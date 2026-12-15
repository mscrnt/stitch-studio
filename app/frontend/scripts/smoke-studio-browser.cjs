// Drives a running Stitch Studio through the everyday flow in a real browser.
// Normally started by scripts/smoke_compose.py, which owns the disposable server.
//   node scripts/smoke-studio-browser.cjs <before|after> <base url> <pdf fixture> <output dir>
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const [phase, base, fixture, output] = process.argv.slice(2);
const account = { name: 'smoke-owner', password: 'disposable-smoke-password' };
const title = 'Smoke granny square';
const stateFile = path.join(output, 'session.json');
const sha256 = data => createHash('sha256').update(data).digest('hex');
const shot = (page, name) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' });

async function openPage(browser, { mobile = false, signedIn = false } = {}) {
  const context = await browser.newContext({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 },
    isMobile: mobile, hasTouch: mobile,
    storageState: signedIn ? stateFile : undefined,
  });
  const page = await context.newPage();
  page.problems = [];
  page.on('pageerror', error => page.problems.push(error.message));
  page.on('request', request => {
    const url = request.url();
    if (/^https?:/.test(url) && !url.startsWith(base)) page.problems.push(`external request: ${url}`);
  });
  return page;
}

async function openPattern(page) {
  await page.goto(base);
  // The app may resume straight into the pattern; otherwise open it from the library.
  const card = page.locator('.recipe-card', { hasText: title });
  const viewer = page.locator('.pdf-page-block canvas').first();
  await card.or(viewer).first().waitFor();
  if (await card.count()) await card.click();
  await viewer.waitFor();
}

async function rendered(page) {
  // The page canvas must contain real ink, not just exist.
  await page.waitForFunction(() => {
    const canvas = document.querySelector('.pdf-page-block .iac-canvas');
    if (!canvas?.width) return false;
    const { data } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 200 && data[i] + data[i + 1] + data[i + 2] < 240) dark += 1;
    return dark > 300;
  });
}

async function openCounter(page, mobile) {
  await page.locator(mobile ? '.mobile-nav-recipe-split-btn--tools' : '.viewer-action-btn[title="Crochet Tools"], .viewer-action-btn[aria-label="Crochet Tools"]').first().click();
  await page.locator('.kt-panel--open .kt-counter-center').waitFor();
}

const counter = async page => parseInt(await page.locator('.kt-panel--open .kt-counter-center').innerText(), 10);

async function noOverflow(page, label) {
  const { width, content } = await page.evaluate(() => ({ width: innerWidth, content: document.documentElement.scrollWidth }));
  assert(content <= width, `${label}: horizontal overflow ${content} > ${width}`);
}

async function originalHash(page, id) {
  const response = await page.request.get(`${base}/api/recipes/${id}/pdf`);
  assert.equal(response.status(), 200);
  return sha256(await response.body());
}

async function before(browser) {
  const page = await openPage(browser);
  await page.goto(base);
  await page.locator('#setup-username').fill(account.name);
  await page.locator('#setup-password').fill(account.password);
  await page.locator('#setup-confirm').fill(account.password);
  await page.waitForTimeout(600); // entrance animation
  await shot(page, 'desktop-1-first-owner-setup');
  assert.equal(await page.title(), 'Stitch Studio');
  await page.locator('.login-btn').click();

  await page.locator('.desktop-nav-item', { hasText: 'Patterns' }).click();
  await page.locator('button:visible', { hasText: 'Add Pattern' }).first().click();
  await page.locator('input[type=file][accept]').first().setInputFiles({
    name: `${title}.pdf`, mimeType: 'application/pdf', buffer: fs.readFileSync(fixture),
  });
  await page.locator('.iw-btn-primary', { hasText: 'Start import' }).click();
  await page.locator('.iw-btn-primary', { hasText: 'Save' }).click();
  await page.locator('.iw-btn-primary', { hasText: 'Close' }).or(page.getByRole('button', { name: 'Close', exact: true })).first().click();
  await page.locator('.recipe-card', { hasText: title }).waitFor();
  await shot(page, 'desktop-2-library');

  await openPattern(page);
  await rendered(page);
  await page.locator('.ps-btn--start:visible').click();
  await page.locator('.yp-btn-skip').click();
  await page.locator('.ps-btn--start:visible').waitFor({ state: 'detached' });

  await openCounter(page, false);
  assert.equal(await counter(page), 0);
  const saved = page.waitForResponse(r => r.url().endsWith('/knitting-tools') && r.request().method() === 'PUT' && r.ok());
  for (let i = 0; i < 3; i += 1) await page.locator('.kt-panel--open button[aria-label="Increase"]').click();
  assert.equal(await counter(page), 3);
  await saved;
  await page.waitForTimeout(1500); // let the debounced autosave send the last change
  await shot(page, 'desktop-3-pattern-project-counter');

  await page.reload();
  await openPattern(page);
  await openCounter(page, false);
  await page.waitForFunction(() => /^3\b/.test(document.querySelector('.kt-panel--open .kt-counter-center').innerText));
  await noOverflow(page, 'desktop viewer');

  const { recipes } = await (await page.request.get(`${base}/api/recipes`)).json();
  assert.equal(recipes.length, 1);
  assert.equal(await originalHash(page, recipes[0].id), sha256(fs.readFileSync(fixture)), 'original PDF bytes');
  await page.context().storageState({ path: stateFile });
  fs.writeFileSync(path.join(output, 'pattern-id.txt'), recipes[0].id);
  assert.deepEqual(page.problems, []);
  return { counter: 3, pattern: recipes[0].id, sha256: sha256(fs.readFileSync(fixture)) };
}

