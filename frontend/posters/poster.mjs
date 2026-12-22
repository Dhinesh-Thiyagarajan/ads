// The poster's HTML, text fitting and manual design. Shared by the renderer (render.mjs) and the poster editor
// in the app (src/poster-editor.tsx), so the editor shows exactly what will be rendered.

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

/** A brand colour close to white doesn't show on the light backgrounds: its lines and areas are drawn in the dark
    brand shade, the corner beside the picture in the background's own colour, and areas behind white text darker. */
function paleBrand(value) {
  const [red, green, blue] = [1,3,5].map(start => Number.parseInt(color(value,'#28365f').slice(start,start+2),16));
  return red * .3 + green * .59 + blue * .11 > 225 ? '--mark:var(--night);--corner:var(--custom-background,var(--tint));--grid:color-mix(in srgb,#000 24%,var(--night));' : '';
}

const fonts = new Set([
  'Arial,"Helvetica Neue",sans-serif', 'Georgia,"Times New Roman",serif',
  '"Trebuchet MS",Verdana,sans-serif', '"Arial Narrow","Roboto Condensed",Impact,sans-serif'
]);

/** Any font, with letters of Indian languages it doesn't have taken from Noto Sans. */
function withIndian(stack) {
  return stack.replace(/,(sans-serif|serif|monospace|cursive)$/, ',"Poster Noto Sans",$1');
}

function fontStack(value) {
  // Only the known stacks: the value goes into a style attribute.
  return escape(withIndian(fonts.has(value) ? value : 'Arial,"Helvetica Neue",sans-serif'));
}

/** Fonts of the poster editor. Those with files are in ./fonts, so they look the same on every computer; the others
    are on most computers. spacing and line suit the headline; a font without them keeps the layout's own. */
export const fontChoices = {
  arial: { label:'Arial', stack:'Arial,"Helvetica Neue",Helvetica,sans-serif' },
  verdana: { label:'Verdana', stack:'Verdana,Geneva,sans-serif', spacing:'-.05em' },
  trebuchet: { label:'Trebuchet MS', stack:'"Trebuchet MS",Verdana,sans-serif', spacing:'-.04em' },
  georgia: { label:'Georgia', stack:'Georgia,"Times New Roman",serif', spacing:'-.04em' },
  times: { label:'Times New Roman', stack:'"Times New Roman",Times,serif', spacing:'-.03em' },
  courier: { label:'Courier New', stack:'"Courier New",Courier,monospace', spacing:'-.05em' },
  impact: { label:'Impact', stack:'Impact,"Arial Narrow",sans-serif', spacing:'0' },
  inter: { label:'Inter', stack:'"Poster Inter",sans-serif', spacing:'-.045em', files:{ wght:'100 900' } },
  roboto: { label:'Roboto', stack:'"Poster Roboto",sans-serif', spacing:'-.03em', files:{ wght:'100 900' } },
  'open-sans': { label:'Open Sans', stack:'"Poster Open Sans",sans-serif', spacing:'-.04em', files:{ wght:'300 800' } },
  montserrat: { label:'Montserrat', stack:'"Poster Montserrat",sans-serif', spacing:'-.04em', files:{ wght:'100 900' } },
  poppins: { label:'Poppins', stack:'"Poster Poppins",sans-serif', spacing:'-.04em', line:'1.05', files:{ 400:'100 599', 700:'600 900' } },
  lato: { label:'Lato', stack:'"Poster Lato",sans-serif', spacing:'-.03em', files:{ 400:'100 599', 700:'600 900' } },
  raleway: { label:'Raleway', stack:'"Poster Raleway",sans-serif', spacing:'-.03em', files:{ wght:'100 900' } },
  nunito: { label:'Nunito', stack:'"Poster Nunito",sans-serif', spacing:'-.03em', files:{ wght:'200 1000' } },
  oswald: { label:'Oswald', stack:'"Poster Oswald",sans-serif', spacing:'-.01em', line:'1.12', files:{ wght:'200 700' } },
  'bebas-neue': { label:'Bebas Neue', stack:'"Poster Bebas Neue",sans-serif', spacing:'0', files:{ 400:'100 900' } },
  'playfair-display': { label:'Playfair Display', stack:'"Poster Playfair Display",serif', spacing:'-.02em', line:'1.05', files:{ wght:'400 900' } },
  merriweather: { label:'Merriweather', stack:'"Poster Merriweather",serif', spacing:'-.03em', line:'1.1', files:{ wght:'300 900' } },
  lora: { label:'Lora', stack:'"Poster Lora",serif', spacing:'-.02em', line:'1.05', files:{ wght:'400 700' } },
  'dancing-script': { label:'Dancing Script', stack:'"Poster Dancing Script",cursive', spacing:'0', line:'1.1', files:{ wght:'400 700' } },
  pacifico: { label:'Pacifico', stack:'"Poster Pacifico",cursive', spacing:'0', line:'1.35', files:{ 400:'100 900' } },
  'noto-sans': { label:'Noto Sans', stack:'"Poster Noto Sans",sans-serif', spacing:'-.03em', files:{ wght:'100 900' }, scripts:true },
  'noto-serif': { label:'Noto Serif', stack:'"Poster Noto Serif",serif', spacing:'-.02em', files:{ wght:'100 900' }, scripts:true },
  anek: { label:'Anek', stack:'"Poster Anek",sans-serif', spacing:'-.02em', files:{ wght:'100 800' }, scripts:true },
  baloo: { label:'Baloo', stack:'"Poster Baloo",sans-serif', spacing:'-.02em', line:'1.05', files:{ wght:'400 800' }, scripts:true },
};
// latin-ext has the rupee sign and other accented letters.
const subsets = {
  latin:'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD',
  'latin-ext':'U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF',
};

