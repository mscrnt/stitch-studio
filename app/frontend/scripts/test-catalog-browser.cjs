// The shared product catalog in a real browser: lookups by barcode, private suggestions and corrections, review, imports,
// six languages on a phone, and the same catalog in a recreated container and in a restored library. Invented products only.
// Started by scripts/smoke_compose.py --suite catalog, which owns the disposable servers. "earlier" makes the accounts and a
// lot with a barcode (on the older image when it upgrades), "before" does the work, "after" runs in a recreated container
// and takes a backup, and "restored" runs in an empty volume that got that backup. Every page goes through a proxy that
// can lose an answer after the server acted on it. No camera is used: numbers are typed.
//   node scripts/test-catalog-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'catalog-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const cara = { username: 'cara', password: 'disposable-cara-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const steps = [], problems = [], heard = new Map();
const facts = phase === 'earlier' ? { secrets: [] } : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
let base = '';

/** Twelve invented digits and their check digit. 200-299 are numbers that a shop makes for itself: never a real product. */
const ean13 = body => body + (10 - [...body].reduce((sum, digit, place) => sum + Number(digit) * (place % 2 ? 3 : 1), 0) % 10) % 10;
const OWN = ean13('200000108001'), HELD = ean13('200000108002'), DECLINED = ean13('200000108003'), WITHDRAWN = ean13('200000108004');
const LATER = ean13('200000108005'), IMPORTED = ean13('200000108006'), TWICE = ean13('200000108007'), WAITING = ean13('200000108008');
const ZEROS = ean13('000000012345');
const DOUBLE = '00000055';   // valid as EAN-8 and as UPC-E: the person chooses
// What only Ana's stash and the people who review may know.
const PLACE = 'pantry shelf invented-private', DYE_LOT = 'A17-invented-private', FEEDBACK = 'invented reviewer feedback: the label is missing';
const ALLOWED = ['kind', 'name', 'brand', 'line', 'colour', 'product_code', 'category', 'fibre', 'weight_class', 'hook_type',
  'package_weight_g', 'package_length_m', 'hook_size_mm', 'gauge_stitches_10cm', 'gauge_rows_10cm', 'image_url'];
const STOCK = ['inventory_items', 'stock_balances', 'stock_operations', 'stock_movements', 'stock_reservations'];

const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });
const database = (statement, ...values) => query(container, statement, ...values);
const id = () => crypto.randomUUID();
/** Every row of the stock tables: what looking up, suggesting, reviewing and importing must leave as it was. */
const stock = () => JSON.stringify(STOCK.map(name => database(`SELECT * FROM ${name} ORDER BY rowid`)));

async function step(name, work) {
  const started = Date.now();
  let result, timer;
  console.error(`step: ${name}`);
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { result = await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started, ...result });
}
async function poll(check, what, seconds = 15) {
  let problem = '';
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) {
    try { const found = await check(); if (found) return found; } catch (error) { problem = ` (${error.message})`; }
  }
  return assert.fail(`waited in vain: ${what}${problem}`);
}

// ── Browser helpers ────────────────────────────────────────────────────────

function watch(page) {
  page.setDefaultTimeout(12_000);
  heard.set(page, []);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('console', message => { if (message.type() === 'error' && message.text().startsWith('App crashed:')) problems.push(message.text()); });
  page.on('request', request => { const url = request.url(); if (/^https?:/.test(url) && ![base, target].some(own => url.startsWith(own))) problems.push(`external request: ${url}`); });
  page.on('response', answer => {
    const url = answer.url().slice(base.length);
    if (!url.startsWith('/api/') || !/json|text/.test(answer.headers()['content-type'] ?? '')) return;
    heard.get(page)?.push(answer.text().then(text => ({ url, text }), () => ({ url, text: '' })));
  });
}
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  const page = await context.newPage();
  watch(page);
  await page.goto(base);
  if (who) await signIn(page, who);
  return page;
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `catalog-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data, more = {}) => page.request.fetch(target + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()), ...more });
async function api(page, method, url, data, more) {
  const answer = await send(page, method, url, data, more);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status, code, data) {
  const answer = await send(page, method, url, data);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
  if (code) assert.equal((await answer.json()).detail.code, code, `${method} ${url}`);
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
const look = (page, barcode, type = '') => api(page, 'GET', `/api/inventory/barcode?barcode=${barcode}&type=${type}`);
const mine = async page => (await api(page, 'GET', '/api/catalog/submissions')).submissions;
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title]')].map(item => [item.value, item.getAttribute('aria-label'), item.title].join(' ')).join('\n')}`);
/** Neither on the screen nor in any answer that this window got since it was last asked. */
async function nothingOf(page, words, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
async function measured(page, label) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const missing = (await page.locator('body').innerText()).match(/\b(?:catalog|scan|found)[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' }); }
async function show(page, me, view) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
}
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => dialog(page).locator('footer button[type=submit]');
const close = async page => { const count = await page.locator('.project-dialog[role=dialog]').count(); await page.keyboard.press('Escape'); await poll(async () => (await page.locator('.project-dialog[role=dialog]').count()) < count, 'the dialog closes'); };
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });

