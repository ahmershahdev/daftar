from django.contrib.sitemaps import Sitemap
from django.urls import reverse


class StaticSitemap(Sitemap):
    changefreq = "monthly"
    protocol = "https"
    i18n = True
    alternates = True
    x_default = True

    def items(self):
        return [("core:home", 1.0), ("register", 0.8), ("verify", 0.6), ("core:about", 0.6)]

    def location(self, item):
        return reverse(item[0])

    def priority(self, item):
        return item[1]


class NoticeSitemap(Sitemap):
    changefreq = "yearly"
    protocol = "https"
    priority = 0.7
    limit = 5000
    i18n = True
    alternates = True
    x_default = True

    def items(self):
        from apps.notices.models import Notice

        return Notice.objects.filter(status=Notice.Status.PUBLISHED).only("public_id", "updated_at").order_by("pk")

    def lastmod(self, notice):
        return notice.updated_at