// Fonts with scripts:true have a file for each of these.
const scripts = {
  devanagari:['U+0900-097F,U+1CD0-1CF9,U+200C-200D,U+A8E0-A8FF', /[\u0900-\u097f]/], bengali:['U+0980-09FE,U+200C-200D', /[\u0980-\u09fe]/],
  gurmukhi:['U+0A01-0A76,U+200C-200D', /[\u0a01-\u0a76]/], gujarati:['U+0A81-0AFF,U+200C-200D', /[\u0a81-\u0aff]/],
  tamil:['U+0B82-0BFA,U+200C-200D', /[\u0b82-\u0bfa]/], telugu:['U+0C00-0C7F,U+200C-200D', /[\u0c00-\u0c7f]/],
  kannada:['U+0C80-0CF3,U+200C-200D', /[\u0c80-\u0cf3]/], malayalam:['U+0D00-0D7F,U+200C-200D', /[\u0d00-\u0d7f]/],
};

/** Whether any of a poster's words are in an Indian script, which then needs Noto Sans. */
export function hasIndian(text) {
  return Object.values(scripts).some(([, letters]) => letters.test(text));
}

/** The @font-face rules of some fonts. url turns a file name in ./fonts into an address. With text, only the
    scripts it is written in. */
export function fontFaces(keys, url, text) {
  const ranges = key => ({ ...subsets, ...(fontChoices[key].scripts ? Object.fromEntries(Object.entries(scripts)
    .filter(([, [, letters]]) => text === undefined || letters.test(text)).map(([script, [range]]) => [script, range])) : {}) });
  return keys.flatMap(key => Object.entries(fontChoices[key]?.files ?? {}).flatMap(([style, weights]) =>
    Object.entries(ranges(key)).map(([subset, range]) => `@font-face{font-family:"Poster ${fontChoices[key].label}";font-weight:${weights};
      src:url("${url(`${key}-${subset}-${style}-normal.woff2`)}") format("woff2");unicode-range:${range}}`))).join('\n');
}

/** The fonts a design uses: one for the poster, and each part's own. */
export function designFonts(design) {
  const chosen = { poster:design?.font };
  for (const [key, part] of Object.entries(design?.elements ?? {})) chosen[key] = part?.font;
  for (const [index, note] of (design?.texts ?? []).entries()) chosen['text-' + index] = note.font;
  return Object.fromEntries(Object.entries(chosen).filter(([, key]) => Object.hasOwn(fontChoices, key ?? ''))
    .map(([part, key]) => [part, { key, ...fontChoices[key], stack:withIndian(fontChoices[key].stack) }]));
}

/** Set the fonts from designFonts. Runs before fitText, so text is fitted in its own font. Self-contained. */
export function applyFonts(fonts, doc = document) {
  if (fonts.poster) doc.querySelector('.poster').style.setProperty('--font', fonts.poster.stack);
  for (const element of doc.querySelectorAll('[data-el]')) {
    const font = fonts[element.dataset.el] ?? fonts.poster, headline = element.dataset.el === 'headline';
    if (font) {
      element.style.fontFamily = font.stack;
      if (font.spacing) element.style.letterSpacing = headline ? font.spacing : 'normal';
      if (font.line && headline) element.style.lineHeight = font.line;
    }
    // Indian scripts have signs above and below the letters, and don't suit tight spacing.
    if (/[\u0900-\u0d7f]/.test(element.textContent)) Object.assign(element.style, { letterSpacing:'normal', lineHeight:headline ? '1.25' : '1.4' });
  }
}

