import pytest

from apps.core.security import safe_http

BLOCKED_HOSTS = [
    "http://127.0.0.1/",
    "http://127.1/",
    "http://2130706433/",
    "http://0x7f000001/",
    "http://017700000001/",
    "http://localhost/",
    "http://0.0.0.0/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:7f00:1]/",
    "http://10.0.0.5/",
    "http://172.16.3.4/",
    "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.64.0.1/",
    "http://[fd00::1]/",
    "http://[fe80::1]/",
    "http://224.0.0.1/",
    "http://255.255.255.255/",
    "https://127.0.0.1:8443/",
]


@pytest.mark.parametrize("url", BLOCKED_HOSTS)
def test_private_and_reserved_addresses_are_refused(url):
    with pytest.raises(safe_http.FetchError, match=r"private or reserved|could not be resolved"):
        safe_http.check_url(url)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("file:///etc/passwd", "Only http and https"),
        ("gopher://example.org/", "Only http and https"),
        ("ftp://example.org/x.pdf", "Only http and https"),
        ("dict://127.0.0.1:11211/", "Only http and https"),
        ("http://user:pass@example.org/", "embedded credentials"),
        ("http:///nohost", "no host"),
    ],
)
def test_unsafe_url_shapes_are_refused(url, message):
    with pytest.raises(safe_http.FetchError, match=message):
        safe_http.check_url(url)


def test_a_host_with_any_private_address_is_refused(monkeypatch):
    def mixed(host, port, type):
        return [(2, 1, 6, "", ("93.184.215.14", port)), (2, 1, 6, "", ("10.0.0.1", port))]

    monkeypatch.setattr(safe_http.socket, "getaddrinfo", mixed)
    with pytest.raises(safe_http.FetchError, match="private"):
        safe_http.resolve_public("mixed.example", 80)


def test_dns_rebinding_is_caught_at_connect_time(monkeypatch):
    answers = iter(["93.184.215.14", "127.0.0.1"])
    monkeypatch.setattr(
        safe_http.socket, "getaddrinfo", lambda host, port, type: [(2, 1, 6, "", (next(answers), port))]
    )
    safe_http.check_url("http://rebind.example/")
    with pytest.raises(safe_http.FetchError, match="private"):
        safe_http.PinnedBackend().connect_tcp("rebind.example", 80)


def test_public_addresses_are_allowed(monkeypatch):
    monkeypatch.setattr(
        safe_http.socket, "getaddrinfo", lambda host, port, type: [(2, 1, 6, "", ("93.184.215.14", port))]
    )
    assert safe_http.resolve_public("example.org", 443) == "93.184.215.14"


def test_proxy_environment_variables_are_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setattr(safe_http, "_follow", lambda client, *a: client)
    client = safe_http.fetch("https://example.org/")
    assert client._trust_env is False
