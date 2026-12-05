import httpx
import pytest
from django.core.management import CommandError, call_command

from apps.notices import tasks, wayback
from apps.notices.models import Notice

from .factories import make

REAL_SAVE = wayback.save
URL = "https://www.sbp.org.pk/notice.pdf"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(wayback.time, "sleep", lambda s: None)


def serve(monkeypatch, handler):
    calls = []

    def record(request):
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(wayback, "_client", lambda: httpx.Client(transport=httpx.MockTransport(record)))
    return calls


def keys(settings):
    settings.WAYBACK_ACCESS_KEY, settings.WAYBACK_SECRET_KEY = "access", "secret"


def test_client_ignores_proxy_settings():
    with wayback._client() as client:
        assert client.timeout.read == 60.0 and not client._trust_env


def test_latest_snapshot_uses_the_availability_api(monkeypatch):
    closest = {"available": True, "url": "http://web.archive.org/web/2026/" + URL}
    serve(monkeypatch, lambda r: httpx.Response(200, json={"archived_snapshots": {"closest": closest}}))
    assert wayback.latest_snapshot(URL) == "https://web.archive.org/web/2026/" + URL


def test_latest_snapshot_falls_back_to_cdx_after_retries(monkeypatch):
    def handler(request):
        if "available" in str(request.url):
            return httpx.Response(503)
        return httpx.Response(200, json=[["timestamp", "original"], ["20260522", URL]])

    calls = serve(monkeypatch, handler)
    assert wayback.latest_snapshot(URL) == f"https://web.archive.org/web/20260522/{URL}"
    assert sum("available" in str(c.url) for c in calls) == wayback.RETRIES


def test_latest_snapshot_is_empty_without_captures(monkeypatch):
    serve(monkeypatch, lambda r: httpx.Response(200, json={} if "available" in str(r.url) else [["header"]]))
    assert wayback.latest_snapshot(URL) == ""


def test_save_without_keys_needs_an_existing_capture(monkeypatch):
    monkeypatch.setattr(wayback, "latest_snapshot", lambda url: "")
    with pytest.raises(wayback.WaybackError, match="No existing snapshot"):
        REAL_SAVE(URL)
    monkeypatch.setattr(wayback, "latest_snapshot", lambda url: "https://web.archive.org/web/1/x")
    assert REAL_SAVE(URL) == "https://web.archive.org/web/1/x"


def test_save_with_keys_polls_until_success(monkeypatch, settings):
    keys(settings)

    def handler(request):
        assert request.headers["Authorization"] == "LOW access:secret"
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "spn2-1"})
        return httpx.Response(200, json={"status": "success", "timestamp": "20261206", "original_url": URL})

    serve(monkeypatch, handler)
    assert REAL_SAVE(URL, poll_seconds=0) == f"https://web.archive.org/web/20261206/{URL}"


@pytest.mark.parametrize(
    ("post", "status", "message"),
    [
        (httpx.Response(200, json={"message": "Too many captures"}), None, "Too many captures"),
        (httpx.Response(200, text="not json"), None, "could not be reached"),
        (httpx.Response(200, json={"job_id": "j"}), {"status": "error", "message": "Blocked"}, "Blocked"),
    ],
)
def test_save_reports_failures(monkeypatch, settings, post, status, message):
    keys(settings)
    serve(monkeypatch, lambda r: post if r.method == "POST" else httpx.Response(200, json=status))
    with pytest.raises(wayback.WaybackError, match=message):
        REAL_SAVE(URL, poll_seconds=0)


def test_save_times_out(monkeypatch, settings):
    keys(settings)
    serve(monkeypatch, lambda r: httpx.Response(200, json={"job_id": "j", "status": "pending"}))
    with pytest.raises(wayback.WaybackError, match="Timed out"):
        REAL_SAVE(URL, poll_seconds=0, max_wait=0)


def test_get_json_gives_up_after_transport_errors(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("down")

    serve(monkeypatch, handler)
    with pytest.raises(wayback.WaybackError, match="did not respond"), wayback._client() as client:
        wayback._get_json(client, wayback.CDX_ENDPOINT)


def test_check_keys_command(monkeypatch, settings, capsys):
    with pytest.raises(CommandError, match="Set WAYBACK"):
        call_command("check_wayback")
    keys(settings)
    serve(monkeypatch, lambda r: httpx.Response(200, json={"available": 7, "processing": 0}))
    call_command("check_wayback")
    assert "Captures available now: 7" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("response", "message"), [(httpx.Response(401), "rejected"), (httpx.Response(500), "HTTP 500")]
)
def test_check_keys_failures(monkeypatch, settings, response, message):
    keys(settings)
    serve(monkeypatch, lambda r: response)
    with pytest.raises(wayback.WaybackError, match=message):
        wayback.check_keys()


def test_check_keys_unreachable(monkeypatch, settings):
    keys(settings)

    def handler(request):
        raise httpx.ConnectError("down")

    serve(monkeypatch, handler)
    with pytest.raises(wayback.WaybackError, match="could not be reached"):
        wayback.check_keys()


def test_archive_task_records_failures_and_skips(monkeypatch, issuer):
    notice = make(issuer, source_url=URL, archive_status=Notice.Job.PENDING)
    monkeypatch.setattr(wayback, "save", lambda url: (_ for _ in ()).throw(wayback.WaybackError("down")))
    tasks.archive_notice.call(notice.pk)
    notice.refresh_from_db()
    assert notice.archive_status == Notice.Job.FAILED and "down" in notice.processing_error
    tasks.archive_notice.call(notice.pk)
    Notice.objects.filter(pk=notice.pk).update(archive_status=Notice.Job.DONE)
    tasks.archive_notice.call(notice.pk)
    notice.refresh_from_db()
    assert notice.archive_status == Notice.Job.DONE
