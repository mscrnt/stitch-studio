// Runs inside a page (page.evaluate) and lists what a person could not read, reach, hit or hear there.
// Only what is on the screen counts: nothing hidden, inert or scrolled out of a closed panel.
/* global document, innerWidth, getComputedStyle, NodeFilter */

function measure({ phone, contrastOnly }) {
  const shown = element => {
    const box = element.getBoundingClientRect(), style = getComputedStyle(element);
    if (box.width <= 1 || box.height <= 1 || style.visibility === 'hidden' || box.right <= 0 || box.left >= innerWidth) return false;
    if (element.closest('[aria-hidden=true],[hidden],[inert]')) return false;
    for (let node = element; node; node = node.parentElement) if (Number(getComputedStyle(node).opacity) < 0.05) return false;
    return true;
  };
  const where = element => {
    const own = `${element.tagName.toLowerCase()}${element.id ? `#${element.id}` : ''}${[...element.classList].slice(0, 3).map(name => `.${name}`).join('')}`;
    const parent = element.parentElement;
    return `${parent ? `${parent.tagName.toLowerCase()}${[...parent.classList].slice(0, 2).map(name => `.${name}`).join('')} > ` : ''}${own}`;
  };
  const words = element => (element.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40);

  // ── Contrast, from the colours that the browser really uses ──
  const parse = text => {
    const n = (text.match(/[\d.]+(?:e-\d+)?/g) || []).map(Number);
    if (text.startsWith('color(srgb')) for (const at of [0, 1, 2]) n[at] *= 255;
    return { r: n[0], g: n[1], b: n[2], a: n.length > 3 ? n[3] : 1 };
  };
  const over = (top, under) => ({ r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a), b: top.b * top.a + under.b * (1 - top.a), a: 1 });
  const light = colour => {
    const part = value => { const v = value / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * part(colour.r) + 0.7152 * part(colour.g) + 0.0722 * part(colour.b);
  };
  const ratio = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  // A gradient counts with each of its colours; a picture has none, so what stands on one needs a background of its own.
  const gradient = image => /url\(/.test(image) ? null : (image.match(/rgba?\([^)]*\)|color\([^)]*\)/g) || []).map(parse);
  const backgrounds = element => {
    const layers = [];
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      const page = node === document.body || node === document.documentElement || node.classList.contains('app-shell');
      if (!page && style.backgroundImage !== 'none') {
        const colours = gradient(style.backgroundImage);
        if (!colours) return null;
        const solid = colours.filter(colour => colour.a === 1);
        layers.push(colours);
        if (solid.length === colours.length) break;
      }
      const colour = parse(style.backgroundColor);
      if (colour.a > 0) { layers.push([colour]); if (colour.a === 1) break; }
      // A picture right behind the element, such as a cover with a badge on it
      if (!page && style.position === 'absolute' && [...(node.parentElement?.children || [])].some(item => item !== node && item.matches('img,canvas'))) return null;
    }
    let all = [{ r: 255, g: 255, b: 255, a: 1 }];
    for (const layer of layers.reverse()) all = layer.flatMap(colour => all.map(under => over(colour, under))).slice(0, 64);
    return all;
  };
  const readable = element => {
    const behind = backgrounds(element);
    if (!behind) return null;
    const own = parse(getComputedStyle(element).color);
    for (let node = element; node; node = node.parentElement) own.a *= Number(getComputedStyle(node).opacity);
    return Math.min(...behind.map(colour => ratio(over(own, colour), colour)));
  };

  const result = { pale: [], onPicture: [] };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const texts = new Set();
  while (walker.nextNode()) {
    const element = walker.currentNode.parentElement;
    if (walker.currentNode.textContent.trim() && !['SCRIPT', 'STYLE', 'OPTION', 'NOSCRIPT', 'TITLE'].includes(element.tagName) && shown(element)) texts.add(element);
  }
  for (const field of document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]):not([type=range]),select,textarea')) if (shown(field)) texts.add(field);
  for (const element of texts) {
    if (element.closest(':disabled,[aria-disabled=true]')) continue;
    const style = getComputedStyle(element), size = parseFloat(style.fontSize);
    const large = size >= 24 || size >= 18.66 && Number(style.fontWeight) >= 700;
    const found = readable(element);
    if (found === null) result.onPicture.push(`${where(element)} "${words(element)}"`);
    else if (found < (large ? 3 : 4.5)) result.pale.push(`${found.toFixed(2)} ${where(element)} ${size}px "${words(element)}"`);
  }
  if (contrastOnly) return result;

  // ── Width, words cut off and letters ──
  result.wide = document.documentElement.scrollWidth > innerWidth + 1 ? [`the page is ${document.documentElement.scrollWidth} wide on ${innerWidth}`] : [];
  const scrolls = element => {
    for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) if (['auto', 'scroll', 'hidden', 'clip'].includes(getComputedStyle(node).overflowX)) return true;
    return false;
  };
  result.cut = []; result.letters = [];
  for (const element of texts) {
    const style = getComputedStyle(element), box = element.getBoundingClientRect(), size = parseFloat(style.fontSize);
    if (size < 12) result.letters.push(`${size}px ${where(element)} "${words(element)}"`);
    if (box.right > innerWidth + 1 && !scrolls(element)) result.cut.push(`past the edge by ${Math.round(box.right - innerWidth)}: ${where(element)} "${words(element)}"`);
    if (style.overflowX === 'visible' && style.display !== 'inline' && element.scrollWidth > element.clientWidth + 1 && !element.matches('input,select,textarea')) result.cut.push(`wider than its place: ${where(element)} "${words(element)}"`);
    if (!element.matches('input,textarea') && ['hidden', 'clip'].includes(style.overflowX) && element.scrollWidth > element.clientWidth + 1 && (style.textOverflow !== 'ellipsis' || element.closest('nav'))) result.cut.push(`${where(element)} "${words(element)}"`);
    const button = element.closest('button,a,label');
    if (button && button !== element) {
      const frame = button.getBoundingClientRect();
      if (box.right > frame.right + 1.5 || box.left < frame.left - 1.5) result.cut.push(`out of its button: ${where(element)} "${words(element)}"`);
    }
  }

  // ── Names, order and size of what can be used ──
  const name = element => {
    const by = element.getAttribute('aria-labelledby');
    if (by) return by.split(/\s+/).map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
    if (element.getAttribute('aria-label')) return element.getAttribute('aria-label').trim();
    if (element.labels?.length) return [...element.labels].map(label => label.textContent).join(' ').trim();
    if (['SELECT', 'TEXTAREA', 'INPUT'].includes(element.tagName)) return element.title || '';
    // Words that the layout leaves out are not there for anybody.
    const said = [...element.childNodes].some(node => node.nodeType === 1) ? [...element.querySelectorAll('*')].filter(item => item.getClientRects().length && !item.closest('[aria-hidden=true]')).concat(element)
      .flatMap(item => [...item.childNodes].filter(node => node.nodeType === 3).map(node => node.textContent)).join(' ') : element.textContent;
    return `${said} ${[...element.querySelectorAll('img[alt],[aria-label]')].map(item => item.alt || item.getAttribute('aria-label')).join(' ')}`.trim() || element.title || '';
  };
  const controls = [...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=switch],[role=menuitem],summary')].filter(shown);
  result.unnamed = []; result.small = [];
  for (const item of controls) {
    if (item.classList.contains('unseen')) continue;
    if (!name(item)) result.unnamed.push(where(item));
    if (!phone || item.matches(':disabled') || getComputedStyle(item).display === 'inline') continue;
    const boxes = [item, ...['checkbox', 'radio', 'file', 'range'].includes(item.type) ? [...item.labels || []] : []].map(part => part.getBoundingClientRect());
    const width = Math.max(...boxes.map(box => box.width)), height = Math.max(...boxes.map(box => box.height));
    if (width < 43.5 || height < 43.5) result.small.push(`${Math.round(width)}x${Math.round(height)} ${where(item)} "${name(item).slice(0, 30)}"`);
  }
  result.mouseOnly = [...document.querySelectorAll('div,span,li,article,img,tr')].filter(item => shown(item) && getComputedStyle(item).cursor === 'pointer'
    && getComputedStyle(item.parentElement).cursor !== 'pointer' && !item.closest('button,a,label,summary,[role=button],[tabindex]') && !item.matches('[data-backdrop]') && !item.querySelector('input')).map(item => `${where(item)} "${words(item)}"`);
  result.noAlt = [...document.images].filter(image => shown(image) && !image.hasAttribute('alt')).map(where);
  const ids = [...document.querySelectorAll('[id]')].map(item => item.id);
  result.doubleIds = [...new Set(ids.filter((id, at) => ids.indexOf(id) !== at))];
  // Headings count for those who listen, also the ones that are only there for them
  // (ST-165: an element that says it is no heading, role none or presentation, is none for them either.)
  const headings = [...document.querySelectorAll('h1,h2,h3,h4')].filter(item => item.getClientRects().length && getComputedStyle(item).visibility !== 'hidden' && !item.closest('[aria-hidden=true],[inert]')
    && !item.matches('[role=none],[role=presentation]')).map(item => Number(item.tagName[1]));
  // A dialog stands in front of the page: the heading of the page is out of reach then, and the dialog has a name of its own (asked for where it is opened).
  const front = document.querySelector(':is([aria-modal=true],[role=alertdialog]):not([inert],[inert] *)');
  result.headings = headings.filter(level => level === 1).length === (front ? 0 : 1) ? [] : [`main headings: ${headings.filter(level => level === 1).length} (${headings.join('')})`];
  // A name in one language must not be a forgotten key
  result.keys = [...texts].filter(element => !element.matches('input,select,textarea')).map(words).filter(text => /^[a-z]+(?:[A-Z][a-z0-9]+)+$/.test(text) || /\{(?!USERNAME\}|APP_URL\})\w+\}/.test(text));   // those two are explained to administrators, who write them into the welcome message
  return result;
}

module.exports = { measure };
