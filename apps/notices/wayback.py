import time

import httpx
from django.conf import settings

SAVE_ENDPOINT = "https://web.archive.org/save"
STATUS_ENDPOINT = "https://web.archive.org/save/status/"
AVAILABLE_ENDPOINT = "https://archive.org/wayback/available"
CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
RETRIES = 3


class WaybackError(Exception):
    pass


def _client():
    return httpx.Client(timeout=60.0, headers={"User-Agent": settings.FETCH_USER_AGENT}, trust_env=False)


def _get_json(client, url, **kwargs):
    """GET with exponential backoff; archive.org regularly answers 502/503 under load."""
    for attempt in range(RETRIES):
        try:
            response = client.get(url, **kwargs)
            if response.status_code < 500 and response.status_code != 429:
                return response.raise_for_status().json()
        except httpx.TransportError, ValueError:
            pass
        time.sleep(2**attempt)
    raise WaybackError(f"archive.org did not respond ({url.split('/')[2]}).")


def _auth(access, secret):
    return {"Authorization": f"LOW {access}:{secret}", "Accept": "application/json"}


def check_keys():
    """Return today's Save Page Now quota, proving the configured keys are accepted."""
    access, secret = settings.WAYBACK_ACCESS_KEY, settings.WAYBACK_SECRET_KEY
    if not (access and secret):
        raise WaybackError("Set WAYBACK_ACCESS_KEY and WAYBACK_SECRET_KEY in .env.")
    with _client() as client:
        try:
            response = client.get(STATUS_ENDPOINT + "user", headers=_auth(access, secret))
        except httpx.HTTPError as exc:
            raise WaybackError("archive.org could not be reached.") from exc
    if response.status_code in (401, 403):
        raise WaybackError("archive.org rejected the keys.")
    try:
        return response.raise_for_status().json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WaybackError(f"archive.org answered HTTP {response.status_code}.") from exc


def latest_snapshot(url):
    with _client() as client:
        try:
            data = _get_json(client, AVAILABLE_ENDPOINT, params={"url": url})
            closest = data.get("archived_snapshots", {}).get("closest") or {}
            if closest.get("available"):
                return closest["url"].replace("http://", "https://", 1)
        except WaybackError:
            pass
        rows = _get_json(
            client,
            CDX_ENDPOINT,
            params={
                "url": url,
                "output": "json",
                "limit": "-1",
                "filter": "statuscode:200",
                "fl": "timestamp,original",
            },
        )
    if len(rows) > 1:
        timestamp, original = rows[-1]
        return f"https://web.archive.org/web/{timestamp}/{original}"
    return ""


def save(url, *, poll_seconds=5, max_wait=180):
    """Ask Save Page Now for a fresh capture; without keys, use the newest existing capture."""
    access, secret = settings.WAYBACK_ACCESS_KEY, settings.WAYBACK_SECRET_KEY
    if not (access and secret):
        snapshot = latest_snapshot(url)
        if not snapshot:
            raise WaybackError("No existing snapshot. Add Wayback keys to request a new capture.")
        return snapshot

    auth = _auth(access, secret)
    with _client() as client:
        try:
            job = client.post(SAVE_ENDPOINT, headers=auth, data={"url": url, "skip_first_archive": "1"}).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise WaybackError("Save Page Now could not be reached.") from exc
        job_id = job.get("job_id")
        if not job_id:
            raise WaybackError(job.get("message", "Save Page Now did not return a job."))
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            time.sleep(poll_seconds)
            status = _get_json(client, STATUS_ENDPOINT + job_id, headers=auth)
            if status.get("status") == "success":
                return f"https://web.archive.org/web/{status['timestamp']}/{status['original_url']}"
            if status.get("status") == "error":
                raise WaybackError(status.get("message", "Capture failed."))
    raise WaybackError("Timed out waiting for the Wayback Machine.")
