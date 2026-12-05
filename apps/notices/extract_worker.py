"""Runs one extraction in a separate process. Reads the document on stdin, writes JSON on stdout.

Started only by apps.notices.sandbox; it never loads Django settings or touches the database.
"""

import json
import sys

from apps.notices.extract import extract


def main():
    config = json.loads(sys.argv[1])
    mime = config.pop("mime")
    data = sys.stdin.buffer.read()
    text, method = extract(data, mime, **config)
    sys.stdout.write(json.dumps({"text": text, "method": method}))


if __name__ == "__main__":
    main()
