import ipaddress

from django.conf import settings


def client_ip(request):
    """Client address, trusting X-Forwarded-For only for the configured number of proxies."""
    remote = request.META.get("REMOTE_ADDR", "")
    hops = settings.TRUSTED_PROXY_COUNT
    if hops:
        chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(chain) >= hops:
            remote = chain[-hops]
    try:
        return str(ipaddress.ip_address(remote))
    except ValueError:
        return "unknown"


def stored_ip(request):
    """The client address for a database column, or None when it is not a valid address."""
    ip = client_ip(request)
    return None if ip == "unknown" else ip
