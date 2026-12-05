import io
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from django.conf import settings
from PIL import Image

log = logging.getLogger(__name__)

# Below this many characters per page a PDF is treated as a scan and sent to OCR.
MIN_CHARS_PER_PAGE = 40
OCR_DPI_SCALE = 300 / 72


def ocr_available():
    return shutil.which(settings.TESSERACT_CMD) is not None


def _ocr(image: Image.Image) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "page.png"
        image.convert("L").save(path)
        result = subprocess.run(  # noqa: S603 - fixed binary, argument list, no shell
            [settings.TESSERACT_CMD, str(path), "stdout", "-l", settings.OCR_LANGUAGES, "--psm", "3"],
            capture_output=True,
            timeout=120,
            check=False,
        )
    if result.returncode != 0:
        log.warning("tesseract failed: %s", result.stderr.decode(errors="replace")[:500])
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def extract(data: bytes, mime: str):
    """Return (text, method) where method is pdf_text, ocr or none."""
    if mime == "application/pdf":
        pdf = pdfium.PdfDocument(data)
        try:
            pages = [pdf[i] for i in range(min(len(pdf), settings.EXTRACT_MAX_PAGES))]
            texts = [page.get_textpage().get_text_bounded() for page in pages]
            text = "\n\f".join(t.strip() for t in texts)
            if len(text.strip()) >= MIN_CHARS_PER_PAGE * max(len(pages), 1) or not ocr_available():
                return text.strip(), ("pdf_text" if text.strip() else "none")
            ocr_text = "\n\f".join(_ocr(page.render(scale=OCR_DPI_SCALE).to_pil()) for page in pages)
            return ocr_text.strip(), ("ocr" if ocr_text.strip() else "none")
        finally:
            pdf.close()

    if mime.startswith("image/") and ocr_available():
        with Image.open(io.BytesIO(data)) as img:
            text = _ocr(img).strip()
        return text, ("ocr" if text else "none")
    return "", "none"
