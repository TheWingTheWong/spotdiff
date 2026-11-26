# spotdiff

<!-- HEADLINE: filled in from results/summary.json once the census and reductions finish -->

spotdiff freezes a real web page, renders the identical bytes in Chrome and in the
[Ladybird](https://ladybird.org) alpha, compares the position and size of every element, and then
shrinks the page, automatically, to the smallest HTML file that still shows the same difference.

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
python3 -m spotdiff census data/tranco-947P2-top1600.txt --run runs/census --control 60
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
- Chrome is the reference for finding differences, not the spec. The Firefox/WebKit vote is there
  so that "Ladybird differs" is not read as "Ladybird is wrong".

## License

MIT. `SpotdiffBlock.ttf` is generated by this repository and dedicated to the public domain.
