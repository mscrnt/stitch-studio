// Offline projects in a real browser against the built container.
//   node scripts/test-offline-browser.cjs <container url> <pdf fixture> <output dir> <container name> <part>
// Started by scripts/smoke_compose.py --suite offline, which owns the disposable servers and runs all parts at
// the same time. Every part has its own server and browser, and starts with the same two steps. Inside a part,
// the order matters.
//
// The browser talks to a small proxy on this computer, so that the test can stop the
// connection, lose an answer after the server has acted on it, or offer another app version.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { editPattern, readingMenu } = require('./reading.cjs');
const { place } = require('./places.cjs');

const [target, fixture, output, container, wanted] = process.argv.slice(2);
const owner = { username: 'offline-owner', password: 'disposable-offline-password' };
const member = { username: 'offline-member', password: 'another-disposable-password' };
const evidence = { part: wanted, scenarios: [] };
const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });

// ── The proxy ──────────────────────────────────────────────────────────────

const proxy = startProxy(target);
const { server, lose } = proxy;
const isEvent = entry => entry.method === 'POST' && entry.url.endsWith('/counter-events');
const isSave = entry => entry.method !== 'GET' && /\/api\/projects\/[^/]+\/(counter-events|notes|position)$/.test(entry.url);

// ── Server side facts ──────────────────────────────────────────────────────

const database = (statement, ...values) => query(container, statement, ...values);
const eventsOf = project => database('SELECT event_id, kind, counter_key, delta, target_event_id, value_after FROM project_counter_events WHERE project_id=? ORDER BY id', project);
const countersOf = project => Object.fromEntries(database('SELECT key, value FROM project_counters WHERE project_id=?', project));
const notesOf = project => database('SELECT body, revision FROM project_notes WHERE project_id=?', project)[0];
const placeOf = project => database('SELECT section, page FROM project_positions WHERE project_id=?', project)[0];

/** Every recorded event counted exactly once, and the total is what they add up to. */
function assertLedger(project) {
  const events = eventsOf(project);
  assert.equal(new Set(events.map(event => event[0])).size, events.length, 'an event was recorded twice');
  const sums = {};
  for (const [, , counter, delta] of events) sums[counter] = (sums[counter] ?? 0) + delta;
  const totals = countersOf(project);
  for (const [counter, sum] of Object.entries(sums)) assert.equal(totals[counter], sum, `${counter}: total and events differ`);
  return events;
}

// ── Browser helpers ────────────────────────────────────────────────────────

let base = '';
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'stitch-offline-profile-'));
const problems = [];

function watch(page) {
  page.on('pageerror', error => problems.push(error.message));
  // A crash that the error page caught is no page error, only a message in the console.
  page.on('console', message => { if (message.type() === 'error' && message.text().startsWith('App crashed:')) problems.push(message.text()); });
  page.on('request', request => { const url = request.url(); if (/^https?:/.test(url) && !url.startsWith(base) && !url.includes('stitch.test')) problems.push(`external request: ${url}`); });
  return page;
}

/** A whole browser with its own profile folder: closing and launching it again is a real restart. */
async function launch({ offline = false, folder = profile } = {}) {
  const context = await chromium.launchPersistentContext(folder, {
    viewport: { width: 1280, height: 800 }, args: ['--host-resolver-rules=MAP stitch.test 127.0.0.1'],
  });
  await context.setOffline(offline);
  context.on('page', watch);
  context.pages().forEach(watch);
  return context;
}
const visit = async context => { const page = await context.newPage(); await page.goto(base); return page; };
const shot = (page, name) => page.screenshot({ path: path.join(output, `offline-${name}.png`), animations: 'disabled' });
async function disconnect(context) { proxy.up = false; await context.setOffline(true); }
async function connect(context) { proxy.up = true; await context.setOffline(false); }

const heading = (page, name) => page.locator('.workbench-title h1', { hasText: name });
// ST-159/171: the projects are in My Studio and the patterns in My Library, each opened by its own button and chosen in
// the page's heading (places.cjs); the other entries are still entries of their own.
const PLACES = { Projects: 'projects', Patterns: 'recipes' };
const menu = (page, label) => (label in PLACES ? { click: () => place(page, PLACES[label]) }
  : page.locator('.desktop-nav-item:visible, .mobile-nav-item-main:visible', { hasText: label }).first());
/** The knitting tools open from My Studio's Tools page, its button beside the heading (03051e5, ST-171; ST-173). */
const openTools = async page => { await place(page, 'calculators'); await page.locator('.stash-page .projects-head .project-button').click(); };
const card = (page, name) => page.locator('.projects-page .project-card', { hasText: name });
const state = (page, kind) => page.locator(`.save-state[data-save="${kind}"]`).waitFor();
const notes = page => page.locator('.notes-panel textarea');
const section = page => page.locator('.workbench-section input');
const bar = (page, text) => page.locator('.notice-bar p', { hasText: text });
const dialog = (page, title) => page.getByRole('dialog', { name: title });
const counter = (page, key) => page.locator(`.workbench-counters [data-counter="${key}"]`);
const shows = (page, key, value) => counter(page, key).locator('.counter-value').filter({ hasText: new RegExp(`^${value}$`) }).waitFor();
async function press(page, key, button, times = 1) {
  const item = counter(page, key).getByRole('button', { name: new RegExp(button) });
  for (let i = 0; i < times; i += 1) await item.click();
}
async function openProject(page, name) {
  await menu(page, 'Projects').click();
  await card(page, name).click();
  await heading(page, name).waitFor();
}
async function signIn(page, who) {
  await page.locator('#username').fill(who.username);
  await page.locator('#password').fill(who.password);
  await page.locator('.login-btn').click();
}
async function signOut(page) {
  await menu(page, 'Settings').click();
  if (proxy.up) {
    await page.locator('.settings-nav-btn', { hasText: 'My Account' }).click();
    await page.locator('.btn-logout').click();
  } else await page.locator('.needs-connection').getByRole('button', { name: 'Sign Out' }).click();
}
async function keep(page) {
  await page.locator('.offline-control').click();
  await dialog(page, 'Keep offline').getByRole('button', { name: /^(Keep offline|Download again)$/ }).click();
}
async function kept(page) {
  await page.locator('.offline-control[data-keep="ready"]').waitFor();
  await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).last().click();
}

/** Real page images with real ink, not just elements. */
async function pagesRendered(page) {
  await page.waitForFunction(() => {
    const images = [...document.querySelectorAll('.pattern-page img')];
    return images.length > 0 && images.every(image => image.complete && image.naturalWidth > 0);
  });
  return page.evaluate(() => [...document.querySelectorAll('.pattern-page img')].map(image => {
    const canvas = Object.assign(document.createElement('canvas'), { width: image.naturalWidth, height: image.naturalHeight });
    const paint = canvas.getContext('2d');
    paint.drawImage(image, 0, 0);
    const { data } = paint.getImageData(0, 0, canvas.width, canvas.height);
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i] + data[i + 1] + data[i + 2] < 240) dark += 1;
    return { source: image.src.split(':')[0], dark };
  }));
}

const stored = page => page.evaluate(() => new Promise((resolve, reject) => {
  const request = indexedDB.open('stitch-studio');
  request.onerror = () => reject(request.error);
  request.onsuccess = async () => {
    const db = request.result, result = {};
    for (const name of db.objectStoreNames) {
      result[name] = await new Promise((done, fail) => {
        const all = db.transaction(name).objectStore(name).getAll();
        all.onsuccess = () => done(all.result.map(row => ({ ...row, data: row.data ? row.data.byteLength : undefined })));
        all.onerror = () => fail(all.error);
      });
    }
    db.close();
    resolve(result);
  };
}));
const cached = page => page.evaluate(async () => (await Promise.all((await caches.keys()).map(async name =>
  (await (await caches.open(name)).keys()).map(request => new URL(request.url).pathname)))).flat());

async function poll(check, label, timeout = 45_000) {
  const until = Date.now() + timeout;
  for (;;) {
    let problem;
    try { const result = await check(); if (result) return result; } catch (error) { problem = error; }
    if (Date.now() > until) throw new Error(`timed out: ${label}${problem ? ` (${problem.message})` : ''}`);
    await sleep(250);
  }
}

async function api(page, method, url, data) {
  const csrf = (await page.context().cookies(base)).find(cookie => cookie.name === 'knitting_csrf');
  const answer = await page.request.fetch(base + url, { method, data, headers: csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf.value) } : {} });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}

/** Another device of the same person: its own browser, directly on the server. */
async function otherDevice(browser, who = owner) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await page.goto(target);
  await signIn(page, who);
  await page.locator('.app-shell').waitFor();
  return page;
}

/**
 * Storage that fails in chosen ways, switched by the test while the page runs (and through reloads):
 * fail-puts: names of stores; fail-unsent, hide-unsent: how many looks at all unsent work fail, or find nothing;
 * fail-deletes: removing ranges.
 */
function faultyStorage() {
  const flag = name => localStorage.getItem(`test-${name}`);
  const store = IDBObjectStore.prototype;
  const { put, getAll } = store, remove = store.delete;
  const once = name => { const left = Number(flag(name)); if (left > 0) localStorage.setItem(`test-${name}`, left - 1); return left > 0; };
  store.put = function broken(...args) {
    if ((flag('fail-puts') ?? '').split(' ').includes(this.name)) throw new DOMException('no room', 'QuotaExceededError');
    return put.apply(this, args);
  };
  store.getAll = function broken(range, ...rest) {
    // Only the question about everything of one person, as asked before a decision.
    if (range?.lower?.length === 1 && this.name === 'outbox') {
      if (once('fail-unsent')) throw new DOMException('read failed', 'UnknownError');
      if (once('hide-unsent')) return getAll.call(this, IDBKeyRange.only(['nobody', 'nothing', 'none']));
    } else if (range?.lower?.length === 1 && this.name === 'drafts' && once('hide-drafts')) return getAll.call(this, IDBKeyRange.only(['nobody', 'nothing', 'none']));
    return getAll.call(this, range, ...rest);
  };
  store.delete = function broken(key) {
    if (flag('fail-deletes') && key instanceof IDBKeyRange) throw new DOMException('cannot delete', 'UnknownError');
    return remove.call(this, key);
  };
}
const fault = (page, name, value) => page.evaluate(([key, text]) => {
  if (text === null) localStorage.removeItem(key); else localStorage.setItem(key, text);
}, [`test-${name}`, value === null ? null : String(value)]);
async function faulty(context, { deaf = false } = {}) {
  const page = await context.newPage();
  if (deaf) await page.addInitScript(() => { delete window.BroadcastChannel; });
  await page.addInitScript(faultyStorage);
  await page.goto(base);
  return page;
}

let current = null;
const part = name => { current = name; };
const scenario = async (name, work) => {
  if (current !== null && current !== wanted) return;
  const started = Date.now();
  try { await work(); } catch (error) {
    console.error(`FAILED: ${name}`);
    throw error;
  }
  evidence.scenarios.push({ name, seconds: Math.round((Date.now() - started) / 100) / 10 });
  console.error(`ok: ${name}`);
};

// ── Scenarios ──────────────────────────────────────────────────────────────

