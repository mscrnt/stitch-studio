// Parts, reminders, working time and progress photos in a real browser, for two people: with and without a
// connection, through lost answers, an ended sign-in, changed clocks and full storage. Started by
// scripts/smoke_compose.py --suite progress, which owns the disposable servers. It prepares the
// accounts in "earlier", recreates the container before "after", and restores the backup of that phase into
// an empty volume. For "restored", that installation answers at the address that this browser already knows.
//   node scripts/test-progress-browser.cjs <earlier|before|after|restored> <container url> <folder with fixtures> <output dir> <container name>
// PROGRESS_STEPS=text runs only the steps of "before" whose name has that text, after the first one.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { chooseTools } = require('./workbench.cjs');

const [phase, target, fixtures, output, container] = process.argv.slice(2);
const owner = { username: 'progress-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const factsFile = path.join(output, 'facts.json');
const profile = path.join(output, 'profile');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const MINUTE = 60_000, HOUR = 60 * MINUTE;
const steps = [], problems = [], pages = new Set();
const facts = phase === 'earlier' ? { ids: {} } : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const { ids } = facts;
const proxy = startProxy(target);
let base = '';

const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });
const database = (statement, ...values) => query(container, statement, ...values);
const sha = data => createHash('sha256').update(data).digest('hex');
const fixture = name => path.join(fixtures, name);
const iso = time => new Date(time).toISOString();

async function step(name, work) {
  if (process.env.PROGRESS_STEPS && phase === 'before' && steps.length && !name.includes(process.env.PROGRESS_STEPS)) return;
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

/**
 * In every page: a device clock that the test can change, storage that can fail, and a timer that looks at itself every
 * second and not every 15. A whole night then takes a moment, and the rules it is judged by stay as they are.
 */
function device() {
  const flag = name => { try { return localStorage.getItem(`test-${name}`); } catch { return null; } };
  const now = Date.now.bind(Date), every = window.setInterval.bind(window);
  Date.now = () => now() + Number(flag('wall') ?? 0);
  window.setInterval = (work, ms, ...rest) => ms === 15_000
    ? every(() => { if (!flag('hold-window-messages')) work(...rest); }, 1_000)
    : every(work, ms, ...rest);
  const post = BroadcastChannel.prototype.postMessage, waiting = [];
  BroadcastChannel.prototype.postMessage = function (message) {
    if (flag('hold-window-messages')) waiting.push([this, structuredClone(message)]);
    else post.call(this, message);
  };
  window.flushWindowMessages = () => { for (const [channel, message] of waiting.splice(0)) post.call(channel, message); };
  const store = IDBObjectStore.prototype, { put } = store;
  store.put = function broken(...args) {
    if ((flag('fail-puts') ?? '').split(' ').includes(this.name)) throw new DOMException('no room', 'QuotaExceededError');
    return put.apply(this, args);
  };
}
const setFlag = (page, name, value) => page.evaluate(([key, text]) => {
  if (text === null) localStorage.removeItem(key); else localStorage.setItem(key, text);
}, [`test-${name}`, value === null ? null : String(value)]);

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
async function visit(context, at = base) { const page = await context.newPage(); await page.goto(at); return page; }
/** Another device, directly on the server. */
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  await context.addInitScript(device);
  context.on('page', watch);
  const page = await visit(context, target);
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

const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `progress-${name}.png`), animations: 'disabled' }); };
async function api(page, method, url, data) {
  const answer = await page.request.fetch(target + url, { method, data, headers: await token(page.context()) });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
const status = async (page, method, url, data) => (await page.request.fetch(target + url, { method, data, headers: await token(page.context()) })).status();
const recordsOf = (page, name) => api(page, 'GET', `/api/projects/${ids[name]}/records`);
/** A change that another device of the same person makes. */
async function elsewhere(page, name, kind, item, set) {
  return (await api(page, 'POST', `/api/projects/${ids[name]}/records`, { op_id: crypto.randomUUID(), kind, id: item.id, base_version: item.version, set })).record;
}

const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const menu = (page, label) => page.locator('.desktop-nav-item:visible', { hasText: label }).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
const panel = page => page.locator('.timer-panel');
const chip = page => page.locator('.timer-chip');
const timer = (page, kind) => page.locator(`.timer-panel[data-timer="${kind}"]`).waitFor();
const part = (page, name) => page.locator(`[data-part="${name}"]`);
const partNames = page => page.locator('[data-part]').evaluateAll(all => all.map(item => item.dataset.part));
const reminder = (page, note) => page.locator(`[data-reminder="${note}"]`);
const photos = page => page.locator('[data-photo]');
const box = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => box(page).locator('footer button[type=submit]');
const boxGone = page => page.locator('.project-dialog').waitFor({ state: 'detached' });
const question = page => page.getByRole('alertdialog');
const decision = (page, kind) => page.locator(`[data-decision="${kind}"]`);
const saved = page => page.locator('.save-state[data-save="saved"]').waitFor();
const total = (page, text) => panel(page).locator('.timer-total strong').filter({ hasText: new RegExp(`^${text}$`) }).waitFor();
const focused = page => page.evaluate(() => { const at = document.activeElement; return `${at.tagName} ${at.getAttribute('aria-label') ?? at.textContent.trim().slice(0, 60)}`; });

/** Projects are in My Workshop now, as in the household and phone suites (the stale "Projects" menu item, fixed with ST-156). */
async function projectsPage(page) {
  // By its place in the menu: some steps run in another language (ST-157).
  await page.locator('.desktop-nav-item:visible, .mobile-nav-item-main:visible').nth(1).click();
  await page.locator('[data-workshop]').waitFor();
  if (page.viewportSize().width <= 600) await page.locator('[data-workshop-select]').selectOption('projects');
  else await page.locator('[data-workshop-section=projects]').click();
}
async function openProject(page, name) {
  await page.locator('.app-shell').waitFor();
  await projectsPage(page);
  await page.locator('.projects-page .project-card', { hasText: name }).click();
  await page.locator('.workbench-title h1', { hasText: name }).waitFor();
  if (page.viewportSize().width < 900) await page.locator('.workbench-tabs [data-panel="progress"]').click();
  await panel(page).waitFor();
}
/** What this browser has stored, with hashes in place of files. */
const stored = page => page.evaluate(() => new Promise((resolve, reject) => {
  const request = indexedDB.open('stitch-studio');
  request.onerror = () => reject(request.error);
  request.onsuccess = async () => {
    const db = request.result, result = {};
    for (const name of db.objectStoreNames) {
      result[name] = await new Promise((done, fail) => {
        const all = db.transaction(name).objectStore(name).getAll();
        all.onsuccess = async () => done(await Promise.all(all.result.map(async row => (row.data
          ? { ...row, data: [...new Uint8Array(await crypto.subtle.digest('SHA-256', row.data))].map(byte => byte.toString(16).padStart(2, '0')).join('') } : row))));
        all.onerror = () => fail(all.error);
      });
    }
    db.close();
    resolve(result);
  };
}));
/** The timer that was started `by` earlier, and last seen `seen` earlier. */
const rewind = (page, by, seen) => page.evaluate(([started, last]) => new Promise((resolve, reject) => {
  const request = indexedDB.open('stitch-studio');
  request.onerror = () => reject(request.error);
  request.onsuccess = () => {
    const db = request.result, store = db.transaction('runs', 'readwrite').objectStore('runs'), all = store.getAll();
    all.onsuccess = () => { for (const row of all.result) if (row.state === 'running') store.put({ ...row, started: row.started - started, seen: row.seen - last }); };
    store.transaction.oncomplete = () => { db.close(); resolve(); };
  };
}), [by, seen]);
/** All windows of the app are closed; this one shows a file, in which no app runs. */
async function away(context) {
  const quiet = await visit(context, `${base}/manifest.json`);
  for (const page of context.pages()) if (page !== quiet) await page.close();
  return quiet;
}
async function back(page, name = 'Bear') {
  await page.goto(base);
  await openProject(page, name);
}
async function measured(page, label, phone, besides = '') {
  await page.waitForTimeout(150);
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone })).filter(([kind]) => kind !== 'onPicture' && kind !== besides).flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
/** Every stretch is there once, the total is the time that they cover together, and no operation was recorded twice. */
function assertWork(name) {
  const rows = database('SELECT id, started_at, ended_at FROM project_work WHERE project_id=? AND removed_at IS NULL ORDER BY started_at', ids[name]);
  assert.equal(new Set(rows.map(([, start]) => start)).size, rows.length, 'a stretch was recorded twice');
  const ops = database('SELECT op_id, revision FROM project_record_ops WHERE project_id=? ORDER BY id', ids[name]);
  assert.deepEqual(ops.map(([, revision]) => revision), ops.map((_, at) => at + 1), 'every operation has its own revision');
  let covered = 0, until = 0;
  for (const [, start, end] of rows) {
    covered += Math.max(0, Date.parse(end) - Math.max(until, Date.parse(start)));
    until = Math.max(until, Date.parse(end));
  }
  return { stretches: rows.length, seconds: Math.floor(covered / 1000) };
}
const seconds = row => (Date.parse(row.ended_at) - Date.parse(row.started_at)) / 1000;
async function typeWork(page, from, until, note = '') {
  const local = time => page.evaluate(at => { const date = new Date(at); return new Date(at - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16); }, time);
  await box(page).getByLabel('From').fill(await local(from));
  await box(page).getByLabel('Until').fill(await local(until));
  if (note) await box(page).getByLabel('Note').fill(note);
}
const files = () => JSON.parse(database("SELECT json_group_array(sha) FROM (SELECT sha256 AS sha FROM project_photos UNION SELECT thumb_sha256 FROM project_photos)")[0][0]);
async function choosePhoto(page, name, caption) {
  await button(page, 'Add a photo').click();
  await box(page).locator('input[type=file]').setInputFiles(fixture(name));
  await box(page).locator('.photo-preview').waitFor();
  if (caption) await box(page).getByLabel('Caption').fill(caption);
}

