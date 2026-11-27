# spotdiff

**I froze the Tranco top 1,000 domains and rendered each frozen page in Chrome and in the
[Ladybird](https://ladybird.org) alpha. On 107 of the 458 pages that could be compared fairly
(23.4%), no element box is off by more than 2 px from Chrome. On 65% of them, at least 99% of the first
three screens line up. spotdiff then shrank the differences, automatically, to 74 minimal
HTML files (median 1,153 bytes, down from a median of 470 KB). In 40 of them Firefox and WebKit agree with
Chrome, which makes them likely Ladybird bugs. In 9 it is Chrome that disagrees with
the other three.**

[![The gallery: each card is a real difference reduced to a minimal repro](assets/hero.png)](https://thewingthewong.github.io/spotdiff/)

**[Browse all repros in the gallery](https://thewingthewong.github.io/spotdiff/)** ·
[results/summary.json](results/summary.json) · [results/audit.csv](results/audit.csv)

spotdiff freezes a real web page, serves the identical bytes to Chrome and to Ladybird, compares
the position and size of every element, and shrinks the page to the smallest HTML file that still
shows the same difference. It is a census tool, a bug-report generator and a one-command check for
your own site.

## What it found

![Outcome of the census](results/buckets.svg)

| Outcome | Sites | Share |
|---|---:|---:|
| No box differs by more than 2 px (outside UA-styled widgets) | 107 | 14.7% |
| At least one box differs by more than 2 px | 351 | 48.1% |
| Frozen copy did not match the live page (excluded) | 218 | 29.9% |
| Parsers built different DOM trees from the same bytes (excluded) | 8 | 1.1% |
| Layout kept changing between measurements (excluded) | 2 | 0.3% |
| Ladybird timed out or a content process hung (excluded) | 38 | 5.2% |
| Ladybird's WebDriver process died (excluded) | 0 | 0.0% |
| Harness error after one retry (excluded) | 6 | 0.8% |
| **Total**: the Tranco top 1,000 domains that served a page | **730** | |
| *(not in the total: domains that did not serve a page)* | *270* | |

| Tolerance | Sites with no author-CSS difference |
|---|---:|
| 1 px | 91 of 458 (19.9%) |
| 2 px | 107 of 458 (23.4%) |
| 5 px | 130 of 458 (28.4%) |

| Snapshot fidelity threshold | Sites compared | Layout matches |
|---|---:|---:|
| 0.0 | 676 | 157 (23.2%) |
| 0.8 | 501 | 112 (22.4%) |
| 0.9 | 458 | 107 (23.4%) |
| 0.95 | 429 | 102 (23.8%) |
| 0.99 | 351 | 88 (25.1%) |

- **Most differences are small.** On the median page that differs, 99.2% of the first three screens
  still match. The gap is mostly a few pixels in line heights, which then push everything below
  them down.
- **The noise floor is zero.** Rendering the same frozen page twice in the same engine never
  moved a box by more than the 2 px tolerance, on all 59 control sites, in either Chrome
  (59/59) or Ladybird (59/59).
- **The headline barely depends on the thresholds.** At 1, 2 or 5 px tolerance the share is
  19.9%, 23.4% and 28.4%. Across snapshot-fidelity cut-offs from 0 to 0.99 it stays between
  22.4% and 25.1% (tables above).
- **Ladybird timed out on 38 pages (5.2%).** Its WebDriver process never died, but a crashed or
  hung content process looks like a timeout to the harness, so the 38 include those.

![How much of each page lands in the same place](results/match-share.svg)

### The repros

Each difference cluster (same element type, display, position and axis) was reduced once, by
delta debugging with Chrome and Ladybird as the oracle, then re-checked on a fresh render.
Every repro was also rendered in Firefox and WebKit:

| Odd engine out | Repros |
|---|---:|
| Ladybird (Chrome, Firefox and WebKit agree) | 40 |
| Chrome (Ladybird, Firefox and WebKit agree) | 9 |
| No majority (two against two, or all different) | 25 |
| **Total** (median 470 KB page reduced to 1.2 KB) | **74** |

Audit labels for the 44 read by hand: 29 Ladybird bugs, 5 Chrome outliers, 9 genuine splits, 1 harness artifact.

I read 44 of them and wrote down what each one shows ([results/audit.csv](results/audit.csv)).
The recurring themes on the Ladybird side:

- **Bounding boxes of curved SVG paths** use the Bezier control points instead of the curve, so
  `getBoundingClientRect()` on almost any icon is a few pixels too big. Seen on 119 of the
  458 compared sites, the most common difference in the census.
- **Empty inline elements get a line box.** An empty `<span>` or icon placeholder gets a 16 px
  line in Ladybird and zero height elsewhere, as CSS 2 requires for lines with no content. With
  `text-align: center` it also lands at the left edge instead of the centre. Seen on 53 sites.
- **`text-box: cap alphabetic` / `text-box-trim` is not implemented**, so trimmed headings and
  buttons are 3-12 px taller.
- **Line-height details with `vertical-align: middle`, `font-size: 0` and mixed font sizes**,
  each off by 2-6 px.
- **Content of a closed `<details>`** has no box at all, where the other three engines lay it out
  hidden. Seen on 68 sites.
- One quirks-mode margin difference matches an issue that is already fixed upstream (#15161). One
  `-webkit-box-pack` case matches a closed issue (#15061). For the others, a search of Ladybird's
  tracker found no matching report.

And on Chrome's side: a few line-height and flex sizing cases where Firefox, WebKit and Ladybird
agree to the pixel and Chrome does not.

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
can open in any browser or attach to a bug report.

To rerun the census (hours; resumable, one directory per site):

```sh
python3 -m spotdiff census data/tranco-947P2-top1600.txt --run runs/census --control 60 --limit 1000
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
  each engine is measured until two passes agree. A control run renders the first 60 sites twice
  in each engine to show the noise floor.
- **Delta debugging with a two-engine oracle.** Every candidate costs one render in each engine,
  so the reducer leans on cheap moves first: a Chrome-only pass drops CSS rules whose selectors
  match nothing, then a binary search over the target's ancestors finds the smallest subtree that
  still shows the difference, then rules, DOM levels (HDD), declarations, attributes, unwrapping
  and text. A real page goes from megabytes to a few hundred bytes in one or two minutes.
- **No dependencies.** Chrome is driven over `--remote-debugging-pipe` (NUL-delimited JSON on
  file descriptors 3 and 4), Ladybird over its W3C WebDriver server, PNGs are decoded with
  `zlib`, charts are hand-written SVG. The Firefox/WebKit vote is the one optional Node tool.

## Limitations

- Fonts are forced to a block font, so text-shaping and font bugs are deliberately out of scope;
  icon fonts render as squares.
- Scripts are stripped in replay, so this measures CSS layout of a frozen DOM, not JavaScript.
  Pages whose frozen copy does not match the live page in Chrome are reported, not compared.
- 218 of the 730 pages (30%) are excluded because their frozen copy did not match the live page
  in Chrome closely enough (fidelity < 0.9: video players, iframes, content that scripts keep
  changing). Another 38 timed out in Ladybird, 8 parsed into different DOM trees, 2 never
  settled and 6 hit a harness error twice. The headline is over the 458 that remain. Every
  site's bucket, fidelity and root counts are in [results/sites.csv](results/sites.csv).
- The census ran with headless Chrome's default 800x600 screen, which makes `max-device-width`
  media queries match in Chrome only. The 28 compared pages that use such a query were re-run
  after the driver was fixed. Two repros produced before the fix turned out to be this artifact.
  One was caught in the audit, the other by the re-verification test. Both are excluded.
- Boxes are compared as `getBoundingClientRect()` reports them. Some differences (curve bounding
  boxes, empty inline boxes) change the reported box without changing pixels. The gallery says
  which is which, using a pixel comparison of the two engines' screenshots of the frozen page
  around the element.
- One alpha build (Ladybird 2026.47.8), one viewport (1280x800), one Chrome version
  (158.0.8127.37), macOS.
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
