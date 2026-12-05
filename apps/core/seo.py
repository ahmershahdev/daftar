import json
from dataclasses import dataclass, field

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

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

    def __post_init__(self):
        if len(self.title) > TITLE_MAX:
            raise ImproperlyConfigured(f"Title is {len(self.title)} chars (max {TITLE_MAX}): {self.title!r}")
        if not 50 <= len(self.description) <= DESCRIPTION_MAX:
            raise ImproperlyConfigured(
                f"Description is {len(self.description)} chars (50-{DESCRIPTION_MAX}): {self.description!r}"
            )

    @property
    def canonical(self):
        return settings.SITE_URL + self.path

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
                "isPartOf": {"@id": f"{settings.SITE_URL}/#website"},
            },
        ]
        if self.breadcrumbs:
            items = [("Home", "/"), *self.breadcrumbs]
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
        raw = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
        return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
