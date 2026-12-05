import pytest

from apps.notices import sandbox


def test_extraction_runs_in_a_child_process(pdf_bytes, settings):
    settings.EXTRACT_SANDBOX = True
    text, method = sandbox.extract(pdf_bytes, "application/pdf")
    assert method == "pdf_text" and "Eid" in text


def test_a_broken_document_fails_cleanly(settings):
    settings.EXTRACT_SANDBOX = True
    with pytest.raises(sandbox.SandboxError, match="Extraction failed"):
        sandbox.extract(b"%PDF-1.7 not really a pdf", "application/pdf")


def test_a_hanging_parser_is_stopped(settings, monkeypatch):
    settings.EXTRACT_SANDBOX = True
    settings.EXTRACT_TIMEOUT = 1
    monkeypatch.setattr(sandbox.sys, "executable", sandbox.sys.executable)
    real_run = sandbox.subprocess.run

    def slow(args, **kwargs):
        return real_run([args[0], "-c", "import time; time.sleep(5)"], **kwargs)

    monkeypatch.setattr(sandbox.subprocess, "run", slow)
    with pytest.raises(sandbox.SandboxError, match="longer than 1 seconds"):
        sandbox.extract(b"%PDF", "application/pdf")


def test_the_child_gets_no_secrets(monkeypatch):
    monkeypatch.setenv("DJANGO_SECRET_KEY", "top-secret")
    monkeypatch.setenv("RESEND_API_KEY", "re_secret")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")
    env = sandbox._environment()
    assert not {"DJANGO_SECRET_KEY", "RESEND_API_KEY", "POSTGRES_PASSWORD"} & env.keys()
