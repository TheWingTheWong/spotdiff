"""Just enough CSS structure for test-case reduction.

A stylesheet is split into rules: `prelude { body }`. Bodies of conditional group rules (@media,
@supports, @layer, @container, @document, @scope, @starting-style) hold nested rules; every
other body is a declaration list, split on top-level semicolons. Strings, comments, escapes and
parentheses are respected; nothing is validated, because the browsers are the judge.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

GROUP_AT = ("@media", "@supports", "@layer", "@container", "@document", "@scope",
            "@starting-style", "@-moz-document")


@dataclass
class Rule:
    prelude: str
    decls: list[str] | None = None          # declaration list, or
    children: list["Rule"] | None = None    # nested rules
    raw: str | None = None                  # statement at-rule without a block (@import ...;)
    keep: bool = True
    nested_decls: list[str] = field(default_factory=list)

    @property
    def is_group(self) -> bool:
        return self.children is not None


def _skip_comment(s: str, i: int) -> int:
    j = s.find("*/", i + 2)
    return len(s) if j < 0 else j + 2


def _skip_string(s: str, i: int) -> int:
    q = s[i]
    i += 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == q or c == "\n":
            return i + 1
        i += 1
    return i


def _match_block(s: str, i: int) -> int:
    """s[i] == '{'; return index just past the matching '}'."""
    depth = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "/" and s.startswith("/*", i):
            i = _skip_comment(s, i)
            continue
        if c in "\"'":
            i = _skip_string(s, i)
            continue
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def strip_comments(s: str) -> str:
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n:
            out.append(s[i:i + 2])
            i += 2
            continue
        if s.startswith("/*", i):
            i = _skip_comment(s, i)
            continue
        if s[i] in "\"'":
            j = _skip_string(s, i)
            out.append(s[i:j])
            i = j
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def split_top(s: str, sep: str = ";") -> list[str]:
    parts, depth, cur, i, n = [], 0, [], 0, len(s)
    while i < n:
        c = s[i]
        if c in "\"'":
            j = _skip_string(s, i)
            cur.append(s[i:j])
            i = j
            continue
        if c == "\\" and i + 1 < n:
            cur.append(s[i:i + 2])
            i += 2
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == sep and depth <= 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def parse(css: str) -> list[Rule]:
    css = strip_comments(css)
    rules: list[Rule] = []
    i, n = 0, len(css)
    while i < n:
        while i < n and css[i] in " \t\r\n\f;":
            i += 1
        if i >= n:
            break
        # read prelude up to '{' or ';' at depth 0
        j, depth = i, 0
        while j < n:
            c = css[j]
            if c == "\\":
                j += 2  # an escaped character (Tailwind: .bg-\[url\(\'x\'\)\]) is never syntax
                continue
            if c in "\"'":
                j = _skip_string(css, j)
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif depth <= 0 and c in "{;":
                break
            elif c == "}" and depth <= 0:
                break
            j += 1
        prelude = css[i:j].strip()
        if j >= n or css[j] in ";}":
            if prelude:
                rules.append(Rule(prelude, raw=prelude + ";"))
            i = j + 1
            continue
        end = _match_block(css, j)
        body = css[j + 1:end - 1]
        low = prelude.lower()
        if low.startswith(GROUP_AT) and not (low.startswith("@layer") and "{" not in css[j:j + 1]):
            rules.append(Rule(prelude, children=parse(body)))
        else:
            decls, nested = _split_body(body)
            r = Rule(prelude, decls=decls)
            if nested:
                r.children = None
                r.nested_decls = []
                # CSS nesting: keep nested rules verbatim as declarations-level raw text
                r.decls = decls + nested
            rules.append(r)
        i = end
    return rules


def _split_body(body: str) -> tuple[list[str], list[str]]:
    """Declarations, plus nested rule blocks (CSS nesting) kept as opaque strings."""
    decls, nested = [], []
    i, n, start = 0, len(body), 0
    depth = 0
    while i < n:
        c = body[i]
        if c == "\\":
            i += 2
            continue
        if c in "\"'":
            i = _skip_string(body, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "{" and depth <= 0:
            end = _match_block(body, i)
            nested.append(body[start:end].strip())
            i = start = end
            continue
        elif c == ";" and depth <= 0:
            d = body[start:i].strip()
            if d:
                decls.append(d)
            start = i + 1
        i += 1
    d = body[start:].strip()
    if d:
        decls.append(d)
    return decls, nested


def serialize(rules: list[Rule], indent: str = "") -> str:
    out = []
    for r in rules:
        if not r.keep:
            continue
        if r.raw is not None:
            out.append(indent + r.raw)
        elif r.children is not None:
            inner = serialize(r.children, indent + "  ")
            if inner.strip():
                out.append(f"{indent}{r.prelude} {{\n{inner}\n{indent}}}")
        else:
            if not r.decls and not r.prelude.lower().startswith("@font-face"):
                continue
            body = "; ".join(d for d in r.decls) if r.decls else ""
            out.append(f"{indent}{r.prelude} {{ {body} }}")
    return "\n".join(out)


def iter_rules(rules: list[Rule]):
    for r in rules:
        yield r
        if r.children:
            yield from iter_rules(r.children)


URL_RE = re.compile(r"""url\(\s*(["']?)([^"')]+)\1\s*\)""", re.I)
IMPORT_RE = re.compile(r"""^@import\s+(?:url\(\s*)?["']?([^"')\s]+)["']?\s*\)?\s*([^;]*)""", re.I)


def absolutize_urls(css: str, base: str) -> str:
    """Resolve relative url(...) references against `base` (a local path or URL)."""

    def sub(m: re.Match) -> str:
        ref = m.group(2).strip()
        if ref.startswith(("data:", "#", "/", "http:", "https:")):
            return m.group(0)
        return f'url("{urljoin(base, ref)}")'

    return URL_RE.sub(sub, css)


def selectors(prelude: str) -> list[str]:
    return split_top(prelude, ",")


PSEUDO_STATE = re.compile(
    r"::?(?:hover|focus|focus-visible|focus-within|active|visited|link|checked|disabled|enabled|"
    r"target|placeholder-shown|autofill|-webkit-autofill|invalid|valid|required|optional|"
    r"before|after|first-line|first-letter|marker|placeholder|selection|backdrop|"
    r"-webkit-[a-z-]+|-moz-[a-z-]+|-ms-[a-z-]+)(?:\([^)]*\))?",
    re.I,
)


def matchable(selector: str) -> str:
    """A selector with state and pseudo-elements stripped, for 'could this ever match' tests."""
    s = PSEUDO_STATE.sub("", selector).strip()
    return s or "*"
