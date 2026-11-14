/**
 * GitHub social preview: social-preview.html -> out/social-preview.png (1280x640, for GitHub)
 * and out/social-preview@2x.png (2560x1280, for LinkedIn / X, over GitHub's 1 MB limit).
 *
 *   node render-social.mjs
 *
 * Upload by hand: repository Settings -> General -> Social preview -> Edit.
 * GitHub has no API for it. Keep the PNG under 1 MB; the script reports the size.
 */
import { chromium } from 'playwright';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, join } from 'node:path';
import { mkdirSync, statSync } from 'node:fs';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = join(here, 'out');
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 760 }, deviceScaleFactor: 2 });
await page.goto(pathToFileURL(join(here, 'social-preview.html')).href, { waitUntil: 'networkidle' });
await page.evaluate(() => document.fonts.ready);

// Overflow check, same reason as check.mjs: clipped content does not look broken.
const overflow = await page.evaluate(() => {
  const bad = [];
  for (const el of document.querySelectorAll('#og .left, #og .right, #og .foot')) {
    if (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1) bad.push(el.className);
  }
  return bad;
});
if (overflow.length) console.warn('OVERFLOW in: ' + overflow.join(', '));

for (const [file, scale] of [['social-preview@2x.png', 2], ['social-preview.png', 1]]) {
  const p = scale === 2 ? page : await browser.newPage({ viewport: { width: 1400, height: 760 }, deviceScaleFactor: 1 });
  if (p !== page) {
    await p.goto(pathToFileURL(join(here, 'social-preview.html')).href, { waitUntil: 'networkidle' });
    await p.evaluate(() => document.fonts.ready);
  }
  const path = join(OUT, file);
  await p.locator('#og').screenshot({ path });
  console.log(`PNG  ${file}  ${(statSync(path).size / 1024).toFixed(0)} KB`);
}

await browser.close();
