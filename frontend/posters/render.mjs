import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { applyDesign, applyFonts, designFonts, fitText, fontFaces, hasIndian, markup } from './poster.mjs';

async function browserForRendering() {
  const options = { headless: true };
  try {
    return await chromium.launch({ ...options, channel: process.env.POSTROOM_BROWSER_CHANNEL || 'chrome' });
  } catch {
    try {
      return await chromium.launch(options);
    } catch {
      throw new Error('Chrome or Playwright Chromium is required for poster typography.');
    }
  }
}

async function render() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const poster = JSON.parse(Buffer.concat(chunks));
  const words = [poster.name, poster.headline, poster.support, poster.cta, poster.contact, ...(poster.design?.texts ?? []).map(note => note.text)].join(' ');
  const fonts = designFonts(poster.design), files = new Map();
  const keys = [...new Set([...Object.values(fonts).map(font => font.key), ...(hasIndian(words) ? ['noto-sans'] : [])])];
  fontFaces(keys, file => files.set(file, ''), words);
  await Promise.all(Array.from(files.keys(), async file => files.set(file,
    'data:font/woff2;base64,' + (await readFile(new URL('./fonts/' + file,import.meta.url))).toString('base64'))));
  const css = await readFile(new URL('./poster.css',import.meta.url),'utf8') + fontFaces(keys, file => files.get(file), words);
  const browser = await browserForRendering();
  try {
    const page = await browser.newPage({ viewport:{ width:poster.width, height:poster.height },deviceScaleFactor:1 });
    await page.setContent(markup(poster,css),{waitUntil:'load'});
    await page.evaluate(applyFonts,fonts);
    await page.evaluate(async () => {
      await Promise.all(Array.from(document.fonts,font => font.load()));
      await document.fonts.ready;
      await Promise.all(Array.from(document.images,image => image.decode()));
    });
    await page.evaluate(fitText);
    if (poster.design) await page.evaluate(applyDesign,poster.design);
    const jpeg = await page.screenshot({type:'jpeg',quality:96});
    process.stdout.write(jpeg);
  } finally {
    await browser.close();
  }
}

render().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
