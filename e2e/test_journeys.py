import re

import pytest
from playwright.sync_api import expect

from .conftest import PASSWORD

pytestmark = pytest.mark.e2e


def test_a_visitor_finds_a_notice_and_opens_it(page, live_server, published, errors):
    page.goto(live_server.url + "/")
    page.get_by_role("link", name=re.compile("Notices", re.I)).first.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Search the notices")

    page.get_by_role("searchbox").press_sequentially("Adha", delay=40)
    expect(page.locator("#results")).to_contain_text("Bank holiday for Eid-ul-Adha 2026")
    expect(page).to_have_url(re.compile(r"q=Adha"))
    expect(page.locator(".result__date").first).to_contain_text("3 days")

    page.get_by_role("searchbox").fill("nothing-matches-this")
    page.get_by_role("searchbox").press("Enter")
    expect(page.locator("#results")).not_to_contain_text("Eid-ul-Adha 2026")

    page.get_by_role("searchbox").fill("")
    page.get_by_role("searchbox").press("Enter")
    page.locator("#results").get_by_role("link", name=re.compile("Eid-ul-Adha")).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Bank holiday for Eid-ul-Adha 2026")
    expect(page.locator("dd.mono")).to_have_text(published.sha256)
    assert errors == []


def test_search_button_sits_level_with_the_box(page, live_server, published):
    page.goto(live_server.url + "/notices/")
    box = page.get_by_role("searchbox").bounding_box()
    button = page.get_by_role("button", name="Search").bounding_box()
    assert abs((box["y"] + box["height"]) - (button["y"] + button["height"])) < 1.5


def test_filters_narrow_the_register(page, live_server, published):
    page.goto(live_server.url + "/notices/")
    page.get_by_label("Applies to").select_option("public")
    expect(page.locator("#results")).not_to_contain_text("Eid-ul-Adha 2026")
    page.get_by_label("Applies to").select_option("banks")
    expect(page.locator("#results")).to_contain_text("Eid-ul-Adha 2026")


def test_verify_page_recognises_an_archived_file(page, live_server, published, notice_pdf, tmp_path, errors):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(notice_pdf)
    page.goto(live_server.url + "/verify/")
    page.locator("[data-verify-file]").set_input_files(str(copy))
    expect(page.locator(".verdict--ok")).to_be_visible()
    expect(page.locator(".verdict--ok")).to_contain_text("Bank holiday for Eid-ul-Adha 2026")

    other = tmp_path / "other.pdf"
    other.write_bytes(notice_pdf + b"\n% changed")
    page.goto(live_server.url + "/verify/")
    page.locator("[data-verify-file]").set_input_files(str(other))
    expect(page.locator(".verdict--bad")).to_be_visible()
    assert errors == []


def test_language_and_theme_switches(page, live_server, published):
    page.goto(live_server.url + "/")
    html = page.locator("html")
    before = html.get_attribute("data-theme")
    page.locator("[data-theme-toggle]").click()
    expect(html).not_to_have_attribute("data-theme", before or "")
    chosen = html.get_attribute("data-theme")
    page.reload()
    expect(html).to_have_attribute("data-theme", chosen)

    page.goto(live_server.url + "/ur/notices/")
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.locator("html")).to_have_attribute("lang", "ur")
    page.goto(live_server.url + "/ar/")
    expect(page.locator("html")).to_have_attribute("lang", "ar")


def test_mobile_menu_opens_and_closes(browser, live_server, published):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(live_server.url + "/")
    toggle = page.locator("[data-menu-toggle]")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#drawer").get_by_role("link", name=re.compile("Notices", re.I))).to_be_visible()
    page.keyboard.press("Escape")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_offline_page_follows_the_connection(page, live_server, published):
    page.goto(live_server.url + "/offline/")
    expect(page.locator("[data-state]")).to_have_attribute("data-state", "online", timeout=10000)
    page.context.set_offline(True)
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.locator("[data-state]")).to_have_attribute("data-state", "offline", timeout=10000)
    page.context.set_offline(False)
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.locator("[data-state]")).to_have_attribute("data-state", "online", timeout=10000)


def test_unknown_pages_get_the_custom_404(page, live_server, published):
    response = page.goto(live_server.url + "/notices/not-a-real-page/")
    assert response.status == 404
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("Notices", re.I)).first).to_be_visible()


def test_reviewer_uploads_edits_and_publishes(page, live_server, published, reviewer, notice_pdf, tmp_path, errors):
    page.goto(live_server.url + "/accounts/login/")
    page.get_by_label("Username").fill("reviewer")
    page.get_by_label("Password", exact=True).fill(PASSWORD)
    page.locator("main form").get_by_role("button", name="Sign in").click()
    page.goto(live_server.url + "/desk/new/")

    upload = tmp_path / "new-notice.pdf"
    upload.write_bytes(notice_pdf + b"\n% another notice")
    page.locator("input[type=file]").set_input_files(str(upload))
    page.get_by_label("Title").fill("Independence Day 2026")
    page.get_by_label("Issued by").select_option(label="State Bank of Pakistan (PK)")
    page.get_by_label("Date issued").fill("2026-08-10")
    page.get_by_label("Applies to").select_option("public")
    page.get_by_role("button", name="Add to the register").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Independence Day 2026")
    page.goto(live_server.url + "/notices/")
    expect(page.locator("#results")).not_to_contain_text("Independence Day 2026")

    page.go_back()
    page.get_by_role("button", name="Send for review").click()
    page.get_by_role("button", name="Publish").click()
    expect(page.get_by_role("button", name="Withdraw")).to_be_visible()
    page.goto(live_server.url + "/notices/")
    expect(page.locator("#results")).to_contain_text("Independence Day 2026")
    assert errors == []


def test_restricted_pages_send_visitors_to_sign_in(page, live_server, published):
    for path in ("/desk/", "/desk/new/", "/accounts/security/"):
        page.goto(live_server.url + path)
        expect(page).to_have_url(re.compile(r"/accounts/login/"))