async function after(browser) {
  const id = fs.readFileSync(path.join(output, 'pattern-id.txt'), 'utf8');
  const anonymous = await openPage(browser);
  const denied = {};
  for (const url of ['/api/recipes', `/api/recipes/${id}`, `/api/recipes/${id}/pdf`, `/api/recipes/${id}/thumbnail`,
    `/api/recipes/${id}/pdf-pages/page-0001.jpg`, '/api/export']) {
    denied[url.replace(id, ':id')] = (await anonymous.request.get(base + url)).status();
  }
  assert(Object.values(denied).every(status => status === 401), JSON.stringify(denied));

  // The session itself survived the restart; no new sign-in is needed.
  const page = await openPage(browser, { mobile: true, signedIn: true });
  await page.goto(base);
  await openPattern(page);
  await rendered(page);
  await page.waitForTimeout(800);
  await noOverflow(page, 'mobile viewer');
  await shot(page, 'mobile-1-pattern');
  await openCounter(page, true);
  await page.waitForFunction(() => /^3\b/.test(document.querySelector('.kt-panel--open .kt-counter-center').innerText));
  await page.waitForTimeout(500);
  await noOverflow(page, 'mobile counter');
  await shot(page, 'mobile-2-counter-after-restart');
  assert.equal(await originalHash(page, id), sha256(fs.readFileSync(fixture)), 'original PDF bytes after restart');
  const recipe = await (await page.request.get(`${base}/api/recipes/${id}`)).json();
  assert.equal(recipe.project_status, 'active');

  await page.locator('.kt-panel--open .kt-close').click();
  await page.locator('.mobile-nav-back').click();
  await page.locator('.mobile-nav-item-main', { hasText: 'Home' }).click();
  await page.locator('.home-page', { hasText: title }).waitFor();
  await page.waitForTimeout(800);
  await noOverflow(page, 'mobile home');
  await shot(page, 'mobile-3-home');

  const desktop = await openPage(browser, { signedIn: true });
  await desktop.goto(base);
  await desktop.locator('.home-page', { hasText: title }).waitFor();
  await desktop.waitForTimeout(800);
  await shot(desktop, 'desktop-4-home-after-restart');
  await desktop.locator('.desktop-nav-item', { hasText: 'Settings' }).click();
  const settings = await desktop.locator('.settings-page').innerText();
  assert(!/\bAI\b|GitHub/.test(settings), 'AI and upstream release settings stay hidden');

  // Sign out through the UI, then back in with the same account.
  await desktop.locator('.settings-page button:visible', { hasText: 'Account' }).first().click();
  await desktop.locator('.btn-logout:visible').click();
  await desktop.locator('.login-page').waitFor();
  await desktop.locator('.login-page #username').fill(account.name);
  await desktop.locator('.login-page #password').fill(account.password);
  await desktop.waitForTimeout(600);
  await shot(desktop, 'desktop-5-sign-in');
  await desktop.locator('.login-btn').click();
  await desktop.locator('.home-page, .settings-page, .library').first().waitFor();
  assert.deepEqual([...page.problems, ...desktop.problems], []);
  return { counter: 3, project: recipe.project_status, denied };
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    console.log(JSON.stringify({ phase, ...(await (phase === 'before' ? before : after)(browser)) }));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
