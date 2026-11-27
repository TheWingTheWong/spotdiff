import random
import unittest

from spotdiff import css as cssm
from spotdiff import htmltree as ht


class CssTest(unittest.TestCase):
    def test_parse_and_serialize(self):
        src = """/* c */ @import url(a.css) screen;
        a { color: red; background: url("x;y.png") }
        @media (min-width: 10px) { .b { width: calc(1px + 2px); } .c{} }
        @font-face { font-family: X; src: url(f.woff) }
        .n { color: blue; & .m { color: green } }
        @keyframes k { from { top: 0 } to { top: 1px } }"""
        rules = cssm.parse(src)
        self.assertEqual(rules[0].raw, "@import url(a.css) screen;")
        self.assertEqual(rules[1].decls, ["color: red", 'background: url("x;y.png")'])
        self.assertTrue(rules[2].is_group)
        self.assertEqual(rules[2].children[0].decls, ["width: calc(1px + 2px)"])
        self.assertEqual(rules[4].decls[0], "color: blue")
        self.assertIn(".m { color: green }", rules[4].decls[1])
        out = cssm.serialize(rules)
        again = cssm.serialize(cssm.parse(out))
        self.assertEqual(out, again)

    def test_strings_and_braces(self):
        rules = cssm.parse('a::before { content: "}{;" } b { x: 1 }')
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0].decls, ['content: "}{;"'])

    def test_selectors_and_matchable(self):
        self.assertEqual(cssm.selectors("a:hover, b > c, :is(d, e)"), ["a:hover", "b > c", ":is(d, e)"])
        self.assertEqual(cssm.matchable("a:hover::before"), "a")
        self.assertEqual(cssm.matchable("::selection"), "*")

    def test_absolutize(self):
        out = cssm.absolutize_urls("a{b:url(img/x.png)} c{d:url('/abs.png')} e{f:url(data:,x)}", "/o/https/h/css/s.css")
        self.assertIn('url("/o/https/h/css/img/x.png")', out)
        self.assertIn("url('/abs.png')", out)
        self.assertIn("url(data:,x)", out)

    def test_random_round_trip_is_stable(self):
        rng = random.Random(3)
        props = ["color: red", "width: 1px", "margin: 0 auto", "content: ';'"]
        for _ in range(100):
            parts = []
            for _ in range(rng.randint(1, 6)):
                decls = "; ".join(rng.sample(props, rng.randint(1, 3)))
                sel = rng.choice(["a", ".b", "#c > d", "e:hover"])
                block = f"{sel} {{ {decls} }}"
                if rng.random() < 0.3:
                    block = f"@media (min-width: {rng.randint(1, 900)}px) {{ {block} }}"
                parts.append(block)
            s1 = cssm.serialize(cssm.parse("\n".join(parts)))
            self.assertEqual(cssm.serialize(cssm.parse(s1)), s1)


class HtmlTreeTest(unittest.TestCase):
    def test_round_trip(self):
        src = ('<!DOCTYPE html><html><head><style id="s">a>b{}</style></head><body class="x y">'
               '<p>t &amp; u<br><img src="a.png" alt=""></p><svg viewBox="0 0 1 1"><path d="M0 0"></path></svg>'
               "<textarea>&lt;b&gt;</textarea></body></html>")
        root = ht.parse(src)
        out = ht.serialize(root)
        self.assertEqual(ht.serialize(ht.parse(out)), out)
        self.assertIn('<style id="s">a>b{}</style>', out)
        self.assertIn("t &amp; u", out)

    def test_implicit_p_close(self):
        root = ht.parse("<body><p>a<div>b</div></body>")
        body = next(n for n in root.elements() if n.tag == "body")
        self.assertEqual([c.tag for c in body.children], ["p", "div"])

    def test_find_and_clone(self):
        root = ht.parse('<html><body><div><span data-t>x</span></div></body></html>')
        t = ht.find_attr(root, "data-t")
        self.assertEqual(t.tag, "span")
        self.assertEqual([a.tag for a in t.ancestors()], ["div", "body", "html", "#document"])
        c = root.clone()
        self.assertEqual(ht.serialize(c), ht.serialize(root))
        self.assertEqual(root.at(t.path()), t)



class EscapeTest(unittest.TestCase):
    def test_escaped_quotes_and_parens_in_selectors(self):
        rules = cssm.parse(r".a\'b { x: 1 } .bg-\[url\(\'\~\/i\.png\'\)\] { background: url('/i.png') } .d { z: 3 }")
        self.assertEqual([r.prelude for r in rules], [r".a\'b", r".bg-\[url\(\'\~\/i\.png\'\)\]", ".d"])


if __name__ == "__main__":
    unittest.main()
