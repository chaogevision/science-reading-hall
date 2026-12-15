import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const entry = path.join(root, 'corpus/work/lessons/can-materials-made-of-the-same-elements-have-different-properties/index.html');
const { chromium } = await import(pathToFileURL(path.join(root, 'corpus/work/qa/node_modules/playwright/index.mjs')).href);
const sample = "A polymer’s properties, a polymer's strength, a polymer-like film, 'polymer' and polymer.";
const expected = [...sample.matchAll(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g)].map(m => m[0]);
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE_PATH });

try {
  const page = await browser.newPage();
  await page.addInitScript((sampleText) => {
    Object.defineProperty(window, 'LESSON_DATA', {
      configurable: true,
      set(data) {
        data.sections[0].paras[0].en = sampleText;
        Object.defineProperty(window, 'LESSON_DATA', { value: data, writable: true, configurable: true });
      },
    });
  }, sample);
  await page.goto(pathToFileURL(entry).href);
  const result = await page.locator('#para-abstract-0 .para-en').evaluate((paragraph) => ({
    words: [...paragraph.querySelectorAll('.rw')].map(word => word.textContent),
    ordinaryTerms: [...paragraph.querySelectorAll('.term')].map(term => term.textContent),
  }));
  assert.deepEqual(result.words, expected, 'Displayed word units must match the narration tokenizer.');
  assert.deepEqual(result.ordinaryTerms.filter(word => word === 'polymer'), ['polymer', 'polymer'], 'Standalone and quoted vocabulary still opens its term card.');
  console.log('PASS apostrophes, hyphens and quoted vocabulary render as complete point-reading words');
} finally {
  await browser.close();
}
