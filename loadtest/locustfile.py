"""Twenty simulated people doing what real visitors and staff do on Daftar.

Each simulated person has their own address (X-Forwarded-For), so per-visitor rate limits apply as in production.
"""

import itertools
import os
import random
import re
import uuid

import urllib3
from locust import HttpUser, between, events, task

urllib3.disable_warnings()

_ips = itertools.count(10)
SEARCHES = ["eid", "Eid ul-Fitr", "ashura", "independence", "bank holiday", "عید", "تعطیلات", "2026", "Iqbal", "labour"]
NOTICE_LINK = re.compile(r'href="(/notices/[0-9a-f-]{36}/[a-z0-9-]+/)"')
DESK_LINK = re.compile(r'href="(/desk/notices/[0-9a-f-]{36}/)"')
CSRF = re.compile(r'name="csrfmiddlewaretoken" value="([^"]+)"')
VERSION = re.compile(r'name="version" value="(\d+)"')
ISSUER = re.compile(r'<option value="(\d+)"')
PASSWORD = os.environ.get("LOADTEST_STAFF_PASSWORD", "")
STRESS = os.environ.get("STRESS") == "1"


LIGHT = os.environ.get("LIGHT") == "1"


def people(n, light=0):
    """Exact head counts: 20 people normally, 5 with LIGHT=1; under stress the mix scales by weight."""
    if STRESS:
        return 0
    return light if LIGHT else n


def pdf(text):
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


class Person(HttpUser):
    abstract = True

    def on_start(self):
        self.client.verify = False
        n = next(_ips)
        self.client.headers.update(
            {"X-Forwarded-For": f"198.18.{n // 250}.{n % 250 + 1}", "User-Agent": f"Mozilla/5.0 Daftar-load {n}"}
        )
        self.notices = []

    def page(self, path, name=None, **kwargs):
        response = self.client.get(path, name=name or path, **kwargs)
        self.notices = NOTICE_LINK.findall(response.text) or self.notices
        return response

    def open_notice(self):
        if not self.notices:
            self.page("/notices/")
        if self.notices:
            path = random.choice(self.notices)
            self.page(path, name="/notices/[id]/[slug]/")
            notice_id = path.split("/")[2]
            return notice_id
        return None


class Visitor(Person):
    """Someone checking whether there is a holiday: home page, search, filters, one notice, the PDF."""

    fixed_count = people(10, 2)
    weight = 10
    wait_time = between(2, 8)

    @task(3)
    def browse(self):
        self.page("/")
        self.page("/notices/")

    @task(5)
    def search(self):
        q = random.choice(SEARCHES)
        self.page("/notices/", params={"q": q}, name="/notices/?q=[term]")
        self.client.get("/notices/", params={"q": q}, headers={"HX-Request": "true"}, name="/notices/?q=[term] (live)")

    @task(2)
    def filter(self):
        params = {"country": random.choice(["PK", "AE", "SA"]), "scope": random.choice(["", "banks", "public"])}
        self.page("/notices/", params=params, name="/notices/?country=[c]&scope=[s]")

    @task(4)
    def read_a_notice(self):
        notice_id = self.open_notice()
        if notice_id and random.random() < 0.4:
            self.client.get(f"/notices/{notice_id}/document/", name="/notices/[id]/document/")

    @task(1)
    def next_page(self):
        response = self.page("/notices/")
        cursor = re.search(r'href="[^"]*cursor=([^"&]+)', response.text)
        if cursor:
            self.page("/notices/", params={"cursor": cursor.group(1)}, name="/notices/?cursor=[next]")

    @task(1)
    def about_and_verify(self):
        self.page("/about/")
        self.page("/verify/")
        self.client.get("/static/css/app.css", name="/static/[asset]")
        self.client.get("/static/js/app.js", name="/static/[asset]")


class UrduVisitor(Visitor):
    """The same journeys in Urdu and Arabic, on a phone."""

    fixed_count = people(3, 1)
    weight = 3

    def on_start(self):
        super().on_start()
        self.lang = random.choice(["/ur", "/ar"])
        self.client.headers["User-Agent"] = "Mozilla/5.0 (Linux; Android 15) Mobile Daftar-load"

    def page(self, path, name=None, **kwargs):
        if path == "/" or path.startswith(("/notices/", "/about/", "/verify/")):
            path, name = self.lang + path, self.lang + (name or path)
        return super().page(path, name=name, **kwargs)


class Researcher(Person):
    """A journalist or developer using the API, feed, exports and citations."""

    fixed_count = people(3, 1)
    weight = 3
    wait_time = between(1, 5)

    @task(4)
    def api(self):
        self.client.get("/api/v1/notices/", params={"q": random.choice(SEARCHES)}, name="/api/v1/notices/?q=[term]")
        self.client.get("/api/v1/holidays/", params={"year": random.choice([2025, 2026]), "country": "PK"},
                        name="/api/v1/holidays/?year=[y]")  # fmt: skip

    @task(2)
    def detail_and_citation(self):
        listing = self.client.get("/api/v1/notices/", name="/api/v1/notices/").json()["results"]
        if listing:
            notice_id = random.choice(listing)["id"]
            self.client.get(f"/api/v1/notices/{notice_id}/", name="/api/v1/notices/[id]/")
            self.client.get(f"/notices/{notice_id}/cite.bib", name="/notices/[id]/cite.bib")
            self.client.get(f"/notices/{notice_id}/og.png", name="/notices/[id]/og.png")

    @task(1)
    def exports(self):
        self.client.get("/notices/feed/", name="/notices/feed/")
        self.client.get("/notices/export.csv", params={"country": "PK"}, name="/notices/export.csv")
        self.client.get("/notices/export.json", name="/notices/export.json")

    @task(1)
    def machine_readable(self):
        for path in ("/sitemap.xml", "/robots.txt", "/llms.txt"):
            self.client.get(path, name=path)


