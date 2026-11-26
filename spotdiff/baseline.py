"""UA baseline: which elements differ between the engines with no author CSS at all.

Form controls, <select>, <details>, <meter> and friends are drawn by each engine's own user-agent
stylesheet and native widgets; their default sizes are allowed to differ and are not layout bugs.
Every element kind is rendered alone (after a fixed-size spacer) in both engines; kinds whose box
differs are listed, and differences rooted at those kinds are excluded from verdicts and from the
bug count.
"""
from __future__ import annotations

from .geometry import compare, diff_kind
from .snapshot import STYLE_TAG

# (key, markup). Keys are what `ua_key` returns for an element.
SAMPLES: list[tuple[str, str]] = [
    ("input[text]", '<input>'),
    ("input[checkbox]", '<input type="checkbox">'),
    ("input[radio]", '<input type="radio">'),
    ("input[button]", '<input type="button" value="Go">'),
    ("input[submit]", '<input type="submit">'),
    ("input[reset]", '<input type="reset">'),
    ("input[search]", '<input type="search">'),
    ("input[email]", '<input type="email">'),
    ("input[password]", '<input type="password">'),
    ("input[number]", '<input type="number">'),
    ("input[range]", '<input type="range">'),
    ("input[color]", '<input type="color">'),
    ("input[date]", '<input type="date">'),
    ("input[file]", '<input type="file">'),
    ("input[image]", '<input type="image" alt="x">'),
    ("input[tel]", '<input type="tel">'),
    ("input[url]", '<input type="url">'),
    ("input[hidden]", '<input type="hidden">'),
    ("button", "<button>Go</button>"),
    ("select", "<select><option>One</option><option>Two</option></select>"),
    ("select[multiple]", "<select multiple><option>One</option><option>Two</option></select>"),
    ("textarea", "<textarea>abc</textarea>"),
    ("progress", '<progress value="3" max="10"></progress>'),
    ("meter", '<meter value="0.4"></meter>'),
    ("details", "<details><summary>More</summary>Body</details>"),
    ("summary", "<details><summary>More</summary>Body</details>"),
    ("fieldset", "<fieldset><legend>L</legend>x</fieldset>"),
    ("legend", "<fieldset><legend>L</legend>x</fieldset>"),
    ("img", '<img alt="">'),
    ("img[alt]", '<img alt="alt text">'),
    ("video", "<video></video>"),
    ("audio", "<audio controls></audio>"),
    ("iframe", "<iframe></iframe>"),
    ("canvas", "<canvas></canvas>"),
    ("svg", "<svg></svg>"),
    ("hr", "<hr>"),
    ("ul", "<ul><li>a</li></ul>"),
    ("ol", "<ol><li>a</li></ol>"),
    ("li", "<ul><li>a</li></ul>"),
    ("table", "<table><tr><td>a</td></tr></table>"),
    ("td", "<table><tr><td>a</td></tr></table>"),
    ("th", "<table><tr><th>a</th></tr></table>"),
    ("caption", "<table><caption>c</caption><tr><td>a</td></tr></table>"),
    ("dialog", "<dialog open>d</dialog>"),
    ("marquee", "<marquee>m</marquee>"),
    ("object", "<object></object>"),
    ("embed", "<embed>"),
    ("output", "<output>o</output>"),
    ("ruby", "<ruby>漢<rt>kan</rt></ruby>"),
    ("rt", "<ruby>漢<rt>kan</rt></ruby>"),
    ("sub", "a<sub>2</sub>"),
    ("sup", "a<sup>2</sup>"),
    ("small", "<small>s</small>"),
    ("big", "<big>b</big>"),
    ("h1", "<h1>h</h1>"),
    ("h2", "<h2>h</h2>"),
    ("pre", "<pre>p</pre>"),
    ("blockquote", "<blockquote>q</blockquote>"),
    ("figure", "<figure>f</figure>"),
    ("dl", "<dl><dt>t</dt><dd>d</dd></dl>"),
    ("dd", "<dl><dt>t</dt><dd>d</dd></dl>"),
    ("p", "<p>p</p>"),
    ("div", "<div>d</div>"),
    ("span", "<span>s</span>"),
    ("a", '<a href="#">a</a>'),
    ("br", "a<br>b"),
    ("wbr", "a<wbr>b"),
    ("math", "<math><mi>x</mi></math>"),
]

INPUT_DEFAULT = "text"


def ua_key(tag: str, type_attr: str | None = None, alt: str | None = None,
           multiple: bool = False) -> str:
    if tag == "input":
        return f"input[{(type_attr or INPUT_DEFAULT).lower()}]"
    if tag == "img" and alt:
        return "img[alt]"
    if tag == "select" and multiple:
        return "select[multiple]"
    return tag


def page(markup: str) -> str:
    return (f"<!DOCTYPE html><html><head>{STYLE_TAG}</head><body>"
            f'<div style="width:100px;height:10px"></div>{markup}<div style="height:10px"></div>'
            "</body></html>")


# Elements whose own default rendering is a UA concern even inside author content.
ALWAYS_UA = {"input", "select", "textarea", "button", "progress", "meter", "option", "optgroup",
             "datalist", "keygen", "details", "summary", "dialog", "marquee", "video", "audio",
             "object", "embed", "iframe", "math"}


def run(chrome, ladybird, server, tol: float = 2.0) -> dict:
    """Render each sample in both engines; return {key: {differs, kind, chrome, ladybird}}."""
    out = {}
    for key, markup in SAMPLES:
        url = server.add_html("baseline", page(markup))
        chrome.load(url)
        a = chrome.geometry()
        ladybird.load(url)
        b = ladybird.geometry()
        tag = key.split("[")[0]
        res = {"differs": False, "kind": "none"}
        if a.tags != b.tags:
            res = {"differs": True, "kind": "dom"}
        else:
            d = compare(a, b, tol)
            idx = [i for i, t in enumerate(a.tags) if t.split(" ", 1)[1] == tag]
            for i in idx:
                k = diff_kind(a.boxes[i], b.boxes[i], tol)
                if k != "none":
                    res = {"differs": True, "kind": k, "chrome": a.boxes[i][:4],
                           "ladybird": b.boxes[i][:4]}
                    break
            if not res["differs"] and not d.matches:
                res = {"differs": True, "kind": "context"}
        out[key] = res
    return out
