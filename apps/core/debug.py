from django.http import HttpResponseNotFound

from .views import page_not_found


class FriendlyNotFoundMiddleware:
    """Development only: show the real 404 page instead of Django's debug page. Add ?debug to see Django's."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        is_debug_page = type(response) is HttpResponseNotFound and response.get("Content-Type", "").startswith(
            "text/html"
        )
        if is_debug_page and "debug" not in request.GET:
            return page_not_found(request, None)
        return response
