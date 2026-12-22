// Reading an approved written pattern in a project (ADR-031) in a real browser: the app from before and this one on one
// device, steps as written, moving through ranges, references and repeats without counting anything, sizes, the source
// beside it, steps and bookmarks in it, another window, no connection, a held answer across an account switch, six languages
// on a phone, the library's reader, a recreated container and a restored library. Invented patterns only; no provider,
// OCR or model is involved. Started by scripts/smoke_compose.py --suite reader, which owns the disposable servers.
// "earlier" makes the accounts, an approved written pattern and a project of it (on the older image when it upgrades) and
// leaves unsent work in Ana's browser; "before" does the work; "after" runs in a recreated container and takes a backup;
// "restored" runs in an empty volume that got that backup. Every phase uses the same address and Ana's browser profile.
//   node scripts/test-reader-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { readingMenu } = require('./reading.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'reader-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, tablet: { width: 820, height: 1180 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const profile = path.join(output, 'profile');
const steps = [], problems = [], pages = new Set(), heard = new Map();
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
let base = '';
// Two sizes; a repeat and a whole repeat of rows whose turns differ by size; one count stated wrong for M, corrected on approval.
const TITLE = 'Okapi mitt invented-private-reader';
const MITT = '# Invented Reader Mitt okapi-private-heading\n\nSizes: S (M)\nUS terms.\n\n## Cuff\nCast on 8 (12) sts.\n'
  + 'Row 1 (RS): *k2, p2; rep from * to end.\nRow 2 (WS): [k2, p2] 2 (3) times (8 (11) sts).\nRows 3-4: Rep rows 1-2.\nRep rows 1-2 2 (3) more times.\n';
const WRONG = 'Row 2 (WS): [k2, p2] 2 (3) times (8 (11) sts).', RIGHT = 'Row 2 (WS): [k2, p2] 2 (3) times (8 (12) sts).';

const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });
const database = (statement, ...values) => query(container, statement, ...values);
const id = () => crypto.randomUUID();
const sha = data => crypto.createHash('sha256').update(data).digest('hex');

async function step(name, work) {
  const started = Date.now();
  let result, timer;
  console.error(`step: ${name}`);
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { result = await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started, ...result });
}
async function poll(check, what, seconds = 20) {
  let problem = '';
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) {
    try { const found = await check(); if (found) return found; } catch (error) { problem = ` (${error.message})`; }
  }
  return assert.fail(`waited in vain: ${what}${problem}`);
}

// ── Browser helpers ────────────────────────────────────────────────────────

