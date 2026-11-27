"""Frozen pages: parse Chrome's MHTML snapshot and turn it into a deterministic local site.

A snapshot is the DOM Chrome had after the page loaded and ran its scripts, plus every subresource
Chrome captured. For replay we strip all scripts (so both engines lay out the same static tree),
rewrite every absolute URL to a local path, and inject a normalisation stylesheet that forces the
Ahem test font and turns off animations, so text-shaping and timing differences between engines
do not drown out layout differences.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import html
import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urljoin, urlsplit


@dataclass
class Part:
    url: str
    content_type: str
    body: bytes


@dataclass
class Snapshot:
    main_url: str
    parts: dict[str, Part] = field(default_factory=dict)

    @property
    def main(self) -> Part:
        return self.parts[self.main_url]


def parse_mhtml(data: str | bytes) -> Snapshot:
    if isinstance(data, str):
        data = data.encode("utf-8", "surrogateescape")
    msg = email.message_from_bytes(data, policy=email.policy.compat32)
    if not msg.is_multipart():
        raise ValueError("not a multipart MHTML document")
    snap = None
    for part in msg.walk():
        if part.is_multipart():
            continue
        loc = part.get("Content-Location") or ""
        if not loc:
            cid = part.get("Content-ID", "").strip("<>")
            loc = f"cid:{cid}" if cid else ""
        if not loc:
            continue
        body = part.get_payload(decode=True) or b""
        ctype = part.get_content_type()
        if snap is None:
            snap = Snapshot(main_url=loc)
        p = Part(loc, ctype, body)
        snap.parts.setdefault(loc, p)
        cid = part.get("Content-ID", "").strip().strip("<>")
        if cid:
            snap.parts.setdefault(f"cid:{cid}", p)  # frames are referenced as cid: URLs
    if snap is None:
        raise ValueError("MHTML has no parts")
    return snap


# -- URL mapping --------------------------------------------------------------------------
# Absolute URLs become /o/<scheme>/<host><path>?<query>; cid: URLs become /o/cid/<id>.
# The mapping is reversible, so relative URLs inside CSS files resolve naturally against the
# local path and can still be looked up.

def to_local(url: str) -> str:
    if url.startswith("cid:"):
        return "/o/cid/" + quote(url[4:], safe="")
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        return url
    path = u.path or "/"
    safe = "/%:@!$&'()*+,;=~-._"
    local = f"/o/{u.scheme}/{u.netloc}{quote(path, safe=safe)}"
    if u.query:
        local += "?" + u.query
    return local


def from_local(path: str, query: str = "") -> str | None:
    """Inverse of to_local for a request path (without query) plus its query string."""
    if not path.startswith("/o/"):
        return None
    rest = path[3:]
    if rest.startswith("cid/"):
        return "cid:" + unquote(rest[4:])
    scheme, _, rest = rest.partition("/")
    if scheme not in ("http", "https") or not rest:
        return None
    host, _, tail = rest.partition("/")
    url = f"{scheme}://{host}/{tail}"
    return url + "?" + query if query else url


# Only where a URL can start: after a quote, paren, '=', ',' or whitespace. This keeps the regex
# out of data: URIs, whose base64 payload can contain "//".
ABS_URL = re.compile(
    r"""(?<=[\s"'(=,])(?:(?:https?:)?//[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::\d+)?[^\s"'()<>\\]*|cid:[^\s"'()<>\\]+)"""
)


def rewrite_urls(text: str, base: str) -> str:
    """Rewrite absolute and protocol-relative URLs in HTML or CSS text to local paths."""
    scheme = urlsplit(base).scheme or "https"

    def sub(m: re.Match) -> str:
        s = m.group(0)
        if s.startswith("//"):
            s = f"{scheme}:{s}"
        return to_local(html.unescape(s)).replace("&", "&amp;") if "&amp;" in m.group(0) else to_local(s)

    return ABS_URL.sub(sub, text)


# -- HTML cleanup -------------------------------------------------------------------------
SCRIPT = re.compile(r"<script\b[^>]*>.*?</script\s*>", re.I | re.S)
SCRIPT_OPEN = re.compile(r"<script\b[^>]*/>", re.I)
CSP_META = re.compile(r"<meta\b[^>]*http-equiv\s*=\s*[\"']?content-security-policy[^>]*>", re.I)
BASE_TAG = re.compile(r"<base\b[^>]*>", re.I)
EVENT_ATTR = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.I)
PRELOAD = re.compile(r"<link\b[^>]*rel\s*=\s*[\"']?(?:preload|modulepreload|prefetch|preconnect|dns-prefetch)[^>]*>", re.I)
# Lazy images and iframes load at a moment that depends on timing and viewport heuristics, so
# the same page measured twice can differ. Replay makes them eager in both engines.
LAZY = re.compile(r"""\s+loading\s*=\s*(["']?)lazy\1""", re.I)
JS_URL = re.compile(r"""(href|src|action)\s*=\s*(["'])\s*javascript:[^"']*\2""", re.I)

NORMALISE_CSS = """@layer spotdiff-normalise {
  *, *::before, *::after, ::marker, ::placeholder {
    font-family: SpotdiffBlock !important;
    animation: none !important;
    transition: none !important;
    caret-color: transparent !important;
    scroll-behavior: auto !important;
  }
  html { scrollbar-width: none !important; }
}
@font-face { font-family: SpotdiffBlock; src: url(/__spotdiff/SpotdiffBlock.ttf) format("truetype"); }
::-webkit-scrollbar { display: none !important; width: 0 !important; height: 0 !important; }
"""

# Scripts are stripped, so custom elements would stay undefined and match `:not(:defined)`, which
# many sites use to hide components until their JavaScript loads. Define every custom element
# name with an empty class: no behaviour, but `:defined` matches as it did on the live page.
DEFINE_JS = (
    "(function(){const d=()=>{for(const e of document.querySelectorAll('*')){const n=e.localName;"
    "if(n.includes('-')&&!customElements.get(n)){try{customElements.define(n,class extends HTMLElement{})}"
    "catch(_){}}}};if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',d);"
    "else d()})()"
)

STYLE_TAG = (f'<style id="spotdiff-normalise">{NORMALISE_CSS}</style>'
             f'<script id="spotdiff-define">{DEFINE_JS}</script>')


OLD_NORMALISE = re.compile(r"<style\b[^>]*id=\"?spotdiff-normalise\"?[^>]*>.*?</style>", re.I | re.S)
OLD_DEFINE = re.compile(r"<script\b[^>]*id=\"?spotdiff-define\"?[^>]*>.*?</script>", re.I | re.S)


def clean_html(text: str, base: str, normalise: bool = True) -> str:
    text = OLD_NORMALISE.sub("", text)
    text = OLD_DEFINE.sub("", text)
    text = SCRIPT.sub("", text)
    text = SCRIPT_OPEN.sub("", text)
    text = CSP_META.sub("", text)
    text = BASE_TAG.sub("", text)
    text = PRELOAD.sub("", text)
    text = EVENT_ATTR.sub("", text)
    text = LAZY.sub("", text)
    text = JS_URL.sub(r'\1=\2#\2', text)
    text = rewrite_urls(text, base)
    if normalise:
        text = inject_head(text, STYLE_TAG)
    return text


HEAD_OPEN = re.compile(r"<head\b[^>]*>", re.I)
HTML_OPEN = re.compile(r"<html\b[^>]*>", re.I)


def inject_head(text: str, snippet: str) -> str:
    """Insert `snippet` as the first child of <head> (layers declared first win for !important)."""
    m = HEAD_OPEN.search(text)
    if m:
        return text[: m.end()] + snippet + text[m.end():]
    m = HTML_OPEN.search(text)
    if m:
        return text[: m.end()] + "<head>" + snippet + "</head>" + text[m.end():]
    return snippet + text


def decode_text(body: bytes) -> str:
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return body.decode(enc)
        except UnicodeDecodeError:
            continue
    return body.decode("utf-8", "replace")


def page_bytes(part: Part, normalise: bool = True) -> bytes:
    """Bytes to serve for a part, with HTML and CSS rewritten for replay."""
    if part.content_type == "text/html":
        return clean_html(decode_text(part.body), part.url, normalise).encode("utf-8")
    if part.content_type == "text/css":
        return rewrite_urls(decode_text(part.body), part.url).encode("utf-8")
    return part.body


def fingerprint(snap: Snapshot) -> str:
    h = hashlib.sha256()
    for k in sorted(snap.parts):
        h.update(k.encode())
        h.update(hashlib.sha256(snap.parts[k].body).digest())
    return h.hexdigest()[:16]


def resolve(snap: Snapshot, url: str) -> Part | None:
    """Look up a part, tolerating the small spelling differences HTML and CSS introduce, and
    fragments (a page whose final URL is https://x/#map=... is stored under that full URL)."""
    for cand in (url, html.unescape(url), url.split("#")[0], unquote(url)):
        if cand in snap.parts:
            return snap.parts[cand]
    base = url.split("#")[0]
    for key, part in snap.parts.items():
        if "#" in key and key.split("#")[0] == base:
            return part
    return None


__all__ = [
    "Part", "Snapshot", "parse_mhtml", "to_local", "from_local", "rewrite_urls", "clean_html",
    "inject_head", "page_bytes", "fingerprint", "resolve", "NORMALISE_CSS", "urljoin",
]