/** The stash, as its own page; then the number typed into the scan dialog, in any language. */
async function scan(page, me, digits, choice) {
  await show(page, me, 'inventory');
  await page.locator('.projects-head .lot-actions button').first().click();
  const box = dialog(page);
  await box.locator('input[inputmode=numeric]').fill(digits);
  await box.locator('footer button[type=submit]').click();
  if (choice) await box.locator('.project-question button', { hasText: choice }).click();
  await page.locator('.project-dialog [data-catalog]').waitFor();
  return dialog(page);
}
async function settings(page, ready = '[data-catalog-admin]') {
  await page.reload();   // each tab reads again when it is opened
  await page.locator('.app-shell').waitFor();
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator('.settings-mobile-row:has(svg.lucide-scan-barcode)').click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator('.settings-nav-btn:has(svg.lucide-scan-barcode)').click();
  }
  await page.locator(ready).waitFor();
}
const catalogTab = (page, index) => page.locator('[data-catalog-admin] [role=tab]').nth(index).click();
/** The suggestion that waits under this name, as an administrator opens it from the queue. */
async function review(page, name) {
  await settings(page);
  await catalogTab(page, 0);
  await page.locator('[data-catalog-queue] [data-reviewed=pending] .publish-open', { hasText: new RegExp(`^${name}$`) }).click();
  const box = dialog(page);
  await box.locator('.catalog-compare').waitFor();
  return box;
}
const suggestion = (page, body) => api(page, 'POST', '/api/catalog/submissions', { op_id: id(), kind: 'new', barcode_type: '', confirm: true, ...body });
async function decide(page, submission, action = 'approve', feedback = '') {
  const seen = await api(page, 'GET', `/api/admin/catalog/submissions/${submission}`);
  return api(page, 'POST', `/api/admin/catalog/submissions/${submission}/decision`, { op_id: id(), version: seen.version, round: seen.round,
    expect_revision: seen.current_revision ?? 0, action, feedback });
}
const yarn = more => ({ kind: 'yarn', name: 'Okapi Merino', brand: 'Invented Mill', colour: 'Teal', weight_class: '4', package_weight_g: '50', package_length_m: '100', ...more });
const entryOf = async (page, barcode) => (await look(page, barcode)).references[0];
const csv = rows => Buffer.from(`﻿${['Barcode,Name,Brand,Weight (oz),Length', ...rows].join('\r\n')}\r\n`, 'utf8');
async function upload(page, name, data) {
  const answer = await page.request.post(`${target}/api/admin/catalog/imports`, { headers: await token(page.context()),
    multipart: { op_id: id(), file: { name, mimeType: 'text/csv', buffer: data } } });
  assert(answer.ok(), await answer.text());
  return answer.json();
}
const blob = sha => `revisions/blobs/${sha.slice(0, 2)}/${sha}`;
const stored = file => { try { execFileSync('docker', ['exec', container, 'test', '-f', `/data/${file}`]); return true; } catch { return false; } };

