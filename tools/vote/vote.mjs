// Render reduced repros in Firefox (Gecko) and WebKit through Playwright and report the target
// element's box, so each Chrome-vs-Ladybird difference can be checked against two more engines.
//
//   cd tools/vote && npm install && npx playwright-core install firefox webkit
//   node vote.mjs ../../results/repros > ../../results/votes.json
import { firefox, webkit } from 'playwright-core';
import { readdirSync, existsSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const TARGET_JS = `(() => {
  const t = document.querySelector('[data-spotdiff-target]');
  if (!t) return null;
  const r = t.getBoundingClientRect();
  return [r.left + scrollX, r.top + scrollY, r.width, r.height];
})()`;

const root = resolve(process.argv[2] || '../../results/repros');
const dirs = readdirSync(root).filter((d) => existsSync(join(root, d, 'repro.html'))).sort();
const out = {};
for (const [name, type] of [['firefox', firefox], ['webkit', webkit]]) {
  const browser = await type.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  for (const d of dirs) {
    await page.goto(pathToFileURL(join(root, d, 'repro.html')).href);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(50);
    (out[d] ??= {})[name] = await page.evaluate(TARGET_JS);
  }
  await browser.close();
}
for (const d of dirs) {
  const meta = JSON.parse(readFileSync(join(root, d, 'repro.json'), 'utf8'));
  out[d].chrome = meta.chrome;
  out[d].ladybird = meta.ladybird;
  out[d].symptom = meta.symptom;
}
process.stdout.write(JSON.stringify(out, null, 1) + '\n');
