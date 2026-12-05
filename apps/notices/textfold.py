import re

# Arabic and Urdu write the same letters with different code points (ي/ی, ك/ک, ه/ہ), so a notice typed
# on an Arabic keyboard would never match a query typed on an Urdu one. Both sides fold to the Urdu form.
# The same table drives the database column (Postgres translate()) and the query, so they cannot drift.
_PAIRS = {
    "ي": "ی",
    "ى": "ی",
    "ك": "ک",
    "ه": "ہ",
    "ھ": "ہ",
    "ۀ": "ہ",
    "ۂ": "ہ",
    "ة": "ہ",
    "ۃ": "ہ",
    "أ": "ا",
    "إ": "ا",
    "آ": "ا",
    "ٱ": "ا",
    "ؤ": "و",
    **{chr(0x0660 + d): str(d) for d in range(10)},
    **{chr(0x06F0 + d): str(d) for d in range(10)},
}
_DROPPED = "".join(chr(c) for c in [*range(0x064B, 0x0660), 0x0670, 0x0640])

FOLD_FROM = "".join(_PAIRS) + _DROPPED
FOLD_TO = "".join(_PAIRS.values())

_TABLE = str.maketrans({**_PAIRS, **dict.fromkeys(_DROPPED)})
_ARABIC_SCRIPT = re.compile("[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")


def fold(value):
    return value.lower().translate(_TABLE)


def is_arabic_script(value):
    return bool(_ARABIC_SCRIPT.search(value))