// ── The accounts, on the version before when it upgrades ───────────────────

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner, three members and a lot of Ana with a barcode', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben, cara]) await addMember(admin, target, who);
    const page = await open(browser, ana);
    facts.lot = (await api(page, 'POST', '/api/inventory', { type: 'yarn', unit: 'skein', name: 'Okapi Merino', brand: 'Invented Mill', colour: 'Teal',
      dye_lot: DYE_LOT, location: PLACE, skein_weight: '50', skein_length: '100', quantity: '3', barcode: OWN, operation_id: id() })).id;
    await page.context().close();
  });
  facts.secrets.push(PLACE, DYE_LOT, FEEDBACK);
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const admin = await open(browser, owner), page = await open(browser, ana), other = await open(browser, ben), third = await open(browser, cara);
  facts.users = { ana: await myId(page), ben: await myId(other), cara: await myId(third), owner: await myId(admin) };
  let books = '';

  await step('a new or upgraded library starts with an empty catalog; guests get nothing and members no administration', async () => {
    assert.deepEqual(database('SELECT (SELECT COUNT(*) FROM catalog_entries), (SELECT COUNT(*) FROM catalog_submissions), (SELECT COUNT(*) FROM catalog_imports)')[0], [0, 0, 0]);
    const guest = await browser.newContext();
    for (const url of ['/api/catalog/submissions', `/api/inventory/barcode?barcode=${OWN}`, '/api/catalog/entries/abcdefgh12345678', '/api/admin/catalog/submissions',
      '/api/admin/catalog/imports', '/api/admin/catalog/entries']) assert.equal((await guest.request.get(target + url)).status(), 401, url);
    assert.equal((await guest.request.post(`${target}/api/catalog/submissions`, { data: {} })).status(), 401);
    await guest.close();
    for (const url of ['/api/admin/catalog/submissions', '/api/admin/catalog/imports', '/api/admin/catalog/entries']) await refused(page, 'GET', url, 403, 'admin_required');
    await refused(page, 'POST', '/api/admin/catalog/submissions/abcdefgh12345678/decision', 403, 'admin_required', {});
    const found = await look(page, OWN);
    assert.deepEqual([found.matches.map(lot => lot.id), found.references, found.mine], [[facts.lot], [], []], 'her own lot, and nothing made up from it');
    assert.deepEqual((await look(admin, OWN)).matches, [], 'nobody else sees her lot');
    books = stock();
  });

  await step('Ana finds her own lot first and suggests the product with exactly the details she sees', async () => {
    const found = await scan(page, facts.users.ana, OWN);
    await found.locator(`[data-found="${facts.lot}"]`).waitFor();
    assert(await found.evaluate(box => Boolean(box.querySelector('[data-found]').compareDocumentPosition(box.querySelector('[data-catalog]')) & Node.DOCUMENT_POSITION_FOLLOWING)), 'her lot comes first');
    await found.locator('[data-suggest]').click();
    const form = dialog(page);
    await form.locator('[data-review-notice]').waitFor();
    assert.equal(await form.locator('[data-fact=name]').inputValue(), '', 'nothing is copied before she asks');
    await form.locator('[data-copy-lot]').click();
    assert.equal(await form.locator('[data-fact=name]').inputValue(), 'Okapi Merino');
    assert(await submit(page).isDisabled(), 'not without her confirmation');
    await form.locator('[data-confirm]').check();
    await measured(page, 'suggest desktop');
    await shot(page, 'desktop-suggest');
    const from = proxy.log.length;
    await submit(page).click();
    await found.locator('[data-waiting]').waitFor();
    await found.locator('.status-success').waitFor();
    const sent = proxy.log.slice(from).filter(item => item.method === 'POST' && item.url === '/api/catalog/submissions');
    assert.equal(sent.length, 1);
    const body = JSON.parse(sent[0].body);
    assert.deepEqual(Object.keys(body).filter(key => !['op_id', 'kind', 'barcode', 'barcode_type', 'fields', 'confirm'].includes(key)), []);
    assert.deepEqual(Object.keys(body.fields).filter(key => !ALLOWED.includes(key)), [], 'only the facts of the catalog');
    assert(![PLACE, DYE_LOT, facts.lot].some(word => sent[0].body.includes(word)), 'nothing private of her lot');
    assert.equal(stock(), books, 'suggesting changed no stock');
    facts.first = (await mine(page))[0].id;
  });

  await step('what waits is invisible to everybody else, everywhere; administrators see no author', async () => {
    for (const who of [other, third]) {
      const found = await look(who, OWN);
      assert.deepEqual([found.matches, found.references, found.mine], [[], [], []]);
      assert.deepEqual(await mine(who), []);
      await refused(who, 'PUT', `/api/catalog/submissions/${facts.first}`, 404, '', { op_id: id(), version: 1, barcode: OWN, barcode_type: '', fields: yarn(), confirm: true });
    }
    const found = await scan(other, facts.users.ben, OWN);
    await found.locator('[data-suggest]').waitFor();
    assert.equal(await found.locator('[data-waiting], [data-reference], [data-found]').count(), 0);
    await nothingOf(other, ['Okapi', PLACE, DYE_LOT], 'ben');
    await close(other);
    const queue = JSON.stringify(await api(admin, 'GET', '/api/admin/catalog/submissions'));
    assert(queue.includes('Okapi Merino') && !queue.includes(facts.users.ana) && !queue.includes('"ana"'), 'the queue names no author');
  });

  await step('the administrator approves once, although the answer gets lost', async () => {
    const box = await review(admin, 'Okapi Merino');
    await measured(admin, 'review desktop');
    const lost = proxy.lose(item => item.method === 'POST' && item.url.endsWith('/decision'), 9);   // a browser may repeat a request by itself
    await box.locator('[data-decide=approve]').click();
    await box.getByRole('alert').waitFor();
    assert.deepEqual(database('SELECT revision FROM catalog_entries'), [[1]], 'only the answer was lost');
    lost.times = 0;
    await box.locator('[data-decide=approve]').click();
    await box.locator('.project-badge', { hasText: 'Approved' }).waitFor();
    const decided = proxy.log.filter(item => item.url.endsWith('/decision'));
    assert(decided.length >= 2 && decided.at(-1).status === 200);
    assert.equal(new Set(decided.map(item => JSON.parse(item.body).op_id)).size, 1, 'the same request, sent again');
    assert.deepEqual(database('SELECT revision, state FROM catalog_entries'), [[1, 'active']], 'published once');
    facts.replay = { url: decided[0].url, body: JSON.parse(decided[0].body) };
    await close(admin);
    assert.equal(stock(), books);
  });

  await step('Ben gets the approved description, not Ana\'s lot, and saves his own lot from it', async () => {
    const found = await scan(other, facts.users.ben, OWN);
    const card = found.locator('[data-reference]');
    await card.filter({ hasText: 'Okapi Merino' }).waitFor();
    assert.equal(await found.locator('[data-found]').count(), 0);
    await nothingOf(other, [PLACE, DYE_LOT, facts.lot], 'ben looks up');
    await card.locator('[data-use-reference]').click();
    const form = dialog(other);
    assert.equal(await form.getByLabel('Item name').inputValue(), 'Okapi Merino');
    await form.getByText('From the catalog. Please check.').first().waitFor();
    await form.getByLabel(/^Colour/).fill('Deep teal');   // its name also has the hint that the catalog suggested it
    await form.getByLabel(/^How much is there now/).fill('2');
    await submit(other).click();
    facts.benLot = await poll(async () => database('SELECT id FROM inventory_items WHERE barcode=? AND id<>?', OWN, facts.lot)[0]?.[0], 'his lot');
    facts.benLotRow = database('SELECT name, colour, brand, barcode FROM inventory_items WHERE id=?', facts.benLot)[0];
    assert.deepEqual(facts.benLotRow, ['Okapi Merino', 'Deep teal', 'Invented Mill', OWN]);
    books = stock();   // his own lot: the one change of stock here, which he saved himself
  });

  await step('two corrections of one revision: one is approved, the other is out of date and looked at again', async () => {
    const found = await scan(other, facts.users.ben, OWN);
    await found.locator('[data-correct]').click();
    let form = dialog(other);
    await form.locator('[data-correcting="1"]').waitFor();
    await form.locator('[data-fact=colour]').fill('Lagoon');
    await form.locator('[data-changed="1"]').waitFor();
    await form.locator('[data-confirm]').check();
    await submit(other).click();
    await found.locator('[data-waiting]').waitFor();
    await close(other);
    const entry = await entryOf(third, OWN);
    const caras = (await suggestion(third, { kind: 'correction', barcode: OWN, entry_id: entry.entry_id, base_revision: 1, fields: yarn({ name: 'Okapi Merino Fine', brand: 'Invented Mill Co' }) })).submission;
    // The administrator looks at Ben's in one window while Cara's is approved in another.
    const box = await review(admin, 'Okapi Merino');
    await box.locator('[data-differs]').first().waitFor();
    await decide(admin, caras.id);
    await box.locator('[data-decide=approve]').click();
    await box.locator('[data-stale]').waitFor();
    assert(await box.locator('[data-decide=approve]').isDisabled(), 'an out-of-date correction cannot be approved');
    await close(admin);
    assert.deepEqual(database('SELECT revision FROM catalog_entries'), [[2]]);
    // Ben sees that it is out of date, and sends it again only after looking at revision 2.
    await show(other, facts.users.ben, 'inventory');
    await other.locator('[data-my-suggestions]').click();
    const list = dialog(other);
    const item = list.locator('[data-suggestion][data-state=pending]');
    await item.locator('[data-stale]').waitFor();
    await item.getByRole('button').first().click();
    form = dialog(other);
    await form.locator('[data-confirm]').check();
    await submit(other).click();
    await form.locator('[data-correcting="2"]').waitFor();
    assert.equal(await form.locator('[data-confirm]').isChecked(), false, 'he confirms again what he now sees');
    await form.locator('[data-confirm]').check();
    await submit(other).click();
    await poll(async () => (await list.locator('[data-stale]').count()) === 0, 'no longer out of date');
    await close(other);
    const waiting = (await mine(other)).find(entryItem => entryItem.state === 'pending');
    assert.deepEqual([waiting.round, waiting.base_revision], [2, 2]);
    await decide(admin, waiting.id);
    assert.deepEqual(database('SELECT revision FROM catalog_entries'), [[3]]);
    assert.deepEqual(database('SELECT name, colour, brand, barcode FROM inventory_items WHERE id=?', facts.benLot)[0], facts.benLotRow, 'a later revision changes no lot');
    assert.deepEqual(database('SELECT brand, colour FROM inventory_items WHERE id=?', facts.lot)[0], ['Invented Mill', 'Teal']);
    assert.equal(stock(), books);
  });

  await step('declined with feedback, deleted now, withdrawn: and sending a request again brings nothing back', async () => {
    const body = { op_id: id(), kind: 'new', barcode: DECLINED, barcode_type: '', confirm: true, fields: yarn({ name: 'Declined Alpaca' }) };
    const made = (await api(third, 'POST', '/api/catalog/submissions', body)).submission;
    await settings(admin);
    await catalogTab(admin, 0);
    await admin.locator('[data-catalog-queue] .publish-open', { hasText: 'Declined Alpaca' }).click();
    const box = dialog(admin);
    assert(await box.locator('[data-decide=reject]').isDisabled(), 'declining needs a reason');
    await box.locator('[data-feedback-field]').fill(FEEDBACK);
    await box.locator('[data-decide=reject]').click();
    await box.locator('.project-badge', { hasText: 'Declined' }).waitFor();
    await close(admin);
    await show(third, facts.users.cara, 'inventory');
    await third.locator('[data-my-suggestions]').click();
    const item = dialog(third).locator(`[data-suggestion="${made.id}"]`);
    await item.locator('[data-feedback]', { hasText: FEEDBACK }).waitFor();
    await item.locator('[data-forget]').click();
    await item.getByText('Details deleted').waitFor();
    await close(third);
    await refused(third, 'POST', '/api/catalog/submissions', 409, 'catalog_submission_purged', body);
    assert.equal(database('SELECT COUNT(*) FROM catalog_rounds WHERE submission_id=? AND fields_json IS NOT NULL', made.id)[0][0], 0);
    // Ana withdraws one of hers.
    const gone = (await suggestion(page, { barcode: WITHDRAWN, fields: yarn({ name: 'Withdrawn Silk' }) })).submission;
    await show(page, facts.users.ana, 'inventory');
    await page.locator('[data-my-suggestions]').click();
    await dialog(page).locator(`[data-suggestion="${gone.id}"] [data-withdraw]`).click();
    await dialog(page).locator(`[data-suggestion="${gone.id}"][data-state=withdrawn]`).waitFor();
    await close(page);
    facts.withdrawn = gone.id;
    assert.equal(stock(), books);
  });

  await step('somebody else signs in at the same browser while a suggestion is on its way: nothing is suggested', async () => {
    const context = await browser.newContext({ viewport: SIZES.desktop, reducedMotion: 'reduce' });
    const window = await context.newPage();
    watch(window);
    await window.goto(base);
    await signIn(window, ben);
    const found = await scan(window, facts.users.ben, HELD);
    await found.locator('[data-suggest]').click();
    const form = dialog(window);
    await form.locator('[data-fact=name]').fill('Held Mohair');
    await form.locator('[data-confirm]').check();
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await window.route('**/api/catalog/submissions', async route => { await held; await route.continue(); });
    await submit(window).click();
    const tab = await context.newPage();
    watch(tab);
    await tab.goto(base);
    await tab.locator('.app-shell').waitFor();
    await tab.evaluate(async () => {
      const csrf = document.cookie.split('; ').find(item => item.startsWith('knitting_csrf='))?.slice(14);
      await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': decodeURIComponent(csrf ?? ''), 'Content-Type': 'application/json' }, body: '{}' });
    });
    assert.equal((await context.request.post(`${base}/api/auth/login`, { data: { username: cara.username, password: cara.password } })).status(), 200);
    heard.get(tab).length = 0;
    release();
    await tab.reload();
    await tab.locator('.app-shell').waitFor();
    await poll(async () => !(await text(window)).includes('Held Mohair'), 'the first window lets go of what ben typed');
    assert.equal(database('SELECT COUNT(*) FROM catalog_submissions WHERE number=?', HELD)[0][0], 0, 'nothing was suggested for ben or cara');
    await nothingOf(tab, ['Held Mohair'], 'cara after ben');
    await context.close();
  });

  await step('an import: mapping and units chosen, every row checked, problems left out, a stale preview refused, a lost answer counted once', async () => {
    const rows = [`${OWN},Okapi Merino Classic,Invented Mill,1.7637,100`, `${IMPORTED},"Quoted ""Fjord"" wool",Invented Mill,2,50`, `${ZEROS},Zero start,Mill,,`,
      `${TWICE},First,Mill,,`, `${TWICE},Second,Mill,,`, `${DOUBLE},Two readings,Mill,,`, 'not-a-barcode,Broken,Mill,,', `${WAITING},Short row`];
    await settings(admin);
    await catalogTab(admin, 2);
    const downloading=admin.waitForEvent('download');await admin.locator('[data-catalog-template]').click();
    const template=await downloading;const templateFile=path.join(output,'catalog-template.csv');await template.saveAs(templateFile);
    const templateText=fs.readFileSync(templateFile,'utf8');assert(templateText.includes('012345678905'));assert(templateText.includes('package_weight_g'));
    await admin.locator('[data-catalog-imports] [data-upload]').setInputFiles({ name: 'invented-products.csv', mimeType: 'text/csv', buffer: csv(rows) });
    const box = dialog(admin);
    await box.locator('[data-sample] td', { hasText: ZEROS }).waitFor();   // leading zeros stay
    for (const [field, column] of [['barcode', '0'], ['name', '1'], ['brand', '2'], ['package_weight_g', '3'], ['package_length_m', '4']]) await box.locator(`[data-map=${field}]`).selectOption(column);
    assert(await box.locator('[data-preview]').isDisabled(), 'nothing is guessed: the units first');
    await box.locator('[data-unit=package_weight_g]').selectOption('oz');
    await box.locator('[data-unit=package_length_m]').selectOption('m');
    await measured(admin, 'import mapping desktop');
    await box.locator('[data-preview]').click();
    await box.locator('[data-preview-rows]').waitFor();
    await admin.waitForFunction(()=>{
      const result=document.querySelector('.project-dialog [data-counts]');
      return result&&document.activeElement===result&&result.getBoundingClientRect().top<300;
    });
    const relations = async () => Object.fromEntries(await box.locator('[data-row]').evaluateAll(all => all.map(row => [row.dataset.row, row.dataset.relation])));
    assert.deepEqual(await relations(), { 1: 'differs', 2: 'new', 3: 'new', 4: 'duplicate', 5: 'duplicate', 6: 'invalid', 7: 'invalid', 8: 'invalid' });
    assert(await box.locator('[data-confirm-import]').isDisabled(), 'not with problems in it');
    await box.locator('[data-skip]').check();
    await box.locator('[data-replace="1"]').check();
    await measured(admin, 'import preview desktop');
    await shot(admin, 'desktop-import-preview');
    // Meanwhile a correction of the first row's product is approved: this preview may not overwrite it.
    const entry = await entryOf(other, OWN);
    await decide(admin, (await suggestion(other, { kind: 'correction', barcode: OWN, entry_id: entry.entry_id, base_revision: entry.revision, fields: yarn({ colour: 'Petrol', brand: 'Invented Mill Co' }) })).submission.id);
    await box.locator('[data-confirm-import]').click();
    await box.getByRole('alert').waitFor();
    assert.deepEqual(database('SELECT revision FROM catalog_entries WHERE number=?', OWN), [[4]], 'the newer correction stays');
    // A new preview clears what was ticked for the old one: tick again once it is there.
    await Promise.all([admin.waitForResponse(answer => answer.url().endsWith('/preview') && answer.request().method() === 'POST'), box.locator('[data-preview]').click()]);
    await poll(async () => !(await box.locator('[data-replace="1"]').isChecked()), 'the new preview');
    await box.locator('[data-replace="1"]').check();
    await box.locator('[data-skip]').check();
    const lost = proxy.lose(item => item.method === 'POST' && item.url.endsWith('/confirm'), 9);
    await box.locator('[data-confirm-import]').click();
    await box.getByRole('alert').waitFor();
    assert.deepEqual(database("SELECT COUNT(*) FROM catalog_revisions WHERE origin='import'"), [[3]], 'only the answer was lost');
    lost.times = 0;
    await box.locator('[data-confirm-import]').click();
    await box.locator('[data-outcomes]').waitFor();
    const confirmed = proxy.log.filter(item => item.url.endsWith('/confirm'));
    assert.equal(new Set(confirmed.slice(1).map(item => JSON.parse(item.body).op_id)).size, 1, 'the same request again');
    assert.deepEqual(database("SELECT COUNT(*) FROM catalog_revisions WHERE origin='import'"), [[3]], 'published once: one replaced, two new');
    assert.deepEqual(database('SELECT revision FROM catalog_entries WHERE number=?', OWN), [[5]]);
    await close(admin);
    assert.equal((await look(other, ZEROS)).references[0].name, 'Zero start');
    assert.equal((await look(other, IMPORTED)).references[0].package_weight_g, '56.699', '2 oz in grams, to a thousandth');
    assert.deepEqual(database('SELECT name, colour, brand, barcode FROM inventory_items WHERE id=?', facts.benLot)[0], facts.benLotRow);
    assert.equal(stock(), books, 'an import changes no stock');
  });

  await step('a long file: every row can be looked at, a change after the first page is chosen, and only the preview on screen is confirmed', async () => {
    const LONG = ean13('200000108011');
    await decide(admin, (await suggestion(other, { barcode: LONG, fields: yarn({ name: 'Okapi Long Original' }) })).submission.id);
    const rows = Array.from({ length: 240 }, (_, index) => (index === 230 ? `${LONG},Okapi Long Corrected,Invented Mill,3.5,100`
      : `${ean13(`2000011${String(index + 1).padStart(5, '0')}`)},${index===0?'Invented long product description '.repeat(5):`Invented row ${index + 1}`},Invented Mill,1,100`));
    // The import as the dialog first reads it is answered only after two previews: by then it is old, and must not be shown.
    const isDetail = url => /\/api\/admin\/catalog\/imports\/[^/]+$/.test(url.pathname);
    let release, asked;
    const released = new Promise(resolve => { release = resolve; }), reached = new Promise(resolve => { asked = resolve; });
    // Routes that stay until the end of the step, each holding one answer: when a page has no route left, Playwright lets
    // a held request go by itself.
    let detailHeld = false, previewHeld = false;
    const holdDetail = async route => {
      if (detailHeld || route.request().method() !== 'GET') { await route.fallback(); return; }
      detailHeld = true;
      const old = await route.fetch();   // read now, before any preview
      asked();
      await released;
      await route.fulfill({ response: old });
    };
    await admin.route(isDetail, holdDetail);
    await settings(admin);
    await catalogTab(admin, 2);
    await admin.locator('[data-catalog-imports] [data-upload]').setInputFiles({ name: 'invented-long.csv', mimeType: 'text/csv', buffer: csv(rows) });
    const box = dialog(admin);
    await reached;
    await box.locator('[data-map=brand]').selectOption(''); // this case adds that recognised column only after its first preview
    for (const [field, column] of [['barcode', '0'], ['name', '1'], ['package_weight_g', '3']]) await box.locator(`[data-map=${field}]`).selectOption(column);
    await box.locator('[data-unit=package_weight_g]').selectOption('g');   // the wrong unit first
    const previewed = () => admin.waitForResponse(answer => answer.url().endsWith('/preview') && answer.request().method() === 'POST');
    const first = await (await Promise.all([previewed(), box.locator('[data-preview]').click()]))[0].json();
    await box.locator('[data-confirm-import]:not([disabled])').waitFor();
    assert(await box.locator('[data-inspect="1"]').evaluate(button=>{
      const words=document.createRange();words.selectNodeContents(button);return words.getClientRects().length===1;
    }),'a long product name leaves room to read the Details control');
    // Any change after the preview: no confirming until a preview of exactly what is shown.
    await box.locator('[data-unit=package_weight_g]').selectOption('oz');
    await box.locator('[data-preview-again]').waitFor();
    assert(await box.locator('[data-confirm-import]').isDisabled(), 'not the preview of another unit');
    await box.locator('[data-unit=package_weight_g]').selectOption('g');
    await box.locator('[data-preview-again]').waitFor({ state: 'detached' });
    assert(await box.locator('[data-confirm-import]').isEnabled(), 'the configuration of the preview on screen again');
    await box.locator('[data-map=brand]').selectOption('2');
    await box.locator('[data-preview-again]').waitFor();
    assert(await box.locator('[data-confirm-import]').isDisabled(), 'not the preview of another mapping');
    await box.locator('[data-map=brand]').selectOption('');
    await box.locator('[data-unit=package_weight_g]').selectOption('oz');
    await box.locator('[data-preview-again]').waitFor();
    // The second preview is held too; meanwhile the first reading of the import arrives, late.
    let answerNow;
    const held = new Promise(resolve => { answerNow = resolve; });
    const isPreview = url => url.pathname.endsWith('/preview');
    const holdPreview = async route => {
      if (previewHeld) { await route.fallback(); return; }
      previewHeld = true;
      const later = await route.fetch();   // made now; its answer arrives after the late reading of the import
      await held;
      await route.fulfill({ response: later });
    };
    await admin.route(isPreview, holdPreview);
    await box.locator('[data-preview]').click();
    const late = admin.waitForResponse(answer => isDetail(new URL(answer.url())) && answer.request().method() === 'GET');
    release();
    await late;
    await sleep(300);
    assert(await box.locator('[data-preview-rows]').isVisible(), 'the late reading of the import, from before any preview, is not shown');
    const secondAnswer = previewed();
    answerNow();
    const second = await (await secondAnswer).json();
    assert.notEqual(second.preview_sha256, first.preview_sha256);
    await box.locator('[data-preview-again]').waitFor({ state: 'detached' });
    assert.equal(await box.locator('[data-unit=package_weight_g]').inputValue(), 'oz');
    await admin.unroute(isDetail, holdDetail);
    await admin.unroute(isPreview, holdPreview);
    assert.match(await box.locator('[data-rows-shown]').innerText(), /1\D+200\D+240/);
    // Row 231, on the second page: every fact as the catalog would keep it, beside the approved revision.
    await box.locator('[data-page-next]').click();
    await box.locator('[data-row="231"][data-relation=differs]').waitFor();
    assert.equal(await box.locator('[data-row]').count(), 40);
    await box.locator('[data-inspect="231"]').click();
    const inspected = box.locator('[data-inspected="231"]');
    await inspected.locator('.catalog-compare').waitFor();
    const seen = await inspected.innerText();
    assert(seen.includes('Okapi Long Original') && seen.includes('Okapi Long Corrected'), seen);
    assert.equal(await inspected.locator('tr[data-differs]', { hasText: '99.223' }).count(), 1, '3.5 oz, in grams, beside the 50 g approved now');
    await box.locator('[data-replace="231"]').check();
    await measured(admin, 'import long file desktop');
    await shot(admin, 'desktop-import-long-row');
    // What was chosen stays chosen, on any page.
    await box.locator('[data-page-previous]').click();
    await box.locator('[data-row="1"]').waitFor();
    await box.locator('[data-relation-filter]').selectOption('differs');
    await box.locator('[data-row="231"]').waitFor();
    assert.equal(await box.locator('[data-row]').count(), 1);
    assert(await box.locator('[data-replace="231"]').isChecked(), 'still chosen');
    const caption = await box.locator('[data-preview-rows] caption').innerText();
    const sent = admin.waitForRequest(request => request.url().endsWith('/confirm'));
    await box.locator('[data-confirm-import]').click();
    const body = JSON.parse((await sent).postData());
    assert.deepEqual([body.preview_sha256, body.replace, body.skip_problem_rows], [second.preview_sha256, [231], false], 'the preview on screen, and the row chosen');
    await box.locator('[data-outcomes]').waitFor();
    await poll(async () => (await box.locator('[data-preview-rows] caption').innerText()) !== caption, 'the outcome, labelled as such');
    await close(admin);
    assert.deepEqual(database('SELECT revision FROM catalog_entries WHERE number=?', LONG), [[2]]);
    assert.equal((await look(other, LONG)).references[0].package_weight_g, '99.223');
    assert.equal(stock(), books, 'an import changes no stock');
  });

  await step('archived products are no longer suggested, and come back', async () => {
    await settings(admin);
    await catalogTab(admin, 1);
    await admin.locator('[data-catalog-products] input[type=search]').fill(IMPORTED);
    await admin.locator('[data-catalog-products] .publish-open').first().click();
    const box = dialog(admin);
    await box.locator('[data-revision="1"]', { hasText: 'row 2' }).waitFor();
    await box.locator('[data-offer=active]').click();
    await box.locator('[data-offer=archived]').waitFor();
    assert.deepEqual((await look(page, IMPORTED)).references, []);
    await box.locator('[data-offer=archived]').click();
    await box.locator('[data-offer=active]').waitFor();
    assert.equal((await look(page, IMPORTED)).references.length, 1);
    await close(admin);
  });

  await step('a preview expires after a day and its file goes; a closed suggestion\'s details go after 90 days', async () => {
    const made = await upload(admin, 'expires.csv', csv([`${LATER},Later Lace,Mill,,`]));
    const sha = database('SELECT upload_sha256 FROM catalog_imports WHERE id=?', made.id)[0][0];
    assert(stored(blob(sha)));
    database("UPDATE catalog_imports SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", made.id);
    assert.equal((await api(admin, 'GET', `/api/admin/catalog/imports/${made.id}`)).state, 'expired');
    assert(!stored(blob(sha)), 'the uploaded file is deleted');
    database("UPDATE catalog_submissions SET purge_after='2000-01-01T00:00:00+00:00' WHERE id=?", facts.withdrawn);
    const gone = (await mine(page)).find(item => item.id === facts.withdrawn);
    assert.deepEqual([gone.purged, gone.name, gone.fields ?? null], [true, '', null]);
    assert.equal(database('SELECT COUNT(*) FROM catalog_rounds WHERE submission_id=? AND fields_json IS NOT NULL', facts.withdrawn)[0][0], 0);
  });

  await step('a deleted account takes its unpublished suggestions along; what was approved stays, with no author', async () => {
    const waiting = (await suggestion(third, { barcode: WAITING, fields: yarn({ name: 'Cara Waiting Wool' }) })).submission;
    await api(admin, 'PUT', `/api/admin/users/${facts.users.cara}`, { active: false });
    await api(admin, 'DELETE', `/api/admin/users/${facts.users.cara}`);
    assert.deepEqual(database('SELECT COUNT(*) FROM catalog_submissions WHERE user_id=?', facts.users.cara), [[0]]);
    assert.deepEqual(database('SELECT state, purged_at IS NOT NULL FROM catalog_submissions WHERE id=?', waiting.id), [['withdrawn', 1]]);
    assert.deepEqual(database('SELECT COUNT(*) FROM catalog_rounds WHERE submission_id=? AND fields_json IS NOT NULL', waiting.id), [[0]]);
    const history = await api(admin, 'GET', `/api/admin/catalog/entries/${(await entryOf(page, OWN)).entry_id}`);
    assert.deepEqual(history.revisions.map(item => item.revision).sort(), [1, 2, 3, 4, 5], 'Cara\'s approved revision 2 stays');
    assert(!JSON.stringify(history).includes(facts.users.cara));
  });

  await step('Ana takes her own suggestions along, and nothing of anybody else', async () => {
    const file = await page.request.get(`${target}/api/catalog/submissions/export`);
    assert.equal(file.status(), 200);
    assert.match(file.headers()['cache-control'], /no-store/);
    const data = await file.json();
    assert.deepEqual(data.suggestions.map(item => item.id).sort(), (await mine(page)).map(item => item.id).sort());
    assert(!JSON.stringify(data).includes('Lagoon') && !JSON.stringify(data).includes(FEEDBACK));
    await show(page, facts.users.ana, 'inventory');
    await page.locator('[data-my-suggestions]').click();
    assert.equal(await dialog(page).locator('[data-export]').getAttribute('href'), '/api/catalog/submissions/export');
    await close(page);
  });

  await step('six languages on a phone and on a narrow phone, light and dark', async () => {
    const phone = await open(browser, ben, 'phone'), narrow = await open(browser, ben, 'narrow');
    for (const [index, language] of LANGUAGES.entries()) {
      const who = index % 2 ? narrow : phone, theme = index % 3 ? 'light' : 'dark', label = `${language} ${theme} ${index % 2 ? 320 : 390}`;
      await looks(who, language, theme);
      const found = await scan(who, facts.users.ben, OWN);
      await found.locator('[data-reference]').waitFor();
      await measured(who, `${label} found`);
      await shot(who, `${label.replace(/ /g, '-')}-found`);
      await found.locator('[data-correct]').click();
      await dialog(who).locator('[data-review-notice]').waitFor();
      await measured(who, `${label} correction`);
      await close(who);
      await close(who);
      await who.locator('[data-my-suggestions]').click();
      await dialog(who).locator('[data-suggestion]').first().waitFor();
      await measured(who, `${label} my suggestions`);
      await close(who);
    }
    await looks(phone, 'en');
    // The administrator's pages on a narrow phone, in two languages.
    const desk = await open(browser, owner, 'narrow');
    for (const [language, theme] of [['de', 'dark'], ['hu', 'light']]) {
      await looks(desk, language, theme);
      await desk.reload();
      await settings(desk);
      await catalogTab(desk, 0);
      await desk.locator('[data-catalog-queue]').waitFor();
      await measured(desk, `${language} review narrow`);
      await catalogTab(desk, 2);
      await desk.locator('[data-catalog-imports] [data-import][data-state=confirmed] .publish-open').first().click();
      await dialog(desk).locator('[data-row="2"]').waitFor();   // opened later, it still shows every row and what was done with it
      await measured(desk, `${language} import narrow`);
      await shot(desk, `narrow-${language}-import`);
      await close(desk);
    }
    await looks(desk, 'en');
    for (const who of [phone, narrow, desk]) await who.context().close();
  });

  await step('nothing private reached a page of anybody else', async () => {
    await nothingOf(admin, [PLACE, DYE_LOT], 'owner');
    await nothingOf(other, [PLACE, DYE_LOT, FEEDBACK], 'ben');
    assert.equal(stock(), books);
  });
  facts.state = await state(admin, page, other);
}

