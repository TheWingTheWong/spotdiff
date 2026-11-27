import unittest

from spotdiff.snapshot import clean_html, from_local, parse_mhtml, page_bytes, resolve, rewrite_urls, to_local

MHTML = b"""From: <Saved by Blink>
Snapshot-Content-Location: https://example.org/a/
Subject: t
MIME-Version: 1.0
Content-Type: multipart/related;
\ttype="text/html";
\tboundary="----MultipartBoundary--abc----"

------MultipartBoundary--abc----
Content-Type: text/html
Content-ID: <frame-1@mhtml.blink>
Content-Transfer-Encoding: quoted-printable
Content-Location: https://example.org/a/

<!DOCTYPE html><html><head><meta http-equiv=3D"Content-Security-Policy" con=
tent=3D"default-src 'none'"><link rel=3D"stylesheet" href=3D"https://cdn.ex=
ample.org/s.css?v=3D1&amp;x=3D2"><script>alert(1)</script></head><body onl=
oad=3D"x()"><img src=3D"//img.example.org/p.png"><a href=3D"javascript:vo=
id(0)">a</a></body></html>
------MultipartBoundary--abc----
Content-Type: text/css
Content-Transfer-Encoding: quoted-printable
Content-Location: https://cdn.example.org/s.css?v=1&x=2

body { background: url(bg.png) }
------MultipartBoundary--abc----
Content-Type: image/png
Content-Transfer-Encoding: base64
Content-Location: https://img.example.org/p.png

iVBORw0KGgo=
------MultipartBoundary--abc------
"""


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.snap = parse_mhtml(MHTML)

    def test_parts(self):
        self.assertEqual(self.snap.main_url, "https://example.org/a/")
        # 3 parts; the frame is also reachable through its Content-ID alias
        self.assertEqual(len({id(p) for p in self.snap.parts.values()}), 3)
        self.assertIs(self.snap.parts["cid:frame-1@mhtml.blink"], self.snap.main)
        self.assertEqual(self.snap.parts["https://img.example.org/p.png"].body[:4], b"\x89PNG")

    def test_url_mapping_round_trip(self):
        for url in ["https://a.b/c/d.css?x=1&y=2", "http://h:8080/", "https://h/p%20q.png",
                    "cid:frame-1@mhtml.blink"]:
            local = to_local(url)
            path, _, query = local.partition("?")
            self.assertEqual(from_local(path, query), url)

    def test_clean_html_strips_active_content(self):
        out = page_bytes(self.snap.main).decode()
        self.assertEqual(out.count("<script"), 1)  # only our custom-element definer
        self.assertIn('<script id="spotdiff-define">', out)
        self.assertNotIn("Content-Security-Policy", out)
        self.assertNotIn("onload", out)
        self.assertNotIn("javascript:", out)
        self.assertIn("spotdiff-normalise", out)
        self.assertIn('href="/o/https/cdn.example.org/s.css?v=1&amp;x=2"', out)
        self.assertIn('src="/o/https/img.example.org/p.png"', out)
        # normalisation layer must come first in <head>
        self.assertLess(out.index("spotdiff-normalise"), out.index("/o/https/cdn"))

    def test_resolve_tolerates_html_escaping(self):
        self.assertIsNotNone(resolve(self.snap, "https://cdn.example.org/s.css?v=1&amp;x=2"))

    def test_rewrite_css_urls(self):
        css = "a{background:url(https://x.y/z.png)} b{background:url('//q.r/s.gif')}"
        out = rewrite_urls(css, "https://base/")
        self.assertIn("url(/o/https/x.y/z.png)", out)
        self.assertIn("url('/o/https/q.r/s.gif')", out)

    def test_inject_without_head(self):
        out = clean_html("<html><body>x</body></html>", "https://a/")
        self.assertTrue(out.startswith("<html><head><style"))


class DataUriTest(unittest.TestCase):
    def test_data_uris_untouched(self):
        src = '<img src="data:image/png;base64,AAAA//o/https/BBB+//cdn.x.y/zz=="><img src="//cdn.x.y/a.png">'
        out = rewrite_urls(src, "https://base/")
        self.assertIn("data:image/png;base64,AAAA//o/https/BBB+//cdn.x.y/zz==", out)
        self.assertIn('src="/o/https/cdn.x.y/a.png"', out)



class InlineTest(unittest.TestCase):
    def test_inline_resources(self):
        from spotdiff.repro import inline_resources
        from spotdiff.snapshot import Part, Snapshot
        s = Snapshot("https://a/")
        s.parts["https://a/x.png?v=1&w=2"] = Part("https://a/x.png?v=1&w=2", "image/png", b"\x89PNG")
        out = inline_resources('<img src="/o/https/a/x.png?v=1&amp;w=2"><i style="background:url(/o/https/b/y.png)">', s)
        self.assertIn('src="data:image/png;base64,iVBORw=="', out)
        self.assertIn("url(data:,)", out)
        self.assertNotIn("/o/", out)



class FragmentTest(unittest.TestCase):
    def test_main_url_with_fragment_resolves(self):
        from spotdiff.snapshot import Part, Snapshot
        s = Snapshot("https://osm.example/#map=5/51/0")
        s.parts[s.main_url] = Part(s.main_url, "text/html", b"<p>x</p>")
        self.assertIs(resolve(s, "https://osm.example/"), s.main)


if __name__ == "__main__":
    unittest.main()
