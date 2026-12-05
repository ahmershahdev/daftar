import io
import re
from functools import cache

from django.conf import settings
from django.utils.formats import date_format
from django.utils.translation import override
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1200, 630
MARGIN = 88
PAPER = (243, 239, 230)
INK = (24, 22, 18)
INK_2 = (88, 84, 76)
SEAL = (166, 48, 28)
RULE = (214, 207, 194)
FONTS = settings.BASE_DIR / "static" / "fonts"
SITE_CARD = settings.BASE_DIR / "static" / "img" / "og.png"
LOGO_BOX = (84, 80, 176, 172)
# Pillow here has no complex-script shaping, so Urdu and Arabic letters would render disconnected.
RTL_SCRIPT = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")


@cache
def _font(name, size, variation=None):
    font = ImageFont.truetype(str(FONTS / name), size)
    if variation is not None:
        font.set_variation_by_axes([variation])
    return font


@cache
def _logo():
    # The seal from the site-wide card, so every card carries exactly the same mark.
    return Image.open(SITE_CARD).convert("RGB").crop(LOGO_BOX)


def _wrap(draw, text, font, width):
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if draw.textlength(candidate, font=font) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    return [*lines, line] if line else lines


def _clip(draw, text, font, width):
    if draw.textlength(text, font=font) <= width:
        return text
    words = text.split()
    while words and draw.textlength(" ".join(words) + "…", font=font) > width:
        words.pop()
    return " ".join(words).rstrip(" ,.;:") + "…"


def _fit_title(draw, title):
    width = WIDTH - 2 * MARGIN
    for size in (78, 66, 56):
        font = _font("instrument-serif-latin-400-normal.woff2", size)
        lines = _wrap(draw, title, font, width)
        if len(lines) <= 3:
            return font, lines
    lines = lines[:3]
    lines[-1] = _clip(draw, lines[-1] + "…", font, width)
    return font, lines


def _holiday_line(holidays):
    if not holidays:
        return ""
    first = holidays[0]
    start, end = first.starts_on, max(h.ends_on for h in holidays)
    if start == end:
        span = date_format(start, "j F Y")
    elif start.year == end.year:
        span = f"{date_format(start, 'j F')} to {date_format(end, 'j F Y')}"
    else:
        span = f"{date_format(start, 'j F Y')} to {date_format(end, 'j F Y')}"
    if len(holidays) > 1:
        name = f"{len(holidays)} holidays"
    else:
        name = "Holiday" if RTL_SCRIPT.search(first.name) else first.name
    return f"{name} · {span}"


def render(notice):
    """A 1200x630 social preview card for one notice, in the same style as the site-wide image."""
    with override("en"):
        holidays = sorted(notice.holidays.all(), key=lambda h: h.starts_on)
        image = Image.new("RGB", (WIDTH, HEIGHT), PAPER)
        draw = ImageDraw.Draw(image)
        mono = _font("geist-mono-latin-wght-normal.woff2", 22)
        sans = _font("geist-latin-wght-normal.woff2", 30, 500)

        image.paste(_logo(), (MARGIN - 4, 56))
        serif = "instrument-serif-latin-400-normal.woff2"
        draw.text((MARGIN + 108, 102), "Daftar", font=_font(serif, 46), fill=INK, anchor="lm")
        draw.text((WIDTH - MARGIN, 102), "OFFICIAL HOLIDAY NOTICE", font=mono, fill=INK_2, anchor="rm")

        issuer = notice.issuer.name if not RTL_SCRIPT.search(notice.issuer.name) else notice.issuer.country.name
        eyebrow = _clip(draw, f"{notice.issuer.country_id} · {issuer}".upper(), mono, WIDTH - 2 * MARGIN)
        draw.text((MARGIN, 196), eyebrow, font=mono, fill=SEAL, anchor="lm")

        title = notice.title if not RTL_SCRIPT.search(notice.title) else f"Official holiday notice, {issuer}"
        font, lines = _fit_title(draw, title)
        line_height = int(font.size * 1.04)
        y = 226
        for line in lines:
            draw.text((MARGIN, y), line, font=font, fill=INK)
            y += line_height

        if holiday := _holiday_line(holidays):
            draw.text((MARGIN, min(y + 18, 446)), holiday, font=sans, fill=INK_2)

        draw.line((MARGIN, 498, WIDTH - MARGIN, 498), fill=RULE, width=2)
        footer = f"ISSUED {date_format(notice.issued_on, 'j M Y').upper()}  ·  SHA-256 {notice.sha256[:16]}…"
        if notice.status == notice.Status.WITHDRAWN:
            footer = "WITHDRAWN  ·  " + footer
        draw.text((MARGIN, 540), footer, font=mono, fill=INK_2, anchor="lm")

        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()
