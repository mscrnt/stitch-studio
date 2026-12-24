// Working steps, bookmarks, keys and remotes, the focus view, the screen lock, the private Home, menu preferences and the
// shopping form, in a real browser. Started by scripts/smoke_compose.py --suite crafting, which owns the disposable servers.
// "earlier" prepares the accounts (on the older image when it upgrades) and leaves unsent work in Ana's browser, "after"
// runs in a recreated container, and "restored" in an empty volume that got the backup of "after". Every phase uses the
// same address, so Ana's browser keeps its storage and, after an upgrade, the app from before in its cache.
//   node scripts/test-crafting-browser.cjs <earlier|before|after|restored> <container url> <pattern pdf> <output dir> <container name>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, target, pdf, output, container] = process.argv.slice(2);
const owner = { username: 'crafting-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const factsFile = path.join(output, 'facts.json');
const profile = path.join(output, 'profile');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [], problems = [], pages = new Set();
const facts = phase === 'earlier' ? { ids: {}, secrets: [] } : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const { ids } = facts;
const proxy = startProxy(target);
let base = '';
/** A pattern as plain text: 34 parts, one of them a long way down. */
const SCARF = ['Scarf in rows', 'Row 1: ch 30, turn.', 'Row 2: sc in each st across (30).',
  ...Array.from({ length: 30 }, (_, index) => `Row ${index + 3}: ch 1, sc across, turn. Keep the edges straight.`), 'Last row: fasten off and weave in.'].join('\n\n');

const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });
const database = (statement, ...values) => query(container, statement, ...values);

async function step(name, work) {
  const started = Date.now();
  let result;
  try { result = await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started, ...result });
  console.error(`ok: ${name}`);
}
async function poll(check, what, seconds = 15) {
  let problem = '';
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(80)) {
    try { const found = await check(); if (found) return found; } catch (error) { problem = ` (${error.message})`; }
  }
  return assert.fail(`waited in vain: ${what}${problem}`);
}

// ── Browser helpers ────────────────────────────────────────────────────────

/** A screen lock that the test controls: "none" has none, "refuse" says no, "late" answers when told to. */
function device() {
  const mode = () => { try { return localStorage.getItem('test-wake') ?? 'grant'; } catch { return 'grant'; } };
  const wake = window.__wake = { requests: 0, released: 0, late: [] };
  Object.defineProperty(Navigator.prototype, 'wakeLock', { configurable: true, get() {
    if (mode() === 'none') return undefined;
    return { request() {
      wake.requests += 1;
      const sentinel = { released: false, release() { if (!this.released) { this.released = true; wake.released += 1; } return Promise.resolve(); }, addEventListener() {} };
      if (mode() === 'refuse') return Promise.reject(new DOMException('not now', 'NotAllowedError'));
      if (mode() === 'late') return new Promise(resolve => { wake.late.push(() => resolve(sentinel)); });
      return Promise.resolve(sentinel);
    } };
  } });
  // Hidden and shown again, the way a phone does it when the screen is switched off.
  window.__show = visible => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (visible ? 'visible' : 'hidden') });
    document.dispatchEvent(new Event('visibilitychange'));
  };
}
const setFlag = (page, name, value) => page.evaluate(([key, text]) => {
  if (text === null) localStorage.removeItem(key); else localStorage.setItem(key, text);
}, [`test-${name}`, value === null ? null : String(value)]);
const wakeCount = page => page.evaluate(() => ({ requests: window.__wake.requests, released: window.__wake.released }));

function watch(page) {
  page.setDefaultTimeout(12_000);
  pages.add(page);
  page.on('close', () => pages.delete(page));
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('console', message => { if (message.type() === 'error' && message.text().startsWith('App crashed:')) problems.push(message.text()); });
  page.on('request', request => { const url = request.url(); if (/^https?:/.test(url) && ![base, target].some(own => url.startsWith(own))) problems.push(`external request: ${url}`); });
}
/** Ana's own browser, which keeps what it has when it is closed. */
async function launch() {
  const context = await chromium.launchPersistentContext(profile, { viewport: SIZES.desktop, reducedMotion: 'reduce' });
  await context.addInitScript(device);
  context.on('page', watch);
  context.pages().forEach(watch);
  return context;
}
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  await context.addInitScript(device);
  context.on('page', watch);
  const page = await context.newPage();
  await page.goto(target);
  if (who) await signIn(page, who);
  return page;
}
async function signIn(page, who) {
  await page.locator('#username').fill(who.username);
  await page.locator('#password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.login-card').waitFor({ state: 'detached' });
  await page.locator('.app-shell').waitFor();
}
async function disconnect(context) { proxy.up = false; await context.setOffline(true); }
async function connect(context) { proxy.up = true; await context.setOffline(false); }

const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `crafting-${name}.png`), animations: 'disabled' }); };
async function api(page, method, url, data) {
  const answer = await page.request.fetch(target + url, { method, data, headers: await token(page.context()) });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, data) {
  const answer = await page.request.fetch(target + url, { method, data, headers: await token(page.context()) });
  return [answer.status(), (await answer.json().catch(() => ({}))).detail?.code ?? ''];
}
const records = (page, name = 'Hat') => api(page, 'GET', `/api/projects/${ids[name]}/records`);
const position = async (page, name = 'Hat') => (await api(page, 'GET', `/api/projects/${ids[name]}`)).position;
const counted = (name = 'Hat') => database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', ids[name])[0][0];
/** What a counter shows on the server. Quick presses may travel as one event, so values are what is compared. */
const value = (key, name = 'Hat') => database('SELECT value FROM project_counters WHERE project_id=? AND key=?', ids[name], key)[0][0];
const aidOps = () => database('SELECT COUNT(*) FROM project_aid_ops')[0][0];
/** The version of the app that the server offers now. */
const shellVersion = async () => (await (await fetch(`${target}/sw.js`)).text()).match(/"version":\s*"([0-9a-f]+)"/)?.[1] ?? '';

