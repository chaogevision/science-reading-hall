import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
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
const source = JSON.parse(await fs.readFile(path.join(root, 'corpus/catalog.json'), 'utf8'));
const verified = JSON.parse(await fs.readFile(path.join(root, 'corpus/ready.json'), 'utf8'));
const siteDirectory = process.env.SJK_PORTABLE_SITE || path.join(root, 'site');
const screenshotDirectory = process.env.QA_SCREENSHOT_DIR || path.join(root, 'corpus/qa');
await fs.mkdir(screenshotDirectory, { recursive: true });
const start = pathToFileURL(path.join(siteDirectory, 'index.html')).href;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE_PATH });
const errors = [];
const unexpectedRequests = [];

async function visit(options) {
  const context = await browser.newContext(options);
  await context.route(/^https?:\/\//i, async (route) => {
    unexpectedRequests.push(route.request().url());
    await route.abort();
  });
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.__qaMedia = [];
    const originalPlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function (...args) {
      const src = this.currentSrc || this.src;
      this.addEventListener('playing', () => window.__qaMedia.push(src), { once: true });
      return originalPlay.apply(this, args);
    };
  });
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (entry) => {
    if (entry.type() === 'error') errors.push(entry.text());
  });
  await page.goto(start, { waitUntil: 'load' });
  return page;
}