function picture(url, className, alt = '', attributes = '') {
  // SVG artwork stays inside <img>, where scripts and external references never run.
  // The poster editor in the app shows the same images from the media API.
  if (!url?.startsWith('data:image/png;base64,') && !url?.startsWith('data:image/svg+xml;base64,')
    && !/^\/api\/businesses\/\d+\/media\/\d+$/.test(url ?? '')) return '';
  return `<img class="${className}" src="${escape(url)}" alt="${escape(alt)}"${attributes}>`;
}

const removable = ['mark', 'name', 'headline', 'support', 'cta', 'contact', 'art', 'panel'];

/** The poster's classes: its layout, and a hide-… class for each part removed in the poster editor. */
export function posterClass(direction, design) {
  return ['poster', directions.has(direction) ? direction : 'editorial',
    ...removable.filter(part => design?.hidden?.includes(part)).map(part => 'hide-' + part)].join(' ');
}

/** The poster's HTML. With poster.editing, parts without text are kept (hidden) so they can be filled in. */
export function markup(poster, css) {
  const keep = value => value || poster.editing;
  const initials = poster.name.trim().split(/\s+/u).slice(0, 2).map(word => Array.from(word)[0]).join('');
  const direction = directions.has(poster.direction) ? poster.direction : 'editorial';
  const logo = poster.logo ? picture(poster.logo,'logo','Brand logo') : `<span class="monogram">${escape(initials)}</span>`;
  const art = picture(poster.art,'subject','Illustration or photograph supporting this advertisement');
  const fragment = direction === 'collage' ? `<div class="art-fragment" data-part="art" aria-hidden="true">${picture(poster.art,'subject')}</div>` : '';
  return `<!doctype html><html><head><meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><style>${css}</style></head>
    <body><main data-page="${Number(poster.page) || 0}" class="${posterClass(direction,poster.design)}" style="--brand:${color(poster.primary,'#28365f')};--accent:${readableAccent(poster.secondary)};${paleBrand(poster.primary)}--font:${fontStack(poster.font)}">
      ${/^\d{1,2}\/\d{1,2}$/.test(poster.counter ?? '') ? `<span class="counter">${poster.counter}</span>` : ''}
      <div class="geometry" data-part="panel" aria-hidden="true"></div>
      <header data-el="logo"><div class="mark">${logo}</div><span data-text="name">${escape(poster.name)}</span></header>
      <div class="art" data-part="art">${art}</div>${fragment}
      <section class="copy" data-fit>
        <h1 data-el="headline" data-text="headline">${escape(poster.headline)}</h1>
        ${keep(poster.support) ? `<p class="support" data-el="support" data-text="support">${escape(poster.support)}</p>` : ''}
      </section>
      ${keep(poster.cta || poster.contact) ? `<footer data-fit>
        ${keep(poster.cta) ? `<div class="cta" data-el="cta"><span data-text="cta">${escape(poster.cta)}</span><span aria-hidden="true">↗</span></div>` : ''}
        ${keep(poster.contact) ? `<div class="contact" data-el="contact" data-text="contact">${escape(poster.contact)}</div>` : ''}
      </footer>` : ''}
      ${(poster.images ?? []).map((url, index) => picture(url,'extra','',` data-el="image-${index}"`)).join('')}
      ${(poster.design?.texts ?? []).map((note, index) => `<div class="note" data-el="text-${index}"><span data-text="text-${index}">${escape(note.text)}</span></div>`).join('')}
    </main></body></html>`;
}

