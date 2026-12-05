import json
from dataclasses import dataclass, field

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static
from django.utils import translation
from django.utils.translation import gettext_lazy as _

TITLE_MAX = 60
DESCRIPTION_MAX = 160


@dataclass(frozen=True)
class Meta:
    """Per-page SEO data. Lengths are enforced so a page cannot ship an over-long title or description."""

    title: str
    description: str
    path: str
    breadcrumbs: tuple = ()
    og_type: str = "website"
    robots: str = "index, follow"
    extra_schema: tuple = field(default=())
    i18n: bool = False
    image: str = ""
    image_alt: str = ""

    def __post_init__(self):
        if len(self.title) > TITLE_MAX:
            raise ImproperlyConfigured(f"Title is {len(self.title)} chars (max {TITLE_MAX}): {self.title!r}")
        if not 50 <= len(self.description) <= DESCRIPTION_MAX:
            raise ImproperlyConfigured(
                f"Description is {len(self.description)} chars (50-{DESCRIPTION_MAX}): {self.description!r}"
            )

    def localize(self, path, lang=None):
        """Prefix a path for a language. Pages outside i18n_patterns keep their path as is."""
        if not self.i18n:
            return path
        lang = lang or translation.get_language()
        if lang != settings.LANGUAGE_CODE and lang in dict(settings.LANGUAGES):
            return f"/{lang}{path}"
        return path

    @property
    def image_url(self):
        return settings.SITE_URL + (self.image or static("img/og.png"))

    @property
    def image_description(self):
        return self.image_alt or "Daftar: the official word, kept."

    @property
    def canonical(self):
        return settings.SITE_URL + self.localize(self.path)

    @property
    def alternates(self):
        if not self.i18n:
            return []
        links = [(code, settings.SITE_URL + self.localize(self.path, code)) for code, _name in settings.LANGUAGES]
        return [*links, ("x-default", settings.SITE_URL + self.path)]

    @property
    def localized_breadcrumbs(self):
        return [(name, self.localize(path)) for name, path in self.breadcrumbs]

    def schema(self):
        graph = [
            {
                "@type": "WebSite",
                "@id": f"{settings.SITE_URL}/#website",
                "url": f"{settings.SITE_URL}/",
                "name": settings.SITE_NAME,
                "inLanguage": ["en", "ur", "ar"],
                "publisher": {"@id": f"{settings.SITE_URL}/#org"},
            },
            {
                "@type": "Organization",
                "@id": f"{settings.SITE_URL}/#org",
                "name": settings.SITE_NAME,
                "url": f"{settings.SITE_URL}/",
                "logo": f"{settings.SITE_URL}/static/img/logo-512.png",
                "sameAs": [settings.REPOSITORY_URL],
            },
            {
                "@type": "WebPage",
                "@id": f"{self.canonical}#page",
                "url": self.canonical,
                "name": self.title,
                "description": self.description,
                "inLanguage": translation.get_language(),
                "isPartOf": {"@id": f"{settings.SITE_URL}/#website"},
            },
        ]
        if self.breadcrumbs:
            items = [(_("Home"), self.localize("/")), *self.localized_breadcrumbs]
            graph.append(
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": i, "name": name, "item": settings.SITE_URL + url}
                        for i, (name, url) in enumerate(items, start=1)
                    ],
                }
            )
        graph.extend(self.extra_schema)
        # Escape so a value containing "</script>" cannot break out of the tag.
        raw = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, default=str)
        return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