try {
  const desktop = await visit({ viewport: { width: 1440, height: 980 } });
  const published = await desktop.evaluate(() => window.SCIENCE_CATALOG);
  const catalog = published.articles;
  assert.deepEqual(catalog.map((article) => article.slug), source.articles.map((article) => article.slug));
  assert.deepEqual(catalog.map((article) => article.url), source.articles.map((article) => article.url));
  assert.equal(new Set(catalog.map((article) => article.url)).size, catalog.length);
  assert.equal(catalog.filter((article) => /[\u3400-\u9fff]/.test(article.titleCn || '')).length, catalog.length);
  assert.equal(await desktop.locator('#topics button').count(), 14);
  assert.equal(await desktop.locator('#levels button').count(), 5);
  const keywords = new Set(source.articles.flatMap((article) => article.keywords));
  assert.deepEqual(new Set(Object.keys(published.keywordNames)), keywords);
  assert.equal(await desktop.locator('#keyword-select option').count(), keywords.size + 1);
  assert.ok([...keywords].every((keyword) => /[\u3400-\u9fff]/.test(published.keywordNames[keyword])));
  assert.equal(await desktop.locator('#coverage').innerText(), `官网收录 ${catalog.length} 篇 · 可点读 ${Object.keys(verified).length} 篇`);
  assert.equal(await desktop.locator('#results-count').innerText(), `${catalog.length} 篇文章`);

  await desktop.screenshot({ path: path.join(screenshotDirectory, 'library-desktop.png') });
  await desktop.locator('#keyword-select').selectOption('Glacier');
  const glacierCount = source.articles.filter((article) => article.keywords.includes('Glacier')).length;
  assert.equal(await desktop.locator('#results-count').innerText(), `${glacierCount} 篇文章`);
  await desktop.getByRole('searchbox').fill('冰川');
  assert.equal(await desktop.locator('#results-count').innerText(), `${glacierCount} 篇文章`);
  await desktop.reload();
  assert.equal(await desktop.locator('#keyword-select').inputValue(), 'Glacier');
  assert.equal(await desktop.locator('#results-count').innerText(), `${glacierCount} 篇文章`);
  await desktop.getByRole('searchbox').fill('');
  await desktop.locator('#keyword-select').selectOption('');
  await desktop.getByRole('button', { name: /^天文学/ }).click();
  assert.equal(await desktop.locator('#results-count').innerText(), '10 篇文章');
  await desktop.getByRole('button', { name: '小学', exact: true }).click();
  const expected = source.articles.filter((article) => article.topics.includes('astronomy') && article.levels.includes('elementary-school'));
  assert.equal(await desktop.locator('#results-count').innerText(), `${expected.length} 篇文章`);
  await desktop.locator('#keyword-select').selectOption('Fish');
  await desktop.getByRole('searchbox').fill('没有这篇文章测试');
  assert.equal(await desktop.locator('#empty').isVisible(), true);
  await desktop.getByRole('button', { name: '清除筛选' }).click();
  assert.equal(await desktop.locator('#keyword-select').inputValue(), '');
  assert.equal(await desktop.locator('#results-count').innerText(), `${catalog.length} 篇文章`);
  await desktop.getByRole('button', { name: '下一页' }).click();
  assert.equal(await desktop.locator('.article-card').first().getAttribute('data-slug'), catalog[12].slug);

  await desktop.getByRole('searchbox').fill('贝努');
  const bennu = desktop.locator('[data-slug="what-clues-does-an-asteroid-hold-about-life-on-earth"]');
  assert.equal(await bennu.count(), 1);
  assert.equal(await bennu.getByRole('link', { name: '查看原文' }).getAttribute('href'),
    'https://www.sciencejournalforkids.org/articles/what-clues-does-an-asteroid-hold-about-life-on-earth/');
  await desktop.getByRole('searchbox').fill('');
  await desktop.getByRole('checkbox', { name: '只看可点读' }).check();
  assert.equal(await desktop.locator('#results-count').innerText(), `${Object.keys(verified).length} 篇文章`);
  const lessonTitles = [];
  for (const entry of catalog.filter((article) => article.lesson)) {
    await desktop.getByRole('searchbox').fill(entry.titleCn);
    const link = desktop.locator(`[data-slug="${entry.slug}"]`).getByRole('link', { name: '开始点读' });
    await link.click();
    await desktop.waitForURL(`**/lessons/${entry.slug}/index.html`);
    await desktop.locator('#page-warmup').waitFor();
    assert.equal(await desktop.locator('.library-sources a', { hasText: '查看 SJK 原文页' }).getAttribute('href'), entry.url);
    assert.equal(await desktop.locator('.library-sources a', { hasText: '原文授权 CC BY 4.0' }).getAttribute('href'),
      'https://creativecommons.org/licenses/by/4.0/');
    assert.equal(await desktop.locator('.library-return').getAttribute('href'), '../../index.html#library');
    lessonTitles.push(await desktop.title());
    await desktop.goBack();
    assert.equal(await desktop.getByRole('checkbox', { name: '只看可点读' }).isChecked(), true);
  }

  const phone = await visit({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  assert.equal(await phone.locator('.hero-art img').evaluate((image) => image.complete && image.naturalWidth > 0), true);
  await phone.screenshot({ path: path.join(screenshotDirectory, 'library-mobile.png') });
  await phone.getByRole('button', { name: '小学', exact: true }).tap();
  assert.equal(await phone.locator('#results-count').innerText(), '33 篇文章');
  await phone.locator('#keyword-select').selectOption('Fish');
  const elementaryFish = source.articles.filter((article) =>
    article.levels.includes('elementary-school') && article.keywords.includes('Fish'));
  assert.equal(await phone.locator('#results-count').innerText(), `${elementaryFish.length} 篇文章`);
  const phoneReader = await visit({ viewport: { width: 320, height: 844 }, hasTouch: true, isMobile: true });
  await phoneReader.getByRole('searchbox').fill('贝努');
  await phoneReader.locator('[data-slug="what-clues-does-an-asteroid-hold-about-life-on-earth"]')
    .getByRole('link', { name: '开始点读' }).tap();
  await phoneReader.locator('.nb-tab[data-page="scenes"]').tap();
  const marker = phoneReader.locator('.scene-hotspot').first();
  const word = await marker.getAttribute('data-word');
  await marker.tap();
  assert.ok(await marker.evaluate((element) => element.classList.contains('mastered')));
  assert.ok(await phoneReader.locator('.word-bubble').first().evaluate((element) => element.classList.contains('mastered')));
  const audio = new URL(`assets/audio/vocab_${word.replace(/\s+/g, '_')}.mp3`, phoneReader.url()).href;
  await phoneReader.waitForFunction((source) => window.__qaMedia.includes(source), audio, { timeout: 5000 });
  assert.deepEqual(errors, []);
  assert.deepEqual(unexpectedRequests, []);
  console.log(`Verified ${catalog.length} source records, ${Object.keys(verified).length} local lesson routes, mobile filtering and point reading.`);
  console.log(lessonTitles.join('\n'));
} finally {
  await browser.close();
}
