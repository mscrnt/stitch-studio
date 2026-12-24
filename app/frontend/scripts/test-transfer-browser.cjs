// Passing on an approved written pattern (ADR-032) in a real browser: the owner chooses it and writes an explanation, looks
// at exactly what goes and changes a share from before the upgrade; the person reads it, copies it, starts a project of the
// passed-on version and reads it without a connection; the share ends and the copy stays; the owner remixes her own with it;
// she sends it to Community, the curator reads the round that was sent, a member adds it and a guest reads it; six languages
// on a phone; a recreated container and a restored library. The owner's reasons and hashes never reach anybody else.
// Invented patterns only; no provider, OCR or model is involved. Started by scripts/smoke_compose.py --suite transfer.
// "earlier" makes the accounts, an approved written pattern and a plain share of it (on the older image when it upgrades);
// "before" does the work; "after" runs in a recreated container and takes a backup; "restored" runs in an empty volume
// that got that backup.
//   node scripts/test-transfer-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { readingMenu } = require('./reading.cjs');
const { place } = require('./places.cjs');

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'transfer-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const profile = path.join(output, 'profile');
const steps = [], problems = [], pages = new Set(), heard = new Map();
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
let base = '';
const TITLE = 'Okapi mitt invented-private-transfer';
const MITT = '# Invented Transfer Mitt\n\nSizes: S (M)\nUS terms.\n\n## Cuff\nCast on 8 (12) sts.\n'
  + 'Row 1 (RS): *k2, p2; rep from * to end.\nRow 2 (WS): [k2, p2] 2 (3) times (8 (11) sts).\nRows 3-4: Rep rows 1-2.\nRep rows 1-2 2 (3) more times.\n';
const WRONG = 'Row 2 (WS): [k2, p2] 2 (3) times (8 (11) sts).', RIGHT = 'Row 2 (WS): [k2, p2] 2 (3) times (8 (12) sts).';
const REASON = 'okapi-private-reason: M by arithmetic';
const EXPLAINED = 'Invented: the M count did not add up.', SENT_EXPLAINED = 'Invented: counted again for Community.';
const NEWER_EXPLAINED = 'Invented: counted a third time, for the newer version.';
const BEN_EXPLAINED = 'Invented: Ben passes it on with his own words.';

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
/** Ben's own browser, which keeps what it has when it is closed. */
async function launch() {
  const context = await chromium.launchPersistentContext(path.join(profile, 'ben'), { viewport: SIZES.desktop, reducedMotion: 'reduce' });
  context.on('page', watch);
  context.pages().forEach(watch);
  return context;
}
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', acceptDownloads: true });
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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `transfer-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data) => page.request.fetch(target + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status) {
  const answer = await send(page, method, url);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
const dialog = page => page.locator('.project-dialog[role=dialog]').last();
const submit = page => dialog(page).locator('footer button[type=submit]').click();
const reader = page => page.locator('[data-native-reader]');
const toggle = page => page.locator('[data-native-toggle]');
async function show(page, view, place = {}) {
  const me = await myId(page);
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, ...place, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
}
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title]')].map(item => [item.value, item.getAttribute('aria-label'), item.title].join(' ')).join('\n')}`);
/** Neither on the screen nor in any answer that this window got since it was last asked. */
async function nothingOf(page, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of facts.private) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
async function measured(page, label) {
  // ST-173: only what is drawn can move what is measured. A transition inside a closed <details> is never drawn, so it never
  // starts or finishes (Chromium keeps it pending); waiting for it would wait for ever (r2/probe/transfer-reach.jsonl).
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity
    && (!item.effect.target || item.effect.target.checkVisibility())).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture' && kind !== 'headings')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const missing = (await page.locator('body').innerText()).match(/\b(native|reader|pass|share|publish)[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language) { await api(page, 'PUT', '/api/auth/settings', { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' }); }
