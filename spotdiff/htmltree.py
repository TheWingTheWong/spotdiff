"""A small mutable HTML tree: parse with the stdlib parser, edit, serialise back.

It does not try to be a spec-compliant HTML parser. The reducer only needs a faithful round trip
of Chrome-serialised markup and the oracle re-checks every candidate in both engines, so a
candidate the browsers parse differently from this tree simply fails the oracle.
"""
from __future__ import annotations

import html
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr", "keygen", "frame"}
RAW_TEXT = {"script", "style", "textarea", "title", "xmp"}
# Elements whose open tag implicitly closes an open <p>.
CLOSES_P = {"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset",
            "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
            "header", "hgroup", "hr", "main", "menu", "nav", "ol", "p", "pre", "section",
            "table", "ul"}


class Node:
    __slots__ = ("tag", "attrs", "children", "text", "parent")

    def __init__(self, tag: str | None, attrs: list[list[str]] | None = None, text: str = ""):
        self.tag = tag  # None for text nodes, "#doctype" for the doctype
        self.attrs = attrs if attrs is not None else []
        self.children: list[Node] = []
        self.text = text
        self.parent: Node | None = None

    @property
    def is_text(self) -> bool:
        return self.tag is None

    def append(self, child: "Node") -> None:
        child.parent = self
        self.children.append(child)

    def get(self, name: str) -> str | None:
        for k, v in self.attrs:
            if k == name:
                return v
        return None

    def set(self, name: str, value: str) -> None:
        for a in self.attrs:
            if a[0] == name:
                a[1] = value
                return
        self.attrs.append([name, value])

    def remove_attr(self, name: str) -> None:
        self.attrs = [a for a in self.attrs if a[0] != name]

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def elements(self):
        return (n for n in self.walk() if n.tag and not n.tag.startswith("#"))

    def depth(self) -> int:
        d, p = 0, self.parent
        while p is not None:
            d, p = d + 1, p.parent
        return d

    def ancestors(self):
        p = self.parent
        while p is not None:
            yield p
            p = p.parent

    def clone(self) -> "Node":
        n = Node(self.tag, [list(a) for a in self.attrs], self.text)
        for c in self.children:
            n.append(c.clone())
        return n

    def path(self) -> tuple[int, ...]:
        out, n = [], self
        while n.parent is not None:
            out.append(n.parent.children.index(n))
            n = n.parent
        return tuple(reversed(out))

    def at(self, path: tuple[int, ...]) -> "Node":
        n = self
        for i in path:
            n = n.children[i]
        return n


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.root = Node("#document")
        self.stack = [self.root]

    @property
    def cur(self) -> Node:
        return self.stack[-1]

    def handle_decl(self, decl):
        self.cur.append(Node("#doctype", text=decl))

    def handle_starttag(self, tag, attrs):
        if tag in CLOSES_P and any(n.tag == "p" for n in self.stack):
            # an open <p> is closed by block-level content
            while self.stack[-1].tag != "p":
                if self.stack[-1].tag in ("button",):
                    break
                self.stack.pop()
            if self.stack[-1].tag == "p":
                self.stack.pop()
        if tag == "li" and self.cur.tag == "li":
            self.stack.pop()
        if tag in ("dt", "dd") and self.cur.tag in ("dt", "dd"):
            self.stack.pop()
        if tag == "option" and self.cur.tag == "option":
            self.stack.pop()
        if tag in ("tr",) and self.cur.tag in ("td", "th"):
            self.stack.pop()
        if tag in ("tr",) and self.cur.tag == "tr":
            self.stack.pop()
        if tag in ("td", "th") and self.cur.tag in ("td", "th"):
            self.stack.pop()
        n = Node(tag, [[k, v if v is not None else ""] for k, v in attrs])
        self.cur.append(n)
        if tag not in VOID:
            self.stack.append(n)

    def handle_startendtag(self, tag, attrs):
        n = Node(tag, [[k, v if v is not None else ""] for k, v in attrs])
        self.cur.append(n)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self._text(data)

    def handle_entityref(self, name):
        self._text(f"&{name};")

    def handle_charref(self, name):
        self._text(f"&#{name};")

    def _text(self, data: str) -> None:
        kids = self.cur.children
        if kids and kids[-1].is_text:
            kids[-1].text += data
        else:
            self.cur.append(Node(None, text=data))

    def handle_comment(self, data):
        pass

    def unknown_decl(self, data):
        pass


def parse(markup: str) -> Node:
    b = _Builder()
    b.feed(markup)
    b.close()
    return b.root


def _attr(k: str, v: str) -> str:
    if v == "":
        return f" {k}"
    return f' {k}="{v.replace(chr(34), "&quot;")}"'


def serialize(node: Node) -> str:
    out: list[str] = []
    _ser(node, out)
    return "".join(out)


def _ser(n: Node, out: list[str]) -> None:
    if n.is_text:
        out.append(n.text)
        return
    if n.tag == "#doctype":
        out.append(f"<!{n.text}>")
        return
    if n.tag == "#document":
        for c in n.children:
            _ser(c, out)
        return
    out.append(f"<{n.tag}{''.join(_attr(k, v) for k, v in n.attrs)}>")
    if n.tag in VOID:
        return
    for c in n.children:
        _ser(c, out)
    out.append(f"</{n.tag}>")


def text_content(n: Node) -> str:
    return "".join(html.unescape(x.text) for x in n.walk() if x.is_text)


def find_attr(root: Node, name: str) -> Node | None:
    for n in root.elements():
        if n.get(name) is not None:
            return n
    return None


def element_index(root: Node, target: Node, skip: set[str]) -> int:
    """Index of `target` in the same preorder the geometry script uses (body-side elements)."""
    i = 0

    def go(n: Node) -> int | None:
        nonlocal i
        if n.tag in skip:
            return None
        if n is target:
            return i
        i += 1
        for c in n.children:
            if c.tag and not c.tag.startswith("#"):
                r = go(c)
                if r is not None:
                    return r
        return None

    html_el = next((c for c in root.children if c.tag == "html"), None)
    return go(html_el) if html_el else -1
