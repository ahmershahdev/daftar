from django.http import HttpResponse, HttpResponseNotFound
from django.test import RequestFactory

from apps.core.debug import FriendlyNotFoundMiddleware


def test_debug_404_pages_are_replaced_by_the_real_one(db):
    debug_page = HttpResponseNotFound("<h1>Page not found at /x</h1>", content_type="text/html")
    middleware = FriendlyNotFoundMiddleware(lambda request: debug_page)
    response = middleware(RequestFactory().get("/x"))
    assert response.status_code == 404 and b"This page is not in the register." in response.content
    assert middleware(RequestFactory().get("/x?debug")) is debug_page


def test_other_responses_pass_through():
    json_404 = HttpResponseNotFound('{"error": "not found"}', content_type="application/json")
    assert FriendlyNotFoundMiddleware(lambda r: json_404)(RequestFactory().get("/api/x")) is json_404
    ok = HttpResponse("fine")
    assert FriendlyNotFoundMiddleware(lambda r: ok)(RequestFactory().get("/")) is ok