const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const menu = (page, label) => page.locator('.desktop-nav-item:visible', { hasText: label }).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
const box = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => box(page).locator('footer button[type=submit]');
const boxGone = page => page.locator('.project-dialog').waitFor({ state: 'detached' });
const current = page => page.locator('.current-step');
const stepIds = page => page.locator('[data-step]').evaluateAll(all => all.map(item => item.dataset.step));
const saved = page => page.locator('.save-state[data-save="saved"]').waitFor();
const blur = page => page.evaluate(() => { if (document.activeElement instanceof HTMLElement) document.activeElement.blur(); });
const focusedOn = page => page.evaluate(() => { const at = document.activeElement; return [...at.attributes].map(item => item.name).find(name => name.startsWith('data-')) ?? at.tagName; });
/** A key event that no real keyboard would count: held down, or in the middle of composing a word. */
const bar = (page, text) => page.locator('.notice-bar p', { hasText: text });
const counterOf = (page, key) => page.locator(`.workbench-counters [data-counter="${key}"]`);
const notes = page => page.locator('.notes-panel textarea');
const textParts = page => page.locator('.pattern-list--text .recipe-markdown > *');
/** Words chosen in one part of the pinned text, or from one part into the next, the way a reader selects them. */
const choose = (page, from, words, to = from, until = '') => page.evaluate(([first, text, last, end]) => {
  const parts = document.querySelectorAll('.pattern-list--text .recipe-markdown > *');
  const start = parts[first].firstChild, stop = parts[last].firstChild;
  parts[first].scrollIntoView({ block: 'center' });
  const range = document.createRange();
  range.setStart(start, start.textContent.indexOf(text));
  range.setEnd(stop, end ? stop.textContent.indexOf(end) + end.length : start.textContent.indexOf(text) + text.length);
  getSelection().removeAllRanges();
  getSelection().addRange(range);
}, [from, words, to, until]);
const synthetic = (page, init) => page.evaluate(options => { document.body.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...options })); }, init);