// ── The accounts ───────────────────────────────────────────────────────────

async function earlier(browser) {
  const admin = await open(browser);
  await step('two people with projects from patterns of their own', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    await addMember(admin, target, ana);
    const pattern = async one => {
      const made = await one.request.post(`${target}/api/recipes`, { headers: await token(one.context()), multipart: {
        title: 'Plush animal', tags: 'toys', categories: 'Home', files: { name: 'p.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture('pattern.pdf')) } } });
      assert(made.ok(), await made.text());
      return (await made.json()).id;
    };
    const page = await open(browser, ana);
    ids.pattern = await pattern(page);
    const owners = await pattern(admin);
    for (const [who, name] of [[page, 'Bear'], [page, 'Scarf'], [admin, 'Owner bear']]) {
      ids[name] = (await api(who, 'POST', '/api/projects', { recipe_id: who === page ? ids.pattern : owners, name, status: 'active', creation_key: crypto.randomUUID() })).id;
      await api(who, 'POST', `/api/projects/${ids[name]}/counter-events`, { event_id: crypto.randomUUID(), kind: 'delta', counter: 'row', delta: 7 });
    }
    await api(page, 'PUT', `/api/projects/${ids.Bear}/notes`, { body: 'Written before anything else', base_revision: 0 });
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const context = await launch();
  let page = context.pages()[0];
  await page.goto(base);
  const admin = await open(browser, owner);
  let other;

  await step('the old project is as it was, with nothing recorded', async () => {
    await signIn(page, ana);
    other = await open(browser, ana);
    const detail = await api(other, 'GET', `/api/projects/${ids.Bear}`);
    assert.equal(detail.notes.body, 'Written before anything else');
    assert.deepEqual([detail.records.parts, detail.records.work_count, detail.records.worked_seconds, detail.records.photos], [[], 0, 0, []]);
    await openProject(page, 'Bear');
    await page.locator('.workbench-counters [data-counter=row] .counter-value', { hasText: /^7$/ }).waitFor();
    await timer(page, 'none');
    await measured(page, 'an empty project', false, 'headings');
    await shot(page, 'desktop-01-nothing-yet');
  });

  await step('parts, with the keyboard alone', async () => {
    await button(page, 'Add a part').focus();
    await page.keyboard.press('Enter');
    for (const name of ['Body', 'Arms', 'Head']) { await page.keyboard.type(name); await page.keyboard.press('Enter'); await part(page, name).waitFor(); }
    await page.keyboard.press('Escape');
    assert.equal(await focused(page), 'BUTTON Add a part', 'the keyboard is back where it was');
    await part(page, 'Body').getByRole('checkbox').focus();
    await page.keyboard.press('Space');
    await page.getByText('Parts done: 1 of 3').first().waitFor();
    await button(page, 'Move Head up').focus();
    await page.keyboard.press('Enter');
    await poll(async () => (await partNames(page)).join() === 'Body,Head,Arms', 'Head is second');
    await button(page, 'Rename Arms').focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('Control+A');
    await page.keyboard.type('Both arms');
    await page.keyboard.press('Enter');
    await part(page, 'Both arms').waitFor();
    assert.equal(await focused(page), 'BUTTON Rename Both arms');
    await button(page, 'Remove Head').focus();
    await page.keyboard.press('Enter');
    await question(page).getByText('Remove the part “Head”?').waitFor();
    await button(question(page), 'Remove').click();
    await part(page, 'Head').waitFor({ state: 'detached' });
    await saved(page);
    const { parts } = await recordsOf(other, 'Bear');
    assert.deepEqual(parts.map(item => [item.name, item.done]), [['Body', true], ['Both arms', false]]);
    await page.reload();
    await part(page, 'Both arms').waitFor();
    await projectsPage(page);
    await page.locator('.project-card', { hasText: 'Bear' }).getByText('Parts done: 1 of 2').waitFor();
  });

  await step('the timer: start, another window, pause, go on and stop, each stretch saved once', async () => {
    await openProject(page, 'Bear');
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await chip(page).getByRole('timer').filter({ hasText: /^0:0[1-9]$/ }).waitFor();
    await page.getByText('The time that is running now is only on this device').waitFor();
    assert.equal((await recordsOf(other, 'Bear')).work_count, 0, 'nothing says that it is saved');
    const second = await visit(context);
    await openProject(second, 'Bear');
    await timer(second, 'running');
    await shot(page, 'desktop-02-running');
    await page.reload();
    await timer(page, 'running');
    await page.waitForTimeout(1_100);
    await button(chip(page), 'Pause').click();
    await timer(second, 'paused');
    await saved(page);
    await poll(async () => (await recordsOf(other, 'Bear')).work_count === 1, 'the first stretch');
    await page.waitForTimeout(1_500);   // a pause is no work
    await button(panel(second), 'Go on').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_500);
    // Delay cross-window notices so both people click the still-running view.
    // Without this delay, the first stop can correctly remove the other button
    // before Playwright clicks it, which tests actionability instead of replay.
    await setFlag(page, 'hold-window-messages', 1);
    try {
      await Promise.all([page, second].map(tab => button(panel(tab), 'Stop').click()));
    } finally {
      await setFlag(page, 'hold-window-messages', null);
      await Promise.all([page, second].map(tab => tab.evaluate(() => window.flushWindowMessages())));
    }
    for (const tab of [page, second]) await timer(tab, 'none');
    const { work, worked_seconds } = await poll(async () => { const now = await recordsOf(other, 'Bear'); return now.work_count === 2 && now; }, 'the second stretch');
    await sleep(500);
    assert.equal((await recordsOf(other, 'Bear')).work_count, 2);
    assert(Date.parse(work[0].started_at) - Date.parse(work[1].ended_at) >= 1_400, 'the pause is between them');
    assert(worked_seconds >= 2 && worked_seconds <= Math.ceil(seconds(work[0]) + seconds(work[1])));
    await second.close();
    return assertWork('Bear');
  });

  await step('the counters stay where they are while a count is saved and the timer runs, in six languages', async () => {
    const round = page.locator('.workbench-counters [data-counter=round]'), widths = [1600, 1280, 1024, 900, 390, 320], used = {};
    const { recipe_id } = await api(page, 'GET', `/api/projects/${ids.Bear}`);
    const made = await api(page, 'POST', '/api/projects', { recipe_id, name: 'Bear for a friend', status: 'active', creation_key: crypto.randomUUID() });
    for (const language of ['de', 'hu', 'fr', 'es', 'no', 'en']) {
      await api(page, 'PUT', '/api/auth/settings', { language });
      await page.goto(base);
      // My Workshop by its place (the label is in another language here), and then its projects (ST-157).
      await page.locator('.desktop-nav-item:visible, .mobile-nav-item-main:visible').nth(1).click();
      await page.locator('[data-workshop]').waitFor();
      if (page.viewportSize().width <= 600) await page.locator('[data-workshop-select]').selectOption('projects');
      else await page.locator('[data-workshop-section=projects]').click();
      await page.locator('.projects-page .project-card', { hasText: 'Bear for a friend' }).click();
      await round.waitFor();
      // Every tool chosen on a phone, where that is a change, so that a phone shows the timer before any time is kept and the
      // header holds it from the start (ST-156). A wide screen shows every tool anyway.
      if (language === 'de') {
        await page.setViewportSize({ width: 390, height: 860 });
        await chooseTools(page, { steps: true, counters: true, progress: true, notes: true, materials: true, helpers: true });
        await page.setViewportSize(SIZES.desktop);
        await round.waitFor();
      }
      const heights = Object.fromEntries(widths.map(width => [width, new Set()]));
      const look = async (save, clock) => {
        await page.locator(`.save-state[data-save="${save}"]`).waitFor();
        await page.locator(`.timer-chip[data-timer="${clock}"]`).waitFor();
        for (const width of widths) {
          await page.setViewportSize({ width, height: 860 });
          heights[width].add(await page.evaluate(() => { const [head, row] = ['.workbench-head', '.workbench-state'].map(name => document.querySelector(name).getBoundingClientRect()); return `${Math.round(head.height)} ${row.right <= innerWidth}`; }));
        }
        await page.setViewportSize(SIZES.desktop);
      };
      await look('saved', 'none');
      await chip(page).locator('button').nth(1).click();
      await look('saved', 'running');
      let release;
      proxy.rules.push({ match: entry => entry.method === 'POST' && entry.url.includes(made.id), times: 1, hold: new Promise(resolve => { release = resolve; }) });
      await round.locator('.counter-step--add').click();
      await look('saving', 'running');
      release();
      await look('saved', 'running');
      const failing = { match: entry => entry.method === 'POST' && entry.url.includes(made.id), times: 99, status: 503 };
      proxy.rules.push(failing);
      await round.locator('.counter-step--add').click();
      await look('device', 'running');
      await chip(page).locator('button').nth(1).click();
      await look('device', 'paused');
      failing.times = 0;
      await page.locator('.save-state button').click();
      await look('saved', 'paused');
      await panel(page).locator('button').nth(1).click();
      await look('saved', 'none');
      const moving = widths.filter(width => heights[width].size > 1 || [...heights[width]].some(item => item.endsWith('false')));
      assert.equal(moving.length, 0, `${language}: ${moving.map(width => `at ${width} px the header is ${[...heights[width]].join(', ')} px high`).join('; ')}`);
      used[language] = widths.map(width => parseInt([...heights[width]][0], 10)).join(' ');
    }
    // The following steps see what a device shows before any choice.
    await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('stitch_project_v1:') && key.includes(':tools:')).forEach(key => localStorage.removeItem(key)));
    await page.goto(base);
    await page.locator('.app-shell').waitFor();
    await api(page, 'DELETE', `/api/recipes/${recipe_id}/sessions/${made.id}`);
    await openProject(page, 'Bear');
    return used;
  });

  await step('one project at a time, unless the person says otherwise', async () => {
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_100);
    await projectsPage(page);
    await page.locator('.project-card', { hasText: 'Bear' }).getByText('Timer running').waitFor();
    await openProject(page, 'Scarf');
    await button(panel(page), 'Start').click();
    await question(page).getByText('The timer of “Bear” is running').waitFor();
    await button(question(page), 'Cancel').click();
    await timer(page, 'none');
    await button(panel(page), 'Start').click();
    await button(question(page), 'Pause it and start this one').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_100);
    await button(panel(page), 'Stop').click();
    await timer(page, 'none');
    await poll(async () => (await recordsOf(other, 'Bear')).work_count === 3 && (await recordsOf(other, 'Scarf')).work_count === 1, 'both are saved');
    await openProject(page, 'Bear');
    await timer(page, 'paused');
    await button(panel(page), 'Stop').click();
    await timer(page, 'none');
    assert.equal((await recordsOf(other, 'Bear')).work_count, 3, 'ending a pause adds no work');
  });

  await step('times by hand: overlap counts once, a correction keeps what it said before, and a removed one comes back', async () => {
    const list = page.locator('.work-list');
    await list.locator('summary').click();
    // The minutes are long ago, so that nothing else overlaps.
    const day = Math.floor((Date.now() - 48 * HOUR) / HOUR) * HOUR;
    const start = (await recordsOf(other, 'Bear')).worked_seconds;
    await button(list, 'Add a time').click();
    await typeWork(page, day, day - HOUR);
    await box(page).getByText('The end has to be after the start.').waitFor();
    assert(await submit(page).isDisabled());
    await typeWork(page, Date.now() - HOUR, Date.now() + 3 * HOUR);
    await box(page).getByText('This time has not happened yet.').waitFor();
    await typeWork(page, day, day + 2 * HOUR, 'On the train');
    await box(page).getByText('2 h 0 min').waitFor();
    await submit(page).click();
    await boxGone(page);
    await button(list, 'Add a time').click();
    await typeWork(page, day + HOUR, day + 3 * HOUR);
    await submit(page).click();
    await poll(async () => (await recordsOf(other, 'Bear')).worked_seconds === start + 3 * 3600, 'three hours, not four');
    assert.equal((await recordsOf(other, 'Bear')).overlap_seconds, 3600);
    await page.getByText('Times that overlap count only once. That was 1 h 0 min.').waitFor();
    const row = list.locator('[data-work]', { hasText: 'On the train' });
    await button(row, 'Change the times').click();
    await typeWork(page, day, day + HOUR, 'On the train home');
    await submit(page).click();
    await poll(async () => (await recordsOf(other, 'Bear')).overlap_seconds === 0, 'no overlap any more');
    await button(row, 'What it said before').click();
    await row.locator('.work-past li').first().waitFor();
    assert.match(await row.locator('.work-past').innerText(), /On the train$/m);
    await shot(page, 'desktop-03-times');
    await button(row, 'Remove this time').click();
    await row.getByText('Removed, does not count').waitFor();
    await poll(async () => (await recordsOf(other, 'Bear')).worked_seconds === start + 2 * 3600, 'it does not count');
    await button(row, 'Bring back').click();
    await poll(async () => (await recordsOf(other, 'Bear')).worked_seconds === start + 3 * 3600, 'it counts again');
    return assertWork('Bear');
  });

  await step('reminders: in the project, on Home and on Projects, and never a promise of a message', async () => {
    const at = ms => page.evaluate(time => { const date = new Date(time); return new Date(time - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16); }, Date.now() + ms);
    for (const [note, ms] of [['Buy safety eyes', -HOUR], ['Wash the scarf', 26 * HOUR]]) {
      await button(page, 'Add a reminder').click();
      await box(page).getByText('You get no message or sound').waitFor();
      await box(page).getByLabel('What do you want to be reminded of?').fill(note);
      await box(page).getByLabel('Day and time').fill(await at(ms));
      await submit(page).click();
      await boxGone(page);
      await reminder(page, note).waitFor();
    }
    await reminder(page, 'Buy safety eyes').getByText('due now').waitFor();
    assert.equal(await reminder(page, 'Wash the scarf').getByText('due now').count(), 0);
    await saved(page);
    for (const place of ['Home', 'Projects']) {
      if (place === 'Projects') await projectsPage(page); else await menu(page, place).click();
      const found = page.locator('.upcoming');
      await reminder(found, 'Buy safety eyes').waitFor();
      assert.deepEqual(await found.locator('[data-reminder]').evaluateAll(all => all.map(item => item.dataset.reminder)), ['Buy safety eyes', 'Wash the scarf'], 'the next one first');
      await measured(page, `${place} with reminders`, false);
      await shot(page, `desktop-04-upcoming-${place.toLowerCase()}`);
    }
    await button(reminder(page, 'Buy safety eyes'), 'Done').click();
    await reminder(page, 'Buy safety eyes').waitFor({ state: 'detached' });
    await button(reminder(page, 'Wash the scarf'), 'Bear').click();
    await panel(page).waitFor();
    await page.getByText('Done and dismissed (1)').click();
    await button(reminder(page, 'Buy safety eyes'), 'Open again').click();
    await reminder(page, 'Buy safety eyes').getByText('due now').waitFor();
    await button(reminder(page, 'Buy safety eyes'), 'Dismiss').click();
    await page.getByText('Done and dismissed (1)').waitFor();
    await poll(async () => (await recordsOf(other, 'Bear')).reminders.find(item => item.note === 'Buy safety eyes').state === 'dismissed', 'dismissed');
    assert.deepEqual((await api(admin, 'GET', '/api/reminders')).reminders, [], 'nobody else is reminded');
  });

  await step('photos: said to be saved only when they are, also after a lost answer and a full disk', async () => {
    await choosePhoto(page, 'with-place.jpg', 'The body');
    await box(page).getByText('The place where a photo was taken is removed').waitFor();
    await shot(page, 'desktop-05-photo-form');
    const refuse = { match: entry => entry.method === 'POST' && entry.url.endsWith('/photos'), times: 1, status: 507 };
    proxy.rules.push(refuse);
    await submit(page).click();
    await box(page).locator('[role=alert]').waitFor();
    assert.equal(await photos(page).count(), 0, 'nothing is shown as saved');
    assert.equal((await recordsOf(other, 'Bear')).photos.length, 0);
    const lost = proxy.lose(entry => entry.method === 'POST' && entry.url.endsWith('/photos'), 9);   // a browser may repeat a request by itself
    await submit(page).click();
    await box(page).getByText('There was no answer, so this photo may not be saved').waitFor();
    assert.equal(await photos(page).count(), 0);
    assert.equal((await recordsOf(other, 'Bear')).photos.length, 1, 'only the answer was lost');
    await shot(page, 'desktop-06-photo-without-answer');
    lost.times = 0;
    await button(box(page), 'Try now').click();
    await boxGone(page);
    await photos(page).first().waitFor();
    await choosePhoto(page, 'second.png', 'Both arms');
    await submit(page).click();
    await boxGone(page);
    await poll(async () => (await photos(page).count()) === 2, 'the second photo');
    // Not a photo, and one that is too large.
    for (const [name, text] of [['broken.jpg', 'This file cannot be read as a photo'], ['large.jpg', 'This photo is too large']]) {
      await button(page, 'Add a photo').click();
      await box(page).locator('input[type=file]').setInputFiles(fixture(name));
      if (name === 'broken.jpg') await submit(page).click();
      await box(page).getByText(text).waitFor();
      await button(box(page), 'Cancel').click();
      if (await question(page).count()) await question(page).getByRole('button').last().click();
      await boxGone(page);
    }
    const { photos: there } = await recordsOf(other, 'Bear');
    assert.deepEqual(there.map(item => item.caption).sort(), ['Both arms', 'The body'], 'each one once');
    facts.photos = {};
    for (const item of there) {
      for (const side of ['full', 'small']) {
        const answer = await other.request.get(`${target}/api/projects/${ids.Bear}/photos/${item.id}/${side}`);
        const body = await answer.body();
        assert.equal(sha(body), side === 'full' ? item.sha256 : item.thumb_sha256);
        for (const secret of ['Exif', 'GPS', 'secret place']) assert(!body.includes(secret), `${secret} is in ${side}`);
        facts.photos[`${item.id} ${side}`] = sha(body);
        assert.equal(await status(admin, 'GET', `/api/projects/${ids.Bear}/photos/${item.id}/${side}`), 404, 'an administrator has no way in');
      }
    }
    const body = there.find(item => item.caption === 'The body');
    assert.deepEqual([body.width, body.height], [600, 800], 'it stands upright');
    await photos(page).filter({ hasText: 'The body' }).getByRole('button').click();
    await page.locator('.photo-dialog img').waitFor();
    await shot(page, 'desktop-07-photo');
    await button(box(page), 'Edit').click();
    await box(page).getByLabel('Caption').fill('The body, stuffed');
    await submit(page).click();
    await page.locator('.photo-dialog h2', { hasText: 'The body, stuffed' }).waitFor();
    await button(page.locator('.photo-dialog footer'), 'Close').click();
    await boxGone(page);
    assert.equal(new Set(files()).size, 4);
  });

  await step('a project with photos kept on this device', async () => {
    await page.getByText('keep the project offline first').waitFor();
    await page.locator('.offline-control').click();
    await page.getByRole('dialog', { name: 'Keep offline' }).getByRole('button', { name: 'Keep offline' }).click();
    await page.locator('.offline-control[data-keep="ready"]').waitFor();
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).last().click();
    await page.getByText('The photos are not on this device.').waitFor();
    assert.equal((await stored(page)).assets.filter(row => Object.values(facts.photos).includes(row.data)).length, 0, 'photos only when asked for');
    // No room: it says so, and what it counts are the files that are really there.
    await setFlag(page, 'fail-puts', 'assets');
    await button(page, /^Keep them on this device/).click();
    await page.locator('.photo-copies [role=alert]').waitFor();
    await page.locator('[data-photos-kept="0/2"]').waitFor();
    await setFlag(page, 'fail-puts', null);
    await button(page, /^Fetch what is missing: 2/).click();
    await page.locator('[data-photos-kept="2/2"]').waitFor();
    const hashes = (await stored(page)).assets.map(row => row.data);
    for (const hash of Object.values(facts.photos)) assert(hashes.includes(hash), 'the same bytes as on the server');
    await measured(page, 'everything recorded', false, 'headings');
    await shot(page, 'desktop-08-kept');
  });

  await step('without a connection: all of it works, and says what the server does not have yet', async () => {
    const known = await recordsOf(other, 'Bear');
    await disconnect(context);
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(2_100);
    await page.reload();
    await timer(page, 'running');
    await button(panel(page), 'Stop').click();
    await panel(page).locator('[data-waiting-time]').waitFor();
    await part(page, 'Both arms').getByRole('checkbox').check();
    await button(page, 'Add a part').click();
    await page.getByLabel('Name of the part').fill('Ears');
    await page.keyboard.press('Enter');
    await button(page.locator('.record-name'), 'Close').click();
    await part(page, 'Ears').getByText('Not sent yet').waitFor();
    await page.locator('.save-state[data-save="device"]').waitFor();
    assert(await button(page, 'Add a photo').isDisabled());
    await page.getByText('Adding a photo needs a connection').waitFor();
    await photos(page).first().getByRole('button').click();
    await page.waitForFunction(() => { const image = document.querySelector('.photo-dialog img'); return image?.complete && image.naturalWidth === 600 || image?.naturalWidth === 500; });
    await button(page.locator('.photo-dialog footer'), 'Close').click();
    await boxGone(page);
    await shot(page, 'desktop-09-offline');
    await projectsPage(page);
    await page.getByText('Without a connection you see only those of projects kept on this device.').waitFor();
    await button(reminder(page, 'Wash the scarf'), 'Done').click();
    await reminder(page, 'Wash the scarf').waitFor({ state: 'detached' });
    assert.deepEqual(await recordsOf(other, 'Bear'), known, 'the server knows nothing of it');
    // A browser that was closed in between, and the first answer gets lost.
    await page.reload();
    await openProject(page, 'Bear');
    await part(page, 'Ears').getByText('Not sent yet').waitFor();
    proxy.lose(entry => entry.method === 'POST' && entry.url.endsWith('/records'));
    await connect(context);
    await saved(page);
    const now = await recordsOf(other, 'Bear');
    assert.equal(now.work_count, known.work_count + 1);
    assert.equal(now.revision, known.revision + 4, 'four changes, each of them once');
    assert.deepEqual(now.parts.map(item => [item.name, item.done]), [['Body', true], ['Both arms', true], ['Ears', false]]);
    assert.equal(now.reminders.find(item => item.note === 'Wash the scarf').state, 'done');
    await panel(page).locator('[data-waiting-time]').waitFor({ state: 'detached' });
    return assertWork('Bear');
  });

  await step('two devices: different fields go together, a contradiction is asked about', async () => {
    const find = async name => (await recordsOf(other, 'Bear')).parts.find(item => item.name === name);
    await disconnect(context);
    await part(page, 'Ears').getByRole('checkbox').check();
    await elsewhere(other, 'Bear', 'part', await find('Ears'), { position: 0.5 });
    await connect(context);
    await saved(page);
    await poll(async () => (await partNames(page))[0] === 'Ears', 'the place from there');
    assert.equal((await find('Ears')).done, true, 'and the tick from here');

    const rename = async (from, to) => { await button(page, `Rename ${from}`).click(); await page.getByLabel('Name of the part').fill(to); await page.keyboard.press('Enter'); await part(page, to).waitFor(); };
    for (const [mine, theirs, choice] of [['Two ears', 'Big ears', 'Keep the saved one'], ['Small ears', 'Huge ears', 'Keep yours']]) {
      const [name] = await partNames(page);
      await disconnect(context);
      await rename(name, mine);
      await elsewhere(other, 'Bear', 'part', await find(name), { name: theirs });
      await connect(context);
      await decision(page, 'stale').waitFor();
      assert.match(await decision(page, 'stale').innerText(), new RegExp(`${mine}[^]*${theirs}`));
      if (choice === 'Keep yours') { await measured(page, 'a decision', false, 'headings'); await shot(page, 'desktop-10-decision'); }
      assert.equal((await find(theirs))?.name, theirs, 'nothing was written over it');
      await button(decision(page, 'stale'), choice).click();
      await decision(page, 'stale').waitFor({ state: 'detached' });
      await saved(page);
      const kept = choice === 'Keep yours' ? mine : theirs;
      await part(page, kept).waitFor();
      assert(await find(kept));
    }
    // Removed there, changed here.
    await disconnect(context);
    await part(page, 'Small ears').getByRole('checkbox').uncheck();
    await elsewhere(other, 'Bear', 'part', await find('Small ears'), { removed: true });
    await connect(context);
    await decision(page, 'stale').locator('dd').nth(1).getByText('removed').waitFor();
    assert.doesNotMatch(await decision(page, 'stale').locator('dd').first().innerText(), /removed/, 'keeping it brings it back');
    await button(decision(page, 'stale'), 'Keep the saved one').click();
    await part(page, 'Small ears').waitFor({ state: 'detached' });
    await saved(page);
  });

  await step('a closed app: the person says how much was work', async () => {
    const count = async () => (await recordsOf(other, 'Bear')).work_count;
    const begin = async () => { await button(panel(page), 'Start').click(); await timer(page, 'running'); };
    let known = await count();
    await begin();
    page = await away(context);
    await rewind(page, 3 * HOUR, 2 * HOUR);   // started three hours ago, and closed two hours ago
    await back(page);
    await timer(page, 'review');
    await chip(page).filter({ hasText: 'Your timer has a question' }).waitFor();
    await page.getByText('The app was closed while the timer was running').waitFor();
    await measured(page, 'a timer with a question', false, 'headings');
    await shot(page, 'desktop-11-timer-question');
    assert.equal(await count(), known, 'nothing is counted before the answer');
    await button(panel(page), /^Only until/).click();
    await timer(page, 'none');
    await saved(page);
    const [latest] = (await recordsOf(other, 'Bear')).work.toSorted((a, b) => b.ended_at.localeCompare(a.ended_at)).filter(item => Math.abs(seconds(item) - 3600) < 5);
    assert(latest && Date.now() - Date.parse(latest.ended_at) > 2 * HOUR - MINUTE, 'one hour, which ended two hours ago');
    known += 1;
    assert.equal(await count(), known);

    await begin();
    page = await away(context);
    await rewind(page, 20 * MINUTE, 10 * MINUTE);
    await back(page);
    await button(panel(page), /^All of it \(20 min\)/).click();
    await timer(page, 'running');
    await chip(page).getByRole('timer').filter({ hasText: /^20:/ }).waitFor();
    // And longer than twelve hours is asked about even in an open window.
    await rewind(page, 13 * HOUR, 0);
    await timer(page, 'review');
    await page.getByText('running for more than 12 hours').waitFor();
    assert.equal(await button(panel(page), /^All of it/).count(), 0);
    await button(panel(page), 'None of it').click();
    await button(question(page), 'None of it').click();
    await timer(page, 'none');
    assert.equal(await count(), known, 'thrown away');
    return assertWork('Bear');
  });

  await step('clocks: a changed one is noticed, a wrong one does no harm, and a night of sleep is settled by the server', async () => {
    const latest = async () => (await recordsOf(other, 'Scarf')).work[0];
    await openProject(page, 'Scarf');
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_200);
    await setFlag(page, 'wall', 2 * HOUR);   // somebody sets it, and the server's clock does not follow
    await timer(page, 'review');
    await page.getByText('The clock of this device was changed').waitFor();
    await button(panel(page), 'Enter the times myself').click();
    const now = Date.now();
    await typeWork(page, now - 30 * MINUTE, now - 10 * MINUTE, 'Typed after the clock jumped');
    await submit(page).click();
    await timer(page, 'none');
    await saved(page);
    const typed = (await recordsOf(other, 'Scarf')).work.find(item => item.note === 'Typed after the clock jumped');
    assert.deepEqual([seconds(typed), typed.source], [1200, 'typed']);

    // The clock of this device is two hours fast all the time: the server's time is used.
    await page.reload();
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(2_100);
    await button(panel(page), 'Stop').click();
    await timer(page, 'none');
    await saved(page);
    const right = await latest();
    assert(Math.abs(Date.parse(right.ended_at) - Date.now()) < 10_000 && seconds(right) < 10, JSON.stringify(right));

    // Both clocks go on by an hour while this page stood still. That is sleep: it was open all along, so the hour counts.
    await setFlag(page, 'wall', -HOUR);
    proxy.ahead = -HOUR;
    await page.reload();
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_200);
    proxy.ahead = 0;
    await setFlag(page, 'wall', null);
    await chip(page).getByRole('timer').filter({ hasText: /^1:00:/ }).waitFor();
    await page.waitForTimeout(2_000);
    await timer(page, 'running');
    await button(panel(page), 'Stop').click();
    await saved(page);
    const slept = await poll(async () => (await recordsOf(other, 'Scarf')).work.find(item => Math.abs(seconds(item) - 3600) < 20), 'the hour');
    assert.equal(slept.source, 'timer');
    return assertWork('Scarf');
  });

  await step('a time from the future is refused, kept here, and can be corrected', async () => {
    // What a device with a wrong clock would send that has never heard the server.
    proxy.rules.push({ match: entry => entry.method === 'POST' && entry.url.endsWith('/records'), times: 1, edit: text => {
      const body = JSON.parse(text);
      Object.assign(body.set, { started_at: iso(Date.now() + 4 * HOUR), ended_at: iso(Date.now() + 5 * HOUR) });
      return JSON.stringify(body);
    } });
    await page.locator('.work-list summary').click();
    await button(page, 'Add a time').click();
    await typeWork(page, Date.now() - 50 * HOUR, Date.now() - 49 * HOUR, 'By a wrong clock');
    await submit(page).click();
    await decision(page, 'work_in_future').waitFor();
    assert((await stored(page)).records.some(row => row.refused === 'work_in_future'), 'it is not lost');
    await button(decision(page, 'work_in_future'), 'Change the times').click();
    await typeWork(page, Date.now() - 51 * HOUR, Date.now() - 49 * HOUR);
    await submit(page).click();
    await decision(page, 'work_in_future').waitFor({ state: 'detached' });
    await saved(page);
    assert.equal(seconds((await recordsOf(other, 'Scarf')).work.find(item => item.note === 'By a wrong clock')), 7200);
  });

  await step('storage that fails: the timer does not pretend, and a change is said to be unsaved', async () => {
    await setFlag(page, 'fail-puts', 'runs records');
    await button(panel(page), 'Start').click();
    await panel(page).getByText('This browser could not store that').waitFor();
    await timer(page, 'none');
    await button(page, 'Add a part').click();
    await page.getByLabel('Name of the part').fill('Fringe');
    await page.keyboard.press('Enter');
    await page.locator('.save-state--problem').waitFor();
    await shot(page, 'desktop-12-storage-fails');
    await setFlag(page, 'fail-puts', null);
    await button(page.locator('.save-state--problem'), 'Try now').click();
    await saved(page);
    assert.deepEqual((await recordsOf(other, 'Scarf')).parts.map(item => item.name), ['Fringe']);
    await button(page.locator('.record-name'), 'Close').click();
  });

  await step('an ended sign-in: the time until then is kept, sent after signing in again, and nobody else sees it', async () => {
    const known = (await recordsOf(other, 'Scarf')).work_count;
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(2_100);
    database("UPDATE sessions SET expires_at='2000-01-01T00:00:00' WHERE user_id=(SELECT id FROM users WHERE username='ana')");
    await part(page, 'Fringe').getByRole('checkbox').check();
    await page.locator('.notice-bar p', { hasText: 'Your sign-in has ended' }).waitFor();
    await timer(page, 'paused');
    await page.getByText('Paused because your sign-in ended').waitFor();
    await shot(page, 'desktop-13-sign-in-ended');
    // Somebody else signs in on this browser: nothing of it is there for them, and nothing is sent in their name.
    await button(page.locator('.notice-bar'), 'Sign in again').click();
    await signIn(page, owner);
    await projectsPage(page);
    await page.locator('.project-card', { hasText: 'Owner bear' }).waitFor();
    assert.equal(await page.locator('.project-card [data-timer]').count(), 0);
    await openProject(page, 'Owner bear');
    await timer(page, 'none');
    const waiting = await stored(page);
    assert.equal(waiting.runs.length + waiting.records.length, 3, 'the paused run, its stretch and the tick wait for her');
    await menu(page, 'Settings').click();
    await page.locator('.settings-nav-btn', { hasText: 'My Account' }).click();
    await page.locator('.btn-logout').click();
    await page.locator('.login-card').waitFor();
    await signIn(page, ana);
    other = await open(browser, ana);
    await poll(async () => (await recordsOf(other, 'Scarf')).work_count === known + 1, 'her time arrives');
    assert.equal((await recordsOf(other, 'Scarf')).parts[0].done, true);
    await openProject(page, 'Scarf');
    await timer(page, 'paused');
    await button(panel(page), 'Stop').click();
    await timer(page, 'none');
    return assertWork('Scarf');
  });

  await step('signing out with a running timer asks first, and sending saves it', async () => {
    const known = (await recordsOf(other, 'Scarf')).work_count;
    await button(panel(page), 'Start').click();
    await timer(page, 'running');
    await page.waitForTimeout(1_200);
    await menu(page, 'Settings').click();
    await page.locator('.settings-nav-btn', { hasText: 'My Account' }).click();
    await page.locator('.btn-logout').click();
    const asking = page.getByRole('dialog', { name: 'Sign Out' });
    await asking.locator('li', { hasText: /^Scarf: A timer is running/ }).waitFor();
    await shot(page, 'desktop-14-sign-out');
    await button(asking, 'Send first').click();
    await page.locator('.login-card').waitFor();
    assert.equal((await recordsOf(other, 'Scarf')).work_count, known + 1);
    const left = await stored(page);
    for (const name of ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs']) assert.deepEqual(left[name], [], `${name} is empty`);
    await signIn(page, ana);
  });

  await step('a deleted project takes its records and photos along, and shared pictures stay', async () => {
    const gone = (await api(other, 'POST', '/api/projects', { recipe_id: ids.pattern, name: 'For a moment', status: 'active', creation_key: crypto.randomUUID() })).id;
    for (const name of ['second.png', 'third.png']) {
      const answer = await other.request.post(`${target}/api/projects/${gone}/photos`, { headers: await token(other.context()), multipart: {
        photo_id: crypto.randomUUID(), file: { name, mimeType: 'image/png', buffer: fs.readFileSync(fixture(name)) } } });
      assert(answer.ok(), await answer.text());
    }
    const of = () => JSON.parse(query(container, "SELECT json_group_array(sha256) FROM project_photos WHERE project_id=?", gone)[0][0]);
    const exists = hash => execFileSync('docker', ['exec', container, 'find', '/data/revisions', '-type', 'f', '-name', `${hash}*`], { encoding: 'utf8' }).trim() !== '';
    const [first, second] = of();
    const shared = [first, second].find(hash => Object.values(facts.photos).includes(hash)), own = [first, second].find(hash => hash !== shared);
    assert(shared && exists(shared) && exists(own));
    assert.equal(await status(admin, 'DELETE', `/api/recipes/${ids.pattern}/sessions/${gone}`), 404, 'not by an administrator');
    const user = database("SELECT id FROM users WHERE username='ana'")[0][0];
    assert.equal(await status(admin, 'DELETE', `/api/admin/users/${user}`), 409, 'and an account with projects is not simply deleted');
    await api(other, 'DELETE', `/api/recipes/${ids.pattern}/sessions/${gone}`);
    assert(exists(shared) && !exists(own), 'the picture that another project has stays');
    for (const name of ['project_parts', 'project_reminders', 'project_work', 'project_photos', 'project_record_ops']) assert.equal(database(`SELECT COUNT(*) FROM ${name} WHERE project_id=?`, gone)[0][0], 0, name);
  });

  await step('the administrator records things in their own project', async () => {
    await openProject(admin, 'Owner bear');
    await button(admin, 'Add a part').click();
    await admin.getByLabel('Name of the part').fill('Owner head');
    await admin.keyboard.press('Enter');
    await part(admin, 'Owner head').waitFor();
    await choosePhoto(admin, 'third.png', 'Only for the owner');
    await submit(admin).click();
    await boxGone(admin);
    await photos(admin).first().waitFor();
    await saved(admin);
    const { photos: [own] } = await recordsOf(admin, 'Owner bear');
    facts.photos[`owner ${own.id} full`] = own.sha256;
    facts.ownerPhoto = own.id;
    for (const [method, url, data] of [['GET', 'records'], ['GET', 'work'], ['GET', `photos/${own.id}/full`], ['DELETE', `photos/${own.id}`],
      ['POST', 'records', { op_id: crypto.randomUUID(), kind: 'part', id: crypto.randomUUID(), base_version: 0, set: { name: 'Not mine', position: 1 } }]]) {
      assert.equal(await status(other, method, `/api/projects/${ids['Owner bear']}/${url}`, data), 404, `${method} ${url} of somebody else`);
    }
  });

  await step('six languages, light and dark, on 390 and 320 px', async () => {
    const small = await open(browser, ana, 'phone'), narrow = await open(browser, ana, 'narrow');
    await api(small, 'POST', `/api/projects/${ids.Bear}/records`, { op_id: crypto.randomUUID(), kind: 'reminder', id: crypto.randomUUID(), base_version: 0, set: { note: 'Sew on the ears', due_at: iso(Date.now() - HOUR) } });
    for (const [language, theme] of [['en', 'dark'], ['no', 'light'], ['de', 'dark'], ['fr', 'light'], ['es', 'dark'], ['hu', 'light']]) {
      await api(small, 'PUT', '/api/auth/settings', { language, theme });
      for (const who of [small, narrow]) {
        const size = who === small ? 'phone' : 'narrow', label = `${language} ${theme} ${size}`;
        await who.goto(target);
        await who.locator('.mobile-nav-item-main').nth(0).click();   // and not where this person was last
        await who.locator('.upcoming').waitFor();
        await measured(who, `${label} home`, true);
        if (['en', 'de'].includes(language)) await shot(who, `${size}-${language}-${theme}-home`);
        await projectsPage(who);
        await who.locator('.projects-page .project-card', { hasText: 'Bear' }).click();
        await who.locator('.workbench-tabs [data-panel="progress"]').click();
        await panel(who).waitFor();
        await photos(who).first().locator('img').waitFor();
        await measured(who, `${label} project`, true, 'headings');
        if (['en', 'de', 'hu'].includes(language)) await shot(who, `${size}-${language}-${theme}-project`);
        await who.locator('.work-list summary').click();
        await panel(who).locator('.project-button--main').click();
        await timer(who, 'running');
        await measured(who, `${label} running, with times`, true, 'headings');
        if (who === narrow && language === 'de') await shot(who, `${size}-${language}-${theme}-running`);
        const text = await who.locator('.workbench').innerText();
        assert.equal(text.match(/\b(?:timer|work|part|reminder|photo|record)[A-Z_]\w+/), null, `${label}: a text is missing`);
        // Thrown away again, so that the records stay as they are.
        await who.goto(`${target}/manifest.json`);
        await rewind(who, 3 * HOUR, 2 * HOUR);
        await who.goto(target);
        await who.locator('.app-shell').waitFor();
        await projectsPage(who);
        await who.locator('.projects-page .project-card', { hasText: 'Bear' }).click();
        await who.locator('.timer-chip--ask').click();
        await timer(who, 'review');
        await measured(who, `${label} timer question`, true, 'headings');
        if (['de', 'hu'].includes(language)) await shot(who, `${size}-${language}-${theme}-question`);
        await who.locator('.timer-review button').last().click();
        await question(who).getByRole('button').last().click();
        await timer(who, 'none');
      }
    }
    await api(small, 'PUT', '/api/auth/settings', { language: 'en', theme: 'light' });
    for (const who of [small, narrow]) await who.context().close();
  });

  // For the backup: a running timer, and work that was not sent, on a device that does not hear of the restore at first.
  for (const name of ['Bear', 'Scarf']) facts[name] = await recordsOf(other, name);
  facts.owner = await recordsOf(admin, 'Owner bear');
  facts.port = proxy.server.address().port;
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  await context.close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page, admin) {
  await step('every record, total and picture is as it was', async () => {
    for (const name of ['Bear', 'Scarf']) assert.deepEqual(await recordsOf(page, name), facts[name], name);
    assert.deepEqual(await recordsOf(admin, 'Owner bear'), facts.owner);
    for (const [key, hash] of Object.entries(facts.photos)) {
      const [first, id, side] = key.startsWith('owner ') ? key.split(' ') : ['', ...key.split(' ')];
      const mine = first ? admin : page, others = first ? page : admin, project = first ? ids['Owner bear'] : ids.Bear;
      const answer = await mine.request.get(`${target}/api/projects/${project}/photos/${id}/${side}`);
      assert.equal(sha(await answer.body()), hash, key);
      assert.equal(await status(others, 'GET', `/api/projects/${project}/photos/${id}/${side}`), 404);
    }
    return { photos: Object.keys(facts.photos).length };
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page, admin);
  await step('a backup to take away, while a timer runs on a device', async () => {
    const context = await launch();
    const own = context.pages()[0];
    await own.goto(base);
    await openProject(own, 'Scarf');
    await button(panel(own), 'Start').click();
    await timer(own, 'running');
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 60);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'progress-backup.zip'), await file.body());
    // After the backup: one part that the server takes and the backup does not have, and one that never leaves this device.
    await button(own, 'Add a part').click();
    await own.getByLabel('Name of the part').fill('After the backup');
    await own.keyboard.press('Enter');
    await saved(own);
    await disconnect(context);
    await own.getByLabel('Name of the part').fill('Never sent');
    await own.keyboard.press('Enter');
    await own.locator('.save-state[data-save="device"]').waitFor();
    const { records, runs } = await stored(own);
    assert.deepEqual([records.map(row => row.set.name), runs.map(row => row.state)], [['Never sent'], ['running']]);
    await context.close();
  });
}

