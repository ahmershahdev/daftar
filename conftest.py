import pytest
from django.core.cache import cache
from django.utils import translation


@pytest.fixture(autouse=True)
def clean_cache():
    # Rate-limit counters live in the cache; without this, one test's sign-ins count against the next.
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def default_language():
    # The test client leaves the last request's language active, which would leak Urdu or Arabic into later tests.
    yield
    translation.activate("en")
