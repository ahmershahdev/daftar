from django.contrib.sitemaps import Sitemap
from django.urls import reverse


class StaticSitemap(Sitemap):
    changefreq = "monthly"
    protocol = "https"

    def items(self):
        return [("core:home", 1.0), ("register", 0.8), ("core:about", 0.6)]

    def location(self, item):
        return reverse(item[0])

    def priority(self, item):
        return item[1]