// ── After the container was recreated, and again after a restore ───────────

/** What the catalog, Ana's suggestions and Ben's lot are, as their own pages read them. */
async function state(admin, page, other) {
  const entries = (await api(admin, 'GET', '/api/admin/catalog/entries')).entries.map(item => [item.fields.barcode, item.revision, item.state, item.fields.name]).sort();
  const suggestions = (await mine(page)).map(item => [item.id, item.state, item.name, item.purged]).sort();
  const lot = await api(other, 'GET', `/api/inventory/${facts.benLot}`);
  return { entries, suggestions, lot: [lot.name, lot.colour, lot.brand, lot.barcode] };
}
async function same(admin, page, other) {
  await step('the catalog, the suggestions and the lots are as they were', async () => {
    assert.deepEqual(await state(admin, page, other), facts.state);
    const found = await look(other, OWN);
    assert.deepEqual([found.references[0].revision, found.matches.map(lot => lot.id)], [5, [facts.benLot]]);
  });
}

async function after(browser) {
  const admin = await open(browser, owner), page = await open(browser, ana), other = await open(browser, ben);
  await same(admin, page, other);
  await step('a request that was answered is answered the same after a restart', async () => {
    const revisions = database('SELECT COUNT(*) FROM catalog_revisions')[0][0];
    const again = await api(admin, 'POST', facts.replay.url, facts.replay.body);
    assert.equal(again.state, 'approved');
    assert.equal(database('SELECT COUNT(*) FROM catalog_revisions')[0][0], revisions, 'nothing is published again');
  });
  await step('a backup with a preview that waits; after it, one more suggestion', async () => {
    const made = await upload(admin, 'waiting.csv', csv([`${LATER},Backup Lace,Mill,,`]));
    await api(admin, 'POST', `/api/admin/catalog/imports/${made.id}/preview`, { op_id: id(), version: made.version, mapping: { barcode: 0, name: 1 }, units: {}, kind: 'yarn' });
    const sha = database('SELECT upload_sha256 FROM catalog_imports WHERE id=?', made.id)[0][0];
    facts.open = made.id;
    facts.unbacked = [blob(sha)];   // a preview is confirmed only where it was made: its file is not in the backup
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 60);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'catalog-backup.zip'), await file.body());
    facts.later = (await suggestion(other, { barcode: LATER, fields: yarn({ name: 'Later Lace' }) })).submission.id;
  });
}

