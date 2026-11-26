"""Search Ladybird's GitHub issues for reports that may match a reduced repro.

Used for the novelty check in the audit: for each audited repro, print the top issue matches for
a few query variants built from its CSS properties and tags. Unauthenticated GitHub search allows
10 requests a minute, so this sleeps between queries. A human decides what counts as a match.

    python3 tools/issues.py "empty inline height" "getBoundingClientRect inline"
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request

API = "https://api.github.com/search/issues?per_page=5&q="


def search(terms: str, repo: str = "LadybirdBrowser/ladybird") -> list[dict]:
    q = f"repo:{repo} is:issue {terms}"
    req = urllib.request.Request(API + urllib.parse.quote(q), headers={
        "Accept": "application/vnd.github+json", "User-Agent": "spotdiff-novelty-check"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    return [{"number": i["number"], "title": i["title"], "state": i["state"], "url": i["html_url"]}
            for i in data.get("items", [])]


def main(queries: list[str]) -> None:
    out = {}
    for n, q in enumerate(queries):
        if n:
            time.sleep(7)
        out[q] = search(q)
    json.dump(out, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main(sys.argv[1:])