/** Opens the written pattern that goes or went along, and its first correction. */
async function readPassedOn(scope, explanation) {
  await scope.locator('[data-passed-on]').first().waitFor();
  await scope.locator('[data-passed-on-open]').first().click();
  await scope.locator('[data-native-reader]').first().waitFor();
  for (let i = 0; i < 12 && !(await scope.locator('[data-native-correction]').count()); i += 1) await scope.locator('[data-native-go="1"]').first().click();
  const said = await scope.locator('[data-native-correction]').first().innerText();
  assert(said.includes(explanation), `the explanation is shown: ${said}`);
  assert(!said.includes('okapi-private-reason'), 'never the owner\'s own reason');
}
async function openProject(page, name) {
  await page.locator('.app-shell').waitFor();
  await place(page, 'projects');   // ST-159/171: Projects is in My Studio
  await page.locator('.projects-page .project-card', { hasText: name }).click();
  await page.locator('.workbench-title h1', { hasText: name }).waitFor();
}
async function readWritten(page) {
  await poll(async () => toggle(page).isEnabled(), 'the written pattern can be read');
  if ((await toggle(page).getAttribute('data-native-toggle')) !== 'native') await toggle(page).click();
  await reader(page).waitFor();
}
async function keepOffline(page) {
  await page.locator('.offline-control:not([data-keep="unknown"])').click();
  const box = page.getByRole('dialog', { name: 'Keep offline' });
  const download = box.getByRole('button', { name: /^(Keep offline|Download again)$/ });
  await box.waitFor();
  if (await download.count()) await download.click();
  await page.locator('.offline-control[data-keep="ready"]').waitFor({ timeout: 30_000 });
  await box.getByRole('button', { name: 'Close', exact: true }).last().click();
}
const counted = project => database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', project)[0][0];
const received = async (page, recipe) => (await api(page, 'GET', `/api/recipes/${recipe}/revisions`)).revisions.find(item => item.native?.schema === 'stitch-native-transfer');

/** The statement that a top-level node was read from, as nativeReview.ts statementOf() cuts it. */
function statementOf(doc, nodeId) {
  const [, region, startText] = nodeId.split(':');
  const start = Number(startText), source = doc.source.regions.find(item => item.id === region);
  const starts = [...doc.sections.map(section => section.id), ...doc.sections.flatMap(section => section.items.map(item => item.id))]
    .map(item => item.split(':')).filter(([, r]) => r === region).map(([, , s]) => Number(s)).filter(s => s > start);
  const next = starts.length ? Math.min(...starts) : Infinity;
  return { target: `${region}:${start}`, text: Array.from(source.text).slice(start, next).join('').replace(/\s+$/u, '') };
}

// ── The accounts, an approved written pattern and a plain share of it, on the version before when it upgrades ──

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner and two members; Ana approves her mitt with a private reason and shares it plainly with Ben, who copies it', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana), other = await open(browser, ben);
    const waiting = await api(page, 'POST', '/api/import/text', { text: MITT, title: TITLE, format: 'markdown' });
    facts.recipe = (await api(page, 'POST', `/api/import/confirm/${waiting.recipe_id}`, { title: TITLE })).recipe_id;
    await api(page, 'POST', `/api/recipes/${facts.recipe}/revisions`);
    const revision = (await api(page, 'GET', `/api/recipes/${facts.recipe}/extraction-sources`)).revisions[0];
    const made = await api(page, 'POST', `/api/recipes/${facts.recipe}/extractions`,
      { operation_id: id(), revision_id: revision.id, asset_id: revision.files.find(file => file.kind === 'text').asset_id });
    await poll(async () => (await api(page, 'GET', `/api/extractions/${made.id}`)).status === 'complete', 'the extraction', 60);
    const draft = await api(page, 'POST', `/api/recipes/${facts.recipe}/native-drafts`, { operation_id: id(), extraction_id: made.id, craft: 'knitting', language: 'en', terminology: 'us' });
    await poll(async () => (await api(page, 'GET', `/api/native-drafts/${draft.id}`)).status === 'open', 'the draft', 60);
    const read = await api(page, 'GET', `/api/native-drafts/${draft.id}/document`);
    const row = read.document.sections.flatMap(section => section.items).find(item => item.type === 'row' && item.from === 2);
    const statement = statementOf(read.document, row.id);
    assert.equal(statement.text, WRONG);
    const edited = await api(page, 'POST', `/api/native-drafts/${draft.id}/save`, { operation_id: id(), base_version: read.version, base_sha256: read.document_sha256,
      review: { ...read.document.review, corrections: [{ id: 'c1', target: statement.target, target_sha256: sha(statement.text), text: RIGHT, reason: REASON }] } });
    const now = await api(page, 'GET', `/api/native-drafts/${draft.id}/document`);
    const approved = await api(page, 'POST', `/api/native-drafts/${draft.id}/approve`, {
      operation_id: id(), version: now.version, document_sha256: now.document_sha256, source_revision_id: edited.revision_id, manifest_sha256: edited.manifest_sha256, source_reviewed: true });
    facts.approved = approved.revision.id;
    const [[native, manifest]] = database('SELECT native_sha256, manifest_sha256 FROM pattern_revision_native WHERE revision_id=?', facts.approved);
    facts.private = [REASON, native, manifest];
    facts.secrets = [TITLE, REASON, native, manifest];
    await api(page, 'PUT', '/api/sharing/name', { name: 'ana' });
    await api(other, 'PUT', '/api/sharing/name', { name: 'ben' });
    const offer = { kind: 'pattern', id: facts.recipe, recipient: 'ben', basis: 'own_work', rights: { copy: true } };
    const seen = await api(page, 'POST', '/api/sharing/preview', offer);
    facts.share = (await api(page, 'POST', '/api/shares', { ...offer, operation_id: id(), expect: seen.expect })).share.id;
    facts.oldCopy = (await api(other, 'POST', `/api/shared/${facts.share}/copy`, { operation_id: id() })).recipe_id;
    for (const each of [page, other]) await each.context().close();
  });
  await admin.context().close();
}