function watch(page) {
  page.setDefaultTimeout(12_000);
  pages.add(page);
  heard.set(page, []);
  page.on('close', () => pages.delete(page));
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('console', message => { if (message.type() === 'error' && message.text().startsWith('App crashed:')) problems.push(message.text()); });
  page.on('request', request => { const url = request.url(); if (/^https?:/.test(url) && ![base, target].some(own => url.startsWith(own))) problems.push(`external request: ${url}`); });
  page.on('response', answer => {
    const url = answer.url().slice(base.length);
    if (!url.startsWith('/api/')) return;
    heard.get(page)?.push(answer.body().then(body => ({ url, text: body.toString('utf8') }), () => ({ url, text: '' })));
  });
}
/** Ana's own browser, which keeps what it has when it is closed. */
async function launch() {
  const context = await chromium.launchPersistentContext(profile, { viewport: SIZES.desktop, reducedMotion: 'reduce' });
  context.on('page', watch);
  context.pages().forEach(watch);
  return context;
}
async function open(browser, who, size = 'desktop', colour = 'light') {
  const small = size === 'phone' || size === 'narrow';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', colorScheme: colour, acceptDownloads: true });
  context.on('page', watch);
  const page = await context.newPage();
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
async function disconnect(context) { proxy.up = false; await context.setOffline(true); }
async function connect(context) { proxy.up = true; await context.setOffline(false); }
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `reader-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data) => page.request.fetch(target + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status, code) {
  const answer = await send(page, method, url);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
  if (code) assert.equal((await answer.json()).detail.code, code, `${method} ${url}`);
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
const bar = (page, text) => page.locator('.notice-bar p', { hasText: text });
const box = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => box(page).locator('footer button[type=submit]');
const boxGone = page => page.locator('.project-dialog').waitFor({ state: 'detached' });
const counterOf = (page, key) => page.locator(`.workbench-counters [data-counter="${key}"]`);
const notes = page => page.locator('.notes-panel textarea');
const reader = page => page.locator('[data-native-reader]');
const where = page => page.locator('[data-native-where]');
const toggle = page => page.locator('[data-native-toggle]');
const saved = page => page.locator('.save-state[data-save="saved"]').waitFor();
const counted = () => database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', facts.project)[0][0];
const value = key => database('SELECT value FROM project_counters WHERE project_id=? AND key=?', facts.project, key)[0][0];
const position = async page => (await api(page, 'GET', `/api/projects/${facts.project}`)).position;
const records = page => api(page, 'GET', `/api/projects/${facts.project}/records`);
/** The version of the app that the server offers now. */
const shellVersion = async () => (await (await fetch(`${target}/sw.js`)).text()).match(/"version":\s*"([0-9a-f]+)"/)?.[1] ?? '';
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title]')].map(item => [item.value, item.getAttribute('aria-label'), item.title].join(' ')).join('\n')}`);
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
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture' && kind !== 'headings')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const missing = (await page.locator('body').innerText()).match(/\b(native|reader|step)[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' }); }
/** My Workshop opens the patterns (ST-157), so the projects are chosen in the Workshop itself. */
async function projectsList(page) {
  await page.locator('.app-shell').waitFor();
  // By its place in the menu: some steps run in another language.
  await page.locator('.desktop-nav-item:visible, .mobile-nav-item-main:visible').nth(1).click();
  await page.locator('[data-workshop]').waitFor();
  const choice = page.locator('[data-workshop-select]');
  await choice.waitFor({ state: 'attached' });
  if (await choice.isVisible()) await choice.selectOption('projects');
  else await page.locator('[data-workshop-section=projects]').click();
}
async function openProject(page) {
  await projectsList(page);
  await page.locator('.projects-page .project-card', { hasText: 'Cuff work' }).click();
  await page.locator('.workbench-title h1', { hasText: 'Cuff work' }).waitFor();
}
/** Kept on this device, as a person does before going without a connection. */
async function keepOffline(page) {
  await page.locator('.offline-control:not([data-keep="unknown"])').click();
  const dialog = page.getByRole('dialog', { name: 'Keep offline' });
  const download = dialog.getByRole('button', { name: /^(Keep offline|Download again)$/ });
  await dialog.waitFor();
  if (await download.count()) await download.click();
  await page.locator('.offline-control[data-keep="ready"]').waitFor({ timeout: 30_000 });
  await dialog.getByRole('button', { name: 'Close', exact: true }).last().click();
}
async function readWritten(page) {
  await poll(async () => toggle(page).isEnabled(), 'the written pattern can be read');
  if ((await toggle(page).getAttribute('data-native-toggle')) !== 'native') await toggle(page).click();
  await reader(page).waitFor();
}
const go = (page, direction) => page.locator(`[data-native-go="${direction}"]`).click();
async function moveTo(page, name) {
  for (let i = 0; i < 20 && (await where(page).innerText()) !== name; i += 1) await go(page, 1);
  assert.equal(await where(page).innerText(), name);
}
/** Words chosen in the step on the screen, as a person selects them. */
const choose = (page, words) => page.evaluate(wanted => {
  for (const element of document.querySelectorAll('[data-native-words]')) {
    const node = [...element.childNodes].find(item => item.nodeType === Node.TEXT_NODE && item.textContent.includes(wanted));
    if (!node) continue;
    const at = node.textContent.indexOf(wanted), range = document.createRange();
    range.setStart(node, at);
    range.setEnd(node, at + wanted.length);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  }
  return false;
}, words);
/** Where the server has the reading place, once it has arrived there. */
const placed = (page, wanted, what) => poll(async () => {
  const native = (await position(page)).native;
  return native && Object.entries(wanted).every(([key, item]) => JSON.stringify(native[key]) === JSON.stringify(item)) && native;
}, what);

/** The statement that a top-level node was read from, as nativeReview.ts statementOf() cuts it. */
function statementOf(doc, nodeId) {
  const [, region, startText] = nodeId.split(':');
  const start = Number(startText), source = doc.source.regions.find(item => item.id === region);
  const starts = [...doc.sections.map(section => section.id), ...doc.sections.flatMap(section => section.items.map(item => item.id))]
    .map(item => item.split(':')).filter(([, r]) => r === region).map(([, , s]) => Number(s)).filter(s => s > start);
  const next = starts.length ? Math.min(...starts) : Infinity;
  return { target: `${region}:${start}`, text: Array.from(source.text).slice(start, next).join('').replace(/\s+$/u, '') };
}

/** An invented pattern imported, read, corrected as a person corrects it and approved: its recipe and approved version. */
async function approveWritten(page, { text, title, craft, terms, corrections, asWritten = false, profile }) {
  const waiting = await api(page, 'POST', '/api/import/text', { text, title, format: 'markdown' });
  const recipe = (await api(page, 'POST', `/api/import/confirm/${waiting.recipe_id}`, { title })).recipe_id;
  await api(page, 'POST', `/api/recipes/${recipe}/revisions`);
  const revision = (await api(page, 'GET', `/api/recipes/${recipe}/extraction-sources`)).revisions[0];
  const made = await api(page, 'POST', `/api/recipes/${recipe}/extractions`,
    { operation_id: id(), revision_id: revision.id, asset_id: revision.files.find(file => file.kind === 'text').asset_id });
  await poll(async () => (await api(page, 'GET', `/api/extractions/${made.id}`)).status === 'complete', 'the extraction', 60);
  const draft = await api(page, 'POST', `/api/recipes/${recipe}/native-drafts`, { operation_id: id(), extraction_id: made.id, craft, language: 'en', terminology: terms, ...(profile ? {profile} : asWritten ? { profile: 'community-en/7' } : {}) });
  await poll(async () => (await api(page, 'GET', `/api/native-drafts/${draft.id}`)).status === 'open', 'the draft', 60);
  const read = await api(page, 'GET', `/api/native-drafts/${draft.id}/document`);
  const items = read.document.sections.flatMap(section => section.items);
  const fixes = corrections.map(({ row: number, wrong, right, reason }, at) => {
    const statement = statementOf(read.document, items.find(item => item.type === 'row' && item.from === number).id);
    assert.equal(statement.text, wrong);
    return { id: `c${at + 1}`, target: statement.target, target_sha256: sha(statement.text), text: right, reason };
  });
  const classifications = [];
  if (asWritten) {
    const stack = [...items];
    while (stack.length) {
      const node = stack.pop(); stack.push(...(node.clauses ?? []), ...(node.body ?? []));
      if (['prose', 'unknown'].includes(node.type)) classifications.push({ id: `w${classifications.length}`, target: node.id,
        target_sha256: sha(node.text), as: 'work', reason: null, note: 'Follow the original work; counts are not calculated.' });
    }
  }
  const edited = await api(page, 'POST', `/api/native-drafts/${draft.id}/save`,
    { operation_id: id(), base_version: read.version, base_sha256: read.document_sha256, review: { ...read.document.review, corrections: fixes, classifications } });
  assert.equal(edited.blocking, 0);
  const now = await api(page, 'GET', `/api/native-drafts/${draft.id}/document`);
  const approved = await api(page, 'POST', `/api/native-drafts/${draft.id}/approve`, {
    operation_id: id(), version: now.version, document_sha256: now.document_sha256, source_revision_id: edited.revision_id, manifest_sha256: edited.manifest_sha256, source_reviewed: true });
  return { recipe, approved: approved.revision.id, first: revision.id };
}

