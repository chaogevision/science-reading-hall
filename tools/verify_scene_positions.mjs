import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const slug = process.argv[2];
if (!slug || !/^[a-z0-9-]+$/.test(slug)) throw new Error('Pass one verified article slug.');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const entry = process.env.SJK_PORTABLE_SITE ? path.join(process.env.SJK_PORTABLE_SITE, 'lessons', slug, 'index.html') : path.join(root, 'corpus/work/lessons', slug, 'index.html');
const playwrightPath = process.env.PLAYWRIGHT_MODULE_PATH;
let playwright;
if (playwrightPath) playwright = await import(pathToFileURL(playwrightPath).href);
else {
  try { playwright = await import('playwright'); }
  catch (e) {
    if (e.code !== 'ERR_MODULE_NOT_FOUND') throw e;
    playwright = await import(pathToFileURL(path.join(root, 'corpus/work/qa/node_modules/playwright/index.mjs')).href);
  }
}
const { chromium } = playwright;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE_PATH });

try {
  for (const width of [320, 360, 375, 390, 768, 1024, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 840 }, hasTouch: true });
    await page.route(/^https?:\/\//i, (route) => route.abort());
    await page.addInitScript(() => {
      window.__scenePlayback = [];
      const originalPlay = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function (...args) {
        const src = this.currentSrc || this.src;
        this.addEventListener('playing', () => window.__scenePlayback.push(src), { once: true });
        return originalPlay.apply(this, args);
      };
    });
    await page.goto(pathToFileURL(entry).href);
    await page.locator('.nb-tab[data-page="scenes"]').tap();
    const geometry = await page.evaluate(() => [...document.querySelectorAll('.scene-card')].map((scene) => {
      const labels = [...scene.querySelectorAll('.word-bubble')].map((label) => ({
        word: label.querySelector('.wb-word').textContent,
        box: label.getBoundingClientRect(),
      }));
      const intersects = (a, b) => (
        Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1
      );
      const hotspots = [...scene.querySelectorAll('.scene-hotspot')].filter((hotspot) =>
        getComputedStyle(hotspot).display !== 'none').map((hotspot) => ({
          word: hotspot.dataset.word,
          box: hotspot.getBoundingClientRect(),
        }));
      const coveredAnchors = hotspots.length ? [] : [...scene.querySelectorAll('.scene-lines circle')].flatMap((anchor, index) => {
        const bounds = anchor.getBoundingClientRect();
        const x = (bounds.left + bounds.right) / 2;
        const y = (bounds.top + bounds.bottom) / 2;
        return labels.filter(({ box }) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom)
          .map(({ word }) => [labels[index].word, word]);
      });
      return {
        labels: labels.length,
        overlaps: labels.flatMap((a, i) => labels.slice(i + 1).filter((b) => intersects(a.box, b.box))
          .map((b) => [a.word, b.word])),
        overflow: labels.filter(({ box }) => box.left < -1 || box.right > innerWidth + 1).map(({ word }) => word),
        coveredAnchors,
        hotspots: hotspots.length,
        overlappingHotspots: hotspots.flatMap((a, i) => hotspots.slice(i + 1).filter((b) => intersects(a.box, b.box))
          .map((b) => [a.word, b.word])),
      };
    }));
    assert.equal(geometry.length, 2);
    assert.ok(geometry.every((scene) =>
      scene.labels === 5 && scene.hotspots === (width <= 700 ? 5 : 0) &&
      !scene.overlaps.length && !scene.overflow.length && !scene.coveredAnchors.length && !scene.overlappingHotspots.length),
      `${width}px: ${JSON.stringify(geometry)}`);
    if (width === 320) {
      const hotspot = page.locator('.scene-hotspot').first();
      const word = await hotspot.getAttribute('data-word');
      await hotspot.tap();
      assert.ok(await hotspot.evaluate((element) => element.classList.contains('mastered')),
        `Tapping the illustration marker did not save progress for ${word}`);
      assert.ok(await page.locator('.word-bubble').first().evaluate((element) => element.classList.contains('mastered')),
        `Tapping the illustration marker did not update its word card for ${word}`);
      const audio = new URL(`assets/audio/vocab_${word.replace(/\s+/g, '_')}.mp3`, page.url()).href;
      await page.waitForFunction((source) => window.__scenePlayback.includes(source), audio, { timeout: 5000 });
    }
    await page.close();
  }
  console.log(`Verified vocabulary layout and mobile marker playback for ${slug} at 320, 360, 375, 390, 768, 1024 and 1440 px.`);
} finally {
  await browser.close();
}