// ── The work ───────────────────────────────────────────────────────────────

/** ee596c2: the optional sharing details (rights, the written pattern, the charts) are under "More options", opened as a
 * person opens them; a dialog that already shows them is left as it is. */
async function moreOptions(dialog, which = '[data-share-options]') {
  const options = dialog.locator(which);
  if (!(await options.evaluate(details => details.open))) await options.locator(':scope > summary').click();
}
async function before(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  facts.ana = await myId(page);

  await step('what was shared before the upgrade carries no written pattern until Ana chooses one', async () => {
    const [made] = (await api(page, 'GET', '/api/shares')).shares;
    assert.equal(made.native, false);
    assert.equal((await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions`)).revisions.filter(item => item.native?.schema === 'stitch-native-transfer').length, 0);
  });

  await step('Ana changes her share to add the written pattern: nothing is chosen or written for her, she is told the whole source goes, and sees exactly what goes', async () => {
    await show(page, 'shared');
    await page.locator('[data-tab=by]').click();
    await page.locator(`[data-made="${facts.share}"] [data-change]`).click();
    const box = dialog(page);
    await moreOptions(box);
    await box.locator('[data-native-choice]').waitFor();
    assert(await box.locator('[data-native-none]').isChecked(), 'no written pattern until she chooses one');
    // With the keyboard: from "none" to the written pattern.
    await box.locator('[data-native-none]').focus();
    await page.keyboard.press('ArrowDown');
    assert(await box.locator('[data-native-pick]').first().isChecked());
    await box.locator('[data-native-source-warning]').waitFor();
    const field = box.locator('[data-native-explain="c1"]');
    assert.equal(await field.inputValue(), '', 'no explanation is filled in for her');
    await field.fill(EXPLAINED);
    await box.locator('[data-rights-choice] input[value=derive]').check();   // Ben may make his own remix of it
    await box.locator('[data-rights-choice] input[value=republish]').check();   // and pass it on again
    await measured(page, 'share choice');
    await submit(page);
    const preview = box.locator('[data-preview]');
    await readPassedOn(preview, EXPLAINED);
    await shot(page, 'share-preview');
    await submit(page);
    await box.locator('[data-shared]').waitFor();
    await submit(page);
    const now = (await api(page, 'GET', '/api/shares')).shares.find(item => item.state === 'active');
    assert.equal(now.native, true);
    facts.share = now.id;
  });

  const context = await launch();
  const own = context.pages()[0] ?? await context.newPage();
  await own.goto(base);
  await signIn(own, ben);
  await step('Ben reads it with Ana\'s explanation and never her reason, copies it, and gets a version of his own with it', async () => {
    await show(own, 'shared');
    await own.locator(`[data-share="${facts.share}"]`).click();
    await readPassedOn(dialog(own), EXPLAINED);
    await nothingOf(own, 'Ben reading');
    await submit(own);
    await dialog(own).locator('[data-copied-native]').waitFor();
    await shot(own, 'copied');
    await dialog(own).locator('header button').first().click();
    facts.copy = (await api(own, 'GET', `/api/shared/${facts.share}`)).copy;
    const version = await received(own, facts.copy);
    assert(version, 'a received version');
    facts.copyRevision = version.id;
    const bytes = await own.request.get(`${target}/api/recipes/${facts.copy}/revisions/${version.id}/native`);
    assert.equal(bytes.status(), 200);
    const doc = JSON.parse(await bytes.text());
    assert.equal(doc.schema, 'stitch-native-transfer');
    assert.equal(doc.decisions.corrections[0].explanation, EXPLAINED);
    assert(!JSON.stringify(doc).includes(REASON) && !('review' in doc));
  });

  await step('passed on again, Ben is never named as its reviewer: Ana reads his re-share with his words and an actor-free review line', async () => {
    const offer = { kind: 'pattern', id: facts.copy, recipient: 'ana', rights: {}, native: { revision: facts.copyRevision, explanations: { c1: BEN_EXPLAINED } } };
    const seen = await api(own, 'POST', '/api/sharing/preview', offer);
    const again = (await api(own, 'POST', '/api/shares', { ...offer, operation_id: id(), expect: seen.expect })).share.id;
    await show(page, 'shared');
    await page.locator(`[data-share="${again}"]`).click();
    await readPassedOn(dialog(page), BEN_EXPLAINED);
    const label = await dialog(page).locator('[data-passed-on] .project-hint').first().innerText();
    assert.equal(label, 'Its conversion was reviewed before it was passed on. Not tested by making it.');
    const shown = await dialog(page).innerText();
    assert(!/passed it on|by the person/i.test(shown), `nobody is credited with the review: ${shown.slice(0, 400)}`);
    assert(!shown.includes(EXPLAINED), 'Ana\'s earlier explanation does not go along');
    await shot(page, 'passed-on-again');
    await dialog(page).locator('header button').first().click();
    await api(own, 'POST', `/api/shares/${again}/end`, {});
  });

  await step('Ben starts a project of the passed-on version, keeps it on his device and reads it without a connection; nothing is counted', async () => {
    facts.benProject = (await api(own, 'POST', '/api/projects', { recipe_id: facts.copy, revision_id: facts.copyRevision, name: 'Passed-on cuff', status: 'active', creation_key: id() })).id;
    await openProject(own, 'Passed-on cuff');
    await readWritten(own);
    await own.locator('[data-native-reviewed]', { hasText: 'Reviewed before it was passed on' }).waitFor();
    await keepOffline(own);
    await disconnect(context);
    await own.reload();
    await openProject(own, 'Passed-on cuff');
    await reader(own).waitFor();
    for (let i = 0; i < 3; i += 1) await own.locator('[data-native-go="1"]').click();
    await connect(context);
    assert.equal(counted(facts.benProject), 0, 'reading counts nothing');
  });

  await step('Ana ends the share: Ben can no longer read hers, and his copy and project read on', async () => {
    await api(page, 'POST', `/api/shares/${facts.share}/end`);
    await refused(own, 'GET', `/api/shared/${facts.share}/native`, 404);
    const project = await api(own, 'GET', `/api/projects/${facts.benProject}`);
    assert.equal(project.revision.native.schema, 'stitch-native-transfer');
    const file = await own.request.get(`${target}/api/recipes/${facts.copy}/revisions/${facts.copyRevision}/native`);
    assert.equal(file.status(), 200);
  });

  await step('after the share ended, Ben remixes his own copy and chooses to take the passed-on written pattern along', async () => {
    await show(own, 'recipes', { recipeId: facts.copy });
    await readingMenu(own, '[data-remix-pattern]');   // ST-159: in the menu's Share and export group
    const box = dialog(own);
    await box.locator('[data-remix-credit]').fill('Ben Invented');
    assert(await box.locator('[data-native-none]').isChecked(), 'nothing goes along until he chooses it');
    await box.locator('[data-native-pick]').first().check();
    assert.equal(await box.locator('[data-native-explain="c1"]').inputValue(), '', 'Ana\'s explanation is not filled in for him');
    await submit(own);
    await box.locator('[data-remixed]', { hasText: 'Your copy has the written pattern' }).waitFor();
    const remix = database("SELECT COUNT(*) FROM pattern_revision_native_received WHERE came_from='remix'")[0][0];
    assert.equal(remix, 1);
    await nothingOf(own, 'Ben remixing');
    await box.locator('header button').click();
  });

  await step('Ana sends it to Community with the written pattern and an explanation; she looks at exactly what is sent', async () => {
    await show(page, 'recipes', { recipeId: facts.recipe });
    await readingMenu(page, '[data-offer-pattern]');
    const box = dialog(page);
    await box.locator('[data-publish-credit]').fill('Ana Invented Designs');
    await box.locator('[data-publish-summary]').fill('An invented mitt');
    await moreOptions(box, '[data-publish-options]');   // ST-173: terms sit under More options
    await box.locator('[data-publish-terms-name]').fill('Invented terms');
    await box.locator('[data-publish-terms]').fill('Invented terms text: credit Ana Invented Designs.');
    await box.locator('[data-native-pick]').first().check();
    await box.locator('[data-native-explain="c1"]').fill(SENT_EXPLAINED);
    await submit(page);
    const preview = box.locator('[data-publish-preview]');
    await readPassedOn(preview, SENT_EXPLAINED);
    await preview.locator('[data-publish-confirm] input').check();
    await submit(page);
    await box.locator('[data-submitted]').waitFor();
    await submit(page);
    facts.submission = (await api(page, 'GET', '/api/publishing/submissions')).submissions[0].id;
  });

  await step('the curator reads the round that was sent, with nothing private, and approves it', async () => {
    await show(admin, 'community');
    await admin.locator('[data-manage]').click();
    await admin.locator('[data-tab=queue]').click();
    await admin.locator('[data-queue] [data-reviewed=pending] button').first().click();
    const box = dialog(admin);
    await readPassedOn(box, SENT_EXPLAINED);
    await nothingOf(admin, 'curator');
    await box.locator('[data-decide=approve]').click();
    await box.locator('[data-decide]').first().waitFor({ state: 'detached' });
    facts.entry = (await api(admin, 'GET', `/api/admin/submissions/${facts.submission}`)).entry_id;
    assert(facts.entry);
  });

  await step('Ben reads it on Community and adds it; his copy has the written pattern as a version of its own', async () => {
    await show(own, 'community');
    await own.locator(`.community-card[data-entry="${facts.entry}"]`).click();
    await readPassedOn(dialog(own), SENT_EXPLAINED);
    await nothingOf(own, 'Ben on Community');
    await submit(own);
    await dialog(own).locator('[data-copied-native]').waitFor();
    await dialog(own).locator('header button').first().click();
    const adopted = database("SELECT COUNT(*) FROM pattern_revision_native_received WHERE came_from='community'")[0][0];
    assert.equal(adopted, 1);
  });

  await step('a guest reads it when both doors are open, and not when one is shut', async () => {
    const { effective: _, ...policy } = await api(admin, 'GET', '/api/admin/access');
    await api(admin, 'PUT', '/api/admin/access', { ...policy, allow_guest_browsing: true, community_visible_to_guests: true });
    const guest = await open(browser, null, 'phone');
    await guest.goto(`${base}/#community`);
    await guest.locator(`.community-card[data-entry="${facts.entry}"]`).click();
    await readPassedOn(dialog(guest), SENT_EXPLAINED);
    await nothingOf(guest, 'guest');
    await measured(guest, 'guest phone');
    const now = await api(admin, 'GET', '/api/admin/access');
    const { effective: __, ...open_ } = now;
    await api(admin, 'PUT', '/api/admin/access', { ...open_, community_visible_to_guests: false });
    const shut = await guest.request.get(`${target}/api/public/community/native/${facts.entry}`, { headers: { 'If-None-Match': '*' } });
    assert.equal(shut.status(), 403, 'shut before any bytes or "not changed"');
    await guest.context().close();
  });

  await step('an open Community reader whose version went out of date shows only the newer version, also when the older answer comes late', async () => {
    const counters = database('SELECT COUNT(*) FROM project_counter_events')[0][0];
    await show(admin, 'community');
    let release, holding = true;
    const held = new Promise(resolve => { release = resolve; });
    await admin.route('**/api/community/native/**', async route => {
      if (!holding) return route.continue();
      holding = false;
      const answer = await route.fetch();   // the first version's bytes, answered only later
      await held;
      await route.fulfill({ response: answer }).catch(() => undefined);
    });
    await admin.locator(`.community-card[data-entry="${facts.entry}"]`).click();
    const box = dialog(admin);
    await box.locator('[data-passed-on]').waitFor();
    const first = await box.locator('[data-passed-on]').getAttribute('data-passed-on');
    await box.locator('[data-passed-on-open]').click();
    await poll(async () => !holding, 'the first answer is held');
    // Meanwhile Ana sends a newer version of the entry, with another explanation, and it is approved.
    const approved = (await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions`)).revisions.find(item => item.native?.schema === 'stitch-native');
    const choices = { recipe: facts.recipe, basis: 'own_work', credit: 'Ana Invented Designs', summary: 'An invented mitt, counted again', craft: 'knitting',
      language: 'en', terms_name: 'Invented terms', terms: 'Invented terms text: credit Ana Invented Designs.', others_may: { remix: true, publish: false },
      target_entry: facts.entry, native: { revision: approved.id, explanations: { c1: NEWER_EXPLAINED } } };
    const seen = await api(page, 'POST', '/api/publishing/preview', choices);
    const sent = (await api(page, 'POST', '/api/publishing/submissions', { ...choices, op_id: id(), expect: seen.expect, confirm: true })).submission;
    const round = await api(admin, 'GET', `/api/admin/submissions/${sent.id}`);
    await api(admin, 'POST', `/api/admin/submissions/${sent.id}/decision`, { version: round.version, round: round.round, action: 'approve', feedback: '' });
    // Adding the version that is shown is refused as out of date, and the newer one replaces it in the same open dialog.
    await submit(admin);
    await poll(async () => (await box.locator('[data-passed-on]').getAttribute('data-passed-on')) !== first, 'the newer version is shown');
    const newer = await box.locator('[data-passed-on]').getAttribute('data-passed-on');
    assert.equal(newer, seen.shown.native.sha256);
    assert.equal(await box.locator('[data-passed-on-open]').getAttribute('aria-expanded'), 'true', 'the reader stayed open');
    await box.locator('[data-native-reader]').waitFor();
    const said = async () => {
      for (let i = 0; i < 12 && !(await box.locator('[data-native-correction]').count()); i += 1) await box.locator('[data-native-go="1"]').first().click();
      return box.locator('[data-native-correction]').first().innerText();
    };
    assert((await said()).includes(NEWER_EXPLAINED), 'the newer words');
    release();   // the first version's answer arrives now, too late
    await admin.waitForTimeout(500);
    const after = await said();
    assert(after.includes(NEWER_EXPLAINED) && !after.includes(SENT_EXPLAINED), `still only the newer version: ${after}`);
    assert.equal(await box.locator('[data-passed-on]').getAttribute('data-passed-on'), newer);
    assert.equal(await box.locator('.pass-reader [role=alert]').count(), 0, 'no problem from the late answer');
    assert.equal(database('SELECT COUNT(*) FROM project_counter_events')[0][0], counters, 'reading counts nothing');
    await admin.unroute('**/api/community/native/**');
    await shot(admin, 'community-refreshed');
    await box.locator('header button').first().click();
  });

  await step('in six languages on a phone and at 320 px: the choice, its warning and the explanation fit', async () => {
    const phone = await open(browser, ana);
    for (const language of LANGUAGES) {
      await looks(phone, language);
      await phone.setViewportSize(SIZES.desktop);
      await show(phone, 'recipes', { recipeId: facts.recipe });
      await readingMenu(phone, '[data-share-pattern]');
      const box = dialog(phone);
      await moreOptions(box);   // ST-173: the choice waits under More options
      await box.locator('[data-native-pick]').first().check();
      await box.locator('[data-native-explain="c1"]').waitFor();
      for (const size of ['phone', 'narrow']) {
        await phone.setViewportSize(SIZES[size]);
        await measured(phone, `${language} ${size}`);
      }
      await box.locator('header button').first().click();
    }
    await looks(phone, 'en');
    await phone.context().close();
  });

  await context.close();
  for (const each of [page, admin]) await each.context().close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page) {
  await step('Ben\'s passed-on version, its project and his Community copy are as they were', async () => {
    const project = await api(page, 'GET', `/api/projects/${facts.benProject}`);
    assert.equal(project.revision.id, facts.copyRevision);
    assert.equal(project.revision.native.schema, 'stitch-native-transfer');
    const file = await page.request.get(`${target}/api/recipes/${facts.copy}/revisions/${facts.copyRevision}/native`);
    assert.equal(file.status(), 200);
    assert.equal(JSON.parse(await file.text()).decisions.corrections[0].explanation, EXPLAINED);
    assert.equal(counted(facts.benProject), 0);
  });
}

async function after(browser) {
  const page = await open(browser, ben), admin = await open(browser, owner);
  await same(page);
  await step('a backup with what was passed on', async () => {
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 90);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'transfer-backup.zip'), await file.body());
  });
}

async function restored(browser) {
  const page = await open(browser, ben, 'phone');
  await same(page);
  await step('the restored library reads the passed-on version in Ben\'s project, on a phone', async () => {
    await show(page, 'projects');
    await page.locator('.projects-page .project-card', { hasText: 'Passed-on cuff' }).click();
    await readWritten(page);
    await page.locator('[data-native-reviewed]', { hasText: 'Reviewed before it was passed on' }).waitFor();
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