// ── The accounts, an approved written pattern and a project, on the version before when it upgrades ──

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner and two members; Ana reads her mitt, corrects a count, approves it and starts a project of it', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana);
    const mitt = await approveWritten(page, { text: MITT, title: TITLE, craft: 'knitting', terms: 'us', corrections: [{ row: 2, wrong: WRONG, right: RIGHT, reason: 'M by arithmetic' }] });
    facts.recipe = mitt.recipe;
    facts.approved = mitt.approved;
    facts.sha = database('SELECT native_sha256 FROM pattern_revision_native WHERE revision_id=?', facts.approved)[0][0];
    facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.recipe, revision_id: facts.approved, name: 'Cuff work', status: 'active', creation_key: id() })).id;
    facts.other = (await api(page, 'POST', '/api/projects', { recipe_id: facts.recipe, revision_id: mitt.first, name: 'Older', status: 'active', creation_key: id() })).id;
    await api(page, 'POST', `/api/projects/${facts.project}/counter-events`, { event_id: id(), kind: 'delta', counter: 'row', delta: 4 });
    facts.secrets = [TITLE, 'okapi-private-heading', 'Second row, purl side'];
    await page.context().close();
  });

  // On the image before when it upgrades: this is the app from before, and what it leaves on the device is its own.
  await step('Ana keeps Cuff work on her device and leaves counts, a note, a step as her place, a part and a running timer there that were never sent', async () => {
    facts.shell = await shellVersion();
    const context = await launch();
    const own = context.pages()[0] ?? await context.newPage();
    await own.goto(base);
    await signIn(own, ana);
    await openProject(own);
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^4$/ }).waitFor();
    await keepOffline(own);
    await disconnect(context);
    for (let i = 0; i < 2; i += 1) await counterOf(own, 'row').getByRole('button', { name: /add one/ }).click();
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^6$/ }).waitFor();
    await notes(own).fill('Written on the app before');
    await notes(own).blur();
    await own.locator('.timer-panel').getByRole('button', { name: 'Start', exact: true }).click();
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    await own.locator('[data-step-add]').click();
    await box(own).locator('[data-step-field="body"]').fill('Made on the app before');
    await submit(own).click();
    await boxGone(own);
    const [made] = await own.locator('[data-step]').evaluateAll(all => all.map(item => item.dataset.step));
    await own.locator(`[data-step="${made}"] .steps-item-main`).click();   // the step that she is on: her place
    await own.locator(`.current-step[data-current-step="${made}"]`).waitFor();
    await own.getByRole('button', { name: 'Add a part', exact: true }).focus();
    await own.keyboard.press('Enter');
    await own.keyboard.type('Thumb');
    await own.keyboard.press('Enter');
    await own.locator('[data-part="Thumb"]').waitFor();
    await own.keyboard.press('Escape');
    await own.locator('.save-state[data-save="device"]').first().waitFor();
    await sleep(1_000);   // the place is stored a moment after it changes
    await context.close();
    proxy.up = true;
    assert.equal(value('row'), 4, 'nothing was sent');
    const elsewhere = await open(browser, ana);
    const kept = await records(elsewhere);
    assert.deepEqual([kept.cues, kept.parts, kept.work], [[], [], []], 'nothing was sent');
    await elsewhere.context().close();
    facts.events = counted();
    facts.before = { cue: made, started: Date.now() };
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const context = await launch();
  const own = context.pages()[0] ?? await context.newPage();
  const admin = await open(browser, owner), other = await open(browser, ben);
  const upgraded = facts.shell !== await shellVersion();

  await step('the app from before and this one on one device: its counts, note, step, place, part and running timer once, and the old window stores nothing', async () => {
    assert.deepEqual(database('SELECT native FROM project_positions WHERE project_id=?', facts.project), [['']], 'an upgraded project has no place in it');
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
      assert.equal(await toggle(own).count(), 0, 'not the app from before');
      await own.evaluate(async () => { await (await navigator.serviceWorker.ready).update(); });
      await bar(own, 'new version').getByRole('button', { name: 'Update now' }).click();
      await own.waitForFunction(() => !window.sameWindow);
      await openProject(own);
      await bar(older, 'can no longer store').waitFor();
      await counterOf(older, 'row').getByRole('button', { name: /add one/ }).click();
      await older.locator('.save-state[data-save="unstored"]', { hasText: 'updated in another window' }).waitFor();
    }
    await counterOf(own, 'row').locator('.counter-value', { hasText: /^6$/ }).waitFor();
    hold.times = 0;
    await own.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await poll(() => value('row') === 6, 'the counts from before, once');
    await poll(async () => (await api(own, 'GET', `/api/projects/${facts.project}`)).notes.body === 'Written on the app before', 'the note from before');
    // The step, the place on it, the part and the timer that the app before kept are here, and sent once.
    const kept = await poll(async () => { const now = await records(own); return now.cues.length && now.parts.length && now; }, 'the records from before');
    assert.deepEqual([kept.cues.map(cue => [cue.id, cue.body]), kept.parts.map(part => part.name), kept.work.length],
      [[[facts.before.cue, 'Made on the app before']], ['Thumb'], 0], 'a running timer is on the device until it stops');
    await poll(async () => (await position(own)).cue === facts.before.cue, 'the place from before');
    await own.locator(`.current-step[data-current-step="${facts.before.cue}"]`).waitFor();
    await own.locator('[data-part="Thumb"]').waitFor();
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    await saved(own);
    await sleep(1_000);
    assert.equal(value('row'), 6, 'nothing twice');
    // Stopped here: one stretch, from when it was started on the app before.
    await own.locator('.timer-panel').getByRole('button', { name: 'Stop', exact: true }).click();
    await own.locator('.timer-panel[data-timer="none"]').waitFor();
    const { work } = await poll(async () => { const now = await records(own); return now.work.length && now.work[0].ended_at && now; }, 'the stretch of work');
    assert.equal(work.length, 1);
    assert(Date.parse(work[0].started_at) <= facts.before.started, `started ${work[0].started_at}, on the app before`);
    facts.work = work.map(item => item.id);
    // The step goes again, so that the next checks begin without one.
    const [cue] = (await records(own)).cues;
    await api(own, 'POST', `/api/projects/${facts.project}/records`, { op_id: id(), kind: 'cue', id: cue.id, base_version: cue.version, set: { removed: true } });
    await older.close();
    facts.events = counted();
    return { upgraded };
  });

  await step('the written pattern opens at its start, as written, and moving through it never counts', async () => {
    await readWritten(own);
    await own.locator('[data-native-reviewed]', { hasText: 'Conversion reviewed · not tested by making it' }).waitFor();
    assert.match(await own.locator('[data-native-reviewed]').innerText(), /US terms · Size S/);
    assert.equal(await where(own).innerText(), 'Start');
    const seen = [];
    for (let i = 0; i < 8; i += 1) { await go(own, 1); seen.push(await where(own).innerText()); }
    assert.deepEqual(seen, ['Row 1 (RS)', 'Row 2 (WS)', 'Row 3 · as Row 1', 'Row 4 · as Row 2',
      'Rows 1–2 again · as Row 1 · pass 1', 'Rows 1–2 again · as Row 2 · pass 1', 'Rows 1–2 again · as Row 1 · pass 2', 'Rows 1–2 again · as Row 2 · pass 2']);
    assert(await own.locator('[data-native-go="1"]').isDisabled(), 'the end');
    await own.locator('[data-native-rows]', { hasText: 'Row 4 of 4 in this step' }).waitFor();
    await go(own, -1);
    await placed(own, { size: 0, range: 2, view: 'native' }, 'the place reaches the server');
    assert.deepEqual([counted(), value('row')], [facts.events, 6], 'reading counts nothing');
    assert.deepEqual((await records(own)).work.map(item => item.id), facts.work, 'and records no work: only the stretch timed on the app before');
    await shot(own, 'reading');
  });

  await step('another size: the same place where it is there, a question where it is not', async () => {
    await own.locator('[data-native-size-pick]').selectOption({ label: 'M' });
    await own.locator('[data-native-rows]', { hasText: 'Row 3 of 6 in this step' }).waitFor();
    await go(own, 1);
    await go(own, 1);
    await go(own, 1);
    await own.locator('[data-native-rows]', { hasText: 'Row 6 of 6 in this step' }).waitFor();
    await placed(own, { size: 1, range: 5 }, 'size M, sixth row');
    await own.locator('[data-native-size-pick]').selectOption({ label: 'S' });
    const question = own.locator('[data-native-size-question]');
    await question.getByText('This place is not in size S').waitFor();
    assert.equal(await own.locator('[data-native-size-pick]').inputValue(), '1', 'nothing moved by itself');
    await shot(own, 'size-question');
    await question.getByRole('button', { name: 'Go to the last available row' }).click();
    await own.locator('[data-native-rows]', { hasText: 'Row 4 of 4 in this step' }).waitFor();
    await placed(own, { size: 0, range: 3 }, 'the last row in S');
  });

  await step('turns of a repeat for the size, a correction beside the original, and the row worked out', async () => {
    await own.locator('.native-reader-more summary', { hasText: 'All steps' }).click();
    await own.locator('.native-reader-outline button', { hasText: 'Row 2 (WS)' }).click();
    await own.locator('[data-native-size-pick]').selectOption({ label: 'M' });
    const correction = own.locator('[data-native-correction]');
    await correction.getByText('M by arithmetic').waitFor();
    assert.match(await correction.innerText(), /\(8 \(11\) sts\)/, 'the original is kept');
    assert.match(await own.locator('.native-step-text').innerText(), /\(8 \(12\) sts\)/);
    assert.match(await own.locator('[data-native-counts]').innerText(), /pattern says 12 · counted 12 · first said 11/);
    await own.locator('[data-native-enter]').click();
    const at = own.locator('[data-native-turn-at]');
    await at.getByText('Turn 1 of 3').waitFor();
    await own.locator('[data-native-turn="1"]').click();
    await own.locator('[data-native-turn="1"]').click();
    await at.getByText('Turn 3 of 3').waitFor();
    assert(await own.locator('[data-native-turn="1"]').isDisabled(), 'three turns in M');
    const third = await placed(own, { size: 1, range: 0 }, 'the third turn');
    assert.equal(third.repeats[0].turn, 2);
    await own.locator('[data-native-size-pick]').selectOption({ label: 'S' });
    await own.locator('[data-native-size-question]').getByRole('button', { name: 'Go to the start of this step' }).click();
    await own.locator('[data-native-enter]').waitFor();
    await placed(own, { size: 0, repeats: [] }, 'S, out of the repeat');
    await own.locator('[data-native-worked]').click();
    assert.deepEqual(await own.locator('[data-native-pieces] .native-piece').allInnerTexts(), ['k2', 'p2', 'k2', 'p2']);
    assert.deepEqual([counted(), value('row')], [facts.events, 6]);
    await shot(own, 'turns');
  });

  await step('the source beside it is the text it was read from, and no other file', async () => {
    await own.locator('[data-native-compare]').click();
    await own.locator('[data-native-source] mark', { hasText: 'Row 2 (WS)' }).waitFor();
    assert.equal(await own.locator('[data-native-picture]').count(), 0, 'a text has no pages to picture');
    await own.locator('[data-native-source-file]').waitFor();
    await shot(own, 'compare');
    await own.locator('[data-native-compare]').click();
  });

  await step('a step and a bookmark in the written pattern lead back to it; one from another document is not available', async () => {
    database("INSERT INTO project_bookmarks (project_id, id, name, position, source, asset, page, page_offset, zoom, quote, version, removed_at, created_at, updated_at, native) "
      + "VALUES (?, 'stale-mark-0001', 'From another pattern', 9, '', '', 0, 0, 1, '', 1, NULL, '2026-01-01T00:00:00', '2026-01-01T00:00:00', ?)",
    facts.project, JSON.stringify({ document: 'b'.repeat(64), node: 'row:p1r6:20', range: 0, repeats: [], size: 0, v: 1 }));
    assert(await choose(own, 'k2, p2'), 'words chosen');
    await own.locator('[data-step-add]').click();
    await box(own).locator('[data-step-field="body"]').fill('Second row, purl side');
    await box(own).locator('[data-step-place-here]').check();
    assert.match(await box(own).locator('label', { has: own.locator('[data-step-place-here]') }).innerText(), /Written pattern · Row 2 \(WS\) · S · “k2, p2”/);
    await submit(own).click();
    await boxGone(own);
    await own.locator('[data-bookmark-add]').click();
    await box(own).locator('[data-step-field="label"]').fill('Row two');
    await submit(own).click();
    await boxGone(own);
    const now = await poll(async () => { const seen = await records(own); return seen.cues.length === 1 && seen.bookmarks.length === 2 && seen; }, 'the step and bookmark');
    const [cue] = now.cues, mark = now.bookmarks.find(item => item.name === 'Row two');
    assert.deepEqual([cue.source, cue.native.quote, cue.native.node, mark.source, mark.native.node], ['', 'k2, p2', cue.native.node, '', cue.native.node]);
    await own.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await own.locator('[data-bookmark="stale-mark-0001"] [data-step-where="unavailable"]').waitFor();
    assert(await own.locator('[data-bookmark="stale-mark-0001"] .steps-item-main').isDisabled(), 'never somewhere else instead');
    await go(own, -1);
    await own.locator(`[data-bookmark="${mark.id}"] .steps-item-main`).click();
    await where(own).getByText('Row 2 (WS)').waitFor();
    await go(own, 1);
    await own.locator(`[data-step="${cue.id}"] .steps-item-main`).click();
    await where(own).getByText('Row 2 (WS)').waitFor();
    await own.locator('.current-step [data-step-place="here"]', { hasText: '“k2, p2”' }).waitFor();
    await placed(own, { node: cue.native.node }, 'the step brings the place');
    assert.deepEqual([counted(), value('row')], [facts.events, 6]);
    facts.cue = cue.id;
  });

  await step('another window moves on and this one follows; a move on another device at the same time is a question', async () => {
    const second = await context.newPage();
    await second.goto(base);
    await openProject(second);
    await reader(second).waitFor();
    await go(second, 1);
    await poll(async () => { const native = (await position(second)).native; return native.node.startsWith('ref:') && native.range === 0; }, 'the other window moved to row 3');
    await own.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await where(own).getByText('Row 3 · as Row 1').waitFor();
    await second.close();   // windows of one browser share one queue: only another device can move at the same time
    const device = await open(browser, ana);
    await openProject(device);
    await where(device).getByText('Row 3 · as Row 1').waitFor();
    const hold = { match: entry => entry.method === 'PUT' && entry.url.endsWith('/position'), times: 1, before: null };
    let release;
    hold.before = new Promise(resolve => { release = resolve; });
    proxy.rules.push(hold);
    const sent = proxy.log.length;
    await go(own, 1);   // held on its way
    await poll(() => proxy.log.slice(sent).some(entry => entry.method === 'PUT' && entry.url.endsWith('/position') && entry.body.includes('"range":1')), 'this move is on its way');
    const mark = proxy.log.length;
    await go(device, 1);
    await go(device, 1);
    await poll(() => proxy.log.slice(mark).some(entry => entry.method === 'PUT' && entry.url.endsWith('/position') && entry.status === 200 && entry.body.includes('"range":0')), 'the other window saved first');
    release();
    await own.locator('.project-question', { hasText: 'place' }).getByRole('button').nth(1).click();   // theirs
    await where(own).getByText('Rows 1–2 again · as Row 1 · pass 1').waitFor();
    await saved(own);
    await device.context().close();
  });

  await step('kept on the device: the written pattern reads and moves without a connection, and the place is sent once', async () => {
    // The copy that the app before kept has no written pattern in it: it says so, and is made complete again.
    if (upgraded) await own.locator('.offline-control[data-keep="incomplete"]').waitFor();
    await keepOffline(own);
    const kept = await own.evaluate(async () => new Promise(resolve => {
      const request = indexedDB.open('stitch-studio');
      request.onsuccess = () => { resolve(request.result.version); request.result.close(); };
      request.onerror = () => resolve(0);
    }));
    assert.equal(kept, 5, 'the current preserving device schema, including chart places');
    await disconnect(context);
    await own.reload();
    await openProject(own);
    await reader(own).waitFor();
    await where(own).getByText('Rows 1–2 again · as Row 1 · pass 1').waitFor();
    await go(own, 1);
    await own.locator('.save-state[data-save="device"]').first().waitFor();
    const puts = proxy.log.length;
    await connect(context);
    await own.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await placed(own, { range: 1 }, 'the place from without a connection');
    await saved(own);
    await sleep(800);
    assert.equal(proxy.log.slice(puts).filter(entry => entry.method === 'PUT' && entry.url.endsWith('/position')).length, 1, 'sent once');
    assert.deepEqual([counted(), value('row')], [facts.events, 6]);
    facts.place = (await position(own)).native;
  });

  await step('the approved file only through its own project: not to Ben, the owner or a guest, and not of another version', async () => {
    const file = `native-${facts.sha}`;
    const answer = await send(own, 'GET', `/api/projects/${facts.project}/assets/${file}`);
    assert.equal(sha(await answer.body()), facts.sha);
    await refused(own, 'GET', `/api/projects/${facts.other}/assets/${file}`, 404, 'asset_not_found');
    for (const who of [other, admin]) await refused(who, 'GET', `/api/projects/${facts.project}/assets/${file}`, 404, 'project_not_found');
    const guest = await browser.newContext();
    assert.equal((await guest.request.get(`${target}/api/projects/${facts.project}/assets/${file}`)).status(), 401);
    await guest.close();
  });

  await step('an answer held across an account switch is never shown to the next person', async () => {
    const page = await open(browser, ana);
    await openProject(page);
    await reader(page).waitFor();
    let release;
    const held = new Promise(resolve => { release = resolve; });
    proxy.rules.push({ match: entry => entry.method === 'GET' && entry.url === `/api/projects/${facts.project}`, times: 1, hold: held });
    await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await poll(() => proxy.log.some(entry => entry.method === 'GET' && entry.url === `/api/projects/${facts.project}` && entry.status), 'the project was asked for');
    await page.context().clearCookies();
    await page.goto(base);
    await signIn(page, ben);
    heard.get(page).splice(0);
    release();
    await sleep(800);
    await nothingOf(page, facts.secrets, 'Ben after Ana');
    await page.context().close();
  });

  await step('the library reads an approved version from History, and keeps no place', async () => {
    const page = await open(browser, ana);
    const kept = (await position(page)).native;
    await page.evaluate(([key, value_]) => localStorage.setItem(key, value_),
      [`knitting_app_resume_v1_${await myId(page)}`, JSON.stringify({ activeView: 'recipes', recipeId: facts.recipe, initialViewMode: 'original', unsent: true, updatedAt: Date.now() })]);
    await page.reload();
    await page.locator('.viewer').waitFor();
    await readingMenu(page, '.viewer-action-btn:has(svg.lucide-history)');   // ST-157: in the reading menu of the pattern
    await box(page).locator('[data-read-written]').click();
    await box(page).locator('[data-library-reader] [data-native-reader]').waitFor();
    await go(page, 1);
    await page.locator('[data-library-reader] [data-native-where]', { hasText: 'Row 1 (RS)' }).waitFor();
    await shot(page, 'library');
    assert.deepEqual((await position(page)).native, kept);
    await page.context().close();
  });

  await step('a correction with no words in the source is said in full or deferred to, never guessed, and counts after a range say so', async () => {
    const page = await open(browser, ana);
    const reed = await approveWritten(page, {
      text: '# Invented Reed Cowl reader-check\n\nCast on 4 sts.\nRow 1: k4.\nRows 2-4: k1, m1, k to end (7 sts).\nRow 5: p7.\n',
      title: 'Invented Reed Cowl', craft: 'knitting', terms: 'us',
      corrections: [{ row: 1, wrong: 'Row 1: k4.', right: 'Row 1: k to last 2 sts, p2.', reason: 'Rib edge' }],
    });
    await api(page, 'POST', '/api/projects', { recipe_id: reed.recipe, revision_id: reed.approved, name: 'Reed work', status: 'active', creation_key: id() });
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await projectsList(page);
    await page.locator('.projects-page .project-card', { hasText: 'Reed work' }).click();
    await readWritten(page);
    await go(page, 1);
    await where(page).getByText('Row 1').waitFor();
    // Before, this crashed the view: 'to last' is said in full, beside the correction and the original.
    assert.deepEqual(await page.locator('[data-native-depth="0"] > li').allInnerTexts(), ['k to last 2 sts', 'p2']);
    await page.locator('[data-native-correction]', { hasText: 'Rib edge' }).waitFor();
    assert.equal(await page.locator('[data-native-unsaid]').count(), 0);
    await go(page, 1);
    await where(page).getByText('Row 2').waitFor();
    const counts = page.locator('[data-native-counts]');
    assert.equal(await counts.getAttribute('data-native-counts-scope'), 'block');
    assert.match(await counts.innerText(), /^Counts after all of Rows 2–4, not after this row: pattern says 7 · counted 7/);
    await shot(page, 'range-counts');
    await go(page, 1);
    await go(page, 1);
    await where(page).getByText('Row 4').waitFor();
    assert.equal(await counts.getAttribute('data-native-counts-scope'), 'row', 'after the last row of the range they are its counts');
    assert.doesNotMatch(await counts.innerText(), /Counts after/);
    // Where a crochet stitch goes ('same st') is not kept in what was read: it is never said as 'next st', only shown as corrected.
    const strip = await approveWritten(page, {
      text: '# Invented Pebble Strip reader-check\n\nUS terms.\nCh 4.\nRow 1: sc in 2nd ch from hook and in each ch across (3 sts).\nRow 2: ch 1, turn, sc in each st across (3 sts).\n',
      title: 'Invented Pebble Strip', craft: 'crochet', terms: 'us',
      corrections: [{ row: 2, wrong: 'Row 2: ch 1, turn, sc in each st across (3 sts).', right: 'Row 2: ch 1, turn, 3 sc in same st, sc in next 2 sts (5 sts).', reason: 'Corner' }],
    });
    await api(page, 'POST', '/api/projects', { recipe_id: strip.recipe, revision_id: strip.approved, name: 'Strip work', status: 'active', creation_key: id() });
    await projectsList(page);
    await page.locator('.projects-page .project-card', { hasText: 'Strip work' }).click();
    await readWritten(page);
    await moveTo(page, 'Row 2');
    await page.locator('[data-native-words]', { hasText: '3 sc in same st' }).waitFor();
    assert.deepEqual(await page.locator('[data-native-depth="0"] > li').allInnerTexts(),
      ['ch 1 (does not count as a st)', 'turn', 'Said in the corrected words above', 'Said in the corrected words above']);
    assert.doesNotMatch((await page.locator('[data-native-depth="0"]').innerText()), /next st/);
    await shot(page, 'deferred-clauses');
    await page.context().close();
  });

  await step('as-written measurement and holder work are native steps with source comparison and honest counts', async () => {
    const page = await open(browser, ana);
    const vest = await approveWritten(page, { title: 'Invented Alder Vest', craft: 'knitting', terms: 'us', corrections: [], asWritten: true,
      text: '# Invented Alder Vest\nSizes: S (M)\nCast on 8 (10) sts.\nRow 1: k8 (10) (8 (10) sts).\n'
        + 'Work in pattern until the piece measures 20 (24) cm.\nRow 2: k2, place the remaining stitches on a holder (6 (8) sts).\n' });
    const project = await api(page, 'POST', '/api/projects', { recipe_id: vest.recipe, revision_id: vest.approved, name: 'Alder work', status: 'active', creation_key: id() });
    const counters = database('SELECT key, value FROM project_counters WHERE project_id=? ORDER BY key', project.id);
    await page.reload();
    await projectsList(page);
    await page.locator('.projects-page .project-card', { hasText: 'Alder work' }).click();
    await readWritten(page); await go(page, 1); await go(page, 1);
    await page.locator('[data-native-step="work"]', { hasText: '20 (24) cm' }).waitFor();
    await page.locator('[data-native-notes] [data-code="work_as_written"]').waitFor();
    await page.locator('[data-native-size-pick]').selectOption({ label: 'M' });
    await page.locator('[data-native-compare]').click();
    await page.locator('[data-native-source] mark', { hasText: '20 (24) cm' }).waitFor();
    await go(page, 1);
    await page.locator('[data-native-work-note]', { hasText: 'stitch counts' }).waitFor();
    assert.match(await page.locator('[data-native-counts]').innerText(), /pattern says 8/);
    assert.doesNotMatch(await page.locator('[data-native-counts]').innerText(), /counted [0-9]/);
    assert.deepEqual(database('SELECT key, value FROM project_counters WHERE project_id=? ORDER BY key', project.id), counters);
    await page.setViewportSize(SIZES.narrow); await measured(page, 'as-written work at 320 pixels'); await shot(page, 'as-written-320');
    await page.context().close();
  });

  await step('multiple stitches stay in the starting chain and each stitch through approval and native reading',async()=>{
    const page=await open(browser,ana);
    const first='Round 1: make six (eight) single crochet stitches in the second chain from the hook (6 (8) sts).';
    const second='Round 2: double the stitches by working two single crochets in every stitch (12 (16) sts).';
    const source=await approveWritten(page,{title:'Invented Foundation Swatch',craft:'crochet',terms:'us',profile:'community-en/12',
      text:'Sizes: S (M)\nUS terms.\nCh 2.\n'+first+'\n'+second+'\n',corrections:[
        {row:1,wrong:first,right:'Round 1: 6 (8) sc in second ch from hook (6 (8) sts).',reason:'Keep all stitches in the starting chain'},
        {row:2,wrong:second,right:'Round 2: [2 sc in each st around] (12 (16) sts).',reason:'Keep two stitches in each stitch'}]});
    const project=await api(page,'POST','/api/projects',{recipe_id:source.recipe,revision_id:source.approved,name:'Foundation work',creation_key:id()});
    facts.foundation={revision:source.approved,sha:database('SELECT native_sha256 FROM pattern_revision_native WHERE revision_id=?',source.approved)[0][0]};
    const counters=database('SELECT key,value FROM project_counters WHERE project_id=? ORDER BY key',project.id);
    await page.reload();await projectsList(page);
    await page.locator('.projects-page .project-card',{hasText:'Foundation work'}).click();
    await readWritten(page);await go(page,1);
    await page.locator('[data-native-size-pick]').selectOption({label:'M'});
    assert.deepEqual(await page.locator('[data-native-depth="0"] > li').allInnerTexts(),['6 (8) sc in 2nd ch from hook']);
    assert.match(await page.locator('[data-native-counts]').innerText(),/counted 8/);
    await go(page,1);
    assert.deepEqual(await page.locator('[data-native-depth="0"] > li').allInnerTexts(),['2 sc in each st']);
    assert.match(await page.locator('[data-native-counts]').innerText(),/counted 16/);
    assert.deepEqual(database('SELECT key,value FROM project_counters WHERE project_id=? ORDER BY key',project.id),counters);
    await page.setViewportSize(SIZES.narrow);await measured(page,'foundation work at 320 pixels');await shot(page,'foundations-320');
    await page.context().close();
  });

  await step('six languages on a phone, light and dark, 320 pixels wide and a tablet', async () => {
    for (const [index, language] of LANGUAGES.entries()) {
      const colour = index % 2 ? 'dark' : 'light';
      const phone = await open(browser, ana, index === LANGUAGES.length - 1 ? 'narrow' : 'phone', colour);
      await looks(phone, language, colour);
      await phone.reload();
      await openProject(phone);
      await reader(phone).waitFor();
      await measured(phone, `${language} reader`);
      await phone.locator('[data-native-compare]').click();
      await phone.locator('[data-native-source] mark').first().waitFor();
      await measured(phone, `${language} compare`);
      if (index < 2) await shot(phone, `${language}-${colour}`);
      await looks(phone, 'en');
      await phone.context().close();
    }
    const tablet = await open(browser, ana, 'tablet', 'dark');
    await openProject(tablet);
    await reader(tablet).waitFor();
    await measured(tablet, 'tablet reader');
    await tablet.context().close();
    assert.deepEqual((await position(own)).native, facts.place, 'looking moved nothing');
  });

  await step('nothing was counted, and the earlier project and version are as they were', async () => {
    assert.deepEqual([counted(), value('row')], [facts.events, 6]);
    assert.deepEqual(database('SELECT native FROM project_positions WHERE project_id=?', facts.other), [['']]);
    facts.records = await records(own);
  });
  await context.close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page) {
  if(facts.foundation)assert.equal(database('SELECT native_sha256 FROM pattern_revision_native WHERE revision_id=?',facts.foundation.revision)[0][0],facts.foundation.sha);
  await step('the place, the step and the bookmarks in the written pattern are as they were', async () => {
    assert.deepEqual((await position(page)).native, facts.place);
    const now = await records(page);
    assert.deepEqual([now.cues, now.bookmarks], [facts.records.cues, facts.records.bookmarks]);
    assert.equal(counted(), facts.events);
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page);
  await step('a backup with the places in the written pattern', async () => {
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 90);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'reader-backup.zip'), await file.body());
  });
}

async function restored(browser) {
  const page = await open(browser, ana, 'phone');
  await same(page);
  await step('the restored library reads on at the same place, on a phone', async () => {
    await openProject(page);
    await reader(page).waitFor();
    assert.equal(await page.locator('[data-native-reader]').getAttribute('data-native-range'), String(facts.place.range));
    await measured(page, 'restored phone');
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => { proxy.server.listen(phase === 'earlier' ? 0 : facts.port, '127.0.0.1', resolve); });
  if (phase === 'earlier') facts.port = proxy.server.address().port;
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream=device-count=0'] });
  try {
    await { earlier, before, after, restored }[phase](browser);
    if (phase !== 'restored') fs.writeFileSync(factsFile, JSON.stringify(facts));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    if (problems.length) console.error(problems.join('\n'));
    await Promise.all([...pages].filter(page => !page.isClosed()).map((page, index) => page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`), timeout: 5_000 }).catch(() => undefined)));
    throw error;
  } finally {
    await browser.close();
    proxy.server.closeAllConnections();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