/** My Workshop opens the patterns (ST-157), so the projects are chosen in the Workshop itself. */
async function openProject(page, name = 'Hat') {
  await page.locator('.app-shell').waitFor();
  await place(page, 'projects');   // ST-159: My Studio, by its data-nav, then Projects
  await page.locator('.projects-page .project-card', { hasText: name }).click();
  await page.locator('.workbench-title h1', { hasText: name }).waitFor();
  await (name === 'Scarf' ? textParts(page).nth(20) : page.locator('.pattern-page img').first()).waitFor();
}
/** Kept on this device, as a person does before going without a connection. A copy that is current needs nothing. */
async function keepOffline(page) {
  await page.locator('.offline-control:not([data-keep="unknown"])').click();
  const dialog = page.getByRole('dialog', { name: 'Keep offline' });
  const download = dialog.getByRole('button', { name: /^(Keep offline|Download again)$/ });
  await dialog.waitFor();
  if (await download.count()) await download.click();
  await page.locator('.offline-control[data-keep="ready"]').waitFor({ timeout: 30_000 });
  await dialog.getByRole('button', { name: 'Close', exact: true }).last().click();
}
/** Scrolls to a page the way a reader does: the app follows only scrolling that somebody started. */
async function toPage(page, number) {
  await page.waitForFunction(() => [...document.querySelectorAll('.pattern-page img')].every(img => img.complete && img.naturalWidth));
  await page.locator('.pattern-scroll').hover();
  const shown = async () => Number((await page.locator('.pattern-count').innerText()).match(/\d+/)[0]);
  for (let i = 0; i < 80 && await shown() !== number; i += 1) {
    await page.mouse.wheel(0, await shown() < number ? 120 : -120);
    await page.waitForTimeout(40);
  }
  assert.equal(await shown(), number);
}
async function addStep(page, body, { label = '', here = true } = {}) {
  await page.locator('[data-step-add]').click();
  if (label) await box(page).locator('[data-step-field="label"]').fill(label);
  await box(page).locator('[data-step-field="body"]').fill(body);
  // A new step has no place until one is chosen.
  if (here) await box(page).locator('[data-step-place-here]').check();
  else assert.equal(await box(page).getByLabel('No place in the pattern').isChecked(), true);
  await submit(page).click();
  await boxGone(page);
}
async function measured(page, label) {
  await page.waitForTimeout(150);
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture' && kind !== 'headings')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}

// ── The accounts, on the version before when it upgrades ───────────────────

async function earlier(browser) {
  const admin = await open(browser);
  await step('two people, a project with counts and a place, and a shopping list', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    await addMember(admin, target, ana);
    const page = await open(browser, ana);
    const pattern = async (who, title) => {
      const made = await who.request.post(`${target}/api/recipes`, { headers: await token(who.context()), multipart: {
        title, tags: 'hats', categories: 'Wear', files: { name: 'hat.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(pdf) } } });
      assert(made.ok(), await made.text());
      return (await made.json()).id;
    };
    ids.pattern = await pattern(page, 'Hat pattern');
    await pattern(admin, 'Owner pattern');   // so that the owner's Home is not the first one
    ids.Hat = (await api(page, 'POST', '/api/projects', { recipe_id: ids.pattern, name: 'Hat', status: 'active', creation_key: crypto.randomUUID() })).id;
    for (const counter of ['row', 'round']) await api(page, 'POST', `/api/projects/${ids.Hat}/counter-events`, { event_id: crypto.randomUUID(), kind: 'delta', counter, delta: 4 });
    await api(page, 'POST', '/api/shopping', { name: 'Wool for the hat', unit: 'skein', basis: 'estimated', quantity: '2', note: '', item_id: null, operation_id: crypto.randomUUID() });
    await api(admin, 'POST', '/api/shopping', { name: 'Buttons of the owner', unit: 'each', basis: 'estimated', quantity: '6', note: '', item_id: null, operation_id: crypto.randomUUID() });
    facts.events = counted();
  });

  // On the image before when it upgrades: this is the app from before, and what it leaves on the device is its own.
  await step('Ana keeps Hat on her device and leaves work there that was never sent', async () => {
    facts.shell = await shellVersion();
    const context = await launch();
    const own = context.pages()[0] ?? await context.newPage();
    await own.goto(base);
    await signIn(own, ana);
    await openProject(own);
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^4$/ }).waitFor();
    await keepOffline(own);
    await button(own.locator('.timer-panel'), 'Start').click();
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    await disconnect(context);
    for (let i = 0; i < 2; i += 1) await counterOf(own, 'row').getByRole('button', { name: /add one/ }).click();
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^6$/ }).waitFor();
    await notes(own).fill('Written on the app before');
    await notes(own).blur();
    await toPage(own, 2);
    await button(own, 'Add a part').focus();
    await own.keyboard.press('Enter');
    await own.keyboard.type('Brim');
    await own.keyboard.press('Enter');
    await own.locator('[data-part="Brim"]').waitFor();
    await own.keyboard.press('Escape');
    await own.locator('.save-state[data-save="device"]').first().waitFor();
    await sleep(1_000);   // the place is stored a moment after the reader stops
    await context.close();
    proxy.up = true;
    assert.equal(value('row'), 4, 'nothing was sent');
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const admin = await open(browser, owner);
  const context = await launch();
  const own = context.pages()[0] ?? await context.newPage();

  const upgraded = facts.shell !== await shellVersion(), began = Date.now();
  await step('the app from before and this one on one device: nothing is lost, sent twice or misread', async () => {
    const now = await records(own);
    assert.deepEqual([now.cues, now.bookmarks, now.parts], [[], [], []], 'nothing new is made up');
    assert.deepEqual([counted(), value('row')], [facts.events, 4]);
    const preferences = await api(admin, 'GET', '/api/me/preferences');
    assert.deepEqual([preferences.hidden, preferences.reading_scale], [[], 1]);
    // A step that this device changes while it is changed somewhere else too.
    const both = (await api(own, 'POST', `/api/projects/${ids.Hat}/records`, { op_id: crypto.randomUUID(), kind: 'cue', id: crypto.randomUUID(), base_version: 0, set: { body: 'Both change this', position: 1 } })).record;
    // Until both apps are open, the server hears nothing from either.
    const hold = { match: entry => entry.url.startsWith('/api/') && entry.method !== 'GET', times: 1e6, status: 503 };
    proxy.rules.push(hold);
    await own.goto(base);
    await openProject(own);
    const older = await context.newPage();
    await older.goto(base);
    await openProject(older);
    for (const tab of [own, older]) {
      await counterOf(tab, 'row').locator('.counter-value', { hasText: /^6$/ }).waitFor();
      await tab.evaluate(() => { window.sameWindow = true; });
    }
    if (upgraded) {
      assert.equal(await own.locator('[data-step-add]').count(), 0, 'not the app from before');
      await own.evaluate(async () => { await (await navigator.serviceWorker.ready).update(); });
      await bar(own, 'new version').getByRole('button', { name: 'Update now' }).click();
      await own.waitForFunction(() => !window.sameWindow);
      await openProject(own);
      // It may not store anything any more, and says so; and the app itself is new elsewhere.
      await bar(older, 'can no longer store').waitFor();
      await bar(older, 'Reload here when it suits you').waitFor();
      assert(await older.evaluate(() => window.sameWindow), 'the other window is left alone');
    }
    // Everything that the app before left is here: counts, note, place, part, and the timer, which still runs.
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^6$/ }).waitFor();
    assert.equal(await notes(own).inputValue(), 'Written on the app before');
    await own.locator('[data-part="Brim"]').waitFor();
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    // Beside them, a step of this app that waits, and a change of one that was changed elsewhere too.
    await addStep(own, 'Made beside the app before', { here: false });
    await own.locator(`[data-step="${both.id}"]`).waitFor();
    await button(own, 'Change step 1').click();
    await box(own).locator('[data-step-field="body"]').fill('Changed on this device');
    await submit(own).click();
    await boxGone(own);
    await own.locator('.save-state[data-save="device"]').first().waitFor();
    await api(own, 'POST', `/api/projects/${ids.Hat}/records`, { op_id: crypto.randomUUID(), kind: 'cue', id: both.id, base_version: both.version, set: { body: 'Changed elsewhere' } });
    if (upgraded) {
      // The app from before may not read this storage any more. It says so, keeps what it has on the screen, and sends nothing.
      await counterOf(older, 'row').getByRole('button', { name: /add one/ }).click();
      await older.locator('.save-state[data-save="unstored"]', { hasText: 'updated in another window' }).waitFor();
    }
    hold.times = 0;
    await own.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    const decision = own.locator('[data-decision="stale"]');
    await decision.waitFor({ timeout: 30_000 });
    await poll(() => value('row') === 6, 'the counts from before, once');
    const sent = await poll(async () => { const records_ = await records(own); return records_.cues.some(cue => cue.body === 'Made beside the app before') && records_; }, 'the step that waited');
    assert.deepEqual(sent.parts.map(item => item.name), ['Brim']);
    const detail = await api(own, 'GET', `/api/projects/${ids.Hat}`);
    assert.deepEqual([detail.notes.body, detail.position.page], ['Written on the app before', 1]);
    await decision.locator('button').first().click();   // mine
    await poll(async () => (await records(own)).cues.find(cue => cue.id === both.id).body === 'Changed on this device', 'the decision');
    await saved(own);
    await sleep(1_500);
    assert.equal(value('row'), 6, 'the window from before sent something');
    // Stopped here: one stretch, from when it was started on the app before.
    await button(own.locator('.timer-panel'), 'Stop').click();
    await own.locator('.timer-panel[data-timer="none"]').waitFor();
    const { work } = await poll(async () => { const now = await records(own); return now.work.length && now; }, 'the stretch of work');
    assert.equal(work.length, 1);
    assert(Date.parse(work[0].started_at) < began, `started ${work[0].started_at}, before this app was opened`);
    // The steps of this check go again, so that the next one begins without any.
    for (const cue of (await records(own)).cues) {
      await api(own, 'POST', `/api/projects/${ids.Hat}/records`, { op_id: crypto.randomUUID(), kind: 'cue', id: cue.id, base_version: cue.version, set: { removed: true } });
    }
    await older.close();
    await own.reload();
    await saved(own);
    facts.events = counted();
    return { upgraded };
  });

  await step('steps are written in order, shown large, and going to one never counts', async () => {
    await openProject(own);
    await own.locator('.current-step--empty').waitFor();
    await toPage(own, 3);
    await poll(async () => (await position(own)).page === 2, 'the place on the third page');
    await addStep(own, 'Round 3: sc, inc, repeat', { label: 'Crown' });
    await addStep(own, 'Weave in the ends', { here: false });
    await saved(own);
    let { cues } = await records(own);
    assert.deepEqual(cues.map(cue => [cue.body, cue.source, cue.page, cue.asset !== '']), [['Round 3: sc, inc, repeat', 'pdf', 2, true], ['Weave in the ends', '', 0, false]]);
    ids.crown = cues[0].id; ids.ends = cues[1].id;
    await button(own, 'Move step 2 up').click();
    await saved(own);
    ({ cues } = await records(own));
    assert.deepEqual(cues.sort((a, b) => a.position - b.position).map(cue => cue.id), [ids.ends, ids.crown]);
    // To the top of the pattern, then to the step: the page comes back with it.
    await toPage(own, 1);
    await poll(async () => (await position(own)).page === 0, 'the first page');
    await own.locator(`[data-step="${ids.crown}"] .steps-item-main`).click();
    await own.locator(`.current-step[data-current-step="${ids.crown}"]`).waitFor();
    await own.locator('.pattern-page[data-page="3"].pattern-part--marked').waitFor();
    await poll(async () => { const place = await position(own); return place.cue === ids.crown && place.page === 2; }, 'the place of the step');
    await button(current(own), 'Previous step').click();
    await own.locator(`.current-step[data-current-step="${ids.ends}"]`).waitFor();
    await button(current(own), 'Larger step text').click();
    assert.equal(await current(own).evaluate(item => item.style.getPropertyValue('--step-scale')), '1.25');
    await saved(own);
    assert.equal(counted(), facts.events, 'navigation counted');
    await shot(own, 'desktop-steps');
  });

  await step('a bookmark leads back to its page', async () => {
    await toPage(own, 2);
    await poll(async () => (await position(own)).page === 1, 'the second page');
    await own.locator('[data-bookmark-add]').click();
    await box(own).locator('[data-step-field="label"]').fill('Brim chart');
    await submit(own).click();
    await boxGone(own);
    await toPage(own, 4);
    await poll(async () => (await position(own)).page === 3, 'the last page');
    await own.locator('[data-bookmark] .steps-item-main').click();
    await poll(async () => (await position(own)).page === 1, 'back at the bookmark');
    const { bookmarks } = await records(own);
    assert.deepEqual(bookmarks.map(mark => [mark.name, mark.source, mark.page]), [['Brim chart', 'pdf', 1]]);
    assert.equal(counted(), facts.events);
  });

  await step('reloaded and opened again without a connection: the same step, page and size', async () => {
    await own.locator(`[data-step="${ids.crown}"] .steps-item-main`).click();
    await saved(own);
    await own.reload();
    await own.locator(`.current-step[data-current-step="${ids.crown}"]`).waitFor();
    assert.equal(await current(own).evaluate(item => item.style.getPropertyValue('--step-scale')), '1.25');
    await keepOffline(own);
    await disconnect(context);
    await own.goto(base);
    await openProject(own);
    await own.locator(`.current-step[data-current-step="${ids.crown}"]`).waitFor();
    await own.locator('.pattern-page[data-page="3"].pattern-part--marked').waitFor();
    // Abbreviations are part of the app, and need no connection.
    await own.locator('[data-lookup]').click();
    await box(own).locator('[data-lookup-search]').fill('sc');
    await box(own).locator('[data-term="sc"]').waitFor();
    await shot(own, 'desktop-lookup-offline');
    await own.keyboard.press('Escape');
    await own.locator('.lookup-dialog').waitFor({ state: 'detached' });
    await addStep(own, 'Written without a connection', { here: false });
    await own.locator('.save-state[data-save="device"]').waitFor();
    await connect(context);
    await saved(own);
    const { cues } = await records(own);
    assert.equal(cues.length, 3);
    ids.offline = cues.find(cue => cue.body === 'Written without a connection').id;
    // Removing a step leaves every count as it was.
    await button(own, 'Remove step 3').click();
    await own.getByRole('alertdialog').getByRole('button', { name: 'Remove' }).click();
    await saved(own);
    assert.deepEqual([(await records(own)).cues.length, counted()], [2, facts.events]);
  });

  await step('keys count only where they should, once each', async () => {
    await button(own, 'Keys: off').click();
    await own.locator('[data-keys="on"]', { hasText: 'Keys count' }).waitFor();
    await blur(own);
    const start = value('round');
    await own.evaluate(() => { window.__keys = []; window.addEventListener('keydown', event => window.__keys.push([event.key, event.defaultPrevented, event.target?.tagName])); });
    for (const key of ['Space', 'ArrowUp', 'ArrowDown', '+']) await own.keyboard.press(key);
    await poll(() => value('round') === start + 2, 'up three times and down once').catch(async error => {
      const seen = await own.evaluate(() => ({ keys: window.__keys, visible: document.visibilityState,
        covered: document.querySelector('[aria-modal="true"], dialog[open], [role="menu"]:not([hidden])')?.outerHTML.slice(0, 200) ?? null,
        dialogs: document.querySelectorAll('[role=dialog], [role=alertdialog]').length }));
      throw new Error(`${error.message} ${JSON.stringify(seen)} server ${value('round')} from ${start}`);
    });
    await saved(own);
    const events = counted();
    // Held down, composing, typing, a dialog: none of them counts.
    await synthetic(own, { key: ' ', code: 'Space', repeat: true });
    await synthetic(own, { key: 'ArrowUp', isComposing: true });
    await synthetic(own, { key: 'Process', keyCode: 229 });
    await own.locator('[data-step-add]').click();
    await box(own).locator('[data-step-field="body"]').press('Space');
    await own.keyboard.press('f');
    assert.equal(await box(own).locator('[data-step-field="body"]').inputValue(), ' f', 'typed, and nothing else');
    await own.keyboard.press('Backspace');
    await own.keyboard.press('Backspace');   // empty again, so that leaving asks nothing
    assert.equal(await own.locator('[data-focus]').count(), 0, 'a key in a dialog opened the focus view');
    await box(own).locator('[data-step-field="label"]').focus();
    await blur(own);   // still in the dialog, on nothing that takes keys
    await own.keyboard.press('Space');
    await own.keyboard.press('Escape');
    await boxGone(own);
    await sleep(800);
    await saved(own);
    assert.deepEqual([value('round'), counted()], [start + 2, events], 'something counted that should not');
    // A remote's Page Up and Page Down go between steps, and count nothing. The chosen step is the last one.
    await blur(own);
    await own.keyboard.press('PageUp');
    await own.locator(`.current-step[data-current-step="${ids.ends}"]`).waitFor();
    await own.keyboard.press('PageDown');
    await own.locator(`.current-step[data-current-step="${ids.crown}"]`).waitFor();
    await own.keyboard.press('PageDown');   // there is no next one
    await poll(async () => (await position(own)).cue === ids.crown, 'the step saved as the place');
    assert.equal(value('round'), start + 2, 'a step counted');
    await own.keyboard.press('Control+z');
    await poll(() => value('round') === start + 1, 'the undo');
    // The chosen counter is gone: keys count nothing until another one is chosen.
    await own.evaluate(hat => {
      const keys = Object.keys(localStorage).find(key => key.endsWith(`:${hat}:keys`));
      localStorage.setItem(keys.replace(/:keys$/, ':dock'), 'gone');
    }, ids.Hat);
    await own.reload();
    await own.locator('[data-keys="on"]', { hasText: 'Keys: choose a counter' }).waitFor();
    await blur(own);
    const before = counted();
    await own.keyboard.press('Space');
    await sleep(500);
    assert.deepEqual([value('round'), counted()], [start + 1, before]);
    await own.keyboard.press(']');   // the next counter: from none, the first one
    await own.locator('[data-keys="on"]', { hasText: 'Keys count: Row' }).waitFor();
    facts.events = counted();
  });

  await step('the focus view opens and closes, and gives the focus back', async () => {
    await own.locator('[data-focus-enter]').click();
    const kind = await own.locator('[data-focus]').getAttribute('data-focus');
    await own.locator('.focus-bar').waitFor();
    await shot(own, 'desktop-focus');
    await own.keyboard.press('Escape');
    await own.locator('[data-focus]').waitFor({ state: 'detached' });
    await poll(async () => (await focusedOn(own)) === 'data-focus-enter', 'the focus back on its button');
    // Without full screen: the page itself, and it says so.
    await own.evaluate(() => Object.defineProperty(Document.prototype, 'fullscreenEnabled', { configurable: true, get: () => false }));
    await blur(own);
    await own.keyboard.press('f');
    await own.locator('[data-focus="view"] [data-focus-kind="view"]').waitFor();
    await measured(own, 'focus view');
    await own.locator('[data-focus-exit]').focus();   // the buttons over the pattern fade; focus brings them back (ST-157)
    await own.locator('[data-focus-exit]').click();
    await own.locator('[data-focus]').waitFor({ state: 'detached' });
    return { first: kind };
  });

  await step('the screen stays on only when asked, and is given back', async () => {
    const counts = await wakeCount(own);
    await button(own, 'Keep screen on').click();
    await own.locator('[data-wake="active"]').waitFor();
    await own.evaluate(() => window.__show(false));
    await own.locator('[data-wake="paused"]').waitFor();
    await own.evaluate(() => window.__show(true));
    await own.locator('[data-wake="active"]').waitFor();
    await menu(own, 'Social').click();
    await poll(async () => { const now = await wakeCount(own); return now.requests === counts.requests + 2 && now.released === counts.released + 2; }, 'both locks given back');
    await setFlag(own, 'wake', 'refuse');
    await openProject(own);
    await button(own, 'Keep screen on').click();
    await own.locator('[data-wake="refused"]').waitFor();
    await setFlag(own, 'wake', 'late');
    await menu(own, 'Social').click();
    await openProject(own);
    await button(own, 'Keep screen on').click();
    await own.locator('[data-wake="pending"]').waitFor();
    await menu(own, 'Social').click();
    const before = await wakeCount(own);
    await own.evaluate(() => window.__wake.late.forEach(answer => answer()));
    await poll(async () => (await wakeCount(own)).released === before.released + 1, 'the late lock given straight back');
    await setFlag(own, 'wake', 'none');
    await openProject(own);
    assert.equal(await own.locator('[data-wake="unsupported"]').isDisabled(), true);
    await setFlag(own, 'wake', null);
  });

  // ST-164: the projects, the reminders and the shopping list are the work of My Studio; Social only has the feed.
  await step('My Studio: own projects, Continue and the own shopping list; without a connection it says what is missing', async () => {
    await place(own, 'projects');
    await own.locator('.home-shopping[data-home-shopping="ready"]', { hasText: 'Wool for the hat' }).waitFor();
    assert.equal(await own.locator('.home-shopping', { hasText: 'Buttons of the owner' }).count(), 0);
    await own.locator('[data-studio-continue]').first().waitFor();
    await admin.goto(target);
    await place(admin, 'projects');
    await admin.locator('.home-shopping[data-home-shopping="ready"]', { hasText: 'Buttons of the owner' }).waitFor();
    assert.equal(await admin.locator('.home-shopping', { hasText: 'Wool' }).count(), 0);
    await disconnect(context);
    await own.reload();
    await place(own, 'projects');
    await own.locator('.home-shopping[data-home-shopping="offline"]').waitFor();
    await own.locator('.project-card', { hasText: 'Hat' }).first().waitFor();
    await shot(own, 'desktop-studio-offline');
    await connect(context);
  });

  await step('menu preferences are personal, are kept, can be put back, and never hide Social or Settings', async () => {
    await own.reload();
    const shown = async page => page.locator('.desktop-nav-item:visible').count();
    await menu(own, 'Settings').waitFor();
    const all = await shown(own);
    // ST-164: the four places, then Statistics, Help and Settings. Only the last group can be hidden from the sidebar.
    assert.equal(all, 7, 'the places, Statistics, Help and Settings');
    await menu(own, 'Settings').click();
    // ST-171: the menu choices are a section of Settings of their own, Preferences.
    await own.locator('.settings-nav-btn[data-settings-section="preferences"]').click();
    const section = own.locator('[data-menu-preferences]');
    for (const key of ['stats', 'help']) await section.locator(`[data-section="${key}"]`).uncheck();
    await section.locator('[data-reading-scale]').selectOption('1.5');
    await section.locator('[data-preferences-save]').click();
    await section.locator('[data-preferences-state="saved"]').waitFor();
    await own.reload();
    await poll(async () => (await shown(own)) === all - 2, 'two sections fewer');
    // Without a connection the menu is the one that was saved, not the one of a fresh device.
    await disconnect(context);
    await own.reload();
    await poll(async () => (await shown(own)) === all - 2, 'the same menu without a connection');
    await connect(context);
    await menu(own, 'Social').waitFor();
    await menu(own, 'Settings').waitFor();
    const mine = await api(own, 'GET', '/api/me/preferences');
    assert.deepEqual([[...mine.hidden].sort(), mine.reading_scale], [['help', 'stats'], 1.5]);
    assert.deepEqual((await api(admin, 'GET', '/api/me/preferences')).hidden, []);
    // Where the person was is saved all the time, and never over the preferences.
    await api(own, 'PUT', '/api/auth/navigation-progress', { activeView: 'home' });
    assert.deepEqual((await api(own, 'GET', '/api/me/preferences')).version, mine.version);
    assert.deepEqual(await refused(own, 'PUT', '/api/me/preferences', { base_version: mine.version, hidden: ['settings'] }), [400, 'invalid_request']);
    assert.deepEqual((await refused(own, 'PUT', '/api/me/preferences', { base_version: 0, hidden: [] }))[0], 409);
    await menu(own, 'Settings').click();
    // Settings opens afresh at its first section, so Preferences is chosen again, as above.
    await own.locator('.settings-nav-btn[data-settings-section="preferences"]').click();
    await own.locator('[data-menu-preferences] [data-preferences-reset]').click();
    await own.locator('[data-preferences-state="saved"]').waitFor();
    await poll(async () => (await shown(own)) === all, 'every section again');
    facts.preferences = await api(own, 'GET', '/api/me/preferences');
  });

  await step('the shopping form says what is missing before anything is sent', async () => {
    await place(own, 'inventory');   // ST-159: the stash is in My Studio
    await own.locator('.stash-tabs button', { hasText: 'Shopping list' }).click();
    await button(own, 'Add an entry').click();
    await box(own).getByLabel('What to buy').fill('Stitch markers');
    await box(own).locator('.form-why', { hasText: 'Enter how much' }).waitFor();
    assert.equal(await submit(own).isDisabled(), true);
    const quantity = box(own).getByLabel('Quantity');
    await quantity.fill('0');
    await box(own).getByText('Enter a number above 0').first().waitFor();
    assert.equal(await quantity.getAttribute('aria-invalid'), 'true');
    await quantity.fill('2');
    await submit(own).click();
    await boxGone(own);
    await own.locator('[data-entry]', { hasText: 'Stitch markers' }).waitFor();
  });

  await step('refusals: somebody else, a file that is not there, a bookmark without a place', async () => {
    const ops = aidOps();
    const cue = (set, id = crypto.randomUUID()) => ({ op_id: crypto.randomUUID(), kind: 'cue', id, base_version: 0, set: { body: 'x', position: 9, ...set } });
    assert.deepEqual((await refused(admin, 'POST', `/api/projects/${ids.Hat}/records`, cue({})))[0], 404);
    assert.deepEqual((await refused(admin, 'GET', `/api/projects/${ids.Hat}/records`))[0], 404);
    assert.deepEqual(await refused(own, 'POST', `/api/projects/${ids.Hat}/records`, cue({ source: 'pdf', asset: 'not-a-file-of-it', page: 0 })), [400, 'anchor_unknown']);
    const mark = set => ({ op_id: crypto.randomUUID(), kind: 'bookmark', id: crypto.randomUUID(), base_version: 0, set: { name: 'Nowhere', position: 1, ...set } });
    assert.deepEqual(await refused(own, 'POST', `/api/projects/${ids.Hat}/records`, mark({})), [400, 'invalid_request']);
    assert.deepEqual(await refused(own, 'POST', `/api/projects/${ids.Hat}/records`,
      mark({ source: '', asset: '', page: 0, page_offset: 0, zoom: 1, quote: '' })), [400, 'anchor_unknown']);
    assert.equal(aidOps(), ops, 'a refusal wrote something');
  });

  await step('places in a text: chosen words, jumping, reloading and without a connection', async () => {
    const made = await own.request.post(`${target}/api/recipes`, { headers: await token(context), multipart: {
      title: 'Scarf pattern', files: { name: 'scarf.txt', mimeType: 'text/plain', buffer: Buffer.from(SCARF) } } });
    assert(made.ok(), await made.text());
    ids.Scarf = (await api(own, 'POST', '/api/projects', { recipe_id: (await made.json()).id, name: 'Scarf', status: 'active', creation_key: crypto.randomUUID() })).id;
    await openProject(own, 'Scarf');
    assert.equal(await textParts(own).count(), 34);
    // Words in the third part, for a step.
    await choose(own, 2, 'sc in each st');
    await own.locator('[data-step-add]').click();
    await box(own).locator('[data-step-field="body"]').fill('Count to 30');
    await box(own).locator('[data-step-place-here]').check();
    await box(own).getByText('Paragraph 3 · “sc in each st”').waitFor();
    await submit(own).click();
    await boxGone(own);
    // From the fifth part into the sixth: only the words of the fifth go with it.
    await choose(own, 4, 'Keep the edges', 5, 'Row 5');
    await own.locator('[data-step-add]').click();
    await box(own).locator('[data-step-field="body"]').fill('Edges');
    await box(own).locator('[data-step-place-here]').check();
    await submit(own).click();
    await boxGone(own);
    // And a bookmark at the last part.
    await choose(own, 33, 'fasten off');
    await own.locator('[data-bookmark-add]').click();
    await box(own).locator('[data-step-field="label"]').fill('The end');
    await submit(own).click();
    await boxGone(own);
    await saved(own);
    const scarf = await records(own, 'Scarf');
    assert.deepEqual(scarf.cues.map(cue => [cue.body, cue.source, cue.page, cue.quote]),
      [['Count to 30', 'text', 2, 'sc in each st'], ['Edges', 'text', 4, 'Keep the edges straight.']]);
    assert.deepEqual(scarf.bookmarks.map(mark => [mark.name, mark.source, mark.page, mark.quote]), [['The end', 'text', 33, 'fasten off']]);
    const [count] = scarf.cues;
    // Jumping: to the bookmark, then to the step, which is marked.
    await own.locator('[data-bookmark] .steps-item-main').click();
    await poll(async () => (await position(own, 'Scarf')).page === 33, 'at the bookmark');
    await own.locator(`[data-step="${count.id}"] .steps-item-main`).click();
    await poll(async () => { const place = await position(own, 'Scarf'); return place.page === 2 && place.cue === count.id; }, 'at the step');
    assert.equal(await textParts(own).nth(2).getAttribute('data-step-mark'), '');
    // While the text is read, nothing is said to be here; when it cannot be read, nothing is.
    let release;
    const unreadable = { match: entry => entry.url.startsWith(`/api/projects/${ids.Scarf}/assets/`), times: 1e6, status: 503, before: new Promise(resolve => { release = resolve; }) };
    proxy.rules.push(unreadable);
    await own.reload();
    await own.locator('.current-step [data-step-place="checking"]').waitFor();
    assert.equal(await own.locator('[data-bookmark] .steps-item-main').isDisabled(), true);
    release();
    await own.locator('.current-step [data-step-place="unavailable"]').waitFor();
    assert.deepEqual(await own.locator('[data-step-where]').evaluateAll(all => all.map(item => item.dataset.stepWhere)), ['unavailable', 'unavailable', 'unavailable']);
    assert.equal(await textParts(own).count(), 0);
    unreadable.times = 0;
    await own.reload();
    await own.locator('.current-step [data-step-place="here"]').waitFor();
    await textParts(own).nth(2).and(own.locator('[data-step-mark]')).waitFor();
    // Kept, and opened again without a connection.
    await keepOffline(own);
    await disconnect(context);
    await own.goto(base);
    await openProject(own, 'Scarf');
    assert.deepEqual(await own.locator('[data-step-where]').evaluateAll(all => all.map(item => item.dataset.stepWhere)), ['here', 'here', 'here']);
    await own.locator('[data-bookmark] .steps-item-main').click();
    await poll(() => own.locator('.pattern-scroll').evaluate(scroll => {
      const part = scroll.querySelectorAll('.recipe-markdown > *')[33];
      return Math.abs(part.offsetTop - scroll.scrollTop) < scroll.clientHeight;
    }), 'the last part on the screen');
    await connect(context);
    await saved(own);
    assert.equal(counted(), facts.events);
  });

  await step('390 and 320 px, light and dark, English and German', async () => {
    const phone = await open(browser, ana, 'phone'), narrow = await open(browser, ana, 'narrow');
    for (const [language, theme] of [['en', 'dark'], ['de', 'light']]) {
      await api(phone, 'PUT', '/api/auth/settings', { language, theme });
      for (const who of [phone, narrow]) {
        const size = who === phone ? 'phone' : 'narrow', label = `${language} ${theme} ${size}`;
        await who.goto(target);
        // ST-164: the shopping list is in My Studio now, beside the projects and the reminders.
        await place(who, 'projects');
        await who.locator('.home-shopping[data-home-shopping="ready"]').waitFor();
        await measured(who, `${label} studio`);
        await openProject(who);
        await who.locator('.workbench-tabs [data-panel="steps"]').click();
        await who.locator('[data-steps]').waitFor();
        await measured(who, `${label} steps`);
        await shot(who, `${size}-${language}-${theme}-steps`);
        await who.locator('.workbench-tabs [data-panel="pattern"]').click();
        await who.locator('[data-focus-enter]').click();
        await who.locator('.focus-bar').waitFor();
        await measured(who, `${label} focus`);
        await shot(who, `${size}-${language}-${theme}-focus`);
        await who.locator('[data-focus-exit]').focus();   // the buttons over the pattern fade; focus brings them back (ST-157)
        await who.locator('[data-focus-exit]').click();
        const text = await who.locator('.workbench').innerText();
        assert.equal(text.match(/\b(?:step|bookmark|keys|focus|wake|lookup|reading)[A-Z_]\w+/), null, `${label}: a text is missing`);
      }
    }
    await api(phone, 'PUT', '/api/auth/settings', { language: 'en', theme: 'light' });
    for (const who of [phone, narrow]) await who.context().close();
  });

  await step('on a phone the places stay, a hidden section changes where My Studio opens, and the last project is one tap away', async () => {
    const phone = await open(browser, ana, 'phone'), narrow = await open(browser, ana, 'narrow');
    const nav = who => who.locator('.mobile-nav .mobile-nav-item-main').evaluateAll(all => all.map(item => item.getAttribute('aria-label')).join());
    // ST-164: the bottom bar is the places themselves, whatever somebody hides within them.
    const ALL = 'My Library,Social,My Studio,Menu';
    const settings = async who => {
      await who.locator('.mobile-nav-item-main[aria-label="Menu"]').click();
      await who.locator('.app-menu-logout').waitFor();
      await who.locator('.app-menu .app-menu-item', { hasText: 'Settings' }).click();
      await who.locator('.settings-mobile-row[data-settings-section="preferences"]').click();
      await who.locator('[data-menu-preferences]').waitFor();
    };
    await poll(async () => (await nav(phone)) === ALL, 'every place');
    await settings(phone);
    for (const key of ['projects', 'recipes', 'inventory']) await phone.locator(`[data-menu-preferences] [data-section="${key}"]`).uncheck();
    await phone.locator('[data-menu-preferences] [data-preferences-save]').click();
    await phone.locator('[data-preferences-state="saved"]').waitFor();
    await measured(phone, 'phone settings');
    for (const who of [phone, narrow]) {
      await who.goto(target);
      await who.locator('[data-nav=studio]:visible').first().click();
      await who.locator('[data-workshop=studio]').waitFor();
      // Projects, the patterns and the stash are hidden, so My Studio opens on the tools and offers nothing else.
      // ST-171: the heading offers the tools and the Pattern Editor alone.
      assert.deepEqual(await who.locator('[data-workshop-select] option').evaluateAll(all => all.map(item => item.value)),
        ['pattern-editor', 'calculators'], 'Projects stays hidden');
      assert.equal(await who.locator('.projects-list').count(), 0, 'and its list is not shown');
      await poll(async () => (await nav(who)) === ALL, 'the same places, whatever is hidden');
    }
    await shot(narrow, 'narrow-menu-hidden');
    // The project worked on last opens from My Studio even with Projects hidden, and that choice stays as it was.
    await narrow.locator('[data-studio-continue]').click();
    await narrow.locator('.workbench-title h1').waitFor();
    assert.deepEqual((await api(narrow, 'GET', '/api/me/preferences')).hidden.slice().sort(),
      ['inventory', 'projects', 'recipes'], 'opening the project hid or unhid nothing');
    assert.equal(await nav(narrow), ALL);
    await settings(narrow);
    await narrow.locator('[data-menu-preferences] [data-preferences-reset]').click();
    await narrow.locator('[data-preferences-state="saved"]').waitFor();
    await phone.reload();
    await poll(async () => (await nav(phone)) === ALL, 'every place again');
    assert.deepEqual((await api(admin, 'GET', '/api/me/preferences')).hidden, [], 'the owner chose nothing');
    facts.preferences = await api(phone, 'GET', '/api/me/preferences');
    assert.deepEqual([facts.preferences.hidden, facts.preferences.reading_scale], [[], 1]);
    for (const who of [phone, narrow]) await who.context().close();
  });

  facts.Hat = await records(own);
  facts.place = await position(own);
  await context.close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page) {
  await step('every step, bookmark, place and preference is as it was', async () => {
    assert.deepEqual(await records(page), facts.Hat);
    const place = await position(page);
    assert.deepEqual([place.page, place.cue], [facts.place.page, facts.place.cue]);
    assert.deepEqual(await api(page, 'GET', '/api/me/preferences'), facts.preferences);
    assert.equal(counted(), facts.events);
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page);
  await step('a backup to take away, and a step that never leaves the device', async () => {
    const context = await launch();
    const own = context.pages()[0] ?? await context.newPage();
    await own.goto(base);
    await openProject(own);
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 60);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'crafting-backup.zip'), await file.body());
    await addStep(own, 'After the backup', { here: false });
    await saved(own);
    await disconnect(context);
    await addStep(own, 'Never sent', { here: false });
    await own.locator('.save-state[data-save="device"]').waitFor();
    await context.close();
    proxy.up = true;
  });
}

