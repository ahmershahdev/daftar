from django.conf import settings
from django.urls import reverse
from django.utils import translation
from django.utils.dateformat import format as date_format
from django.utils.text import Truncator
from django.utils.translation import gettext as _

from apps.core.seo import DESCRIPTION_MAX, TITLE_MAX, Meta

_SUFFIX = " · Daftar"


def notice_meta(notice):
    # Meta adds the language prefix itself, so it needs the unprefixed path.
    with translation.override(settings.LANGUAGE_CODE):
        path = notice.get_absolute_url()
    title = Truncator(notice.title).chars(TITLE_MAX - len(_SUFFIX)) + _SUFFIX
    description = Truncator(
        f"{notice.issuer.name}, {notice.issuer.country.name}, {date_format(notice.issued_on, 'j F Y')}. "
        f"{notice.get_scope_display()}. Kept with its Wayback snapshot and SHA-256 fingerprint: {notice.title}"
    ).chars(DESCRIPTION_MAX)
    return Meta(
        title=title,
        description=description,
        path=path,
        og_type="article",
        robots="noindex, follow" if notice.status == notice.Status.WITHDRAWN else "index, follow",
        breadcrumbs=((_("Notices"), "/notices/"), (Truncator(notice.title).chars(40), path)),
        extra_schema=(_document_schema(notice, settings.SITE_URL + notice.get_absolute_url()),),
        i18n=True,
        image=reverse("notice_og_image", args=[notice.public_id]),
        image_alt=Truncator(f"Daftar: {notice.title}, issued by {notice.issuer.name}").chars(120),
    )


def _document_schema(notice, url):
    identifiers = [{"@type": "PropertyValue", "propertyID": "SHA-256", "value": notice.sha256}]
    if notice.reference_number:
        identifiers.append({"@type": "PropertyValue", "propertyID": "reference", "value": notice.reference_number})
    publisher = {
        "@type": "GovernmentOrganization",
        "name": notice.issuer.name,
        "address": {"@type": "PostalAddress", "addressCountry": notice.issuer.country_id},
    }
    if notice.issuer.website:
        publisher["url"] = notice.issuer.website
    schema = {
        "@type": "DigitalDocument",
        "@id": f"{url}#document",
        "url": url,
        "name": notice.title,
        "datePublished": notice.issued_on.isoformat(),
        "identifier": identifiers,
        "publisher": publisher,
        "encodingFormat": notice.mime_type or None,
        "sameAs": [link for link in (notice.archive_link, notice.source_link) if link] or None,
        "isBasedOn": settings.SITE_URL + notice.amends.get_absolute_url()
        if notice.amends and notice.amends.is_public
        else None,
    }
    return {k: v for k, v in schema.items() if v is not None}