async function restored(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page, admin);
  await step('the device that was away goes on with the restored library', async () => {
    const context = await launch();
    const own = context.pages()[0];
    await own.goto(base);
    await own.locator('.login-card, .notice-bar').first().waitFor();   // nobody is signed in after a restore
    if (await own.locator('.notice-bar').count()) await button(own.locator('.notice-bar'), 'Sign in again').click();
    await signIn(own, ana);
    await openProject(own, 'Scarf');
    await timer(own, 'review');
    await own.getByText(/restored from a backup while the timer was running|sign-in ended while the timer was running/).waitFor();
    await shot(own, 'desktop-15-after-the-restore');
    await button(panel(own), 'Enter the times myself').click();
    await typeWork(own, Date.now() - 70 * HOUR, Date.now() - 69 * HOUR, 'After the restore');
    await submit(own).click();
    await timer(own, 'none');
    await part(own, 'Never sent').waitFor();
    await poll(async () => (await recordsOf(page, 'Scarf')).parts.some(item => item.name === 'Never sent'), 'what was never sent arrives');
    await saved(own);
    const now = await recordsOf(page, 'Scarf');
    assert.deepEqual(now.parts.map(item => item.name), ['Fringe', 'Never sent'], 'and what the backup does not have is not made up');
    assert.equal(now.work_count, facts.Scarf.work_count + 1);
    assert.equal(now.worked_seconds, facts.Scarf.worked_seconds + 3600);
    // Adding a photo to the restored library.
    await openProject(own, 'Bear');
    await choosePhoto(own, 'third.png', 'After the restore');
    await submit(own).click();
    await boxGone(own);
    await poll(async () => (await photos(own).count()) === 3, 'three photos');
    await context.close();
    return assertWork('Scarf');
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => { proxy.server.listen(phase === 'restored' || phase === 'after' ? facts.port : 0, '127.0.0.1', resolve); });
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  const browser = await chromium.launch();
  try {
    await { earlier, before, after, restored }[phase](browser);
    if (phase === 'earlier') fs.writeFileSync(factsFile, JSON.stringify(facts));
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
