import pytest
from django.utils import translation


@pytest.fixture(autouse=True)
def default_language():
    # The test client leaves the last request's language active, which would leak Urdu or Arabic into later tests.
    yield
    translation.activate("en")
