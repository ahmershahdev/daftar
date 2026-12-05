import json
import os
import subprocess
import sys

from django.conf import settings

from . import extract as in_process


class SandboxError(Exception):
    pass


def _limits():  # pragma: no cover - only runs in the child on POSIX
    import resource

    memory = settings.EXTRACT_MEMORY_LIMIT
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (settings.EXTRACT_CPU_SECONDS, settings.EXTRACT_CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (50 * 1024 * 1024, 50 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NPROC, (16, 16))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _environment():
    """Only what Python and tesseract need: no database URL, no secret key, no API keys."""
    keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "TESSDATA_PREFIX", "PYTHONPATH")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def extract(data: bytes, mime: str):
    """Parse an untrusted document in a short-lived child process with resource limits."""
    if not settings.EXTRACT_SANDBOX:
        return in_process.extract(data, mime)
    config = {
        "mime": mime,
        "tesseract": settings.TESSERACT_CMD,
        "languages": settings.OCR_LANGUAGES,
        "max_pages": settings.EXTRACT_MAX_PAGES,
    }
    try:
        result = subprocess.run(  # noqa: S603 - our own interpreter and module, argument list, no shell
            [sys.executable, "-m", "apps.notices.extract_worker", json.dumps(config)],
            input=data,
            capture_output=True,
            timeout=settings.EXTRACT_TIMEOUT,
            cwd=settings.BASE_DIR,
            env=_environment(),
            preexec_fn=_limits if os.name == "posix" else None,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SandboxError(f"Extraction took longer than {settings.EXTRACT_TIMEOUT} seconds.") from exc
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
        raise SandboxError(f"Extraction failed (exit {result.returncode}): {detail[0][:300]}")
    payload = json.loads(result.stdout)
    return payload["text"], payload["method"]