/** Shrink text until it fits its box. Runs in the page, so it can't use anything outside itself. */
export function fitText(doc = document) {
  for (const box of doc.querySelectorAll('[data-fit]')) {
    const headings = Array.from(box.querySelectorAll('h1, p, .cta, .contact')).filter(element => element.getClientRects().length);
    const base = headings.map(element => Number.parseFloat(doc.defaultView.getComputedStyle(element).fontSize));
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

/** Apply the changes made in the poster editor: colours, and each part's position (% of the poster), size and
    text width. Runs after fitText, on elements without earlier overrides. Also self-contained. */
export function applyDesign(design, doc = document) {
  const poster = doc.querySelector('.poster'), page = Number(poster.dataset.page);
  // Dark behind light text, and light behind dark text.
  const shade = element => {
    const [red, green, blue] = (doc.defaultView.getComputedStyle(element).color.match(/[\d.]+/g) ?? []).map(Number);
    const glow = red * .3 + green * .59 + blue * .11 > 128 ? '#000000' : '#ffffff';
    element.style.textShadow = `0 .03em .08em ${glow}cc,0 0 .3em ${glow}b3,0 0 .6em ${glow}80`;
  };
  // Something added to the poster: where it is, how it lies, and on which images of a carousel.
  const order = design?.order;
  const place = (element, item) => Object.assign(element.style, { rotate:`${item.rotate || 0}deg`,
    zIndex:String(order ? order.indexOf(element.dataset.el) + 1 || 70 + (item.layer || 0) : (item.behind ? 1 : 70) + (item.layer || 0)), display:item.pages && !item.pages.includes(page) ? 'none' : '',
    translate:`calc(-50% + ${item.x || 0}cqw) calc(-50% + ${item.y || 0}cqh)` });
  if (order) {
    // The order chosen in the editor, in place of the stylesheet's.
    const layers = { panel:'.geometry', art:'.art, .art-fragment', copy:'.copy', logo:'header', footer:'footer' };
    for (const [key, selector] of Object.entries(layers)) {
      for (const element of doc.querySelectorAll(selector)) if (order.includes(key)) element.style.zIndex = String(order.indexOf(key) + 1);
    }
  }
  for (const key of ['background', 'panel']) {
    if (design?.[key]) poster.style.setProperty('--custom-' + key, design[key]);
  }
  for (const element of doc.querySelectorAll('[data-el]')) {
    const part = design?.elements?.[element.dataset.el];
    if (!part) continue;
    const text = ['headline', 'support'].includes(element.dataset.el);
    if (part.color) element.style.color = part.color;
    if (part.fill) {
      element.style.background = part.fill;
      if (element.dataset.el === 'logo') {
        Object.assign(element.style, { width:'max-content', maxWidth:'87.6%', padding:'.7cqmin 2cqmin .7cqmin .7cqmin', borderRadius:'1.1cqmin' });
      }
    }
    if (part.width && text) Object.assign(element.style, { width:part.width + 'cqw', maxWidth:'none' });
    if (part.size && part.size !== 1) {
      if (text) element.style.fontSize = Number.parseFloat(doc.defaultView.getComputedStyle(element).fontSize) * part.size + 'px';
      else Object.assign(element.style, { scale:String(part.size), transformOrigin:element.dataset.el === 'contact' ? 'right center' : 'left center' });
    }
    if (part.x || part.y) element.style.translate = `${part.x || 0}cqw ${part.y || 0}cqh`;
    if (part.shadow) shade(element);
  }
  for (const [index, image] of (design?.images ?? []).entries()) {
    const element = doc.querySelector(`[data-el="image-${index}"]`);
    if (!element) continue;
    Object.assign(element.style, { width:25 * (image.size || 1) + 'cqw', borderRadius:(image.round || 0) + '%' });
    place(element, image);
  }
  for (const [index, note] of (design?.texts ?? []).entries()) {
    const element = doc.querySelector(`[data-el="text-${index}"]`);
    if (!element) continue;
    element.dataset.shape = note.shape || 'plain';
    element.style.fontSize = 5 * (note.size || 1) + 'cqmin';
    if (note.width) Object.assign(element.style, { width:note.width + 'cqw', maxWidth:'none' });
    if (note.color) element.style.color = note.color;
    if (note.fill) element.style.background = note.fill;
    if (note.shadow) shade(element);
    place(element, note);
  }
  // The stylesheet decides which way each layout's coloured area grows.
  if (design?.elements?.panel?.size) poster.style.setProperty('--panel-size', design.elements.panel.size);
  const art = design?.elements?.art, frame = doc.querySelector('.art'), subject = frame?.querySelector('.subject');
  if (art && frame) {
    if (art.fill) frame.style.background = art.fill;
    if (art.size && art.size !== 1) frame.style.scale = String(art.size);
    if (art.x || art.y) frame.style.translate = `${art.x || 0}cqw ${art.y || 0}cqh`;
    if (subject && (art.zoom || art.focus_x != null || art.focus_y != null)) {
      const focus = `${art.focus_x ?? 50}% ${art.focus_y ?? 50}%`;
      Object.assign(subject.style, { scale:String(art.zoom || 1), objectPosition:focus, transformOrigin:focus });
    }
  }
}
