import datetime
import hashlib
import json
from dataclasses import dataclass

from django.contrib.postgres.search import SearchHeadline, SearchQuery, SearchRank, TrigramWordSimilarity
from django.core import signing
from django.db.models import F, FloatField, Q, Value
from django.db.models.functions import Cast, Greatest, StrIndex, Substr
from django.utils.html import escape
from django.utils.safestring import mark_safe

from .models import Notice
from .textfold import fold, is_arabic_script

PAGE_SIZE = 20
EXCERPT_CHARS = 280
_CURSOR_SALT = "notices.search.cursor"

# Private-use code points mark the matched words, so the headline can be HTML-escaped as a whole and
# only then turned into <mark> tags. Letting Postgres emit tags would put unescaped document text in the page.
_OPEN, _CLOSE = "", ""

LIST_FIELDS = (
    "public_id",
    "title",
    "reference_number",
    "issued_on",
    "scope",
    "source_url",
    "wayback_url",
    "issuer__name",
    "issuer__country__code",
    "issuer__country__name",
)


@dataclass
class Page:
    notices: list
    next_cursor: str | None


def _exact(score):
    # Both scores are float4, which the driver reads back rounded; a rounded value in the cursor would
    # re-admit rows tied with the last one shown. As float8 the value survives the round trip exactly.
    return Cast(score, FloatField())


def _fingerprint(params):
    params = {k: v for k, v in params.items() if v}
    raw = json.dumps(params, sort_keys=True, default=lambda v: getattr(v, "pk", str(v)))
    return hashlib.blake2b(raw.encode(), digest_size=8).hexdigest()


def _keys(notice, sort):
    if sort == "relevance":
        return [notice.rank, notice.pk]
    return [notice.issued_on.isoformat(), notice.pk]


def _after(sort, keys):
    if sort == "relevance":
        rank, pk = float(keys[0]), int(keys[1])
        return Q(rank__lt=rank) | Q(rank=rank, pk__lt=pk)
    issued, pk = datetime.date.fromisoformat(keys[0]), int(keys[1])
    if sort == "oldest":
        return Q(issued_on__gt=issued) | Q(issued_on=issued, pk__gt=pk)
    return Q(issued_on__lt=issued) | Q(issued_on=issued, pk__lt=pk)


def _decode_cursor(cursor, fingerprint):
    """A cursor from another query, a tampered one or an expired key all fall back to the first page."""
    if not cursor:
        return None
    try:
        data = signing.loads(cursor, salt=_CURSOR_SALT)
    except signing.BadSignature:
        return None
    if not isinstance(data, dict) or data.get("f") != fingerprint:
        return None
    return data.get("k")


def _highlight(fragment):
    return mark_safe(escape(fragment).replace(_OPEN, "<mark>").replace(_CLOSE, "</mark>"))  # noqa: S308  # nosec B308 B703 - escaped first


def _excerpt(window, needle):
    if not window:
        return ""
    at = window.lower().find(needle.lower()) if needle else -1
    if at < 0:
        return escape(window)
    end = at + len(needle)
    marked = f"{escape(window[:at])}<mark>{escape(window[at:end])}</mark>{escape(window[end:])}"
    return mark_safe(marked)  # noqa: S308  # nosec B308 B703 - every piece is escaped


def _sort(params):
    q = params.get("q") or ""
    sort = params.get("sort") or ("relevance" if q else "newest")
    return "newest" if sort == "relevance" and not q else sort


def matching(params, snippets=False, fields=LIST_FIELDS):
    """Published notices matching a validated SearchForm's cleaned_data, in the requested order."""
    q = params.get("q") or ""
    sort = _sort(params)
    qs = Notice.objects.filter(status=Notice.Status.PUBLISHED).select_related("issuer__country").only(*fields)
    if params.get("country"):
        qs = qs.filter(issuer__country=params["country"])
    if params.get("issuer"):
        qs = qs.filter(issuer=params["issuer"])
    if params.get("scope"):
        qs = qs.filter(scope=params["scope"])
    if params.get("issued_from"):
        qs = qs.filter(issued_on__gte=params["issued_from"])
    if params.get("issued_to"):
        qs = qs.filter(issued_on__lte=params["issued_to"])

    if q and is_arabic_script(q):
        needle = fold(q)
        qs = qs.filter(Q(search_folded__contains=needle) | Q(search_folded__trigram_word_similar=needle))
        qs = qs.annotate(
            rank=_exact(TrigramWordSimilarity(Value(needle), "search_folded")),
            excerpt_window=Substr("text", Greatest(StrIndex("text", Value(q)) - 80, 1), EXCERPT_CHARS),
        )
    elif q:
        query = SearchQuery(q, search_type="websearch", config="english")
        qs = qs.filter(search_vector=query).annotate(rank=_exact(SearchRank(F("search_vector"), query)))
        if snippets:
            qs = qs.annotate(
                headline=SearchHeadline(
                    "text",
                    query,
                    config="english",
                    start_sel=_OPEN,
                    stop_sel=_CLOSE,
                    max_words=35,
                    min_words=15,
                    max_fragments=2,
                    fragment_delimiter=" … ",
                ),
            )

    order = {
        "relevance": ["-rank", "-pk"],
        "oldest": ["issued_on", "pk"],
        "newest": ["-issued_on", "-pk"],
    }[sort]
    return qs.order_by(*order)


def search(params, cursor=None, snippets=True):
    """Run a validated SearchForm's cleaned_data against published notices, one keyset page at a time."""
    q = params.get("q") or ""
    sort = _sort(params)
    arabic = bool(q) and is_arabic_script(q)
    qs = matching(params, snippets=snippets)

    fingerprint = _fingerprint({**params, "sort": sort})
    keys = _decode_cursor(cursor, fingerprint)
    if keys:
        qs = qs.filter(_after(sort, keys))

    rows = list(qs.prefetch_related("holidays")[: PAGE_SIZE + 1])
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    for notice in rows:
        if arabic:
            notice.snippet = _excerpt(notice.excerpt_window, q)
        elif q and snippets:
            notice.snippet = _highlight(notice.headline)
        else:
            notice.snippet = ""

    next_cursor = None
    if more:
        next_cursor = signing.dumps({"f": fingerprint, "k": _keys(rows[-1], sort)}, salt=_CURSOR_SALT, compress=True)
    return Page(notices=rows, next_cursor=next_cursor)