/** For whoever is signed in there. */
async function addPattern(page, title) {
  const csrf = decodeURIComponent((await page.context().cookies(base)).find(cookie => cookie.name === 'knitting_csrf').value);
  const made = await page.request.post(`${base}/api/recipes`, { headers: { 'X-CSRF-Token': csrf }, multipart: {
    title, files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) },
  } });
  assert.equal(made.status(), 200, await made.text());
  return (await made.json()).id;
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => { server.listen(0, '127.0.0.1', resolve); });
  base = `http://127.0.0.1:${server.address().port}`;
  const elsewhere = await chromium.launch();
  let context = await launch();
  let page = await visit(context);
  const ids = {};
  let recipe;

  try {
    await scenario('setup: one pattern, three projects', async () => {
      await setUp(page, owner);
      await page.locator('.login-btn').click();
      await page.locator('.app-shell').waitFor();
      recipe = await addPattern(page, 'Offline square');
      for (const name of ['Blue', 'Green', 'Red']) {
        ids[name] = (await api(page, 'POST', '/api/projects', { recipe_id: recipe, name, status: 'active', creation_key: `creation-${name}-key` })).id;
      }
      await addMember(page, base, member);
      assert.equal(new Set(database('SELECT DISTINCT revision_id FROM project_sessions').flat()).size, 1, 'all pinned to one revision');
    });

    await scenario('keep two projects of one pattern', async () => {
      await openProject(page, 'Blue');
      await press(page, 'round', 'add one', 3);
      await notes(page).fill('Blue: 4 mm hook');
      await section(page).fill('Border');
      await state(page, 'saved');
      await page.locator('.offline-control').click();
      await shot(page, '01-keep-dialog');
      await dialog(page, 'Keep offline').getByRole('button', { name: 'Keep offline' }).click();
      await page.locator('.offline-control[data-keep="ready"]').waitFor();
      await sleep(300);
      await shot(page, '02-kept');
      await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).last().click();
      await openProject(page, 'Green');
      await press(page, 'row', 'add one', 2);
      await notes(page).fill('Green: leave out the border');
      await state(page, 'saved');
      await keep(page);
      await kept(page);
      const { assets, kept: rows } = await stored(page);
      assert.deepEqual(rows.map(row => [row.detail.name, row.state]).sort(), [['Blue', 'ready'], ['Green', 'ready']]);
      // Files as they arrived are recorded too. The workbench does not show them, so they are not downloaded.
      const recorded = database("SELECT id, sha256, size, role FROM pattern_revision_assets WHERE role<>'source'");
      for (const name of ['Blue', 'Green']) {
        const own = assets.filter(asset => asset.project === ids[name]);
        assert.deepEqual(own.map(asset => [asset.asset, asset.sha256, asset.data]).sort(), recorded.map(([id, sha256, size]) => [id, sha256, size]).sort(), `${name}: every pinned file, complete`);
      }
      evidence.kept_files = recorded.map(([, , size, role]) => ({ role, size }));
      const { total, usage } = await page.evaluate(async () => ({ total: (await navigator.storage.estimate()).quota, usage: (await navigator.storage.estimate()).usage }));
      evidence.storage = { quota: total, usage, persisted: await page.evaluate(() => navigator.storage.persisted()) };
    });

    part('use');
    await scenario('worker and manifest are served and registered', async () => {
      const worker = await page.request.get(`${base}/sw.js`);
      assert.match(worker.headers()['content-type'], /javascript/);
      assert.equal(worker.headers()['cache-control'], 'no-cache');
      const link = await page.locator('link[rel=manifest]').getAttribute('href');
      const manifest = await (await page.request.get(base + link)).json();
      assert.deepEqual([manifest.start_url, manifest.scope, manifest.display], ['/', '/', 'standalone']);
      for (const icon of manifest.icons) assert.equal((await page.request.get(new URL(icon.src, base).href)).headers()['content-type'], 'image/png');
      const registration = await page.evaluate(async () => {
        const ready = await navigator.serviceWorker.ready;
        return { scope: ready.scope, script: ready.active.scriptURL };
      });
      assert.deepEqual(registration, { scope: `${base}/`, script: `${base}/sw.js` });
      const cdp = await context.newCDPSession(page);
      const { installabilityErrors } = await cdp.send('Page.getInstallabilityErrors');
      evidence.installability = installabilityErrors.map(error => error.errorId);
      for (const missing of ['/assets/gone-12345678.js', '/gone.js', '/gone.webmanifest']) {
        const answer = await page.request.get(base + missing);
        assert.equal(answer.status(), 404, `${missing} must not be answered with the app page`);
        assert(!(await answer.text()).includes('<html'));
      }
    });

    await scenario('a new browser start without any connection', async () => {
      await context.close();
      proxy.up = false;
      context = await launch({ offline: true });
      page = await visit(context);
      await bar(page, "You're offline.").waitFor();
      await menu(page, 'Social').click();
      // 03051e5 took the project card off Home (now the Social page); Home still opens without a connection, and the
      // two kept projects are counted on Projects below (ST-173).
      await page.locator('.home-page').waitFor();
      assert.equal(await page.locator('.needs-connection').count(), 0, 'Home opens without a connection');
      const fonts = await page.evaluate(async () => {
        await document.fonts.ready;
        return [...document.fonts].filter(font => font.status === 'loaded').map(font => font.family.replace(/"/g, ''));
      });
      assert(fonts.includes('DM Sans') && fonts.includes('Playfair Display'), `fonts: ${fonts}`);
      await sleep(400);
      await shot(page, '03-home-without-connection');
      await menu(page, 'Projects').click();
      await card(page, 'Blue').waitFor();
      assert.equal(await page.locator('.projects-page .project-card').count(), 2, 'only kept projects are offered');
      await sleep(300);
      await shot(page, '04-projects-without-connection');
      // Offline My Library asks for a connection, so its button is pressed as it is, without waiting for its page (ST-173).
      await page.locator('[data-nav=library]:visible').first().click();
      await page.locator('.needs-connection').waitFor();
      await shot(page, '05-needs-connection');
    });

    const clicked = {};
    await scenario('work on both projects offline, through reloads and a restart', async () => {
      await openProject(page, 'Blue');
      const images = await pagesRendered(page);
      assert(images.every(image => image.source === 'blob' && image.dark > 100), JSON.stringify(images));
      evidence.offline_pages = images;
      await shows(page, 'round', 3);
      assert.equal(await notes(page).inputValue(), 'Blue: 4 mm hook');
      await press(page, 'round', 'add one', 4);       // 7
      await press(page, 'round', 'undo', 5);          // 2: also a click from before the connection was lost
      await press(page, 'round', 'redo', 2);          // 4
      await press(page, 'stitch', 'add one', 6);
      await press(page, 'stitch', 'take one off');    // 5
      await shows(page, 'round', 4);
      await notes(page).fill('Blue: 4 mm hook, written offline');
      await section(page).fill('Corner');
      await page.locator('.pattern-scroll').hover();
      for (let i = 0; i < 60 && !(await page.locator('.pattern-count').innerText()).startsWith('Page 3'); i += 1) { await page.mouse.wheel(0, 120); await sleep(40); }
      await state(page, 'device');
      await sleep(300);
      await shot(page, '06-desktop-workbench-without-connection');
      await openProject(page, 'Green');
      await shows(page, 'row', 2);
      await shows(page, 'round', 0);
      await press(page, 'row', 'undo');
      await press(page, 'row', 'add one', 10);        // 11
      await notes(page).fill('Green: changed offline');
      await state(page, 'device');

      const check = async () => {
        await openProject(page, 'Blue');
        await shows(page, 'round', 4);
        await shows(page, 'stitch', 5);
        assert.equal(await notes(page).inputValue(), 'Blue: 4 mm hook, written offline');
        assert.equal(await section(page).inputValue(), 'Corner');
        await page.locator('.pattern-count', { hasText: 'Page 3' }).waitFor();
        await pagesRendered(page);
        await state(page, 'device');
        await openProject(page, 'Green');
        await shows(page, 'row', 11);
        assert.equal(await notes(page).inputValue(), 'Green: changed offline');
      };
      await page.reload();
      await heading(page, 'Green').waitFor();         // comes back to the project that was open
      await check();
      await context.close();
      context = await launch({ offline: true });
      page = await visit(context);
      await check();
      await menu(page, 'Projects').click();
      await card(page, 'Green').filter({ hasText: 'Row 11' }).waitFor();
      await card(page, 'Blue').filter({ hasText: 'Corner' }).waitFor();
      const { outbox, drafts } = await stored(page);
      for (const name of ['Blue', 'Green']) clicked[name] = outbox.filter(row => row.project === ids[name]).sort((a, b) => a.order - b.order);
      assert.deepEqual([clicked.Blue.length, clicked.Green.length], [18, 11]);
      assert.equal(new Set(outbox.map(row => row.id)).size, 29);
      assert.deepEqual(drafts.map(row => `${row.project === ids.Blue ? 'Blue' : 'Green'} ${row.name}`).sort(), ['Blue notes', 'Blue place', 'Green notes']);
    });

    await scenario('mobile size without connection, and a project that was not kept', async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await openProject(page, 'Blue');
      await pagesRendered(page);
      await sleep(300);
      await shot(page, '07-mobile-workbench-without-connection');
      const { width, content } = await page.evaluate(() => ({ width: innerWidth, content: document.documentElement.scrollWidth }));
      assert(content <= width, `horizontal overflow ${content} > ${width}`);
      const user = (await stored(page)).kept[0].user;
      await page.evaluate(([key, value]) => localStorage.setItem(key, value),
        [`knitting_app_resume_v1_${user}`, JSON.stringify({ activeView: 'projects', projectId: ids.Red, unsent: true })]);
      await page.reload();
      await page.locator('.projects-empty', { hasText: 'not kept on this device' }).waitFor();
      await shot(page, '08-mobile-project-not-kept');
      await page.setViewportSize({ width: 1280, height: 800 });
    });

    await scenario('reconnect with lost answers and two windows: every click counts once', async () => {
      const before = Object.fromEntries(['Blue', 'Green'].map(name => [name, eventsOf(ids[name]).length]));
      const second = await visit(context);
      await openProject(page, 'Blue');
      await openProject(second, 'Blue');
      await shows(second, 'round', 4);
      const lost = [lose(isEvent, 3), lose(entry => entry.method === 'PUT' && entry.url.endsWith('/notes')), lose(entry => entry.method === 'PUT' && entry.url.endsWith('/position'))];
      proxy.log.length = 0;
      await connect(context);
      await poll(() => lost.every(rule => rule.times === 0), 'answers get lost');
      await Promise.all([page.reload(), second.reload()]);   // in the middle of it
      await poll(async () => { const rows = await stored(page); return rows.outbox.length === 0 && rows.drafts.length === 0; }, 'queue drains');
      for (const tab of [page, second]) {
        await heading(tab, 'Blue').waitFor();
        await shows(tab, 'round', 4);
        await shows(tab, 'stitch', 5);
        await state(tab, 'saved');
      }
      for (const name of ['Blue', 'Green']) {
        const events = assertLedger(ids[name]).slice(before[name]);
        assert.deepEqual(events.map(([id, kind]) => [id, kind]), clicked[name].map(change => [change.id, change.kind]), `${name}: same events, same order`);
        assert.deepEqual(events.map(event => event[4]), clicked[name].map(change => change.target ?? null), `${name}: same undo and redo targets`);
      }
      assert.deepEqual([countersOf(ids.Blue).round, countersOf(ids.Blue).stitch, countersOf(ids.Green).row], [4, 5, 11]);
      assert.equal(notesOf(ids.Blue)[0], 'Blue: 4 mm hook, written offline');
      assert.deepEqual(placeOf(ids.Blue), ['Corner', 2]);
      assert.equal(notesOf(ids.Green)[0], 'Green: changed offline');
      const sent = proxy.log.filter(isEvent);
      evidence.reconnect = { events_sent: sent.length, answers_lost: proxy.log.filter(entry => entry.lost).length, events_recorded: clicked.Blue.length + clicked.Green.length };
      assert(sent.length > 29, 'some events really were sent again');
      await second.close();

      const device = await otherDevice(elsewhere);
      await openProject(device, 'Blue');
      await shows(device, 'round', 4);
      assert.equal(await notes(device).inputValue(), 'Blue: 4 mm hook, written offline');
      assert.equal(await section(device).inputValue(), 'Corner');
      await device.locator('.pattern-count', { hasText: 'Page 3' }).waitFor();
      await device.context().close();
    });

    await scenario('clicks in two windows at once', async () => {
      const second = await visit(context);
      await openProject(page, 'Green');
      await openProject(second, 'Green');
      const before = eventsOf(ids.Green).length;
      await Promise.all([press(page, 'repeat', 'add one', 8), press(second, 'repeat', 'add one', 8)]);
      for (const tab of [page, second]) { await shows(tab, 'repeat', 16); await state(tab, 'saved'); }
      assert.equal(assertLedger(ids.Green).length - before, 16);
      await second.close();
    });

    await scenario('work from the earlier version in localStorage is taken over once', async () => {
      await menu(page, 'Social').click();
      await disconnect(context);
      const user = (await stored(page)).kept[0].user;
      const prefix = `stitch_project_v1:${user}:${ids.Green}`;
      const [revision] = [notesOf(ids.Green)[1]];
      const old = [
        { id: 'legacy-click-0001', kind: 'delta', counter: 'stitch', delta: 3, order: 1 },
        { id: 'legacy-click-0002', kind: 'delta', counter: 'stitch', delta: 4, order: 2 },
        { id: 'legacy-undo-00001', kind: 'undo', counter: 'stitch', order: 3 },
      ];
      await page.evaluate(([start, items, base, stranger]) => {
        for (const item of items) localStorage.setItem(`${start}:count:${item.id}`, JSON.stringify(item));
        localStorage.setItem(`${start}:draft:notes`, JSON.stringify({ base, value: 'Green: from the old version' }));
        localStorage.setItem(`${start}:count:damaged-00001`, '{"id":"damaged-00001","ki');
        localStorage.setItem(`stitch_project_v1:somebody-else:${stranger}:count:foreign-00001`, '{"id":"foreign-00001","kind":"delta","counter":"row","delta":1,"order":1}');
        localStorage.setItem('unrelated', 'stays');
      }, [prefix, old, revision, ids.Green]);
      // An upgrade that was interrupted after storing the first record and before removing the old one.
      await page.evaluate(([row]) => new Promise((resolve, reject) => {
        const request = indexedDB.open('stitch-studio');
        request.onsuccess = () => {
          const tx = request.result.transaction('outbox', 'readwrite');
          tx.objectStore('outbox').put(row);
          tx.oncomplete = () => { request.result.close(); resolve(); };
          tx.onerror = () => reject(tx.error);
        };
      }), [{ ...old[0], user, project: ids.Green }]);
      await page.reload();
      await bar(page, "couldn't be read").waitFor();
      const keys = await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('stitch_project_v1') || key === 'unrelated').sort());
      // Settings of this device's display live beside them, so that signing out forgets them too; the takeover leaves them alone.
      assert.deepEqual(keys.filter(key => !/:(?:dock|keys|step-size)$|:preferences:/.test(key)), [`${prefix}:count:damaged-00001`, `stitch_project_v1:somebody-else:${ids.Green}:count:foreign-00001`, 'unrelated'].sort());
      const { outbox, drafts } = await stored(page);
      assert.deepEqual(outbox.sort((a, b) => a.order - b.order).map(row => row.id), old.map(item => item.id));
      assert.equal(drafts[0].value, 'Green: from the old version');
      await bar(page, "couldn't be read").getByRole('button').click();
      await dialog(page, 'Unreadable changes').locator('pre', { hasText: 'damaged-00001' }).waitFor();
      await dialog(page, 'Unreadable changes').getByRole('button', { name: 'Remove them' }).click();
      await connect(context);
      // Nobody wrote down whether the library was restored since then, so a different text on the server is a question.
      await openProject(page, 'Green');
      await page.locator('.notes-panel').getByRole('button', { name: 'Keep mine' }).click();
      await poll(async () => (await stored(page)).outbox.length + (await stored(page)).drafts.length === 0, 'old work is sent');
      assert.deepEqual(assertLedger(ids.Green).slice(-3).map(event => event[0]), old.map(item => item.id));
      assert.equal(countersOf(ids.Green).stitch, 3);
      assert.equal(notesOf(ids.Green)[0], 'Green: from the old version');
      assert.equal(database("SELECT COUNT(*) FROM project_counter_events WHERE event_id='foreign-00001'")[0][0], 0);
    });

    part('decisions');
    await scenario('the same notes changed elsewhere: both versions survive, clicks still arrive', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      await disconnect(context);
      await notes(page).fill('From the train');
      await section(page).fill('On the train');
      await press(page, 'repeat', 'add one', 5);
      await state(page, 'device');
      const device = await otherDevice(elsewhere);
      await openProject(device, 'Blue');
      await notes(device).fill('From the tablet');
      await section(device).fill('On the tablet');
      await press(device, 'repeat', 'add one', 2);
      await state(device, 'saved');
      await connect(context);
      await page.locator('.notes-panel .project-question', { hasText: 'From the tablet' }).waitFor();
      await page.locator('.workbench-messages .project-question', { hasText: 'On the tablet' }).waitFor();
      await shows(page, 'repeat', 7);
      await state(page, 'attention');
      await poll(() => countersOf(ids.Blue).repeat === 7, 'the clicks arrive although questions are open');
      assert.deepEqual([notesOf(ids.Blue)[0], placeOf(ids.Blue)[0], countersOf(ids.Blue).repeat], ['From the tablet', 'On the tablet', 7]);
      await shot(page, '09-conflict');
      await disconnect(context);
      await page.reload();
      await page.locator('.notes-panel .project-question', { hasText: 'From the tablet' }).waitFor();
      assert.equal(await notes(page).inputValue(), 'From the train');
      assert.equal(await section(page).inputValue(), 'On the train');
      await connect(context);
      await state(page, 'attention');
      await page.getByRole('button', { name: 'Keep both' }).click();
      await page.getByRole('button', { name: 'Stay here' }).click();
      await state(page, 'saved');
      assert.deepEqual([notesOf(ids.Blue)[0], placeOf(ids.Blue)[0]], ['From the tablet\n\nFrom the train', 'On the train']);
      assertLedger(ids.Blue);
      await device.context().close();
    });

    await scenario('the library goes back to a backup under open pages and kept copies', async () => {
      // What a restore does to the records, without its steps: scripts/smoke_compose.py --suite household takes those.
      const green = ids.Blue, restored = { body: 'In the backup', section: 'Backup sleeve' };
      const [library] = database("SELECT value FROM app_settings WHERE key='library_id'")[0];
      const { row = 0 } = countersOf(green), [{ length }, [, notesAt]] = [eventsOf(green), notesOf(green)];
      const at = database('SELECT counter_revision, version, name FROM project_sessions WHERE id=?', green)[0];
      await page.locator('.offline-control[data-keep="ready"]').waitFor();
      const second = await visit(context), deaf = await faulty(context, { deaf: true });   // the last one hears nothing from the others
      await openProject(second, 'Blue');
      await openProject(deaf, 'Blue');
      await press(page, 'row', 'add one', 3);
      for (const text of ['one', 'two', 'three']) { await notes(page).fill(text); await notes(page).blur(); await state(page, 'saved'); await poll(() => notesOf(green)[0] === text, text); }
      await shows(second, 'row', row + 3);
      await poll(async () => (await stored(page)).kept.find(item => item.project === green).detail?.notes.body === 'three', 'the kept copy is ahead');
      database('DELETE FROM project_counter_events WHERE id IN (SELECT id FROM project_counter_events WHERE project_id=? ORDER BY id DESC LIMIT 3)', green);
      database("UPDATE project_counters SET value=? WHERE project_id=? AND key='row'", row, green);
      database('UPDATE project_sessions SET counter_revision=?, version=?, name=? WHERE id=?', ...at.slice(0, 2), 'Blue again', green);
      // The same number that this browser has, and other words: only the name of the library tells them apart.
      database('UPDATE project_notes SET body=? WHERE project_id=?', restored.body, green);
      database('UPDATE project_positions SET section=? WHERE project_id=?', restored.section, green);
      // Its regular question to the server would tell the deaf window. That answer does not come.
      const polls = { match: entry => entry.url === '/api/work-queue' && entry.library === library, times: 99, before: new Promise(() => undefined) };
      proxy.rules.push(polls);
      database("UPDATE app_settings SET value='another-library' WHERE key='library_id'");
      assert.equal(eventsOf(green).length, length);

      await notes(second).fill('Written over old words');
      await notes(second).blur();
      for (const tab of [second, page]) {
        await heading(tab, 'Blue again').waitFor();
        await shows(tab, 'row', row);
        await tab.locator('.notes-panel .project-question', { hasText: restored.body }).waitFor();
        assert.equal(await notes(tab).inputValue(), 'Written over old words');
        assert.equal(await section(tab).inputValue(), restored.section);
      }
      assert.deepEqual([notesOf(green)[0], notesOf(green)[1]], [restored.body, notesAt + 3], 'nothing was saved over it');
      await press(page, 'row', 'add one');
      for (const tab of [second, page]) await shows(tab, 'row', row + 1);
      await second.getByRole('button', { name: 'Keep both' }).click();
      for (const tab of [second, page]) await state(tab, 'saved');
      assert.equal(notesOf(green)[0], `${restored.body}\n\nWritten over old words`);
      assertLedger(green);
      await page.locator('.offline-control[data-keep="ready"]').waitFor();
      await poll(async () => {
        const { detail } = (await stored(page)).kept.find(item => item.project === green);
        return detail?.name === 'Blue again' && detail.notes.body === notesOf(green)[0] && detail.counters.items.find(item => item.key === 'row').value === row + 1;
      }, 'the kept copy is the restored project');
      // It still shows the old place and has its number, which is also the number of the restored one.
      await heading(deaf, /^Blue(?! again)/).waitFor();
      await section(deaf).fill('Sleeve from before');
      await section(deaf).blur();
      await heading(deaf, 'Blue again').waitFor();
      await deaf.locator('.workbench-messages .project-question', { hasText: restored.section }).waitFor();
      assert.equal(placeOf(green)[0], restored.section);
      await deaf.getByRole('button', { name: 'Stay here' }).click();
      await poll(() => placeOf(green)[0] === 'Sleeve from before', 'the decision is saved');
      polls.times = 0;
      await deaf.close();
      await second.close();

      // For what follows: the old name and count again. Going back is the same thing once more.
      await counter(page, 'row').getByRole('button', { name: /undo/ }).click();
      await state(page, 'saved');
      await poll(() => countersOf(green).row === row, 'the click is undone');
      const blue = await api2(page, 'GET', `/api/projects/${green}`);
      await api2(page, 'PUT', `/api/projects/${green}`, { version: blue.version, name: 'Blue' });
      database("UPDATE app_settings SET value=? WHERE key='library_id'", library);
      await page.reload();
      await heading(page, 'Blue').waitFor();
      await page.locator('.offline-control[data-keep="ready"]').waitFor();
      await state(page, 'saved');
    });

    await scenario('the last page is remembered, also when the message before it is slow', async () => {
      let slow = true;
      await page.route('**/api/auth/navigation-progress', async route => {
        if (route.request().method() === 'PUT' && slow) { slow = false; await sleep(1_000); }
        await route.continue();
      });
      await openProject(page, 'Blue');
      const place = () => JSON.parse(database('SELECT data_json FROM app_navigation_progress WHERE user_id=(SELECT user_id FROM project_sessions WHERE id=?)', ids.Blue)[0][0]).projectId;
      await sleep(1_500);
      await poll(() => place() === ids.Blue, 'the server has the project, not the list before it');
      await page.unroute('**/api/auth/navigation-progress');
      await page.reload();
      await heading(page, 'Blue').waitFor();
    });

    await scenario('refused clicks wait for a decision and block nothing', async () => {
      await disconnect(context);
      await press(page, 'row', 'add one', 2);
      await state(page, 'device');
      const device = await otherDevice(elsewhere);
      const blue = await api2(device, 'GET', `/api/projects/${ids.Blue}`);
      await api2(device, 'PUT', `/api/projects/${ids.Blue}`, { version: blue.version, status: 'completed' });
      await notes(page).fill('Still writing');
      await connect(context);
      await page.locator('.refused-counts li').nth(1).waitFor();
      await poll(() => notesOf(ids.Blue)[0] === 'Still writing', 'notes are saved all the same');
      await state(page, 'attention');
      await page.reload();
      await page.locator('.refused-counts li', { hasText: 'Row +1' }).first().waitFor();
      await shot(page, '10-refused-clicks');
      await page.locator('.workbench-status').selectOption('active');
      await page.waitForTimeout(500);
      await page.getByRole('button', { name: 'Try again' }).click();
      await state(page, 'saved');
      assert.equal(countersOf(ids.Blue).row, 2);
      assertLedger(ids.Blue);
      await device.context().close();
    });

    await scenario('a deleted project: what was not sent is shown, not lost', async () => {
      await openProject(page, 'Red');
      await keep(page);
      await kept(page);
      await disconnect(context);
      await notes(page).fill('Never sent');
      await press(page, 'row', 'add one', 2);
      await state(page, 'device');
      const device = await otherDevice(elsewhere);
      await api2(device, 'DELETE', `/api/recipes/${recipe}/sessions/${ids.Red}`);
      await device.context().close();
      await connect(context);
      await page.locator('.leftover', { hasText: 'Counter changes: 2' }).waitFor();
      await page.locator('.leftover pre', { hasText: 'Never sent' }).waitFor();
      await shot(page, '11-deleted-project');
      await menu(page, 'Projects').click();
      await page.locator('.left-behind').getByRole('button', { name: 'Red' }).click();
      await page.locator('.leftover').getByRole('button', { name: 'Remove them' }).click();
      await card(page, 'Blue').waitFor();
      assert.equal(await page.locator('.left-behind').count(), 0);
      const rows = await stored(page);
      for (const name of ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs']) assert.equal(rows[name].filter(row => row.project === ids.Red).length, 0, name);
      assert.equal(rows.kept.length, 2);
    });

    await scenario('an expired session sends nothing until the same person signs in', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      await disconnect(context);
      await press(page, 'row', 'add one', 3);
      await notes(page).fill('Waiting for me');
      await state(page, 'device');
      const waiting = (await stored(page)).outbox.map(row => row.id).sort();
      database("UPDATE sessions SET expires_at='2000-01-01T00:00:00'");
      proxy.log.length = 0;
      await connect(context);
      await bar(page, 'Your sign-in has ended').waitFor();
      await shot(page, '12-session-ended');
      await sleep(3_000);
      assert.equal(proxy.log.filter(entry => isSave(entry) && entry.status < 400).length, 0, 'nothing was accepted');
      assert.equal(countersOf(ids.Blue).row, 2);
      await page.reload();
      await page.locator('.login-card', { hasText: 'Changes that were not sent are still on this device' }).waitFor();
      await shot(page, '13-sign-in-with-waiting-changes');
      await disconnect(context);
      await page.reload();
      await page.locator('.login-card', { hasText: 'Your sign-in has ended' }).waitFor();   // a refusal is not covered up offline
      await connect(context);

      // Somebody else signs in on this browser.
      proxy.log.length = 0;
      await page.reload();
      await signIn(page, member);
      await page.locator('.app-shell').waitFor();
      await menu(page, 'Projects').click();
      await page.locator('.projects-empty').waitFor();
      assert.equal(await page.locator('.project-card, .left-behind').count(), 0);
      await sleep(2_000);
      assert.equal(proxy.log.filter(isSave).length, 0, 'the other person sends nothing of it');
      assert.deepEqual((await stored(page)).outbox.map(row => row.id).sort(), waiting, 'and it is still there');
      // Even a request that names the wrong person is refused by the server itself.
      const mixed = await page.evaluate(async ([url, id]) => {
        const csrf = document.cookie.split('; ').find(item => item.startsWith('knitting_csrf=')).split('=')[1];
        const answer = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': decodeURIComponent(csrf), 'X-Stitch-User': id }, body: '{"event_id":"mixed-up-0001","kind":"delta","counter":"row","delta":1}' });
        return [answer.status, (await answer.json()).detail.code];
      }, [`/api/projects/${ids.Blue}/counter-events`, (await stored(page)).kept[0].user]);
      assert.deepEqual(mixed, [401, 'different_user']);
      await disconnect(context);
      await page.reload();
      await page.locator('.login-card', { hasText: 'no project is kept on this device' }).waitFor();   // not the owner's projects
      await connect(context);
      await page.reload();
      await page.locator('.app-shell').waitFor();
      await signOut(page);
      await page.locator('.login-card').waitFor();
      assert.deepEqual((await stored(page)).outbox.map(row => row.id).sort(), waiting, 'their sign-out leaves it alone');

      await signIn(page, owner);
      await poll(async () => { const rows = await stored(page); return rows.outbox.length + rows.drafts.length === 0; }, 'the owner returns and it is sent');
      assert.equal(countersOf(ids.Blue).row, 5);
      assert.equal(notesOf(ids.Blue)[0], 'Waiting for me');
      assertLedger(ids.Blue);
    });

    await scenario('sign in again on top of open work', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      database("UPDATE sessions SET expires_at='2000-01-01T00:00:00'");
      await press(page, 'row', 'add one');
      await page.locator('.save-state[data-save="problem"]').waitFor();
      await bar(page, 'Your sign-in has ended').getByRole('button', { name: 'Sign in again' }).click();
      await signIn(page, owner);
      await state(page, 'saved');
      await heading(page, 'Blue').waitFor();
      assert.equal(countersOf(ids.Blue).row, 6);
    });

    await scenario('signing out with unsent work asks first, and then clears every window', async () => {
      await disconnect(context);
      await press(page, 'row', 'add one');
      await state(page, 'device');
      const second = await visit(context);
      await second.locator('.app-shell').waitFor();
      await signOut(second);
      const question = dialog(second, 'Sign Out');
      await question.locator('li', { hasText: 'Blue: 1 unsent' }).waitFor();
      await question.getByText('The server session ends as soon as').waitFor();
      await sleep(300);
      await shot(second, '14-sign-out-without-connection');
      await question.getByRole('button', { name: 'Cancel' }).click();
      assert.equal((await stored(second)).outbox.length, 1);
      await shows(page, 'row', 7);
      const cookie = (await context.cookies(base)).find(item => item.name === 'knitting_session').value;
      await signOut(second);
      await dialog(second, 'Sign Out').getByRole('button', { name: 'Discard them and sign out' }).click();
      for (const tab of [page, second]) await tab.locator('.login-card', { hasText: 'signed out on this device' }).waitFor();
      const rows = await stored(second);
      for (const name of ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs']) assert.deepEqual(rows[name], [], name);
      assert.equal(rows.meta[0].user, null);
      await page.reload();
      await page.locator('.login-card').waitFor();
      const alive = () => database('SELECT COUNT(*) FROM sessions WHERE token=?', cookie)[0][0];
      assert.equal(alive(), 1, 'the server cannot know yet');
      await connect(context);
      await page.reload();
      await page.locator('.login-card').waitFor();
      await poll(() => alive() === 0, 'the server session ends');
      assert.equal(await page.locator('.app-shell').count(), 0, 'no way back in without signing in');
      assert.equal(countersOf(ids.Blue).row, 6, 'the discarded click was never sent');
      await second.close();
    });

    part('storage');
    await scenario('answers that arrive after signing out restore nothing', async () => {
      await signOut(page);
      await signIn(page, owner);
      await openProject(page, 'Blue');
      let release;
      const hold = new Promise(resolve => { release = resolve; });
      const held = { match: entry => entry.url.includes('/assets/') && entry.user !== null, times: 5, hold };
      proxy.rules.push(held);
      await keep(page);
      // A window that does not hear about the others, like a suspended tab. Only the database can stop it.
      const deaf = await context.newPage();
      await deaf.addInitScript(() => { delete window.BroadcastChannel; });
      await deaf.goto(base);
      await openProject(deaf, 'Green');
      await keep(deaf);
      await poll(() => held.times < 4, 'two downloads are on their way');
      const slow = { match: entry => entry.method === 'GET' && entry.url === `/api/projects/${ids.Blue}`, times: 5, hold };
      proxy.rules.push(slow);
      await page.evaluate(id => { void fetch(`/api/projects/${id}`); }, ids.Blue);
      await page.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();
      const second = await visit(context);
      await second.locator('.app-shell').waitFor();
      await signOut(second);
      for (const tab of [page, second]) await tab.locator('.login-card').waitFor();
      assert.equal(await heading(deaf, 'Green').count(), 1, 'this window still knows nothing');
      release();
      held.times = slow.times = 0;
      await sleep(1_500);
      await deaf.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click().catch(() => undefined);
      await press(deaf, 'row', 'add one').catch(() => undefined);
      await sleep(1_500);
      await deaf.close();
      const rows = await stored(page);
      for (const name of ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs']) assert.deepEqual(rows[name], [], name);
      const files = await cached(page);
      assert(files.length > 10 && files.every(file => !file.startsWith('/api') && !file.startsWith('/data')), files.join());
      evidence.cache_after_sign_out = files.length;
      const left = await page.evaluate(() => Object.keys(localStorage).sort());
      assert(left.every(key => !key.includes(ids.Blue) && !key.startsWith('knitting_app_resume')), left.join());
      await second.close();
    });

    await scenario('storage failures are visible, and nothing stored is lost', async () => {
      await signIn(page, owner);
      await openProject(page, 'Blue');
      await state(page, 'saved');
      await page.evaluate(() => {
        const { put } = IDBObjectStore.prototype;
        window.brokenStores = [];
        IDBObjectStore.prototype.put = function broken(...args) {
          if (window.brokenStores.includes(this.name)) throw new DOMException('no room', 'QuotaExceededError');
          return put.apply(this, args);
        };
      });
      const start = countersOf(ids.Blue).round;
      // A download that runs out of room, with a change waiting.
      proxy.rules.push({ match: isEvent, times: 99, status: 503 });
      await press(page, 'round', 'add one');
      await state(page, 'device');
      await page.evaluate(() => { window.brokenStores = ['assets']; });
      await keep(page);
      await dialog(page, 'Keep offline').getByText('not enough room').waitFor();
      await shot(page, '15-no-room-for-copy');
      let rows = await stored(page);
      assert.deepEqual([rows.assets.length, rows.kept[0].state, rows.outbox.length], [0, 'failed', 1]);
      await page.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();

      // A click and text that cannot be stored.
      proxy.rules.push({ match: entry => entry.url.endsWith('/notes'), times: 99, status: 503 });
      await page.evaluate(() => { window.brokenStores = ['assets', 'outbox', 'drafts']; });
      await press(page, 'round', 'add one');
      await notes(page).fill('Only in this window');
      await state(page, 'unstored');
      await shows(page, 'round', start + 2);
      await shot(page, '16-not-stored');
      rows = await stored(page);
      assert.deepEqual([rows.outbox.length, rows.drafts.length], [1, 0], 'the stored click is untouched');
      await page.evaluate(() => { window.brokenStores = []; });
      await poll(async () => { const now = await stored(page); return now.outbox.length === 2 && now.drafts.length === 1; }, 'stored once there is room again');
      await state(page, 'device');
      proxy.rules.forEach(rule => { rule.times = 0; });
      await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
      await state(page, 'saved');
      assert.equal(countersOf(ids.Blue).round, start + 2);
      assert.equal(notesOf(ids.Blue)[0], 'Only in this window');
      assertLedger(ids.Blue);
      await keep(page);
      await kept(page);
    });

    await scenario('a click that cannot be stored is not sent; later it goes out once, under one id', async () => {
      const tab = await faulty(context);
      await openProject(tab, 'Blue');
      await state(tab, 'saved');
      const before = eventsOf(ids.Blue).length, value = countersOf(ids.Blue).stitch;
      await fault(tab, 'fail-puts', 'outbox');
      proxy.log.length = 0;
      await press(tab, 'stitch', 'add one', 2);
      await press(tab, 'stitch', 'undo');
      await state(tab, 'unstored');
      await shows(tab, 'stitch', value + 1);
      await sleep(6_000);   // longer than a storage retry
      await tab.locator('.save-state').getByRole('button', { name: 'Try now' }).click();
      await sleep(500);
      await state(tab, 'unstored');
      assert.equal(proxy.log.filter(isEvent).length, 0, 'the server was there, and nothing was sent');
      assert.equal(eventsOf(ids.Blue).length, before);
      await shot(tab, '17-count-waits-for-storage');

      const lost = lose(isEvent);
      const down = { match: isEvent, times: 9_999, status: 503 };   // and nothing gets through after that
      proxy.rules.push(down);
      await fault(tab, 'fail-puts', null);
      await poll(() => lost.times === 0, 'sent without being asked, and the answer gets lost');
      const waiting = (await stored(tab)).outbox.sort((a, b) => a.order - b.order);
      assert.equal(waiting.length, 3, 'all of it was stored first');
      await poll(() => eventsOf(ids.Blue).length === before + 1, 'the server counted the one whose answer was lost');
      await tab.reload();
      down.times = 0;
      await heading(tab, 'Blue').waitFor();
      await state(tab, 'saved');
      await shows(tab, 'stitch', value + 1);
      const recorded = assertLedger(ids.Blue).slice(before);
      assert.deepEqual(recorded.map(event => [event[0], event[1], event[4]]), waiting.map(row => [row.id, row.kind, row.target ?? null]));
      const sent = proxy.log.filter(isEvent).map(entry => entry.body).filter(body => body.includes(waiting[0].id));
      assert(sent.length >= 2 && new Set(sent).size === 1, 'the repeated request is the same one');
      evidence.unstored_click = { requests_while_unstored: 0, repeated_request: JSON.parse(sent[0]), recorded_once: recorded.length === 3 };
      await tab.close();
    });

    part('downloads');
    await scenario('a real quota, and an interrupted download', async () => {
      const cdp = await context.newCDPSession(page);
      await openProject(page, 'Green');
      await page.locator('.offline-control').click();
      await dialog(page, 'Keep offline').getByRole('button', { name: 'Remove from this device' }).click();
      await page.locator('.offline-control[data-keep="none"]').waitFor();
      // Chromium does not tell pages about this limit: estimate() stays generous and only the write is refused.
      const { usage } = await cdp.send('Storage.getUsageAndQuota', { origin: base });
      await cdp.send('Storage.overrideQuotaForOrigin', { origin: base, quotaSize: usage + 20_000 });
      await sleep(32_000);   // and IndexedDB uses its last known figure for half a minute
      await keep(page);
      await dialog(page, 'Keep offline').getByText('not enough room').waitFor();
      let rows = await stored(page);
      assert.equal(rows.assets.filter(asset => asset.project === ids.Green).length, 0, 'the unfinished copy makes room');
      assert.equal(rows.kept.find(row => row.project === ids.Blue).state, 'ready', 'the other project stays available');
      await cdp.send('Storage.overrideQuotaForOrigin', { origin: base });
      const hold = new Promise(() => undefined);
      const stuck = { match: entry => entry.url.includes('/assets/') && entry.user !== null && stuck.seen++ >= 2, seen: 0, times: 99, hold };
      proxy.rules.push(stuck);
      await dialog(page, 'Keep offline').getByRole('button', { name: 'Download again' }).click();
      await dialog(page, 'Keep offline').getByText(/Downloading 2 of/).waitFor();
      await shot(page, '18-downloading');
      await page.reload();
      stuck.times = 0;
      await page.locator('.offline-control[data-keep="interrupted"]').waitFor();
      proxy.log.length = 0;
      await keep(page);
      await kept(page);
      const fetched = proxy.log.filter(entry => entry.url.includes('/assets/') && entry.user !== null).length;
      assert(fetched > 0 && fetched < database("SELECT COUNT(*) FROM pattern_revision_assets WHERE role<>'source'")[0][0], 'only what was missing is fetched again');
      const cancelled = { match: entry => entry.url.includes('/assets/') && entry.user !== null, times: 99, hold };
      await page.locator('.offline-control').click();
      await dialog(page, 'Keep offline').getByRole('button', { name: 'Remove from this device' }).click();
      await page.locator('.offline-control[data-keep="none"]').waitFor();
      proxy.rules.push({ match: cancelled.match, times: 1, damage: true });
      await keep(page);
      await dialog(page, 'Keep offline').getByText('arrived damaged').waitFor();
      assert.equal((await stored(page)).kept.find(row => row.project === ids.Green).state, 'failed');
      await page.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();
      proxy.rules.push(cancelled);
      await keep(page);
      await poll(() => cancelled.times < 99, 'a download is on its way');
      await dialog(page, 'Keep offline').getByRole('button', { name: 'Stop the download' }).click();
      await page.locator('.offline-control[data-keep="none"]').waitFor();
      cancelled.times = 0;
      assert.equal((await stored(page)).assets.filter(asset => asset.project === ids.Green).length, 0);
      await page.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();
      await keep(page);
      await kept(page);
    });

    await scenario('files that the browser removed are noticed', async () => {
      await openProject(page, 'Blue');
      const before = await stored(page);
      const needed = before.kept.find(row => row.project === ids.Blue).assets;   // not the small picture for lists
      const victim = before.assets.find(asset => asset.project === ids.Blue && needed.includes(asset.asset) && asset.type.startsWith('image/'));
      await page.evaluate(([key]) => new Promise(resolve => {
        const request = indexedDB.open('stitch-studio');
        request.onsuccess = () => {
          const tx = request.result.transaction('assets', 'readwrite');
          tx.objectStore('assets').delete(key);
          tx.oncomplete = () => { request.result.close(); resolve(); };
        };
      }), [[victim.user, victim.project, victim.asset]]);
      await page.reload();
      await page.locator('.offline-control[data-keep="incomplete"]').waitFor();
      await disconnect(context);
      await page.reload();
      await page.locator('.projects-empty', { hasText: 'not kept on this device' }).waitFor();
      await menu(page, 'Projects').click();
      await card(page, 'Green').waitFor();
      assert.equal(await card(page, 'Blue').count(), 0);
      await connect(context);
      await card(page, 'Blue').waitFor();
      await openProject(page, 'Blue');
      await keep(page);
      await kept(page);
    });

    part('unsent');
    await scenario('a browser that refuses storage altogether keeps counts in the window until it can store them', async () => {
      const closed = await context.newPage();
      await closed.addInitScript(() => {
        window.refuse = true;
        const { open } = IDBFactory.prototype;
        IDBFactory.prototype.open = function refusing(...args) {
          if (window.refuse) throw new DOMException('denied', 'SecurityError');
          return open.apply(this, args);
        };
      });
      await closed.goto(base);
      await bar(closed, 'not storing changes').waitFor();
      await openProject(closed, 'Green');
      const start = countersOf(ids.Green).row;
      await notes(closed).fill('Written without storage');
      await poll(() => notesOf(ids.Green)[0] === 'Written without storage', 'text can still be saved online');
      await state(closed, 'saved');
      await closed.locator('.offline-control').click();
      await dialog(closed, 'Keep offline').getByRole('button', { name: 'Keep offline' }).click();
      await dialog(closed, 'Keep offline').getByText('could not store the files').waitFor();
      assert.equal(await closed.locator('.offline-control').getAttribute('data-keep'), 'failed');
      await closed.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();
      proxy.log.length = 0;
      await press(closed, 'row', 'add one', 2);
      await state(closed, 'unstored');
      await shot(closed, '19-storage-refused');
      await signOut(closed);
      await dialog(closed, 'Sign Out').locator('li', { hasText: '1 unsent' }).waitFor();   // asked about, although stored nowhere
      await dialog(closed, 'Sign Out').getByText("We can't read this browser's saved work right now").waitFor();
      await dialog(closed, 'Sign Out').getByRole('button', { name: 'Cancel' }).click();
      await openProject(closed, 'Green');
      await shows(closed, 'row', start + 2);
      assert.equal(proxy.log.filter(isEvent).length, 0);
      assert.equal(countersOf(ids.Green).row, start);
      await closed.evaluate(() => { window.refuse = false; });
      await poll(() => countersOf(ids.Green).row === start + 2, 'stored and sent as soon as the browser allows it');
      await state(closed, 'saved');
      await closed.close();
      assert.equal((await stored(page)).kept.length, 2, 'the offline copies were not touched');
      assertLedger(ids.Green);
    });

    await scenario('a project opens while earlier work is being sent', async () => {
      await openProject(page, 'Green');
      await state(page, 'saved');
      const start = countersOf(ids.Green).row;
      const down = { match: isEvent, times: 9_999, status: 503 };
      proxy.rules.push(down);
      await press(page, 'row', 'add one');
      await state(page, 'device');
      await page.goto('about:blank');
      const next = await context.newPage();
      await next.addInitScript(() => {
        const free = new Promise(resolve => { window.free = resolve; });
        const { request } = LockManager.prototype;
        LockManager.prototype.request = async function waiting(...args) { await free; return request.apply(this, args); };
      });
      await next.goto(base);
      await openProject(next, 'Green');
      await next.locator('.pattern-page img').first().waitFor();
      await shows(next, 'row', start + 1);
      down.times = 0;
      await next.evaluate(() => window.free());
      await state(next, 'saved');
      assert.equal(countersOf(ids.Green).row, start + 1);
      assertLedger(ids.Green);
      await next.close();
      await page.goto(base);
      await page.locator('.app-shell').waitFor();
    });

    await scenario('unsent work that cannot be read is never taken for nothing', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      const down = { match: isSave, times: 9_999, status: 503 };
      proxy.rules.push(down);
      await press(page, 'row', 'add one', 2);
      await notes(page).fill('From the window before');
      await poll(async () => (await stored(page)).drafts.length === 1, 'stored');
      const before = await stored(page);
      const untouched = async (where, what) => {
        const rows = await stored(where);
        assert.deepEqual(rows.outbox.map(row => row.id).sort(), before.outbox.map(row => row.id).sort(), what);
        assert.deepEqual(rows.drafts.map(row => row.value), ['From the window before'], what);
        assert.equal(rows.kept.length, 2, what);
        assert.equal((await where.request.get(`${base}/api/auth/me`)).status(), 200, `${what}: still signed in`);
      };
      await page.goto('about:blank');   // only storage knows about this work now

      const tab = await faulty(context);
      await openProject(tab, 'Green');
      const question = dialog(tab, 'Sign Out');
      await fault(tab, 'fail-unsent', 1);
      await signOut(tab);
      await question.getByText("We can't read this browser's saved work right now").waitFor();
      await sleep(1_000);
      await untouched(tab, 'sign-out after one failed look');
      assert.equal(await question.getByRole('button', { name: 'Send first' }).count(), 0);
      await shot(tab, '20-unsent-work-unknown');
      await question.getByRole('button', { name: 'Try now' }).click();
      await question.locator('li', { hasText: 'Blue: 3 unsent' }).waitFor();
      await fault(tab, 'fail-unsent', 2);
      await question.getByRole('button', { name: 'Send first' }).click();
      await question.getByText("We can't read this browser's saved work right now").waitFor();
      await untouched(tab, 'sending first, without knowing what there is');
      await question.getByRole('button', { name: 'Cancel' }).click();

      // The look finds nothing, but by the time of the removal there is something: it stops, and asks.
      await fault(tab, 'hide-unsent', 1);
      await fault(tab, 'hide-drafts', 1);
      await tab.locator('.btn-logout').click();
      await question.locator('li', { hasText: 'Blue: 3 unsent' }).waitFor();
      await untouched(tab, 'work that turned up after the look');
      await question.getByRole('button', { name: 'Cancel' }).click();

      await openProject(tab, 'Blue');
      await tab.locator('.offline-control[data-keep="ready"]').click();
      await fault(tab, 'fail-unsent', 1);
      await dialog(tab, 'Keep offline').getByRole('button', { name: 'Remove from this device' }).click();
      const removal = dialog(tab, 'Remove from this device');
      await removal.getByText("We can't read this browser's saved work right now").waitFor();
      await sleep(500);
      await untouched(tab, 'removing a copy after one failed look');
      await removal.getByRole('button', { name: 'Try now' }).click();
      await removal.locator('li', { hasText: 'Blue: 3 unsent' }).waitFor();
      await fault(tab, 'fail-deletes', 1);
      await removal.getByRole('button', { name: 'Discard them and remove' }).click();
      await removal.getByText("We couldn't remove everything").waitFor();
      await untouched(tab, 'a removal that failed');
      await fault(tab, 'fail-deletes', null);
      await removal.getByRole('button', { name: 'Cancel' }).click();
      const start = countersOf(ids.Blue).row;
      down.times = 0;
      await tab.close();
      await page.goto(base);
      await openProject(page, 'Blue');
      await state(page, 'saved');
      assert.equal(countersOf(ids.Blue).row, start + 2);
      assert.equal(notesOf(ids.Blue)[0], 'From the window before');
      assertLedger(ids.Blue);
    });

    await scenario('a failed clean-up after one person never touches the work of another', async () => {
      const rowsOf = async (where, user) => Object.fromEntries(Object.entries(await stored(where)).filter(([name]) => name !== 'meta')
        .map(([name, rows]) => [name, rows.filter(row => row.user === user).map(row => row.id ?? row.asset ?? row.value ?? row.project).sort()]));
      await openProject(page, 'Blue');
      await disconnect(context);
      const start = countersOf(ids.Blue).row;
      await press(page, 'row', 'add one', 2);
      await notes(page).fill('The owner is not finished');
      await state(page, 'device');
      await poll(async () => (await stored(page)).drafts.length === 1, 'stored');
      const ownerId = (await stored(page)).kept[0].user;
      const owners = await rowsOf(page, ownerId);
      assert.deepEqual([owners.outbox.length, owners.drafts.length, owners.kept.length], [2, 1, 2]);
      database("UPDATE sessions SET expires_at='2000-01-01T00:00:00'");
      await connect(context);
      await page.goto('about:blank');

      const tab = await faulty(context);
      await signIn(tab, member);
      await tab.locator('.app-shell').waitFor();
      const mine = (await api(tab, 'POST', '/api/projects', { recipe_id: await addPattern(tab, 'Their square'), name: 'Mine', status: 'active', creation_key: 'creation-Mine-key' })).id;
      const memberId = (await api(tab, 'GET', '/api/auth/me')).id;
      await tab.reload();   // the app reopens the last page: its list may be older than this project
      await tab.locator('.app-shell').waitFor();
      await openProject(tab, 'Mine');
      await keep(tab);
      await kept(tab);
      // Not 503: after that every window with waiting work asks the server who is here, at a moment of its own.
      const down = { match: isEvent, times: 9_999, status: 500 };
      proxy.rules.push(down);
      await press(tab, 'row', 'add one');
      await state(tab, 'device');
      // Windows that hear nothing from the others. Two of them will ask the server who is here at a bad moment.
      const deaf = await faulty(context, { deaf: true });
      await openProject(deaf, 'Mine');
      const [asksBefore, asksBetween] = [await faulty(context, { deaf: true }), await faulty(context, { deaf: true })];
      for (const other of [asksBefore, asksBetween]) await other.locator('.app-shell').waitFor();
      const askWhoIsHere = other => other.evaluate(() => { window.dispatchEvent(new Event('offline')); });
      const answered = (from, url) => proxy.log.slice(from).some(entry => entry.url === url && entry.status === 200);
      const members = await rowsOf(tab, memberId);

      await fault(tab, 'fail-deletes', 1);
      await signOut(tab);
      await dialog(tab, 'Sign Out').locator('li', { hasText: 'Mine: 1 unsent' }).waitFor();
      await sleep(1_000);
      let answer, end;
      const asked = proxy.log.length;
      proxy.rules.push({ match: entry => entry.url === '/api/auth/me', times: 1, hold: new Promise(resolve => { answer = resolve; }) });
      await askWhoIsHere(asksBefore);
      await poll(() => answered(asked, '/api/auth/me'), 'the server said who is here, before the sign-out');
      proxy.rules.push({ match: entry => entry.url === '/api/auth/logout', times: 1, before: new Promise(resolve => { end = resolve; }) });
      await dialog(tab, 'Sign Out').getByRole('button', { name: 'Discard them and sign out' }).click();
      await poll(() => proxy.log.slice(asked).some(entry => entry.url === '/api/auth/logout'), 'the sign-out is on its way');
      const between = proxy.log.length;
      await askWhoIsHere(asksBetween);
      await poll(() => answered(between, '/api/auth/me'), 'the server still knew this person');
      await asksBetween.locator('.login-card').waitFor();
      end();
      const told = () => tab.locator('.login-card', { hasText: 'could not remove your offline copies yet' }).waitFor();
      await told();
      answer();
      await asksBefore.locator('.login-card').waitFor();
      assert.equal((await stored(tab)).meta[0].user.id, memberId, 'nothing could be changed in the database');
      assert.equal(await tab.evaluate(id => localStorage.getItem(`stitch_leaving_v1:${id}`), memberId), 'discard', 'an old answer does not open the door again');
      for (const other of [asksBefore, asksBetween]) await other.close();
      await shot(tab, '21-clean-up-failed');
      assert.deepEqual(await rowsOf(tab, ownerId), owners, 'nothing of the owner is gone');
      assert.deepEqual(await rowsOf(tab, memberId), members, 'and the failure is not called a success');
      assert.equal((await tab.request.get(`${base}/api/auth/me`)).status(), 401, 'the server session has ended');

      // A window that heard nothing can add nothing.
      down.times = 0;
      proxy.log.length = 0;
      await press(deaf, 'row', 'add one');
      await state(deaf, 'unstored');
      await sleep(1_000);
      assert.deepEqual(await rowsOf(tab, memberId), members);
      assert.equal(proxy.log.filter(entry => isEvent(entry) && entry.status < 400).length, 0);
      await deaf.close();

      // The door stays closed, without a connection too.
      await disconnect(context);
      await tab.reload();
      await told();
      assert.equal(await tab.locator('.app-shell').count(), 0);
      await connect(context);
      await tab.reload();
      await told();

      // The same person comes back while it still cannot be removed: what they gave up stays given up.
      await signIn(tab, member);
      await tab.locator('.app-shell').waitFor();
      await openProject(tab, 'Mine');
      await shows(tab, 'row', 0);
      await sleep(3_000);
      assert.equal(eventsOf(mine).length, 0);
      await signOut(tab);
      await dialog(tab, 'Sign Out').getByText("We can't read this browser's saved work right now").waitFor();
      await dialog(tab, 'Sign Out').getByRole('button', { name: 'Discard them and sign out' }).click();
      await told();

      // The owner returns, and nothing is missing.
      await signIn(tab, owner);
      await poll(async () => { const rows = await rowsOf(tab, ownerId); return rows.outbox.length + rows.drafts.length === 0; }, 'the work of the owner is sent');
      assert.equal(countersOf(ids.Blue).row, start + 2);
      assert.equal(notesOf(ids.Blue)[0], 'The owner is not finished');
      assertLedger(ids.Blue);
      await fault(tab, 'fail-deletes', null);
      await tab.reload();
      await tab.locator('.app-shell').waitFor();
      assert.deepEqual(await rowsOf(tab, memberId), { assets: [], drafts: [], kept: [], outbox: [], records: [], runs: [] }, 'tried again on the next start');
      assert.deepEqual((await rowsOf(tab, ownerId)).kept, owners.kept);
      assert.deepEqual((await rowsOf(tab, ownerId)).assets, owners.assets);
      assert.equal(await tab.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('stitch_leaving')).length), 0);
      assert.equal(eventsOf(mine).length, 0, 'the discarded count was never sent');
      await tab.close();
      await page.goto(base);
      await page.locator('.app-shell').waitFor();
    });

    await scenario('signing out can send the waiting changes first', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      const start = countersOf(ids.Blue).row;
      const down = { match: isEvent, times: 999, status: 503 };
      proxy.rules.push(down);
      await press(page, 'row', 'add one', 2);
      await state(page, 'device');
      await signOut(page);
      const question = dialog(page, 'Sign Out');
      await question.getByRole('button', { name: 'Send first' }).click();
      await question.locator('.project-error').waitFor();   // still not possible: nobody is signed out
      assert.equal((await stored(page)).outbox.length, 2);
      down.times = 0;
      await question.getByRole('button', { name: 'Send first' }).click();
      await page.locator('.login-card').waitFor();
      assert.equal(countersOf(ids.Blue).row, start + 2);
      const rows = await stored(page);
      for (const name of ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs']) assert.deepEqual(rows[name], [], name);
      assert.equal((await page.request.get(`${base}/api/auth/me`)).status(), 401);
      await signIn(page, owner);
      await page.locator('.app-shell').waitFor();
    });

    part('versions');
    await scenario('a new app version waits for a decision and keeps unsent work', async () => {
      await openProject(page, 'Blue');
      await state(page, 'saved');
      const start = countersOf(ids.Blue).round;
      const second = await visit(context);
      await openProject(second, 'Green');
      proxy.rules.push({ match: isEvent, times: 999, status: 503 });
      await press(page, 'round', 'add one', 2);
      await state(page, 'device');
      for (const tab of [page, second]) await tab.evaluate(() => { window.sameWindow = true; });
      proxy.worker = text => text.replace(/"version": "[0-9a-f]+"/, '"version": "test-next-version"');
      await page.evaluate(async () => { await (await navigator.serviceWorker.ready).update(); });
      await bar(page, 'new version').waitFor();
      await shot(page, '22-update-ready');
      await sleep(1_500);
      assert(await page.evaluate(() => window.sameWindow), 'nothing reloads on its own');
      await bar(page, 'new version').getByRole('button', { name: 'Update now' }).click();
      await page.waitForFunction(() => !window.sameWindow);
      await heading(page, 'Blue').waitFor();
      await shows(page, 'round', start + 2);
      await state(page, 'device');
      await bar(second, 'updated in another window').waitFor();
      assert(await second.evaluate(() => window.sameWindow), 'the other window is left alone');
      await press(second, 'round', 'add one', 3);
      await state(second, 'device');
      const names = await page.evaluate(() => caches.keys());
      assert(names.includes('stitch-shell-test-next-version') && names.length <= 2, names.join());
      proxy.rules.forEach(rule => { rule.times = 0; });
      for (const tab of [page, second]) { await tab.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); }); await state(tab, 'saved'); }
      assert.deepEqual([countersOf(ids.Blue).round, countersOf(ids.Green).round], [start + 2, 3]);
      assertLedger(ids.Blue);
      assertLedger(ids.Green);

      // A later version also changes the database while this window still has it open: one past the version of now.
      await page.evaluate(() => new Promise((resolve, reject) => {
        const now = indexedDB.open('stitch-studio');
        now.onerror = () => reject(now.error);
        now.onsuccess = () => {
          const next = now.result.version + 1;
          now.result.close();
          const request = indexedDB.open('stitch-studio', next);
          request.onupgradeneeded = () => undefined;
          request.onsuccess = () => { request.result.close(); resolve(); };
          request.onerror = () => reject(request.error);
          request.onblocked = () => reject(new Error('the open window blocks the upgrade'));
        };
      }));
      proxy.log.length = 0;
      await press(second, 'round', 'add one');
      await second.locator('.save-state[data-save="unstored"]', { hasText: 'updated in another window' }).waitFor();
      await shows(second, 'round', 4);
      await sleep(6_000);
      assert.equal(proxy.log.filter(isEvent).length, 0, 'what cannot be stored is not sent');
      assert.equal(countersOf(ids.Green).round, 3);
      // Leaving would lose it, so the browser asks first.
      const asked = new Promise(resolve => { second.once('dialog', question => { resolve(question.type()); void question.accept(); }); });
      await second.close({ runBeforeUnload: true });
      assert.equal(await asked, 'beforeunload');
    });

    await scenario('an address without https keeps working online and explains the limit', async () => {
      const insecure = await context.newPage();
      const address = base.replace('127.0.0.1', 'stitch.test');
      await insecure.goto(address);
      assert.equal(await insecure.evaluate(() => window.isSecureContext), false);
      await signIn(insecure, owner);
      await openProject(insecure, 'Green');
      await press(insecure, 'round', 'add one');
      await state(insecure, 'saved');
      assert.equal(countersOf(ids.Green).round, 4);
      await insecure.locator('.offline-control').click();
      await dialog(insecure, 'Keep offline').getByText('needs a secure address').waitFor();
      assert(await dialog(insecure, 'Keep offline').getByRole('button', { name: 'Keep offline' }).isDisabled());
      await shot(insecure, '23-insecure-address');
      await insecure.close();
    });

    await scenario('a short loss of connection leaves an open pattern page alone', async () => {
      await openProject(page, 'Blue');
      await page.getByText('Open pattern page').click();
      const pattern = page.locator('[data-reading-surface]');   // the pattern page opens in the reader (ST-157; ST-173)
      await pattern.waitFor();
      await sleep(1_000);
      await pattern.evaluate(element => { element.sameElement = true; });   // a reload of the page's content would replace it, and unsaved text with it
      const noticed = page.waitForEvent('requestfailed', request => request.url().endsWith('/api/auth/me'));
      await disconnect(context);
      await noticed;
      await sleep(300);
      proxy.log.length = 0;
      await connect(context);
      await poll(() => proxy.log.some(entry => entry.url === '/api/auth/me' && entry.status === 200), 'the server is asked again');
      await sleep(1_500);
      assert.equal(await pattern.evaluate(element => element.sameElement), true);
    });

    part('visits');
    const question = tab => tab.getByRole('alertdialog');
    /** Whose window it is shows in its colours. */
    const belongsTo = (tab, who) => tab.locator(`html[data-colour-theme="${who === member ? 'terracotta' : 'studio'}"] .app-shell`).waitFor();
    const idOf = who => database('SELECT id FROM users WHERE username=?', who.username)[0][0];
    const navigation = who => database('SELECT data_json FROM app_navigation_progress WHERE user_id=?', idOf(who)).map(([text]) => JSON.parse(text))[0];
    const libraryId = () => database("SELECT value FROM app_settings WHERE key='library_id'")[0][0];
    const restoreAs = name => database("UPDATE app_settings SET value=? WHERE key='library_id'", name);
    const removals = () => proxy.log.filter(entry => entry.method === 'DELETE');
    /** Somebody else takes over in another window of this browser. */
    const takeOver = async (tab, who) => {
      await signOut(tab);
      await tab.locator('.login-card').waitFor();
      await signIn(tab, who);
      await belongsTo(tab, who);
    };
    /** What was sent since the last sign-out, and accepted, is from the person who is here now. */
    const onlyFrom = who => {
      const since = proxy.log.findLastIndex(entry => entry.url.endsWith('/auth/logout'));
      const others = proxy.log.slice(since).filter(entry => entry.method !== 'GET' && entry.status < 400 && !/\/auth\/(login|logout)$/.test(entry.url) && entry.user !== idOf(who));
      assert.deepEqual(others.map(({ method, url, user }) => [method, url, user]), []);
    };
    let other;

    await scenario('a question ends with the sign-in, the account or the library that it was asked in', async () => {
      await api(page, 'POST', `/api/projects/${ids.Blue}/counters`, { key: 'extra-5ec2e75ec2e7', label: 'Secret sleeve' });
      other = await visit(context);
      database("UPDATE users SET colour_theme='terracotta' WHERE username=?", member.username);
      const private_ = page.getByText('Secret sleeve');
      const asked = async () => {
        await openProject(page, 'Blue');
        await counter(page, 'extra-5ec2e75ec2e7').getByRole('button', { name: 'Remove Secret sleeve' }).click();
        await question(page).filter({ hasText: 'Secret sleeve' }).waitFor();
      };
      proxy.log.length = 0;

      await asked();
      await signOut(other);
      await page.locator('.login-card').waitFor();
      assert.deepEqual([await question(page).count(), await private_.count()], [0, 0], 'signed out in another window');
      await signIn(other, owner);
      await page.locator('.app-shell').waitFor();   // this window follows

      await asked();
      await takeOver(other, member);
      await belongsTo(page, member);
      await shot(page, '24-question-ended-with-the-account');
      assert.deepEqual([await question(page).count(), await private_.count()], [0, 0], 'somebody else took over');
      await takeOver(other, owner);
      await belongsTo(page, owner);

      // The administrator of the server sets a new password there, which ends every sign-in.
      await asked();
      owner.password = 'recovered-offline-password';
      execFileSync('docker', ['exec', '-i', container, 'python', '-m', 'app.cli', 'reset-password', owner.username, '--password-stdin'], { input: `${owner.password}\n` });
      await bar(page, 'Your sign-in has ended').waitFor();
      assert.equal(await question(page).count(), 0, 'the recovery ended the sign-in');
      await bar(page, 'Your sign-in has ended').getByRole('button', { name: 'Sign in again' }).click();
      await signIn(page, owner);
      await bar(page, 'Your sign-in has ended').waitFor({ state: 'detached' });
      await heading(page, 'Blue').waitFor();
      assert.equal(await question(page).count(), 0, 'and it does not come back');

      await asked();
      const library = libraryId();
      restoreAs('from-a-backup');
      await question(page).waitFor({ state: 'detached' });
      await heading(page, 'Blue').waitFor();
      await state(page, 'saved');
      restoreAs(library);
      await page.reload();

      assert.deepEqual(removals(), [], 'nobody agreed to anything');
      await asked();
      await question(page).getByRole('button', { name: 'Remove' }).click();
      await counter(page, 'extra-5ec2e75ec2e7').waitFor({ state: 'detached' });
      assert.deepEqual(removals().map(entry => entry.status), [200], 'asked anew, it works');
    });

    await scenario('a window that has not noticed yet cannot do it under the other account', async () => {
      const made = await page.request.post(`${base}/api/yarns`, { headers: await token(context), multipart: { name: 'Shared merino' } });
      assert.equal(made.status(), 200, await made.text());
      const yarn = (await made.json()).id;
      await api(page, 'PUT', '/api/auth/navigation-progress', { activeView: 'yarnDatabase', yarnId: yarn });
      await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('knitting_app_resume')).forEach(key => localStorage.removeItem(key)));
      const me = (await api(page, 'GET', '/api/auth/me')).id;
      const deaf = await faulty(context, { deaf: true });
      // ST-164: a new window opens the start page, and a reload in a window that was placed goes back to its place (ST-173).
      await deaf.waitForFunction(who => sessionStorage.getItem(`stitch_placed_${who}`) === '1', me);
      await deaf.evaluate(([key, value]) => localStorage.setItem(key, value),
        [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: 'yarnDatabase', yarnId: yarn, updatedAt: Date.now() })]);
      await deaf.reload();
      await deaf.locator('.yv-name', { hasText: 'Shared merino' }).waitFor();
      // Its regular question to the server would tell it. That answer does not come.
      const hold = new Promise(() => undefined), polls = { match: entry => entry.url === '/api/work-queue' && entry.user !== idOf(member), times: 99, before: hold };
      proxy.rules.push(polls);
      await deaf.getByRole('button', { name: 'Delete yarn' }).click();
      await question(deaf).waitFor();
      await takeOver(other, member);
      assert.equal(await question(deaf).count(), 1, 'it still knows nothing');
      proxy.log.length = 0;
      await question(deaf).getByRole('button', { name: 'Delete yarn' }).click();
      await belongsTo(deaf, member);   // the refusal tells it
      assert.deepEqual(removals().map(entry => entry.status), [401]);
      assert.equal(database('SELECT COUNT(*) FROM yarns WHERE id=?', yarn)[0][0], 1, 'the yarn is still there');
      assert.deepEqual([await question(deaf).count(), await deaf.getByText('Shared merino').count()], [0, 0], 'and no message about it for the other person');
      polls.times = 0;
      await deaf.close();
      await takeOver(other, owner);
      await belongsTo(page, owner);
    });

    await scenario('several steps after one question stop when the account or the library changes in between', async () => {
      const library = libraryId();
      for (const [change, back] of [
        [() => takeOver(other, member), () => takeOver(other, owner)],
        [async () => { restoreAs('from-a-backup'); }, async () => { restoreAs(library); }],
      ]) {
        const names = [1, 2, 3].map(number => `Short-lived ${number}`);
        for (const title of names) {
          const made = await page.request.post(`${base}/api/recipes`, { headers: await token(context), multipart: {
            title, files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) },
          } });
          assert.equal(made.status(), 200, await made.text());
        }
        await page.reload();
        await page.locator('.app-shell').waitFor();
        await menu(page, 'Patterns').click();
        // ST-165: every card has its own checkbox; there is no Select mode to turn on first.
        for (const title of names) await page.locator('.recipe-card-wrap', { hasText: title }).first().locator('input[type=checkbox]').check();
        let release;
        const first = { match: entry => entry.method === 'DELETE', times: 1, hold: new Promise(resolve => { release = resolve; }) };
        proxy.rules.push(first);
        proxy.log.length = 0;
        await page.locator('.selection-btn--danger').click();
        await question(page).getByRole('button', { name: 'Delete (3)' }).click();
        await poll(() => removals()[0]?.status === 200, 'the first one is deleted');
        const shell = await page.locator('.library-meta').elementHandle();
        await change();
        await poll(() => shell.evaluate(element => !element.isConnected), 'the window shows the new situation');
        release();
        await sleep(1_500);
        assert.equal(removals().length, 1, 'the others are not touched');
        assert.equal(await question(page).count(), 0);
        await back();
        await page.reload();
        await page.locator('.app-shell').waitFor();
        for (const [id] of database("SELECT id FROM recipes WHERE title LIKE 'Short-lived%'")) await api(page, 'DELETE', `/api/recipes/${id}`);
      }
    });

    await scenario('a place that waits to be saved is never saved for somebody else', async () => {
      const before = navigation(member), tabs = [page, await faulty(context, { deaf: true })];   // one that follows the others, and one that does not notice
      const releases = [];
      for (const tab of tabs) {
        await menu(tab, 'Social').click();
        await sleep(500);
        const slow = { match: entry => entry.method === 'PUT' && entry.url.endsWith('/navigation-progress'), times: 1, before: new Promise(resolve => { releases.push(resolve); }) };
        proxy.rules.push(slow);
        await menu(tab, 'Projects').click();
        await poll(() => slow.times === 0, 'the first save is on its way');
        await card(tab, 'Blue').click();   // this one waits for it
        await heading(tab, 'Blue').waitFor();
      }
      const polls = { match: entry => entry.url === '/api/work-queue' && entry.user !== idOf(member), times: 99, before: new Promise(() => undefined) };
      proxy.rules.push(polls);
      await takeOver(other, member);
      await belongsTo(page, member);
      assert.equal(await heading(tabs[1], 'Blue').count(), 1, 'it still shows the project');
      releases.forEach(release => release());
      await sleep(1_500);
      assert.deepEqual(navigation(member), before, 'the other person has their own place');
      await belongsTo(tabs[1], member);   // the refusal told it
      polls.times = 0;
      await tabs[1].close();
      onlyFrom(member);
      assert.equal(navigation(owner).activeView, 'settings', 'what came too late was refused: the owner signed out there, in the other window');
      const left = await page.evaluate(() => Object.keys(localStorage));
      assert(!left.includes(`knitting_app_resume_v1_${idOf(owner)}`), left.join());
      for (const tab of [page, other]) { await tab.reload(); await belongsTo(tab, member); }
      await takeOver(other, owner);
      await belongsTo(page, owner);
    });

    await scenario('a place in the library before a restore does not replace the one in the backup', async () => {
      const library = libraryId();
      let release;
      const slow = { match: entry => entry.method === 'PUT' && entry.url.endsWith('/navigation-progress'), times: 1, before: new Promise(resolve => { release = resolve; }) };
      proxy.rules.push(slow);
      await menu(page, 'Projects').click();
      await poll(() => slow.times === 0, 'the first save is on its way');
      await card(page, 'Blue').click();
      await heading(page, 'Blue').waitFor();
      const inBackup = { activeView: 'projects', projectId: ids.Green };
      database('UPDATE app_navigation_progress SET data_json=? WHERE user_id=?', JSON.stringify(inBackup), idOf(owner));
      restoreAs('from-a-backup');
      await poll(() => proxy.log.some(entry => entry.library === 'from-a-backup'), 'the window has noticed');
      release();
      await sleep(1_500);
      assert.deepEqual(navigation(owner), inBackup);
      // ST-164: the saved place opens on its own only for whoever starts where they left off, so this case chooses that,
      // and gives back the earlier choice after (ST-173). The old place in this tab leads nowhere after the restore.
      const chosen = await api(page, 'GET', '/api/me/preferences');
      await api(page, 'PUT', '/api/me/preferences', { schema: 1, base_version: chosen.version, start_page: 'resume' });
      await page.reload();
      await heading(page, 'Green').waitFor();
      const now = await api(page, 'GET', '/api/me/preferences');
      await api(page, 'PUT', '/api/me/preferences', { schema: 1, base_version: now.version, start_page: chosen.start_page });
      restoreAs(library);
      await page.reload();
      await page.locator('.app-shell').waitFor();
    });

    await scenario('counters and pattern pages that close save nothing into another account', async () => {
      const tables = ['app_knitting_tools', 'recipe_knitting_tools', 'recipe_viewer_progress', 'annotations'];
      const rows = who => tables.map(name => database(`SELECT * FROM ${name} WHERE user_id=?`, idOf(who)));
      const before = rows(member);
      const switched = async () => {
        await takeOver(other, member);
        await belongsTo(page, member);
        await sleep(1_500);
        onlyFrom(member);
        assert.deepEqual(rows(member), before);
        await takeOver(other, owner);
        await belongsTo(page, owner);
      };
      const loaded = page.waitForResponse(answer => answer.url().endsWith('/api/auth/knitting-tools'));
      await openTools(page);
      await loaded;
      await page.locator('.kt-panel--open .kt-counter-side').last().click();
      await poll(() => database('SELECT data_json FROM app_knitting_tools WHERE user_id=?', idOf(owner)).some(([text]) => JSON.parse(text).currentRow === 1), 'the owner has a count');
      await switched();

      await openProject(page, 'Blue');
      await page.getByText('Open pattern page').click();
      await page.locator('[data-reading-surface]').waitFor();
      await poll(() => rows(owner)[2].length === 1, 'the owner has a place in the pattern');
      await switched();
      const left = await page.evaluate(() => Object.keys(localStorage));
      assert(!left.some(key => key.startsWith('knitting_recipe_viewer_state_v1_')), left.join());
      await other.close();
    });

    // ── The same person signs in again on top of the open page ──
    part('recovery');
    /** The administrator of the server sets a new password there, which ends every sign-in. */
    let renewed = 0;
    const endSignIn = () => {
      owner.password = `recovered-${renewed += 1}-password`;
      execFileSync('docker', ['exec', '-i', container, 'python', '-m', 'app.cli', 'reset-password', owner.username, '--password-stdin'], { input: `${owner.password}\n` });
    };
    /** The password was set by somebody else and has to be replaced, for example after the account was recovered. */
    const demandChange = () => database("UPDATE users SET temporary_until=strftime('%Y-%m-%dT%H:%M:%S','now','+1 day') WHERE username=?", owner.username);
    const hasEnded = tab => bar(tab, 'Your sign-in has ended').waitFor();
    const signInAgain = async (tab, change = false) => {
      await bar(tab, 'Your sign-in has ended').getByRole('button', { name: 'Sign in again' }).click();
      await signIn(tab, owner);
      if (change) {
        owner.password = `chosen-${renewed += 1}-password`;
        await tab.locator('.login-form input[autocomplete="new-password"]').first().waitFor();
        for (const field of await tab.locator('.login-form input[autocomplete="new-password"]').all()) await field.fill(owner.password);
        await tab.locator('.login-form .login-btn').click();
      }
      await bar(tab, 'Your sign-in has ended').waitFor({ state: 'detached' });
    };
    const statusOf = project => database('SELECT status FROM project_sessions WHERE id=?', project)[0][0];
    const late = (match, kind) => {
      let release;
      const rule = { match, times: 1, [kind]: new Promise(resolve => { release = resolve; }) };
      proxy.rules.push(rule);
      return { rule, release };
    };
    const changes = since => proxy.log.slice(since).filter(entry => entry.method !== 'GET' && entry.status < 400 && !entry.url.startsWith('/api/auth/')).map(entry => `${entry.method} ${entry.url}`);

    for (const [how, end, change] of [['the sign-in ended', endSignIn, false], ['the password has to be changed', demandChange, true]]) {
      await scenario(`${how}: a late question from before is not asked after signing in again`, async () => {
        await openProject(page, 'Blue');
        await state(page, 'saved');
        const { release } = late(entry => entry.url.endsWith(`/projects/${ids.Blue}/materials`), 'content');
        await page.locator('.workbench-status').selectOption('completed');   // looks up what that frees, and then asks
        await poll(() => proxy.log.some(entry => entry.begun && entry.url.endsWith('/materials')), 'the first lines of the answer');
        end();
        await hasEnded(page);
        await notes(page).fill(`Typed while signed out (${how})`);
        await signInAgain(page, change);
        const since = proxy.log.length;
        release();
        await sleep(1_500);
        assert.equal(await question(page).count(), 0, 'nobody asks');
        assert.equal(statusOf(ids.Blue), 'active');
        await poll(() => notesOf(ids.Blue)[0] === `Typed while signed out (${how})`, 'what was typed is kept, and saved');
        assert.deepEqual(changes(since).filter(entry => !entry.endsWith('/notes')), []);
        const key = change ? 'extra-5ec2e75ec2e6' : 'extra-5ec2e75ec2e7';
        await api(page, 'POST', `/api/projects/${ids.Blue}/counters`, { key, label: 'Sleeve' });
        await page.reload();
        await counter(page, key).getByRole('button', { name: 'Remove Sleeve' }).click();
        await question(page).getByRole('button', { name: 'Remove' }).click();
        await counter(page, key).waitFor({ state: 'detached' });   // asked anew, it works
      });
    }

    await scenario('several steps after one question stop when the sign-in ends in between', async () => {
      const names = [1, 2, 3].map(number => `Short-lived ${number}`);
      for (const title of names) {
        const made = await page.request.post(`${base}/api/recipes`, { headers: await token(context), multipart: {
          title, files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) },
        } });
        assert.equal(made.status(), 200, await made.text());
      }
      await menu(page, 'Patterns').click();
      // ST-165: every card has its own checkbox; there is no Select mode to turn on first.
      for (const title of names) await page.locator('.recipe-card-wrap', { hasText: title }).first().locator('input[type=checkbox]').check();
      const since = proxy.log.length;
      const { release } = late(entry => entry.method === 'DELETE', 'content');
      await page.locator('.selection-btn--danger').click();
      await question(page).getByRole('button', { name: 'Delete (3)' }).click();
      await poll(() => proxy.log.some(entry => entry.begun && entry.method === 'DELETE'), 'the first one is deleted');
      endSignIn();
      await hasEnded(page);
      await signInAgain(page);
      release();
      await sleep(1_500);
      assert.equal(changes(since).filter(entry => entry.startsWith('DELETE')).length, 1, 'the others are not touched');
      assert.equal(await page.locator('.selection-btn--danger').isEnabled(), true, 'the page can be used');
      await page.reload();
      await page.locator('.app-shell').waitFor();
      for (const [id] of database("SELECT id FROM recipes WHERE title LIKE 'Short-lived%'")) await api(page, 'DELETE', `/api/recipes/${id}`);
    });

    await scenario('a save that waited since before is not sent, and what is on the page is', async () => {
      const rows = () => database('SELECT data_json FROM app_knitting_tools WHERE user_id=?', idOf(owner)).map(([text]) => JSON.parse(text).currentRow)[0];
      await menu(page, 'Social').click();
      await openTools(page);
      const count = page.locator('.kt-panel--open .kt-counter-side').last();
      await count.click();
      await poll(() => rows() === 1, 'one row is saved');
      const { rule, release } = late(entry => entry.method === 'PUT' && entry.url.endsWith('/navigation-progress'), 'before');
      await page.keyboard.press('Escape');
      await menu(page, 'Projects').click();
      await poll(() => rule.times === 0, 'the first place is on its way');
      await menu(page, 'Patterns').click();   // this one waits for it
      await openTools(page);
      endSignIn();
      await count.click();
      await hasEnded(page);
      await page.keyboard.press('Escape');
      const before = navigation(owner), since = proxy.log.length;
      await signInAgain(page);
      release();
      await poll(() => rows() === 2, 'the second row was still on the page, and is saved now');
      await sleep(1_000);
      assert.deepEqual(navigation(owner), before, 'the place from before is not');
      assert.deepEqual([...new Set(changes(since))], []);
    });

    await scenario('a drawing is not lost when it could not be loaded or saved', async () => {
      const drawn = () => JSON.parse(database('SELECT data FROM annotations WHERE user_id=?', idOf(owner))[0][0]);
      const strokes = entry => /\/annotations\//.test(entry.url);
      const open = async () => {
        await openProject(page, 'Blue');
        await page.getByText('Open pattern page').click();
        await editPattern(page);   // ST-157: drawing belongs to Edit
        await page.locator('.iac-canvas').first().waitFor();
      };
      const draw = async () => {
        if (!await page.locator('.iac-canvas.drawing').count()) await page.locator('.annotation-toggle').first().click();
        // The page may be scrolled, and the editor's sticky bars cover its top (ST-157/159): draw where the drawing
        // page itself is under the pointer at both ends of the line (ST-173).
        const spot = await page.locator('.iac-canvas').first().evaluate(canvas => {
          const box = canvas.getBoundingClientRect(), left = box.left + box.width / 4, right = box.left + box.width / 2;
          const on = (x, y) => canvas === document.elementFromPoint(x, y);
          for (let top = Math.max(box.top, 0) + 10; top + 90 < Math.min(box.bottom, innerHeight); top += 10) {
            if (on(left, top) && on(right, top + 80)) return { left, right, top };
          }
          return null;
        });
        assert.ok(spot, 'part of the drawing page shows');
        const { left, right, top } = spot;
        await page.mouse.move(left, top);
        await page.mouse.down();
        await page.mouse.move(right, top + 80, { steps: 4 });
        await page.mouse.up();
      };
      await open();
      await draw();
      await poll(() => drawn().length === 1, 'one line is saved');
      await menu(page, 'Social').click();
      const refused = { match: entry => entry.method === 'GET' && strokes(entry), times: 9, status: 503 };
      proxy.rules.push(refused);
      await open();
      await poll(() => refused.times < 9, 'the drawing could not be loaded');
      refused.times = 0;
      await menu(page, 'Social').click();
      await sleep(1_000);
      assert.equal(drawn().length, 1, 'an empty page does not replace it');

      // Drawn while the sign-in is over, which comes back in another window.
      other = await visit(context);
      await other.locator('.app-shell').waitFor();
      await open();
      await poll(() => page.locator('.annotation-toggle.has-marks').count(), 'the drawing is shown');
      endSignIn();
      await hasEnded(other);
      await draw();
      await sleep(500);
      assert.equal(drawn().length, 1, 'nothing is saved without a sign-in');
      await signInAgain(other);
      await poll(() => drawn().length === 2, 'the second line is saved, beside the first');
    });

    await scenario('a window follows when the same person signs in again in another one', async () => {
      await openProject(page, 'Blue');
      await api(page, 'POST', `/api/projects/${ids.Blue}/counters`, { key: 'extra-5ec2e75ec2e8', label: 'Cuff' });
      await page.reload();
      const remove = () => counter(page, 'extra-5ec2e75ec2e8').getByRole('button', { name: 'Remove Cuff' }).click();
      await remove();
      await question(page).waitFor();
      endSignIn();
      await hasEnded(other);
      await signInAgain(other);
      await question(page).waitFor({ state: 'detached' });   // whether it had noticed already or not
      await bar(page, 'Your sign-in has ended').waitFor({ state: 'detached' });
      await poll(async () => { await remove(); return question(page).count(); }, 'it can ask again');
      await disconnect(context);
      await bar(page, "You're offline.").waitFor();
      assert.equal(await question(page).count(), 1, 'losing the connection ends nothing');
      await connect(context);
      await bar(page, "You're offline.").waitFor({ state: 'detached' });
      await question(page).getByRole('button', { name: 'Remove' }).click();
      await counter(page, 'extra-5ec2e75ec2e8').waitFor({ state: 'detached' });
      await other.close();
    });

    // ── The same on a pattern page, which fills the window and so had no notice ──
    part('viewer');
    const ended = tab => tab.locator('.notice-bar:visible, .ended-notice:visible').filter({ hasText: 'Your sign-in has ended' }).last();
    const renew = async (tab, change = false, who = owner) => {
      await ended(tab).getByRole('button', { name: 'Sign in again' }).click();
      await signIn(tab, who);
      if (change) {
        owner.password = `chosen-${renewed += 1}-password`;
        await tab.locator('.login-form input[autocomplete="new-password"]').first().waitFor();
        for (const field of await tab.locator('.login-form input[autocomplete="new-password"]').all()) await field.fill(owner.password);
        await tab.locator('.login-form .login-btn').click();
      }
      await ended(tab).waitFor({ state: 'detached' });
    };
    const viewer = async (tab, id = recipe) => {
      await menu(tab, 'Patterns').click();
      await tab.locator('.recipe-card', { hasText: titleOf(id) }).first().click();
      await tab.locator('.viewer').waitFor();
      await editPattern(tab);   // ST-157: drawing, the tools and the text belong to Edit
      await tab.evaluate(() => { document.querySelector('.viewer').dataset.same = 'yes'; });   // gone when the page is built anew
    };
    const titleOf = id => database('SELECT title FROM recipes WHERE id=?', id)[0][0];
    const stayed = async tab => assert.equal(await tab.locator('.viewer[data-same="yes"]').count(), 1, 'the pattern stayed open');
    const inView = async item => {   // not only on the page, but in reach: nothing lies over it
      await item.waitFor();
      assert(await item.evaluate(element => { const { left, top, width, height } = element.getBoundingClientRect(); return element.contains(document.elementFromPoint(left + width / 2, top + height / 2)); }), 'nothing covers it');
    };
    const ways = [['the sign-in ended', endSignIn, false], ['the password has to be changed', demandChange, true]];

    for (const [how, end, change] of ways) {
      await scenario(`${how}: the pattern page says so, and keeps what is typed in the window over it`, async () => {
        await viewer(page);
        await readingMenu(page, '.viewer-action-btn[aria-label="Edit pattern"]');   // in the editor's More actions (ST-173)
        const edit = page.locator('.edit-modal'), before = titleOf(recipe), title = `Offline square, ${how}`;
        await edit.locator('#edit-title').fill(title);
        await edit.locator('#edit-notes').fill('Typed before it ended');
        end();
        await inView(ended(page).getByRole('button', { name: 'Sign in again' }));
        await shot(page, `viewer-01-window-${change ? 'change' : 'ended'}`);
        await edit.locator('#edit-notes').fill('Typed before and after it ended');
        await edit.getByRole('button', { name: 'Save Changes' }).click();
        await edit.locator('[role="alert"]').waitFor();   // refused, and still all there
        assert.equal(titleOf(recipe), before);
        const since = proxy.log.length;
        await renew(page, change);
        await stayed(page);
        assert.deepEqual([await edit.locator('#edit-title').inputValue(), await edit.locator('#edit-notes').inputValue()], [title, 'Typed before and after it ended']);
        await sleep(1_000);
        assert.deepEqual(changes(since).filter(entry => !entry.endsWith('/viewer-progress')), [], 'nothing but the place in the pattern is sent by itself');
        await edit.getByRole('button', { name: 'Save Changes' }).click();
        await edit.waitFor({ state: 'detached' });
        assert.deepEqual(database('SELECT title, description FROM recipes WHERE id=?', recipe)[0], [title, 'Typed before and after it ended']);
        await stayed(page);
      });
    }

    await scenario('text that is being written in the page is not given up to sign in', async () => {
      const made = await page.request.post(`${base}/api/recipes`, { headers: await token(context), multipart: {
        title: 'Written shawl', files: { name: 'shawl.txt', mimeType: 'text/plain', buffer: Buffer.from('Row 1: ch 20\n') },
      } });
      assert.equal(made.status(), 200, await made.text());
      ids.text = (await made.json()).id;
      await page.reload();
      await viewer(page, ids.text);
      // 29026f0: the editable copy has its own Edit beside its heading; the reader's document panel keeps only the history note (ST-173).
      await page.locator('[data-reader-panel="document"]').click();
      await page.locator('.recipe-reader-document .recipe-reader-hint').waitFor();
      await page.locator('.text-version-header .text-version-actions').getByRole('button', { name: 'Edit', exact: true }).click();
      const field = page.locator('textarea.text-version-editor');
      await field.fill('Row 1: ch 20\nRow 2: written while signed in\n');
      endSignIn();
      await inView(ended(page).getByRole('button', { name: 'Sign in again' }));
      assert.match(await ended(page).innerText(), /Keep this page open/);
      await field.fill('Row 1: ch 20\nRow 2: written while signed in, and after\n');
      await renew(page);
      assert.equal(await question(page).count(), 0, 'nobody is asked to give it up');
      await stayed(page);
      assert.equal(await field.inputValue(), 'Row 1: ch 20\nRow 2: written while signed in, and after\n');
      await page.locator('.text-version-panel').getByRole('button', { name: 'Save Changes' }).click();
      await field.waitFor({ state: 'detached' });
      assert.match(database('SELECT content_markdown FROM recipe_text_versions WHERE recipe_id=?', ids.text)[0][0], /signed in, and after/);
    });

    await scenario('full screen: the notice is in reach, and a drawing is saved afterwards', async () => {
      await viewer(page);
      await page.locator('.pdf-open-btn').click();
      await page.locator('.pdf-fullscreen .iac-canvas').first().waitFor();
      const drawn = () => JSON.parse(database('SELECT data FROM annotations WHERE user_id=? AND recipe_id=?', idOf(owner), recipe)[0]?.[0] ?? '[]');
      const draw = async y => {
        if (!await page.locator('.iac-canvas.drawing').count()) await page.locator('.annotation-toggle').first().click();
        const { x, width } = await page.locator('.iac-canvas').first().boundingBox();
        await page.mouse.move(x + width / 4, y);
        await page.mouse.down();
        await page.mouse.move(x + width / 2, y + 60, { steps: 4 });
        await page.mouse.up();
      };
      await draw(260);
      await poll(() => drawn().length === 1, 'the first line is saved');
      endSignIn();
      await inView(ended(page).getByRole('button', { name: 'Sign in again' }));
      await inView(page.locator('.pdf-open-btn'));   // and the way out of full screen as well
      await draw(380);
      await shot(page, 'viewer-02-full-screen');
      assert.equal(drawn().length, 1);
      await renew(page);
      await poll(() => drawn().length === 2, 'the second line is saved, beside the first');
      await stayed(page);
      assert.equal(await page.locator('.pdf-fullscreen').count(), 1, 'it is still full screen');
      await page.locator('.pdf-open-btn').click();
    });

    await scenario('tools over the pattern: counted on while the sign-in is over, saved once afterwards', async () => {
      const rounds = () => database('SELECT data_json FROM app_knitting_tools WHERE user_id=?', idOf(owner)).map(([text]) => JSON.parse(text).currentRow)[0] ?? 0;
      const first = rounds();
      await viewer(page);
      await page.locator('.viewer-action-btn[aria-label="Crochet tools"]').click();
      const count = page.locator('.kt-panel--open .kt-counter-side').last();
      await count.click();
      await poll(() => rounds() === first + 1, 'one row is saved');
      endSignIn();
      await inView(ended(page).getByRole('button', { name: 'Sign in again' }));
      await count.click();
      await count.click();
      await shot(page, 'viewer-03-tools');
      assert.equal(rounds(), first + 1);
      await renew(page);
      await poll(() => rounds() === first + 3, 'both rows are saved');
      await stayed(page);
      await page.keyboard.press('Escape');
    });

    await scenario('a late answer does not ask to delete the pattern after signing in again', async () => {
      await viewer(page);
      const { release } = late(entry => entry.method === 'GET' && entry.url.includes(`/api/recipes/${ids.text}/`) && entry.url.includes('project'), 'content');
      await viewer(page, ids.text);
      await readingMenu(page, '.viewer-action-btn.danger');   // Delete is in the editor's More actions (ST-173)
      await poll(() => proxy.log.some(entry => entry.begun && entry.url.includes(ids.text)), 'the first lines of the answer');
      endSignIn();
      await renew(page);
      const since = proxy.log.length;
      release();
      await sleep(1_500);
      assert.equal(await question(page).count(), 0, 'nobody asks');
      assert.deepEqual(changes(since).filter(entry => entry.startsWith('DELETE')), []);
      await readingMenu(page, '.viewer-action-btn.danger');   // Delete is in the editor's More actions (ST-173)
      await question(page).waitFor();   // asked anew, it works
      await page.keyboard.press('Escape');
      await stayed(page);
    });

    await scenario('another window, and starting anew while the sign-in is over', async () => {
      await viewer(page);
      await readingMenu(page, '.viewer-action-btn[aria-label="Edit pattern"]');   // in the editor's More actions (ST-173)
      await page.locator('.edit-modal #edit-notes').fill('Typed in the first window');
      other = await visit(context);
      await other.locator('.app-shell').waitFor();
      endSignIn();
      await inView(ended(page).getByRole('button', { name: 'Sign in again' }));
      await other.reload();   // here nothing was open that could stay
      await other.locator('.login-page', { hasText: 'ended' }).waitFor();
      await signIn(other, owner);
      await other.locator('[data-workshop=library]').waitFor();   // ST-164: signing in opens the start page, My Library (ST-173)
      await ended(page).waitFor({ state: 'detached' });
      await stayed(page);
      assert.equal(await page.locator('.edit-modal #edit-notes').inputValue(), 'Typed in the first window');
      await other.close();
      await page.locator('.edit-modal').getByRole('button', { name: 'Save Changes' }).click();
      await page.locator('.edit-modal').waitFor({ state: 'detached' });
    });

    await scenario('no connection is something else, and nothing typed is lost there either', async () => {
      await viewer(page);
      await readingMenu(page, '.viewer-action-btn[aria-label="Edit pattern"]');   // in the editor's More actions (ST-173)
      await page.locator('.edit-modal #edit-notes').fill('Typed without a connection');
      await disconnect(context);
      await page.locator('.notice-bar', { hasText: "You're offline." }).waitFor();
      assert.equal(await ended(page).count(), 0, 'the sign-in has not ended');
      await connect(context);
      await page.locator('.notice-bar', { hasText: "You're offline." }).waitFor({ state: 'detached' });
      await stayed(page);
      await page.locator('.edit-modal').getByRole('button', { name: 'Save Changes' }).click();
      await page.locator('.edit-modal').waitFor({ state: 'detached' });
      assert.equal(database('SELECT description FROM recipes WHERE id=?', recipe)[0][0], 'Typed without a connection');
    });

    await scenario('every window over a pattern says so, with its own way out still in reach', async () => {
      const made = await page.request.post(`${base}/api/recipes`, { headers: await token(context), multipart: {
        title: 'Photographed shawl', files: { name: 'photo.png', mimeType: 'image/png', buffer: await page.screenshot() },
      } });
      assert.equal(made.status(), 200, await made.text());
      ids.photo = (await made.json()).id;
      await page.reload();
      const top = name => ({ click: () => readingMenu(page, `.viewer-action-btn[aria-label="${name}"]`) }), button =   // in the editor's More actions (ST-173)
        name => page.getByRole('button', { name, exact: true }).locator('visible=true').first();
      const windows = [
        [recipe, 'history', top('Originals and versions')], [recipe, 'export', top('Export')], [recipe, 'project', button('Start another project')],
        [ids.text, 'reader', button('Focus reading')], [ids.photo, 'crop', button('Crop')], [ids.photo, 'adjust', button('Adjust image')],
      ];
      for (const [id, name, opener] of windows) {
        await viewer(page, id);
        await opener.click();
        const box = page.locator('[role="dialog"][aria-modal="true"]:not([inert])').last();
        await box.waitFor();
        await page.route('**/api/auth/me', route => route.fulfill({ status: 401, json: { detail: 'ended' } }));
        await page.route('**/api/work-queue', route => route.fulfill({ status: 401, json: { detail: 'ended' } }));
        for (const [width, height] of [[1280, 800], [390, 844], [320, 640]]) {
          await page.setViewportSize({ width, height });
          await inView(box.locator('.ended-notice button'));
          await inView(box.locator('button[aria-label="Close"], button[aria-label="Exit focus"]').first());
          const last = box.locator('footer button, .modal-footer button, .review-asset-footer button').last();
          if (await last.count()) await inView(last);
          if (width !== 320) await shot(page, `viewer-05-${name}-${width}`);
        }
        await page.unroute('**/api/auth/me');
        await page.unroute('**/api/work-queue');
        await page.setViewportSize({ width: 1280, height: 800 });
        await page.reload();
        await page.locator('.viewer').waitFor();
      }
    });

    await scenario('on a phone, dark, in every language', async () => {
      const sizes = [[390, 844], [320, 640]], csrf = await token(context), cases = [];
      for (const language of ['en', 'no', 'de', 'fr', 'es', 'hu']) {
        await page.request.put(`${base}/api/auth/settings`, { headers: csrf, data: { theme: 'dark', language, currency: 'EUR' } }).then(answer => assert(answer.ok(), 'settings'));
        await page.reload();
        await page.locator('.viewer').waitFor();
        Object.assign(csrf, await token(context));
        // Only this page hears that the sign-in has ended, so that one account does for all languages.
        await page.route('**/api/auth/me', route => route.fulfill({ status: 401, json: { detail: 'ended' } }));
        await page.route('**/api/work-queue', route => route.fulfill({ status: 401, json: { detail: 'ended' } }));
        const action = page.locator('.notice-bar button');
        await action.waitFor();
        for (const [width, height] of sizes) {
          await page.setViewportSize({ width, height });
          await inView(action);
          const found = await action.evaluate(element => ({ high: element.getBoundingClientRect().height, wide: document.documentElement.scrollWidth - innerWidth, text: element.textContent }));
          assert(found.high >= 44 && found.wide <= 0, `${language} ${width}: ${JSON.stringify(found)}`);
          cases.push(`${language} ${width}: ${found.text}`);
          if (language === 'de' || language === 'en') await shot(page, `viewer-04-phone-${language}-${width}`);
        }
        await page.unroute('**/api/auth/me');
        await page.unroute('**/api/work-queue');
        await page.setViewportSize({ width: 1280, height: 800 });
      }
      assert.equal(new Set(cases.map(text => text.split(': ')[1])).size, 6, cases.join());
      evidence.languages = cases;
      await page.request.put(`${base}/api/auth/settings`, { headers: csrf, data: { theme: 'light', language: 'en', currency: 'EUR' } });
      await page.reload();
      await page.locator('.viewer').waitFor();
    });

    await scenario('somebody else signs in there: nothing of the first person stays or is saved', async () => {
      await viewer(page);
      await readingMenu(page, '.viewer-action-btn[aria-label="Edit pattern"]');   // in the editor's More actions (ST-173)
      await page.locator('.edit-modal #edit-notes').fill('Only for the owner to see');
      endSignIn();
      const since = proxy.log.length, before = navigation(owner);
      await renew(page, false, member);
      await page.locator('.edit-modal').waitFor({ state: 'detached' });
      await page.locator('.viewer').waitFor({ state: 'detached' });
      await sleep(1_000);
      assert.equal(await page.getByText('Only for the owner to see').count(), 0);
      assert.deepEqual(changes(since).filter(entry => !entry.includes('navigation-progress')), []);
      assert.deepEqual(navigation(owner), before);
      assert.notEqual(database('SELECT description FROM recipes WHERE id=?', recipe)[0][0], 'Only for the owner to see');
    });

    assert(evidence.scenarios.length > 2, `there is no part "${wanted}"`);
    assert.deepEqual(problems, []);
    evidence.browser = `Chromium ${elsewhere.version()}`;
    evidence.result = 'PASS';
  } catch (error) {
    await Promise.all(context.pages().map((tab, index) => shot(tab, `failure-${wanted}-${index}`).catch(() => undefined)));
    if (problems.length) console.error(problems.join('\n'));
    throw error;
  } finally {
    await context.close().catch(() => undefined);
    await elsewhere.close();
    server.closeAllConnections();
    server.close();
    fs.rmSync(profile, { recursive: true, force: true });
  }
  console.log(JSON.stringify(evidence));
}

async function api2(page, method, url, data) {
  const csrf = (await page.context().cookies(target)).find(cookie => cookie.name === 'knitting_csrf');
  const answer = await page.request.fetch(target + url, { method, data, headers: { 'X-CSRF-Token': decodeURIComponent(csrf.value) } });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}

main().catch(error => { console.error(error); process.exit(1); });
