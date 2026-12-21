#!/usr/bin/env node
/**
 * Draws the default browser and home-screen icons from the owner's square icon,
 * src/assets/brand/stitch-studio-icon.svg, with the Chromium that Playwright
 * already uses for the browser checks. Nothing is downloaded.
 *
 *   node scripts/render-brand-icons.cjs [--preview DIR]
 *
 * Writes public/favicon-32.png (clear background), and public/apple-touch-icon.png,
 * public/favicon-192.png and public/brand-logo.png (180, 192 and 512 pixels, on the
 * app's paper colour, because a home screen shows a clear corner as black or white).
 * --preview also writes a 16 and a 32 pixel preview to DIR, to check the tab size.
 * The same input and the same browser give the same files.
 */
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const SOURCE = path.join(ROOT, 'src/assets/brand/stitch-studio-icon.svg');
const PAPER = '#f8f4ea';
// Padding is the share of each side left empty around the artwork's own viewBox.
const ICONS = [
  { file: 'public/favicon-32.png', size: 32, padding: 0, background: null },
  { file: 'public/apple-touch-icon.png', size: 180, padding: 0.08, background: PAPER },
  { file: 'public/favicon-192.png', size: 192, padding: 0.08, background: PAPER },
  { file: 'public/brand-logo.png', size: 512, padding: 0.08, background: PAPER },
];

async function main() {
  const at = process.argv.indexOf('--preview');
  const preview = at > 0 ? path.resolve(process.argv[at + 1]) : null;
  const svg = fs.readFileSync(SOURCE);
  const picture = `data:image/svg+xml;base64,${svg.toString('base64')}`;
  const icons = [...ICONS];
  if (preview) {
    fs.mkdirSync(preview, { recursive: true });
    icons.push({ file: path.join(preview, 'preview-16.png'), size: 16, padding: 0, background: null },
      { file: path.join(preview, 'preview-32.png'), size: 32, padding: 0, background: null });
  }
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 600, height: 600 }, deviceScaleFactor: 1 });
    for (const icon of icons) {
      const art = Math.round(icon.size * (1 - 2 * icon.padding));
      await page.setContent(`<!DOCTYPE html><html><body style="margin:0;background:transparent">
        <div id="icon" style="width:${icon.size}px;height:${icon.size}px;display:flex;align-items:center;justify-content:center;background:${icon.background || 'transparent'}">
          <img src="${picture}" width="${art}" height="${art}" alt="" style="display:block">
        </div></body></html>`);
      await page.locator('#icon img').evaluate(image => image.decode());
      const out = path.isAbsolute(icon.file) ? icon.file : path.join(ROOT, icon.file);
      await page.locator('#icon').screenshot({ path: out, omitBackground: !icon.background, animations: 'disabled' });
      console.log(`${path.relative(process.cwd(), out)} ${icon.size}x${icon.size}`);
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exit(1); });