async function restored(browser) {
  const page = await open(browser, ana);
  await same(page);
  await step('the device that was away goes on with the restored library', async () => {
    const context = await launch();
    const own = context.pages()[0] ?? await context.newPage();
    await own.goto(base);
    await own.locator('.login-card, .notice-bar').first().waitFor();   // nobody is signed in after a restore
    if (await own.locator('.notice-bar').count()) await button(own.locator('.notice-bar'), 'Sign in again').click();
    await signIn(own, ana);
    await openProject(own);
    await poll(async () => (await records(page)).cues.some(cue => cue.body === 'Never sent'), 'what was never sent arrives');
    await saved(own);
    const now = await records(page);
    assert.deepEqual(now.cues.map(cue => cue.body).sort(), [...facts.Hat.cues.map(cue => cue.body), 'Never sent'].sort(), 'and what the backup does not have is not made up');
    assert.deepEqual(now.bookmarks, facts.Hat.bookmarks);
    assert.equal(counted(), facts.events);
    await context.close();
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => { proxy.server.listen(phase === 'earlier' ? 0 : facts.port, '127.0.0.1', resolve); });
  if (phase === 'earlier') facts.port = proxy.server.address().port;
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  const browser = await chromium.launch();
  try {
    await { earlier, before, after, restored }[phase](browser);
    if (phase !== 'restored') fs.writeFileSync(factsFile, JSON.stringify(facts));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    if (problems.length) console.error(problems.join('\n'));
    await Promise.all([...pages].map((page, index) => page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`), timeout: 5_000 }).catch(() => undefined)));
    throw error;
  } finally {
    await browser.close();
    proxy.server.closeAllConnections();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