class Staff(Person):
    abstract = True
    username_prefix = ""
    wait_time = between(5, 15)
    _numbers = None

    def on_start(self):
        super().on_start()
        number = next(type(self)._numbers)
        self.sign_in(f"{self.username_prefix}{number}")

    def csrf(self, html):
        match = CSRF.search(html)
        return match.group(1) if match else ""

    def sign_in(self, username):
        form = self.client.get("/accounts/login/", name="/accounts/login/")
        self.client.post(
            "/accounts/login/",
            {"username": username, "password": PASSWORD, "csrfmiddlewaretoken": self.csrf(form.text)},
            headers={"Referer": self.host + "/accounts/login/"},
            name="/accounts/login/ (sign in)",
        )

    def transition(self, desk_path, action, note=""):
        page = self.client.get(desk_path, name="/desk/notices/[id]/")
        version = VERSION.search(page.text)
        if not version:
            return None
        return self.client.post(
            f"{desk_path}status/{action}/",
            {"version": version.group(1), "note": note, "csrfmiddlewaretoken": self.csrf(page.text)},
            headers={"Referer": self.host + desk_path},
            name=f"/desk/notices/[id]/status/{action}/",
        )


class Reviewer(Staff):
    """Archives new notices from PDFs and sends them for review."""

    fixed_count = people(2, 1)
    weight = 2
    username_prefix = "reviewer"
    _numbers = itertools.cycle(range(1, 4))

    @task(3)
    def add_a_notice(self):
        form = self.client.get("/desk/new/", name="/desk/new/")
        issuers = ISSUER.findall(form.text)
        if not issuers:
            return
        tag = uuid.uuid4().hex[:10]
        response = self.client.post(
            "/desk/new/",
            {
                "csrfmiddlewaretoken": self.csrf(form.text),
                "title": f"Simulated notice {tag}",
                "issuer": random.choice(issuers),
                "issued_on": "2026-12-01",
                "scope": random.choice(["public", "banks", "all_government"]),
                "reference_number": f"SIM/{tag}",
            },
            files={"document": (f"{tag}.pdf", pdf(f"Simulated notice {tag}"), "application/pdf")},
            headers={"Referer": self.host + "/desk/new/"},
            name="/desk/new/ (upload)",
        )
        desk = re.search(r"/desk/notices/[0-9a-f-]{36}/", response.url)
        if desk:
            self.transition(desk.group(0), "submit")

    @task(2)
    def check_the_desk(self):
        self.client.get("/desk/", name="/desk/")
        self.client.get("/accounts/security/", name="/accounts/security/")


class Publisher(Staff):
    """Publishes what reviewers sent, a different person from the author as the review rule requires."""

    fixed_count = people(1, 0)
    weight = 1
    username_prefix = "publisher"
    _numbers = itertools.cycle(range(1, 4))

    @task
    def publish_waiting_notices(self):
        queue = self.client.get("/desk/", params={"status": "review"}, name="/desk/?status=review")
        for desk_path in DESK_LINK.findall(queue.text)[:3]:
            self.transition(desk_path, "publish")


class Abuser(Person):
    """Someone poking at the site: guessing passwords, odd URLs, oversized and hostile input."""

    fixed_count = people(1, 0)
    weight = 1
    wait_time = between(1, 3)

    def expect(self, method, path, allowed, name, **kwargs):
        with self.client.request(method, path, name=name, catch_response=True, **kwargs) as response:
            if response.status_code in allowed:
                response.success()
            else:
                response.failure(f"unexpected {response.status_code}")

    @task(3)
    def guess_passwords(self):
        form = self.client.get("/accounts/login/", name="/accounts/login/")
        token = CSRF.search(form.text)
        self.expect(
            "POST",
            "/accounts/login/",
            (200, 429),
            "/accounts/login/ (wrong password)",
            data={"username": "publisher1", "password": "guess", "csrfmiddlewaretoken": token[1] if token else ""},
            headers={"Referer": self.host + "/accounts/login/"},
        )

    @task(2)
    def hostile_input(self):
        q = random.choice(["' OR 1=1 --", "<script>alert(1)</script>", "../../etc/passwd", "a" * 5000, "%00"])
        self.expect("GET", "/notices/", (200, 400, 414, 429), "/notices/?q=[hostile]", params={"q": q})
        self.expect("GET", "/api/v1/notices/", (200, 400, 429), "/api/v1/notices/?[bad]", params={"issued_from": "x"})

    @task(2)
    def forbidden_places(self):
        for path in ("/desk/", "/admin/", "/accounts/security/", "/.env", "/wp-login.php", "/notices/../../etc"):
            self.expect("GET", path, (301, 302, 400, 404, 429), "[forbidden or missing]", allow_redirects=False)
        self.expect("POST", "/api/v1/notices/", (403, 405, 429), "/api/v1/notices/ (POST)")


@events.quitting.add_listener
def summary(environment, **_kwargs):
    stats = environment.stats.total
    if stats.num_requests:
        print(
            f"SUMMARY requests={stats.num_requests} failures={stats.num_failures} "
            f"rps={stats.total_rps:.1f} p50={stats.get_response_time_percentile(0.5):.0f}ms "
            f"p95={stats.get_response_time_percentile(0.95):.0f}ms p99={stats.get_response_time_percentile(0.99):.0f}ms"
        )
