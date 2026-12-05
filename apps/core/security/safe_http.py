import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx
from django.conf import settings

MAX_REDIRECTS = 5


class FetchError(Exception):
    pass


@dataclass
class Fetched:
    url: str
    content: bytes
    content_type: str


def _public(ip):
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def resolve_public(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError("The host could not be resolved.") from exc
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(_public(a) for a in addresses):
        raise FetchError("The link points to a private or reserved address.")
    return addresses[0]


class PinnedBackend(httpcore.SyncBackend):
    """Resolves and validates the host itself, then connects to that exact IP.

    httpx would otherwise resolve again at connect time, so a DNS answer that changes
    between our check and the connection (rebinding) could still reach an internal host.
    TLS keeps verifying the original hostname because httpcore passes it separately for SNI.
    """

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        return super().connect_tcp(resolve_public(host, port), port, timeout, local_address, socket_options)


def _transport():
    transport = httpx.HTTPTransport(retries=0)
    # httpx has no public hook for the network backend, so the pool is replaced.
    transport._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(), network_backend=PinnedBackend())
    return transport


def check_url(url):
    """Early, user-friendly rejection of URLs that cannot be fetched. PinnedBackend is the real enforcement."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise FetchError("Only http and https links can be fetched.")
    if parts.username or parts.password:
        raise FetchError("Links with embedded credentials are not allowed.")
    if not parts.hostname:
        raise FetchError("The link has no host.")
    resolve_public(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    return parts


def fetch(url, *, max_bytes=None, allowed_types=None, timeout=20.0):
    """GET a public URL, following redirects by hand so every hop is re-checked."""
    max_bytes = max_bytes or settings.UPLOAD_MAX_BYTES
    headers = {"User-Agent": settings.FETCH_USER_AGENT, "Accept": ", ".join(allowed_types or ["*/*"])}
    client = httpx.Client(
        transport=_transport(), timeout=timeout, follow_redirects=False, headers=headers, trust_env=False
    )
    try:
        with client:
            return _follow(client, url, max_bytes, allowed_types)
    except httpx.HTTPError as exc:
        raise FetchError(f"The link could not be fetched ({type(exc).__name__}).") from exc


def _follow(client, url, max_bytes, allowed_types):
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        with client.stream("GET", url) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            if response.status_code != 200:
                raise FetchError(f"The server answered with HTTP {response.status_code}.")

            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if allowed_types and content_type not in allowed_types and content_type != "application/octet-stream":
                raise FetchError(f"Unsupported content type: {content_type or 'unknown'}.")
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("The file is larger than the upload limit.")

            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise FetchError("The file is larger than the upload limit.")
            return Fetched(url=str(response.url), content=bytes(body), content_type=content_type)
    raise FetchError("Too many redirects.")
