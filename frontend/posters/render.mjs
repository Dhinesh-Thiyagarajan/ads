import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright';

const directions = new Set([
  'illustrated', 'split', 'editorial', 'photographic', 'coaching',
  'technology', 'collage', 'corporate', 'infographic'
]);

function escape(value = '') {
  return String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[character]);
}

function color(value, fallback) {
  return /^#[a-f0-9]{6}$/i.test(value ?? '') ? value : fallback;
}

function readableAccent(value) {
  const base = color(value,'#eaca6e');
  const channels = [1,3,5].map(start => Number.parseInt(base.slice(start,start+2),16));
  for (const white of [0,.2,.4,.6,1]) {
    const rgb = channels.map(channel => Math.round(channel * (1-white) + 255 * white));
    const linear = rgb.map(channel => channel <= 10 ? channel/3294.6 : ((channel/255+.055)/1.055)**2.4);
    if (linear[0]*.2126 + linear[1]*.7152 + linear[2]*.0722 >= .36) {
      return '#' + rgb.map(channel => channel.toString(16).padStart(2,'0')).join('');
    }
  }
}

const fonts = new Set([
  'Arial,"Helvetica Neue",sans-serif', 'Georgia,"Times New Roman",serif',
  '"Trebuchet MS",Verdana,sans-serif', '"Arial Narrow","Roboto Condensed",Impact,sans-serif'
]);

function fontStack(value) {
  // Only the known stacks: the value goes into a style attribute.
  return escape(fonts.has(value) ? value : 'Arial,"Helvetica Neue",sans-serif');
}

function picture(url, className, alt = '') {
  // SVG artwork stays inside <img>, where scripts and external references never run.
  if (!url?.startsWith('data:image/png;base64,') && !url?.startsWith('data:image/svg+xml;base64,')) return '';
  return `<img class="${className}" src="${escape(url)}" alt="${escape(alt)}">`;
}

function markup(poster, css) {
  const initials = poster.name.trim().split(/\s+/u).slice(0, 2).map(word => Array.from(word)[0]).join('');
  const direction = directions.has(poster.direction) ? poster.direction : 'editorial';
  const logo = poster.logo ? picture(poster.logo,'logo','Brand logo') : `<span class="monogram">${escape(initials)}</span>`;
  const art = picture(poster.art,'subject','Illustration or photograph supporting this advertisement');
  const fragment = direction === 'collage' ? `<div class="art-fragment" aria-hidden="true">${picture(poster.art,'subject')}</div>` : '';
  return `<!doctype html><html><head><meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><style>${css}</style></head>
    <body><main class="poster ${direction}" style="--brand:${color(poster.primary,'#28365f')};--accent:${readableAccent(poster.secondary)};--font:${fontStack(poster.font)}">
      ${/^\d{1,2}\/\d{1,2}$/.test(poster.counter ?? '') ? `<span class="counter">${poster.counter}</span>` : ''}
      <div class="geometry" aria-hidden="true"></div>
      <header><div class="mark">${logo}</div><span>${escape(poster.name)}</span></header>
      <div class="art">${art}</div>${fragment}
      <section class="copy" data-fit>
        <h1>${escape(poster.headline)}</h1>
        ${poster.support ? `<p class="support">${escape(poster.support)}</p>` : ''}
      </section>
      ${poster.cta || poster.contact ? `<footer data-fit>
        ${poster.cta ? `<div class="cta"><span>${escape(poster.cta)}</span><span aria-hidden="true">↗</span></div>` : ''}
        ${poster.contact ? `<div class="contact">${escape(poster.contact)}</div>` : ''}
      </footer>` : ''}
    </main></body></html>`;
}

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

function fitText() {
  for (const box of document.querySelectorAll('[data-fit]')) {
    const headings = Array.from(box.querySelectorAll('h1, p, .cta, .contact'));
    const base = headings.map(element => Number.parseFloat(getComputedStyle(element).fontSize));
    const fits = () => {
      const boundary = box.getBoundingClientRect();
      return headings.every(element => {
        const rect = element.getBoundingClientRect();
        return rect.top >= boundary.top - 2 && rect.bottom <= boundary.bottom + 2
          && element.scrollWidth <= element.clientWidth + 2;
      });
    };
    for (let step = 0; step < 24 && !fits(); step++) {
      for (const [index, element] of headings.entries()) {
        element.style.fontSize = Math.max(element.tagName === 'H1' ? 16 : 11,
          base[index] * (1 - (step + 1) * .025)) + 'px';
      }
    }
    if (!fits()) {
      const label = box.tagName === 'FOOTER' ? 'contact or call-to-action' : 'headline or supporting copy';
      throw new Error(`Poster ${label} exceeds this layout. Shorten it or try another direction.`);
    }
  }
}

async function render() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const poster = JSON.parse(Buffer.concat(chunks));
  const css = await readFile(new URL('./poster.css',import.meta.url),'utf8');
  const browser = await browserForRendering();
  try {
    const page = await browser.newPage({ viewport:{ width:poster.width, height:poster.height },deviceScaleFactor:1 });
    await page.setContent(markup(poster,css),{waitUntil:'load'});
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(Array.from(document.images,image => image.decode()));
    });
    await page.evaluate(fitText);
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
