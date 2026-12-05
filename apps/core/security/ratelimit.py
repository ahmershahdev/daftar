import functools
import hashlib
import math
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.template.loader import render_to_string

from .net import client_ip


def hit(key, limit, window):
    """Count one request in a fixed window. Returns (allowed, seconds_until_reset).

    cache.add is atomic, so concurrent first hits cannot both create the counter,
    and incr is atomic on Redis, so the count cannot be lost under contention.
    """
    now = time.time()
    bucket = int(now // window)
    cache_key = f"rl:{key}:{bucket}"
    if cache.add(cache_key, 1, timeout=window + 1):
        count = 1
    else:
        try:
            count = cache.incr(cache_key)
        except ValueError:
            cache.add(cache_key, 1, timeout=window + 1)
            count = 1
    reset = math.ceil((bucket + 1) * window - now)
    return count <= limit, max(reset, 1)


def _key(scope, request):
    ident = client_ip(request)
    return hashlib.blake2b(f"{scope}|{ident}".encode(), digest_size=12).hexdigest()


def too_many(request, retry_after):
    from django.utils.translation import gettext as _

    from apps.core.seo import Meta

    meta = Meta(
        title=_("Too many requests · Daftar"),
        description=_("Too many requests reached the Daftar archive from your connection. Please wait and retry."),
        path=request.path,
        robots="noindex, nofollow",
    )
    body = render_to_string("errors/429.html", {"retry_after": retry_after, "meta": meta}, request=request)
    response = HttpResponse(body, status=429)
    response.headers["Retry-After"] = str(retry_after)
    return response


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith(settings.STATIC_URL):
            for rule in settings.RATE_LIMITS:
                if request.method in rule["methods"] and request.path.startswith(rule["prefix"]):
                    scope = f"{rule['prefix']}:{','.join(rule['methods'])}"
                    allowed, reset = hit(_key(scope, request), rule["limit"], rule["window"])
                    if not allowed:
                        return too_many(request, reset)
                    break
        return self.get_response(request)


def ratelimit(scope, limit, window, methods=("POST",)):
    """Per-view limit, stacked on top of the global middleware rules."""

    def decorator(view):
        @functools.wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method in methods:
                allowed, reset = hit(_key(scope, request), limit, window)
                if not allowed:
                    return too_many(request, reset)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
