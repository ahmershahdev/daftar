from django import template
from django.conf import settings
from django.urls import translate_url

register = template.Library()

NATIVE_NAMES = {"en": "EN", "ur": "اردو", "ar": "عربي"}
OG_LOCALES = {"en": "en_US", "ur": "ur_PK", "ar": "ar_AR"}


@register.simple_tag(takes_context=True)
def language_links(context):
    request = context["request"]
    current = context.get("LANGUAGE_CODE", settings.LANGUAGE_CODE)
    return [
        {
            "code": code,
            "name": NATIVE_NAMES[code],
            "url": translate_url(request.get_full_path(), code),
            "current": code == current,
        }
        for code, _name in settings.LANGUAGES
    ]


@register.filter
def og_locale(code):
    return OG_LOCALES.get(code, OG_LOCALES["en"])