async function restored(browser) {
  const admin = await open(browser, owner), page = await open(browser, ana), other = await open(browser, ben, 'phone');
  await same(admin, page, other);
  await step('the restored library: no preview to resume, nothing made up, and the catalog still prefills a lot', async () => {
    assert(!(await mine(other)).some(item => item.id === facts.later), 'what came after the backup is not made up');
    const waiting = await api(admin, 'GET', `/api/admin/catalog/imports/${facts.open}`);
    assert.equal(waiting.state, 'expired');
    await refused(admin, 'POST', `/api/admin/catalog/imports/${facts.open}/preview`, 409, '', { op_id: id(), version: waiting.version, mapping: { barcode: 0, name: 1 }, units: {}, kind: 'yarn' });
    assert(!stored(facts.unbacked[0]));
    const again = await api(admin, 'POST', facts.replay.url, facts.replay.body);
    assert.equal(again.state, 'approved');
    const confirmed = (await api(admin, 'GET', '/api/admin/catalog/imports')).imports.find(item => item.state === 'confirmed');
    assert(stored(blob(database('SELECT upload_sha256 FROM catalog_imports WHERE id=?', confirmed.id)[0][0])), 'a confirmed import keeps its file');
    const found = await scan(other, await myId(other), OWN);
    await found.locator('[data-reference]').locator('[data-use-reference]').click();
    assert.equal(await dialog(other).getByLabel('Item name').inputValue(), 'Okapi Merino Classic');
    await measured(other, 'restored phone');
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => { proxy.server.listen(phase === 'earlier' ? 0 : facts.port, '127.0.0.1', resolve); });
  if (phase === 'earlier') facts.port = proxy.server.address().port;
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  // No camera at all: numbers are typed.
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream=device-count=0'] });
  try {
    await { earlier, before, after, restored }[phase](browser);
    if (phase !== 'restored') fs.writeFileSync(factsFile, JSON.stringify(facts));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    if (problems.length) console.error(problems.join('\n'));
    const open = [...heard.keys()].filter(page => !page.isClosed());
    await Promise.all(open.map((page, index) => page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`), timeout: 5_000 }).catch(() => undefined)));
    throw error;
  } finally {
    await browser.close();
    proxy.server.closeAllConnections();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
