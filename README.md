# spotdiff

**I froze the Tranco top 1,000 domains and rendered each frozen page in Chrome and in the
[Ladybird](https://ladybird.org) alpha. 326 real pages could be compared fairly (error pages, bot
challenges and stubs set aside). On 40 of them (12.3%), no root layout difference outside native
form widgets is larger than 2 px. That drops to 7.3% on pages with at least 100 elements, while on
the median differing page 99.3% of the first three screens still line up. spotdiff reduced the
differences, automatically and verified on fresh renders, to 66 HTML files (median 1.2 KB of page
markup, down from a median of 436 KB) and rendered each in Firefox and WebKit too. Reading 63 of
them gives 25 distinct Ladybird bugs. The most common is `getBoundingClientRect()` on SVG curves, which
returns the box of the control points (at least 61 real pages). Two of the 25 match issues
already closed upstream, and two more look related to known issues.**

[![The gallery: each card is a real difference reduced to a minimal repro](assets/hero.png)](https://thewingthewong.github.io/spotdiff/)

**[Browse all repros in the gallery](https://thewingthewong.github.io/spotdiff/)** ·
[results/summary.json](results/summary.json) · [results/audit.csv](results/audit.csv)

spotdiff freezes a real web page, serves the identical bytes to Chrome and to Ladybird, compares
the position and size of every element, and shrinks the page to the smallest HTML file that still
shows the same difference. Run it over a list of sites for a census, or on one URL to check your own
site and get bug-report-ready repros.

## What it found

![Outcome of the census](results/buckets.svg)

| Outcome | Sites | Share of the 730 |
|---|---:|---:|
| No root box difference over 2 px (native form widgets excluded) | 107 | 14.7% |
| At least one root box difference over 2 px | 354 | 48.5% |
| Frozen copy did not match the live page (excluded) | 220 | 30.1% |
| The site served an XML or other non-HTML document (excluded) | 3 | 0.4% |
| Parsers built different DOM trees from the same bytes (excluded) | 0 | 0.0% |
| Layout kept changing between measurements (excluded) | 2 | 0.3% |
| Ladybird timed out or a content process hung (excluded) | 38 | 5.2% |
| Ladybird's WebDriver process died (excluded) | 0 | 0.0% |
| Harness error after one retry (excluded) | 6 | 0.8% |
| **Total**: the Tranco top 1,000 domains that served a page | **730** | |
| *(not in the total: domains that did not serve a page)* | *270* | |

| Tolerance | Sites with no author-CSS difference |
|---|---:|
| 1 px | 91 of 461 (19.7%) |
| 2 px | 107 of 461 (23.2%) |
| 5 px | 131 of 461 (28.4%) |

| Pages | Compared | No root difference over 2 px |
|---|---:|---:|
| All compared pages | 461 | 107 (23.2%) |
| Real pages (no error, bot-challenge or stub page) | 326 | 40 (12.3%) |
| Real pages with at least 50 elements | 305 | 31 (10.2%) |
| Real pages with at least 100 elements | 288 | 21 (7.3%) |
| Real pages with at least 200 elements | 269 | 17 (6.3%) |

| Snapshot fidelity threshold | Sites compared | Layout matches |
|---|---:|---:|
| 0.0 | 681 | 158 (23.2%) |
| 0.8 | 504 | 112 (22.2%) |
| 0.9 | 461 | 107 (23.2%) |
| 0.95 | 432 | 102 (23.6%) |
| 0.99 | 354 | 88 (24.9%) |

- **A third of the compared pages are not real pages.** 135 of the 461 are error pages, bot
  challenges (Akamai "Access Denied", Cloudflare "Just a moment...") or stubs under 20 elements,
  and they match far more often (67 of 135). Without them the rate is 40 of 326 (12.3%). With a
  minimum page size it is 10.2% at 50 elements, 7.3% at 100 and 6.3% at 200. `page_kind` and the
  title of every page are in [results/sites.csv](results/sites.csv).
- **Most differences are small.** On the median page that differs, 99.3% of the first three screens
  still match. The gap is mostly a few pixels in line heights, which then push everything below
  them down.
- **The noise floor is zero.** Rendering the same frozen page twice in the same engine never
  moved a box by more than the 2 px tolerance, on all 58 control sites, in either Chrome
  (58/58) or Ladybird (58/58).
- **The thresholds matter less than the page mix.** Over all 461 compared pages, the share at 1, 2
  or 5 px tolerance is 19.7%, 23.2% and 28.4%. Across snapshot-fidelity cut-offs from 0 to 0.99 it stays between
  22.2% and 24.9% (tables above).
- **Ladybird timed out on 38 pages (5.2%).** Its WebDriver process never died, but a crashed or
  hung content process looks like a timeout to the harness, so the 38 include those.

![How much of each page lands in the same place](results/match-share.svg)

### The repros

Each cluster of differences (same element type, display, position and axis, seen on at least two
compared sites) was reduced once, by delta debugging with Chrome and Ladybird as the oracle. The
oracle keeps the target's tag and namespace, keeps an element that was drawn from turning into an
empty one, and keeps the difference within 3x of its size on the site, so a reduction cannot drift
to a different bug. Every result was re-checked on a fresh render, and the test suite re-checks all
of them again. 110 clusters qualified. 66 reduced, verified and published within the time cap (53
fully, 13 partially, each under 64 KB). The other 44 timed out, no longer reproduced, or stopped
partway on pages too big to give a usable file. Every repro was then rendered in Firefox and
WebKit, comparing all four box values:

| Odd engine out | Repros |
|---|---:|
| Ladybird (Chrome, Firefox and WebKit agree within 2 px or a quarter of the gap) | 31 |
| Chrome (Ladybird, Firefox and WebKit agree) | 2 |
| No majority (two against two, or all different) | 33 |
| **Total** | **66** |

I read 63 of the 66 (every Ladybird-only one, and all but three of the rest) and recorded what
each shows, with a `bug` column naming
the underlying bug, in [results/audit.csv](results/audit.csv). They come to 25 distinct Ladybird
bugs at the repro level (34 repros; the six line-height ones may share fewer root causes), 2 Chrome outliers and 27 splits or feature differences. The tracker searches
behind the "not found" entries (queries and top results) are logged in
[results/issue-search.json](results/issue-search.json) and
[results/issue-search-2.json](results/issue-search-2.json). They are unauthenticated top-5 keyword
searches, so "not found" means not found by those queries. They did turn up likely relatives for
the static-position bug (#15150, open) and an aspect-ratio case (#15090, #15139, closed). The recurring Ladybird bugs, with the
number of real compared pages whose differences fall in each (a page can be in several):

- **SVG curves: the box of the control points (at least 61 real pages).** `getBoundingClientRect()`
  on a `<path>` or `<g>` with Bezier curves or arcs covers the curve's control points in Ladybird.
  On unstroked curves Chrome, Firefox and WebKit agree to 0.1 px on the curve itself (k461149e48b,
  ke05fd5b240, kc70847f5e3, kc2133abbee, ke5cbceca7f;
  [examples/svg-bbox.html](examples/svg-bbox.html)). The count is printed by
  `tools/svg_bbox_sites.py`: a basic shape or group (not `<use>`) that is wider or taller in
  Ladybird other than by uniform growth on all sides. It reads each site's 12 largest root
  differences, so it is a lower bound. The box changes, not the drawing.
- **`text-overflow: ellipsis` clips the reported box (29 real pages).** Ladybird reports the inline
  box of clipped text at the clipped width. Chrome and Firefox report the full text width
  (k110151de6c, kc49bfe3f7e, kad9d2bd253). WebKit reports a third value in one of the three.
- **`content-visibility: hidden` removes boxes** that the other three keep laid out (k9152e3ea0b).
- **The static position of absolutely positioned elements** (screen-reader-only spans) is off by
  20-40 px (k23a1c19666, kf681a962d2).
- **Line-height details**: `vertical-align: middle` and `text-top`, `font-size: 0` struts and
  mixed font sizes, each off by 2-6 px (k6bb34ba34e, k82849e5e36, k7330eac01f, k5a5f862afc,
  kcffe393fbd, k4c62da0d8a).
- **Legacy `-webkit-box`** properties change flex layout (ka05dcbde35, matching the closed issue
  #15061; k219e48434c). An invalid empty `display:` declaration in an inline style turns an
  element into a block (k79b7e5a449, kce1d3375a5).
- **Quirks mode**: the body's first child keeps its top margin (k1071f020d8, matching the closed
  issue #15161; the fix is newer than the alpha tested).
- **Others, one repro each**: `max-height` with auto margins on a grid card, `aspect-ratio` items,
  `columns: 2` link widths, `line-break: anywhere`, nested SVG viewports with `height: auto`.

Chrome's side is short. One example: an absolutely positioned child of an inline-flex link still
gets the flex `gap` in Chrome only (k8b2c106f40).

Some splits are legitimate feature differences, not bugs, and it is worth knowing which:

- **SVG stroke in the box (at least 37 real pages):** Ladybird and Firefox include the stroke in
  `getBoundingClientRect()` (a `<circle r=29>` with a 6 px stroke is 64x64), Chrome and WebKit do
  not (58x58) (k5bd30066cd, kdf638ecc89).
- **`@supports not selector(::-webkit-scrollbar)`** matches in Ladybird and Firefox but not in
  Chrome and WebKit, so some carousels get extra padding (kb2dceec836).
- **`<use>` of a `<symbol>` without a viewBox:** Ladybird and Firefox report the use's viewport
  (300x20, 24x150), Chrome and WebKit the referenced path's box (k267dde7579, kbba911aa4e).
- **`vertical-align: middle` on images and small inline-blocks:** Chrome and WebKit agree on one
  offset, Ladybird and Firefox on another, about 2.4 px apart (k8db5b5f19e, kd57de0292b).

#### A few of them

**SVG path bounding box: the box covers the curve's control points (Ladybird only)** (ke05fd5b240)

![SVG path bounding box: the box covers the curve's control points (Ladybird only)](assets/cards/ke05fd5b240.png)

**An absolutely positioned span's static position, 20 px off (Ladybird only)** (k23a1c19666)

![An absolutely positioned span's static position, 20 px off (Ladybird only)](assets/cards/k23a1c19666.png)

**vertical-align: middle grows the line by 3 px (Ladybird only)** (k6bb34ba34e)

![vertical-align: middle grows the line by 3 px (Ladybird only)](assets/cards/k6bb34ba34e.png)

**text-overflow: ellipsis clips the reported box** (k110151de6c)

![text-overflow: ellipsis clips the reported box](assets/cards/k110151de6c.png)

**content-visibility: hidden drops the box entirely (Ladybird only)** (k9152e3ea0b)

![content-visibility: hidden drops the box entirely (Ladybird only)](assets/cards/k9152e3ea0b.png)

**Chrome adds a flex gap for an absolutely positioned child (Chrome only)** (k8b2c106f40)

![Chrome adds a flex gap for an absolutely positioned child (Chrome only)](assets/cards/k8b2c106f40.png)

Each card shows the repro source, both engines rendering the repro, and both engines rendering the frozen site around the element (text is drawn in the block font). The [gallery](https://thewingthewong.github.io/spotdiff/) has all of them.

## Quickstart

Needs Python 3.11+, Google Chrome, and the Ladybird alpha
([download](https://ladybird.org/#download); on macOS put `Ladybird.app` in `/Applications` or
point `SPOTDIFF_LADYBIRD` at it). No Python dependencies.

```sh
git clone https://github.com/TheWingTheWong/spotdiff && cd spotdiff
python3 -m spotdiff check https://www.rfc-editor.org/ --reduce 1
open spotdiff-report/report.html
```

`check` freezes the page, renders it in both engines, prints the root differences and writes a
side-by-side report; `--reduce N` shrinks the N biggest ones to standalone `repro.html` files you
can open in any browser or attach to a bug report. It exits 0 when the layouts match and 1 when
they differ, so it can gate a CI job.

To rerun the census (hours; resumable, one directory per site):

```sh
python3 -m spotdiff census data/tranco-947P2-top1600.txt --run runs/census --control 60 --limit 1000
python3 -m spotdiff control --run runs/census --sites 20   # extra noise-floor sites from stored snapshots
python3 -m spotdiff reduce-all --run runs/census          # one reduction per difference cluster
(cd tools/vote && npm install && npx playwright-core install firefox webkit \
  && node vote.mjs ../../runs/census/repros > ../../results/votes.json)
python3 -m spotdiff export && python3 -m spotdiff report && python3 -m spotdiff site
```

## How it works

1. **Freeze.** Chrome loads the live page with scripts on, scrolls it to trigger lazy loading, and
   saves an MHTML snapshot: the DOM as the scripts left it plus every subresource.
2. **Replay the same bytes to both engines.** A local server serves the snapshot with all scripts
   removed, every URL rewritten to the snapshot, and nothing fetched from the network. Both
   engines load exactly the same bytes from `127.0.0.1`.
3. **Normalise text.** Every element is forced to `SpotdiffBlock`, a generated font in which every
   Unicode code point is a 1em square (see below), and animations are off. Text shaping and font
   fallback differ between engines; with this font they cannot, so what is left is layout.
4. **Measure.** One script, identical in both engines, walks the DOM and records every element's
   border box. If the two parsers built different trees from the same bytes the page goes into its
   own bucket; otherwise elements are matched one to one.
5. **Find root causes.** An element whose size differs while none of its descendants' sizes do is
   a root; an element that only moved is a root only if its parent matches and nothing before it
   differs. Everything else is a consequence.
6. **Reduce.** Each root difference becomes a test-case reduction: hierarchical delta debugging
   over DOM levels, then CSS rules, declarations, attributes, class tokens, unwrapping and text,
   until no single removal keeps the difference. The oracle renders every candidate in both
   engines and asks one question: does the marked element still differ along the same axis, in
   the same direction, by more than 2 px?
7. **Vote.** Every reduced repro is rendered in Firefox and WebKit too. If both agree with Chrome
   it is labelled Ladybird-only; if both agree with Ladybird, Chrome is the outlier.

## The block font

[Ahem](https://www.w3.org/Style/CSS/Test/Fonts/Ahem/), the W3C test font, removes text-shaping
differences from layout tests by drawing every Latin glyph as a square. It only covers Latin, so
on real pages Arabic, CJK, Cyrillic and emoji fall back to whatever system font each engine picks
and the boxes drift apart. `spotdiff/fontgen.py` generates a 2 KB TrueType font whose `cmap`
format 13 subtable maps all 1.1 million code points to three glyphs (square, blank, zero-width).
Both engines then lay out any script with identical metrics.

## Design decisions

- **Same bytes, not same URL.** Loading a live URL twice gives two different pages (ads,
  experiments, consent banners, personalised content). Comparing engines on a frozen copy served
  from localhost is the only way a difference can be blamed on the engine. The price is that the
  frozen copy must be faithful; that is measured per site (Chrome live vs Chrome replay) rather
  than assumed.
- **Boxes, not pixels, to find differences.** Pixel diffs drown in antialiasing and subpixel
  positioning. Border boxes from `getBoundingClientRect()` are exact numbers that both engines
  report for the same element, so the diff can say *which* element moved and by how much.
  Pixels are used afterwards, to tell differences that change what the page looks like from
  differences that only change a reported box.
- **Deterministic measurement.** Lazy loading is turned off in replay, custom elements are
  defined (scripts are gone, and many sites hide undefined elements with `:not(:defined)`), and
  each engine is measured until two passes agree. A control run renders 58 sites twice in each
  engine to show the noise floor (33 of them real compared pages; the rest are error pages or pages
  excluded for fidelity, which exercise the same harness). That proves the harness is deterministic; it says
  nothing about live-page variance, which is why engines are only compared on frozen copies.
- **Delta debugging with a two-engine oracle.** Every candidate costs one render in each engine,
  so the reducer leans on cheap moves first: a Chrome-only pass drops CSS rules whose selectors
  match nothing, then a binary search over the target's ancestors finds the smallest subtree that
  still shows the difference, then rules, DOM levels (HDD), declarations, attributes, unwrapping
  and text. The median repro went from 436 KB to 1.2 KB in about five and a half minutes.
- **No dependencies.** Chrome is driven over `--remote-debugging-pipe` (NUL-delimited JSON on
  file descriptors 3 and 4), Ladybird over its W3C WebDriver server, PNGs are decoded with
  `zlib`, charts are hand-written SVG. The Firefox/WebKit vote is the one optional Node tool.

## Limitations

- Fonts are forced to a block font, so text-shaping and font bugs are deliberately out of scope;
  icon fonts render as squares.
- Scripts are stripped in replay, so this measures CSS layout of a frozen DOM, not JavaScript.
  Pages whose frozen copy does not match the live page in Chrome are reported, not compared.
- 220 of the 730 pages (30%) are excluded because their frozen copy did not match the live page
  in Chrome closely enough (fidelity < 0.9: video players, iframes, content that scripts keep
  changing). Another 38 timed out in Ladybird, 3 were XML documents, 2 never settled and 6
  hit a harness error twice (3 of them an exception in the measuring script on very deep
  pages, 3 browser timeouts). The tables cover the 461 that remain; the headline uses the 326
  of them that are real pages. Every
  site's bucket, fidelity and root counts are in [results/sites.csv](results/sites.csv).
- The census ran with headless Chrome's default 800x600 screen, which makes `max-device-width`
  media queries match in Chrome only. The 28 compared pages that use such a query were re-run
  after the driver was fixed. Two repros produced before the fix turned out to be this artifact.
  One was caught in the audit, the other by the re-verification test. Both are excluded.
- Boxes are compared as `getBoundingClientRect()` reports them. Some differences (curve bounding
  boxes, empty stroked shapes) change the reported box without changing how the element itself is
  drawn. The gallery's pixel note is coarser. It compares the two engines' screenshots of the
  frozen page in the area around the element, so it also picks up neighbouring differences, and
  says only whether that area of the page looks different.
- One alpha build (Ladybird 2026.47.8), one viewport (1280x800), one Chrome version
  (158.0.8127.37), macOS.
- "Native widgets excluded" means differences rooted at elements whose default rendering is
  UA-specific: `input`, `select`, `textarea`, `button`, `progress`, `meter`, `details`/`summary`,
  `dialog`, `marquee`, `video`, `audio`, `iframe`, `object`/`embed`, `math`, `ruby`/`rt` and
  `wbr` (the UA baseline in `spotdiff/baseline.py`). Counting only true form controls instead
  leaves the real-page headline at 40 of 326.
- Chrome is the reference for finding differences, not the spec. The Firefox/WebKit vote is there
  so that "Ladybird differs" is not read as "Ladybird is wrong".

## References

- Ladybird alpha announcement: <https://ladybird.org/posts/alpha/> (Hacker News, November 2026)
- Tranco top sites list, list ID `947P2`: <https://tranco-list.eu/list/947P2>
- A. Zeller and R. Hildebrandt, *Simplifying and Isolating Failure-Inducing Input* (ddmin), 2002
- G. Misherghi and Z. Su, *HDD: Hierarchical Delta Debugging*, ICSE 2006
- W3C Ahem font, the idea behind `SpotdiffBlock`: <https://www.w3.org/Style/CSS/Test/Fonts/Ahem/>
- Chrome DevTools Protocol, `--remote-debugging-pipe`; W3C WebDriver

## License

MIT. `SpotdiffBlock.ttf` is generated by this repository and dedicated to the public domain.
