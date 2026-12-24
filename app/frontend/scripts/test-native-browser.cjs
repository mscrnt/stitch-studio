// Written-pattern drafts in a real browser: read a finished source text into a draft, find its problems beside the source,
// correct a count and keep finishing prose as written with reasons, a lost answer, a save from another window, approve into a
// new version, download it and start a project from it, a held body across an account switch, six languages on a phone in
// light and dark, a recreated container and a restored library. Invented patterns only; no provider, OCR or model is involved.
// Started by scripts/smoke_compose.py --suite native, which owns the disposable servers. "earlier" makes the accounts, the
// pattern, a project and a finished extraction (on the older image when it upgrades), "before" does the work, "after" runs in
// a recreated container and takes a backup, and "restored" runs in an empty volume that got that backup.
//   node scripts/test-native-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync}=require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { editPattern } = require('./reading.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'native-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, tablet: { width: 820, height: 1180 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const steps = [], problems = [], heard = new Map();
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
// The invented pullover of the backend tests: six sizes, a count that is wrong for XL only, and finishing prose.
// Text under a metadata heading that is no fact, and a size with no number to cast on (ST-101B review R1, R2).
const COWL = '# Invented Pebble Cowl\n\nSizes: S (M, L)\n\n## Gauge\n20 sts and 28 rows to 10 cm.\nShape the top as for the hat, reversing the shaping.\n\n'
  + '## Cowl\nCast on 80 (-, 120) sts.\nRow 1: knit.\n';
const KNIT = fs.readFileSync(path.join(__dirname, '../../backend/tests/native_fixtures.py'), 'utf8').match(/^KNIT = """([\s\S]*?)"""/m)[1];
const TITLE = 'Okapi pullover invented-private-title';
facts.secrets = [TITLE, 'Invented Harbour Pullover', 'invented worsted'];
let base = '';

const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });
const database = (statement, ...values) => query(container, statement, ...values);
const id = () => crypto.randomUUID();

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

/** My Workshop opens the patterns (ST-157), so the projects are chosen in the Workshop itself, as the progress suite does. */
async function projectsPage(page) {
  await place(page, 'projects');   // ST-159: My Studio, by its data-nav, then Projects
}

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
async function open(browser, who, size = 'desktop', colour = 'light') {
  const small = size === 'phone' || size === 'narrow';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', colorScheme: colour, acceptDownloads: true });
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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `native-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data, extra = {}) => page.request.fetch(target + url, { method, ...(data === undefined ? {} : { data }), ...extra, headers: await token(page.context()) });
async function api(page, method, url, data, extra) {
  const answer = await send(page, method, url, data, extra);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status, code, data) {
  const answer = await send(page, method, url, data);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
  if (code) assert.equal((await answer.json()).detail.code, code, `${method} ${url}`);
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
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
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const missing = (await page.locator('body').innerText()).match(/\b(native|extract)[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' }); }
async function pattern(page, me, recipe) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value),
    [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: 'recipes', recipeId: recipe, initialViewMode: 'original', unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.viewer').waitFor();
  const run=(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run;
  if(run&&run.state!=='approved')await organise(page);
}
async function organise(page){
  await editPattern(page);   // ST-157: organising belongs to Edit; reading shows the pages
  const direct=page.locator('[data-native-convert]:visible:not(.mobile-action-row)');
  if(await direct.count())return direct.click();
  await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
  await page.locator('.mobile-panel--actions.mobile-panel--open [data-native-convert]').click();
}
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => dialog(page).locator('footer button[type=submit]');
/** The drafts of the extraction that Ana made earlier: the source text dialog, then "Make a written draft". */
async function drafts(page) {
  await editPattern(page);   // ST-159: source extraction is in the editor's menu, behind Edit in My Studio
  const menu=page.locator('[data-viewer-action-menu]');
  if(await menu.isVisible()&&await menu.getAttribute('open')===null)await menu.locator('> summary').click();
  const direct = page.locator('.viewer-action-btn:has(svg.lucide-scan-text):visible');
  if (await direct.count()) await direct.first().click();
  else {
    await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
    await page.locator('.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-scan-text)').click();
  }
  const row = dialog(page).locator(`.extract-jobs li[data-status=complete]`).first();
  await row.locator('.extract-actions button').nth(1).click();
  await dialog(page).locator('.native-choice').waitFor();
  return dialog(page);
}
const draftRow = page => dialog(page).locator('.native-drafts li');
async function advancedReview(page) {
  await dialog(page).locator('[data-guided-import]').waitFor();
  const options=dialog(page).locator('.import-guide-options');
  if(await options.count()&&await options.getAttribute('open')===null)await options.locator('summary').click();
  const mode=dialog(page).locator('[data-native-mode=guided]');
  await mode.waitFor();
  assert.equal(await dialog(page).locator('[data-guided-import]').count(),1);
  assert(await dialog(page).locator('.native-decide textarea:visible').count()<=1,'guided editing shows one action');
  await mode.click();
  await dialog(page).locator('[data-native-mode=advanced]').waitFor();
}

/** Rows that drafting and approving must leave as they are. Approving adds a revision on purpose, and a project is started from it. */
const unrelated = () => JSON.stringify(['inventory_items', 'recipe_text_versions', 'pattern_search', 'recipes', 'extraction_jobs']
  .map(name => database(`SELECT * FROM ${name} ORDER BY rowid`)));
const sha = data => crypto.createHash('sha256').update(data).digest('hex');

// ── The accounts, the pattern, a project and an extraction, on the version before when it upgrades ──

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner, two members; Ana with a text pattern, a project on it and a finished extraction of its text', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana);
    const waiting = await api(page, 'POST', '/api/import/text', { text: KNIT, title: TITLE, format: 'markdown' });
    facts.recipe = (await api(page, 'POST', `/api/import/confirm/${waiting.recipe_id}`, { title: TITLE })).recipe_id;
    await api(page, 'POST', `/api/recipes/${facts.recipe}/revisions`);
    const revision = (await api(page, 'GET', `/api/recipes/${facts.recipe}/extraction-sources`)).revisions[0];
    facts.revision = revision.id;
    facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.recipe, name: 'Before drafts', status: 'active', creation_key: id() })).id;
    const made = await api(page, 'POST', `/api/recipes/${facts.recipe}/extractions`,
      { operation_id: id(), revision_id: revision.id, asset_id: revision.files.find(file => file.kind === 'text').asset_id });
    await poll(async () => (await api(page, 'GET', `/api/extractions/${made.id}`)).status === 'complete', 'the extraction', 60);
    facts.extraction = made.id;
    const second = await api(page, 'POST', '/api/import/text', { text: COWL, title: 'Invented Pebble Cowl', format: 'markdown' });
    facts.cowl = (await api(page, 'POST', `/api/import/confirm/${second.recipe_id}`, { title: 'Invented Pebble Cowl' })).recipe_id;
    await api(page, 'POST', `/api/recipes/${facts.cowl}/revisions`);
    const cowl = (await api(page, 'GET', `/api/recipes/${facts.cowl}/extraction-sources`)).revisions[0];
    const read = await api(page, 'POST', `/api/recipes/${facts.cowl}/extractions`,
      { operation_id: id(), revision_id: cowl.id, asset_id: cowl.files.find(file => file.kind === 'text').asset_id });
    await poll(async () => (await api(page, 'GET', `/api/extractions/${read.id}`)).status === 'complete', 'the second extraction', 60);
    await page.context().close();
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const page = await open(browser, ana), other = await open(browser, ben), admin = await open(browser, owner);
  facts.users = { ana: await myId(page), ben: await myId(other) };

  await step('an upgraded library has no drafts; guests, other members and administrators reach nothing', async () => {
    assert.deepEqual(database('SELECT (SELECT COUNT(*) FROM native_drafts), (SELECT COUNT(*) FROM pattern_revision_native)')[0], [0, 0]);
    facts.unrelated = unrelated();
    facts.pinned = database('SELECT revision_id FROM project_sessions WHERE id=?', facts.project)[0][0];
    const guest = await browser.newContext();
    for (const url of [`/api/recipes/${facts.recipe}/native-drafts`, `/api/native-drafts/${id()}`])
      assert.equal((await guest.request.get(target + url)).status(), 401, url);
    await guest.close();
    for (const who of [other, admin]) {
      await refused(who, 'GET', `/api/recipes/${facts.recipe}/native-drafts`, 404, 'pattern_not_found');
      await refused(who, 'POST', `/api/recipes/${facts.recipe}/native-drafts`, 404, 'pattern_not_found',
        { operation_id: id(), extraction_id: facts.extraction, craft: 'knitting', language: 'en', terminology: 'unknown' });
    }
  });

  await step('Ana reads her extraction into a knitting draft, and an answer lost on the way makes one draft', async () => {
    await pattern(page, facts.users.ana, facts.recipe);
    const box = await drafts(page);
    await box.getByLabel('Knitting').check();
    const lost = proxy.lose(entry => entry.method === 'POST' && entry.url.endsWith('/native-drafts'), 9);
    await submit(page).click();
    await box.locator('.stash-dialog-error').waitFor();
    lost.times = 0;
    await submit(page).click();
    await draftRow(page).first().waitFor();
    const rows = database('SELECT id FROM native_drafts WHERE recipe_id=?', facts.recipe);
    assert.equal(rows.length, 1, 'one draft although the request went twice');
    facts.draft = rows[0][0];
    await poll(async () => (await draftRow(page).first().getAttribute('data-status')) === 'open', 'the draft is read', 60);
    await draftRow(page).first().getByText(/Draft 1/).waitFor();
    await shot(page, 'list');
  });

  await step('its problems jump to the source; XL is counted 101 where the pattern says 100', async () => {
    await draftRow(page).first().getByRole('button', { name: 'Review' }).click(); await advancedReview(page);
    const box = dialog(page);
    await box.locator('.native-decide').waitFor();
    const problem = box.locator('.native-problems li[data-code=count_mismatch] button');
    assert.match(await problem.innerText(), /The pattern says 100 stitches; counting gives 101\. \(XL\)/);
    assert.match(await problem.locator('[data-native-passage-excerpt]').innerText(), /Row 7/);
    await problem.click();
    await box.locator('.native-source mark', { hasText: 'Row 7' }).waitFor();
    assert.equal(await box.locator('.native-items li[data-selected]').count(), 1);
    assert.equal(await box.locator('.native-size select option:checked').innerText(), 'XL', 'the problem chose its size');
    await box.locator('.native-items li[data-selected][data-differs]').getByText('pattern says 100 · counted 101').waitFor();
    await box.locator('.native-items li[data-type=meta]', { hasText: 'Yarn' }).first().waitFor();
    await box.locator('.native-size select').selectOption({ label: 'M' });
    assert.equal(await box.locator('.native-items li[data-selected][data-differs]').count(), 0, 'M is right');
    assert(await box.getByRole('button', { name: 'Use this pattern…' }).isDisabled(), 'nothing is approved with a problem left');
    await shot(page, 'review');
  });

  await step('a correction with its reason, finishing kept as written with a note, then a save from another window', async () => {
    const box = dialog(page);
    const corrected = box.getByLabel('Your wording');
    assert.equal(await corrected.inputValue(), 'Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 100, 109) sts).');
    await corrected.fill('Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 101, 109) sts).');
    await box.getByLabel('Note about this change').fill('XL by arithmetic');
    await box.getByRole('button', { name: 'Use this wording' }).click();
    await box.locator('.native-problems li[data-code=unresolved_text] button').click();
    await box.locator('.native-source mark', { hasText: 'Sew the side seams' }).waitFor();
    await box.getByLabel('Note',{exact:true}).fill('finishing as written');
    await box.getByRole('button', { name: 'Make this an as-written step', exact: true }).click();
    await box.locator('.native-decisions li', { hasText: 'Kept as a step in the original wording' }).waitFor();
    // The two choices stay distinct; keep the existing prose/rebase scenario too.
    await box.getByRole('button', { name: 'Keep as written text' }).click();
    await box.locator('.native-decisions li').nth(1).waitFor();
    // Another window saves first, at the same version.
    const read = await api(page, 'GET', `/api/native-drafts/${facts.draft}/document`);
    const review = { ...read.document.review, pages: [{ id: 'w1', page: 1, decision: 'order_reviewed', note: 'checked in the other window' }] };
    await api(page, 'POST', `/api/native-drafts/${facts.draft}/save`, { operation_id: id(), base_version: 1, base_sha256: read.document_sha256, review });
    await submit(page).click();
    await box.locator('.native-conflict', { hasText: 'version 2' }).waitFor();
    await box.getByRole('button', { name: 'Load it and keep my decisions' }).click();
    await box.locator('.native-decisions li').nth(2).waitFor();
    await submit(page).click();
    await box.getByText('Draft 3').waitFor();
    const versions = database('SELECT version, origin, blocking FROM native_draft_versions WHERE draft_id=? ORDER BY version', facts.draft);
    assert.deepEqual(versions, [[1, 'parsed', 2], [2, 'edited', 2], [3, 'edited', 0]]);
    await shot(page, 'decided');
  });

  await step('approving makes a new version with the same files; the earlier project keeps its own', async () => {
    const box = dialog(page);
    await box.getByRole('button', { name: 'Use this pattern…' }).click();
    await dialog(page).getByText('Stitch Studio hasn’t tested the pattern by making it.').waitFor();
    const notes=dialog(page).locator('[data-native-final-notes]');
    assert.equal(await notes.getAttribute('open'),null);
    await notes.locator('summary').click();
    await dialog(page).getByText('Kept as written; not counted.').waitFor();
    await submit(page).click();
    await dialog(page).getByText(/Saved as version \d+ of this pattern, from version 1\./).waitFor();
    const [row] = database('SELECT r.id, r.number, n.native_sha256, n.source_number FROM pattern_revisions r JOIN pattern_revision_native n ON n.revision_id=r.id WHERE r.recipe_id=?', facts.recipe);
    facts.approved = { id: row[0], number: row[1], sha: row[2] };
    assert.equal(row[3], 1);
    assert.deepEqual(database('SELECT role, sha256 FROM pattern_revision_assets WHERE revision_id=? ORDER BY role, position', row[0]),
      database('SELECT role, sha256 FROM pattern_revision_assets WHERE revision_id=? ORDER BY role, position', facts.revision));
    assert.equal(database('SELECT revision_id FROM project_sessions WHERE id=?', facts.project)[0][0], facts.pinned);
    const [file] = await Promise.all([page.waitForEvent('download'), dialog(page).getByRole('button', { name: 'Download written pattern' }).click()]);
    const data = fs.readFileSync(await file.path());
    assert.equal(sha(data), facts.approved.sha);
    const written = JSON.parse(data.toString('utf8'));
    assert.deepEqual([written.schema, written.version, written.summary.approvable, written.summary.blocking], ['stitch-native', 2, true, 0]);
    assert(!data.toString('utf8').includes(facts.recipe), 'no private id in the portable file');
    for (const who of [other, admin]) await refused(who, 'GET', `/api/recipes/${facts.recipe}/revisions/${row[0]}/native`, 404, 'pattern_not_found');
    await shot(page, 'approved');
  });

  await step('a project started from it uses that version, and its export carries the written pattern', async () => {
    await dialog(page).getByRole('button', { name: 'Add to project' }).click();   // ST-160: the chooser, then New project
    await page.locator('[data-project-chooser] [data-chooser-new]').click();
    const chosen = dialog(page).locator('select');
    assert.equal(await chosen.inputValue(), facts.approved.id);
    assert.match(await chosen.locator('option:checked').innerText(), /written pattern from version 1/);
    await submit(page).click();
    const project = await poll(() => database('SELECT id FROM project_sessions WHERE recipe_id=? AND revision_id=?', facts.recipe, facts.approved.id)[0], 'the new project');
    facts.started = project[0];
    const answer = await send(page, 'GET', `/api/projects/${facts.started}/native`);
    assert.equal(answer.headers()['cache-control'], 'private, no-store');
    assert.equal(sha(await answer.body()), facts.approved.sha);
    const exported = await api(page, 'GET', `/api/projects/${facts.started}/export?format=json`);
    assert.equal(exported.native.sha256, facts.approved.sha);
    assert(exported.included.includes('approved_written_pattern'));
    await refused(page, 'GET', `/api/projects/${facts.project}/native`, 404, 'native_not_found');
  });

  await step('a body held across an account switch is never shown to the next person', async () => {
    await pattern(page, facts.users.ana, facts.recipe);
    await drafts(page);
    let release;
    const held = new Promise(resolve => { release = resolve; });
    proxy.rules.push({ match: entry => entry.method === 'GET' && entry.url.startsWith(`/api/native-drafts/${facts.draft}/document`), times: 1, hold: held });
    await draftRow(page).first().getByRole('button', { name: 'Review' }).click();
    await poll(() => proxy.log.some(entry => entry.url.startsWith(`/api/native-drafts/${facts.draft}/document`)), 'the document was asked for');
    await page.context().clearCookies();
    await page.goto(base);
    await signIn(page, ben);
    heard.get(page).splice(0);
    release();
    await sleep(800);
    await nothingOf(page, facts.secrets, 'Ben after Ana');
    await refused(page, 'GET', `/api/native-drafts/${facts.draft}`, 404, 'native_draft_not_found');
    await page.context().close();
  });

  await step('six languages on a phone, light and dark, and 320 pixels wide', async () => {
    for (const [index, language] of LANGUAGES.entries()) {
      const colour = index % 2 ? 'dark' : 'light';
      const phone = await open(browser, ana, index === LANGUAGES.length - 1 ? 'narrow' : 'phone', colour);
      await looks(phone, language, colour);
      await pattern(phone, facts.users.ana, facts.recipe);
      await drafts(phone);
      await draftRow(phone).first().waitFor();
      await measured(phone, `${language} drafts`);
      await draftRow(phone).first().locator('.extract-actions button').first().click(); await advancedReview(phone);
      await dialog(phone).locator('.native-outline').waitFor();
      await dialog(phone).locator('.native-items li').nth(3).click();
      await measured(phone, `${language} review`);
      if (index < 2) await shot(phone, `${language}-${colour}`);
      await looks(phone, 'en');
      await phone.context().close();
    }
    const tablet = await open(browser, ana, 'tablet', 'dark');
    await pattern(tablet, facts.users.ana, facts.recipe);
    await drafts(tablet);
    await draftRow(tablet).first().locator('.extract-actions button').first().click(); await advancedReview(tablet);
    await dialog(tablet).locator('.native-outline').waitFor();
    await measured(tablet, 'tablet review');
    await tablet.context().close();
  });

  await step('a gauge heading keeps its fact but not an instruction, and a size with no number blocks until corrected', async () => {
    const cowl = await open(browser, ana);
    await pattern(cowl, facts.users.ana, facts.cowl);
    const box = await drafts(cowl);
    await box.getByLabel('Knitting').check();
    await submit(cowl).click();
    await poll(async () => (await draftRow(cowl).first().getAttribute('data-status')) === 'open', 'the cowl draft is read', 60);
    await draftRow(cowl).first().getByText(/Draft 1/).waitFor();
    await draftRow(cowl).first().getByRole('button', { name: 'Review' }).click(); await advancedReview(cowl);
    const review = dialog(cowl);
    await review.locator('.native-outline').waitFor();
    const missing = review.locator('.native-problems li[data-code=size_value_missing] button');
    await missing.getByText('Gives no number for this size. (M)',{exact:true}).waitFor();
    assert.match(await missing.locator('[data-native-passage-excerpt]').innerText(), /Cast on 80/);
    await missing.click();
    await review.locator('.native-source mark', { hasText: 'Cast on 80 (-, 120) sts' }).waitFor();
    assert.equal(await review.locator('.native-size select option:checked').innerText(), 'M', 'the problem chose its size');
    assert(await review.getByRole('button', { name: 'Use this pattern…' }).isDisabled());
    await review.getByLabel('Your wording').fill('Cast on 80 (100, 120) sts.');
    await review.getByLabel('Note about this change').fill('M from the schematic');
    await review.getByRole('button', { name: 'Use this wording' }).click();
    await review.locator('.native-problems li[data-code=unresolved_text] button').click();
    await review.locator('.native-source mark', { hasText: 'Shape the top as for the hat' }).waitFor();
    assert.equal(await review.locator('.native-items li[data-type=meta]').count(), 1, 'only the gauge is a fact');
    await review.getByLabel('Note',{exact:true}).fill('shaping as written');
    await review.getByRole('button', { name: 'Keep as written text' }).click();
    await review.locator('.native-decisions li').nth(1).waitFor();
    await shot(cowl, 'metadata-and-sizes');
    await submit(cowl).click();
    await review.getByText('Draft 2').waitFor();
    assert.deepEqual(database('SELECT v.version, v.blocking FROM native_draft_versions v JOIN native_drafts d ON d.id=v.draft_id WHERE d.recipe_id=? ORDER BY v.version', facts.cowl),
      [[1, 2], [2, 0]]);
    await cowl.context().close();
  });

  await step('nothing else changed: no stock, text, search, pattern or extraction row', async () => {
    assert.equal(unrelated(), facts.unrelated);
  });

  await step('reference notes are chosen in review and read beside the work, without advancing counters', async () => {
    const notePage=await open(browser,ana);
    const text='# Invented reference swatch\n\nFinished width 80 (90) cm.\n\nCast on 4 sts.\nRow 1: k4 (4 sts).\nRow 2: p4 (4 sts).\n';
    const staged=await api(notePage,'POST','/api/import/text',{text,title:'Reference swatch',format:'plain'});
    const recipe=(await api(notePage,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Reference swatch'})).recipe_id;
    const revision=(await api(notePage,'GET',`/api/recipes/${recipe}/extraction-sources`)).revisions[0];
    const extraction=await api(notePage,'POST',`/api/recipes/${recipe}/extractions`,{operation_id:id(),revision_id:revision.id,asset_id:revision.files.find(f=>f.kind==='text').asset_id});
    await poll(async()=>(await api(notePage,'GET',`/api/extractions/${extraction.id}`)).status==='complete','reference extraction',60);
    const draft=await api(notePage,'POST',`/api/recipes/${recipe}/native-drafts`,{operation_id:id(),extraction_id:extraction.id,craft:'knitting',language:'en',terminology:'unknown',profile:'community-en/8'});
    await poll(async()=>(await api(notePage,'GET',`/api/native-drafts/${draft.id}`)).status==='open','reference draft',60);
    await pattern(notePage,facts.users.ana,recipe);await drafts(notePage);
    await draftRow(notePage).first().getByRole('button',{name:'Review',exact:true}).click(); await advancedReview(notePage);
    const box=dialog(notePage);
    await box.locator('.native-problems li[data-code=unresolved_text] button').click();
    await box.getByLabel('Note',{exact:true}).fill('Keep the sizing information beside the steps.');
    await box.getByRole('button',{name:'Keep as a reference note',exact:true}).click();
    await box.locator('.native-decisions li',{hasText:'Kept as a reference note'}).waitFor();
    await submit(notePage).click();
    await box.getByText('Draft 2').waitFor();
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();await submit(notePage).click();
    const approved=await poll(async()=>{const d=await api(notePage,'GET',`/api/native-drafts/${draft.id}`);return d.status==='approved'&&d;},'reference approval',60);
    const project=await api(notePage,'POST','/api/projects',{recipe_id:recipe,revision_id:approved.approved_revision_id,name:'Reference swatch work',creation_key:id()});
    const native=await send(notePage,'GET',`/api/projects/${project.id}/native`);facts.reference={project:project.id,sha:sha(await native.body())};
    const before=await api(notePage,'GET',`/api/projects/${project.id}`);
    await notePage.reload();await notePage.locator('.app-shell').waitFor();
    await projectsPage(notePage);
    await notePage.locator('.project-card',{hasText:'Reference swatch work'}).click();
    const toggle=notePage.locator('[data-native-toggle]');
    await poll(async()=>toggle.isEnabled(),'the reference pattern can be read');
    if(await toggle.getAttribute('data-native-toggle')!=='native')await toggle.click();
    const panel=notePage.locator('[data-native-references]');await panel.locator('summary').click();
    assert.equal(await panel.locator('[data-native-reference-text]').innerText(),'Finished width 80 (90) cm.');
    const placeBefore=await notePage.locator('[data-native-reader]').getAttribute('data-native-node');
    await panel.locator('[data-native-reference-compare]').click();
    await panel.locator('.native-source mark',{hasText:'Finished width 80 (90) cm.'}).waitFor();
    assert.equal(await notePage.locator('[data-native-reader]').getAttribute('data-native-node'),placeBefore,'checking a note does not move the working place');
    await notePage.locator('[data-native-reader] [data-native-go="1"]').click();
    await notePage.locator('[data-native-reader] [data-native-go="1"]').click();
    await notePage.locator('[data-native-where]',{hasText:'Row 2'}).waitFor();
    assert.deepEqual((await api(notePage,'GET',`/api/projects/${project.id}`)).counters,before.counters);
    await notePage.setViewportSize(SIZES.narrow);
    await panel.locator('[data-native-reference-text]').scrollIntoViewIfNeeded();
    await measured(notePage,'reference notes at 320 pixels');await shot(notePage,'reference-notes-320');
    await notePage.context().close();
  });
  await sectionHeading(browser);
  await referenceFigures(browser);
  await sourceRoles(browser);
  await longReview(browser);
  await sourceCards(browser);
  await guidedImport(browser);
}

async function guidedImport(browser){
  await step('guided import saves details, shows one stage, keeps the original nearby and previews editable instructions',async()=>{
    const page=await open(browser,ana);
    await page.setViewportSize({width:1600,height:1000});
    const text='SUNNY MITTENS\n\nDESIGNED BY\n\nMIRA\n\nWOOL\n\nMaterials: Soft wool.\n\nHook: 4 mm.\n\nCast on 4 sts.\nRow 1: k4 (4 sts).\n\nFold the piece. Sew the side seam.';
    const staged=await api(page,'POST','/api/import/text',{title:'SUNNY_MITTENS.pdf',text,format:'plain'});
    const recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'SUNNY_MITTENS.pdf',native_import:true})).recipe_id;
    await pattern(page,await myId(page),recipe);
    const prepared=await poll(async()=>{const run=(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run;return run&&['choices','review'].includes(run.state)&&run},'guided draft',60);
    if(prepared.state==='choices'){await page.getByLabel('Knitting',{exact:true}).check();await page.getByRole('button',{name:'Carry on',exact:true}).click();}
    const guide=page.locator('[data-guided-import]');await guide.waitFor();
    await poll(async()=>await guide.getAttribute('data-guide-stage')==='0','details stage');
    assert.equal(await guide.locator('[data-guide-title]').inputValue(),'Sunny Mittens');
    assert.equal(await guide.locator('[data-guide-creator]').inputValue(),'Mira Wool');
    assert.equal(await guide.locator('textarea:visible').count(),0);
    const options=dialog(page).locator('.import-guide-options');await options.locator('summary').focus();await page.keyboard.press('Enter');
    assert.notEqual(await options.getAttribute('open'),null);await page.keyboard.press('Escape');assert.equal(await options.getAttribute('open'),null);assert(await guide.isVisible());
    const bounds=await dialog(page).boundingBox();assert(bounds.width>1450,'desktop import uses the available screen');
    await guide.locator('[data-guide-title]').fill('My sunny mittens');
    await guide.locator('[data-guide-creator]').fill('Mira Wool, chosen credit');
    await dialog(page).locator('[data-guide-next]').click();
    await poll(async()=>await guide.getAttribute('data-guide-stage')==='1','supplies stage');
    await guide.locator('[data-guide-detail=materials]').fill('100 g soft wool');
    await guide.locator('[data-guide-stage-button="0"]').click();
    await poll(async()=>await guide.getAttribute('data-guide-stage')==='0','back keeps the fields');
    assert.equal(await guide.locator('[data-guide-title]').inputValue(),'My sunny mittens');
    await dialog(page).getByRole('button',{name:'Close',exact:true}).last().click();
    await page.locator('[data-review-import]').click();await guide.waitFor();
    assert.equal(await guide.locator('[data-guide-creator]').inputValue(),'Mira Wool, chosen credit');
    await dialog(page).locator('[data-guide-next]').click();
    await guide.locator('[data-guide-detail=materials]').waitFor();
    assert.equal(await guide.locator('[data-guide-detail=materials]').inputValue(),'100 g soft wool');
    await dialog(page).locator('[data-guide-next]').click();
    await poll(async()=>await guide.getAttribute('data-guide-stage')==='2','instructions stage');
    assert.equal(await guide.locator('.native-problems').count(),0);
    assert(await guide.locator('[data-guide-step]').textContent());
    await guide.getByRole('button',{name:'Edit this step',exact:true}).click();
    const wording=guide.getByLabel('Instructions',{exact:true});const before=await wording.inputValue();
    await wording.fill(before+' My own reminder.');await guide.getByRole('button',{name:'Done editing',exact:true}).click();
    await poll(async()=>await guide.locator('[data-guide-step]').textContent().then(text=>text.includes('My own reminder.')),'step edit is saved');
    await shot(page,'guided-import-desktop');
    await page.setViewportSize({width:1024,height:768});
    const editor=await guide.locator('[data-guide-content]').boundingBox(),original=await guide.locator('.import-guide-source').boundingBox();
    assert(editor&&original&&editor.width>=340&&original.x>=editor.x+editor.width-1,'iPad landscape keeps the original beside the editor');
    await measured(page,'guided import iPad landscape');await shot(page,'guided-import-ipad-landscape');
    for(const size of ['tablet','phone','narrow']){
      await page.setViewportSize(SIZES[size]);
      let phoneWording;
      if(size==='phone'){
        await guide.getByRole('button',{name:'Edit this step',exact:true}).click();
        const field=guide.getByLabel('Instructions',{exact:true});phoneWording=(await field.inputValue())+' My phone note.';await field.fill(phoneWording);
        await page.setViewportSize({width:390,height:560});await field.scrollIntoViewIfNeeded();
        assert((await dialog(page).locator('footer').boundingBox()).y+1<560,'primary actions stay reachable with less keyboard space');
      }
      const toggle=guide.getByRole('button',{name:'See the original',exact:true});await toggle.click();
      await guide.locator('.import-guide-source.is-open').waitFor();
      assert.equal(await guide.locator('[data-guide-content]').evaluate(el=>el.inert),true);
      const panel=await guide.locator('.import-guide-source').boundingBox(),back=await guide.locator('.import-guide-source-back').boundingBox();
      assert(back.width>=panel.width-32,'return from the original has a full-width touch target');
      if(size==='phone')await guide.locator('.import-guide-source-back').click();else await page.keyboard.press('Escape');
      await guide.locator('.import-guide-source.is-open').waitFor({state:'hidden'});
      assert.equal(await guide.locator('[data-guide-content]').evaluate(el=>el.inert),false);
      if(size==='phone'){
        assert.equal(await guide.getByLabel('Instructions',{exact:true}).inputValue(),phoneWording,'opening the original keeps unfinished phone edits');
        await page.setViewportSize(SIZES.phone);await guide.getByRole('button',{name:'Done editing',exact:true}).click();
      }
      await measured(page,`guided import ${size}`);await shot(page,`guided-import-${size}`);
    }
    for(const [index,language] of LANGUAGES.entries()){
      await looks(page,language,index%2?'dark':'light');await page.reload();await page.locator('.viewer').waitFor();await organise(page);await guide.waitFor();
      await measured(page,`guided import ${language} at 320 pixels`);
    }
    await looks(page,'en','light');await page.reload();await page.locator('.viewer').waitFor();await organise(page);await guide.waitFor();
    await page.setViewportSize({width:1600,height:1000});await dialog(page).locator('[data-guide-next]').click();
    await guide.locator('[data-guide-preview]').waitFor();assert(await guide.locator('[data-guide-preview]').textContent().then(text=>text.includes('100 g soft wool')));
    assert.equal(await dialog(page).locator('[data-guide-finish]').isEnabled(),true);
    await dialog(page).locator('[data-guide-finish]').click();await page.locator('[data-native-result]').waitFor();
    const saved=await api(page,'GET',`/api/recipes/${recipe}`);
    assert.equal(saved.title,'My sunny mittens');assert.equal(saved.details.designer,'Mira Wool, chosen credit');
    assert.equal(saved.native_import.state,'approved');
    facts.guide={recipe,title:saved.title,revision:saved.native_import.approved_revision_id};
    await page.context().close();
  });
}


async function longReview(browser){
  await step('a long review keeps its editor reachable and every unresolved check available',async()=>{
    const page=await open(browser,ana,'phone');
    const text=Array.from({length:12},(_,i)=>`Fold fabric panel ${i+1} to the marked edge.`+(i===0?'\n\nRow 1: make a tassel.\nRow 2: rep row 1.':'')).join('\n\n');
    const staged=await api(page,'POST','/api/import/text',{title:'Long review',format:'plain',text});
    const recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Long review',native_import:true})).recipe_id;
    await pattern(page,await myId(page),recipe);
    const importPanel=page.locator('[data-native-import]');
    const prepared=await poll(async()=>{const value=(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run;return value&&['choices','review'].includes(value.state)&&value},'source is ready to read',60);
    if(prepared.state==='choices'){
      await importPanel.getByLabel('Knitting',{exact:true}).check();await importPanel.getByRole('button',{name:'Carry on',exact:true}).click();
    }
    const run=await poll(async()=>{const value=(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run;return value?.state==='review'&&value},'long review draft',60);
    const original=await api(page,'GET',`/api/native-drafts/${run.draft_id}/document`);
    const expected=original.document.diagnostics.filter(d=>d.severity==='blocking');assert(expected.length>=12);
    await page.locator('[data-guided-import]').waitFor();
    await dialog(page).getByRole('button',{name:'Close',exact:true}).last().click();
    await page.locator('[data-editable-copy]').click();
    await organise(page);
    await page.locator('[data-review-import]').waitFor();
    assert.equal(await page.locator('[data-guided-import]').count(),0,'returning to the pattern must keep a closed editor closed');
    await page.locator('[data-review-import]').click();
    await advancedReview(page);const box=dialog(page);
    await box.locator('.native-outline').waitFor();
    const body=box.locator('.project-dialog-body');
    const top=await box.locator('.native-compare-tabs').boundingBox();
    assert(top&&top.y+top.height<750,'the editor controls must not sit below a wall of warnings');
    const firstEdit=await box.getByLabel('Your wording',{exact:true}).boundingBox();
    const footer=await box.locator('footer').boundingBox();
    assert(firstEdit&&footer&&firstEdit.y<footer.y-40,'the first passage can be edited without scrolling through introductory options');
    const checks=box.locator('[data-native-review-checks]');assert.equal(await checks.getAttribute('open'),null);
    assert.equal(await checks.locator('.native-problems li').count(),expected.length,'all diagnostics remain available');
    const excerpts=await checks.locator('[data-native-passage-excerpt]').allTextContents();
    assert(excerpts.length>=12,'review notes show actual passages before choosing one');
    assert(new Set(excerpts).size>=12,'different passages have different source wording');
    assert(excerpts.some(text=>text.includes('panel 12')));
    assert.equal(await box.getByRole('button',{name:'Use this pattern…',exact:true}).isDisabled(),true);
    await box.getByRole('button',{name:'Show me a passage',exact:true}).click();
    const decide=box.locator('.native-decide');await poll(async()=>decide.evaluate(el=>document.activeElement===el),'check receives keyboard focus');
    let area=await decide.boundingBox();assert(area&&area.y>=0&&area.y<500,'the selected editor scrolls into view');
    const field=box.getByLabel('Your wording',{exact:true});await field.fill('My unfinished wording');
    assert.equal(await field.inputValue(),'My unfinished wording','focusing the field does not redirect focus or erase typing');
    await checks.locator('summary').click();await checks.locator('.native-problems button').last().click();
    await poll(async()=>box.locator('.native-item[aria-pressed=true]').innerText().then(text=>text.includes('panel 12')),'last unresolved passage is selected');
    await poll(async()=>decide.evaluate(el=>document.activeElement===el&&el.getBoundingClientRect().top<500),'the chosen passage scrolls into view');
    area=await decide.boundingBox();assert(area&&area.y<500,'a check chosen from the expanded list reaches the editor');
    assert.match(await field.inputValue(),/panel 12/);
    await box.getByRole('button',{name:'Back to my edit',exact:true}).click();assert.equal(await field.inputValue(),'My unfinished wording');
    assert.equal(await box.getByRole('button',{name:'Use this pattern…',exact:true}).isDisabled(),true,'navigation does not resolve checks');
    assert.equal((await api(page,'GET',`/api/native-drafts/${run.draft_id}/document`)).document_sha256,original.document_sha256);
    await box.getByRole('button',{name:'Undo these changes',exact:true}).click();
    await measured(page,'long review at 390 pixels');await shot(page,'long-review-390');
    await box.locator('[data-native-keep-original] > summary').click();
    await box.getByRole('button',{name:'Create editable pattern',exact:true}).click();
    const kept=await poll(async()=>{const value=await api(page,'GET','/api/native-drafts/'+run.draft_id+'/document');return value.document.summary.approvable&&value},'the whole remaining wording becomes editable');
    assert.deepEqual(kept.document.source,original.document.source);
    assert.equal(kept.draft.status,'open','keeping words never saves a final pattern automatically');
    assert.equal(kept.document.review.classifications.length,13);
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();
    const notes=dialog(page).locator('[data-native-final-notes]');
    assert.equal(await notes.getAttribute('open'),null,'saving does not reopen the long notes list');
    assert.equal(await notes.locator('.native-problems > li').count(),kept.document.diagnostics.filter(d=>d.severity==='advisory').length,'all retained notes stay available');
    await submit(page).click();
    await page.locator('[data-native-result] [data-native-reader]').waitFor();
    assert.equal((await api(page,'GET','/api/recipes/'+recipe+'/native-import')).run.state,'approved');
    assert.match(await page.locator('[data-native-result] .native-step').innerText(),/Fold fabric panel 1/);
    await page.context().close();
  });
}

async function sourceCards(browser){
  await step('an imported passage becomes editable steps without AI, with split, join and original comparison',async()=>{
    const page=await open(browser,ana),words='Fold the 🧶 pieces together, then mark the open edge.';
    const staged=await api(page,'POST','/api/import/text',{title:'Assembly cards',format:'plain',text:`Sizes: S (L)\n\nYarn: 2 (3) skeins.\n\n${words}`});
    const recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Assembly cards'})).recipe_id;
    const revision=(await api(page,'GET',`/api/recipes/${recipe}/extraction-sources`)).revisions[0];
    const extraction=await api(page,'POST',`/api/recipes/${recipe}/extractions`,{operation_id:id(),revision_id:revision.id,asset_id:revision.files.find(file=>file.kind==='text').asset_id});
    await poll(async()=>(await api(page,'GET',`/api/extractions/${extraction.id}`)).status==='complete','card source',60);
    await pattern(page,await myId(page),recipe);await drafts(page);await submit(page).click();
    await poll(async()=>(await draftRow(page).first().getAttribute('data-status'))==='open','ordinary import review',60);
    const draft=(await api(page,'GET',`/api/recipes/${recipe}/native-drafts`)).items[0];
    const original=await api(page,'GET',`/api/native-drafts/${draft.id}/document`);
    await draftRow(page).first().getByRole('button',{name:'Review',exact:true}).click(); await advancedReview(page);const box=dialog(page);
    await box.locator('.native-item').filter({hasText:'Fold the'}).click();
    await box.getByRole('button',{name:'Save as a step',exact:true}).click();
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}`)).profile==='source-cards/1','step tools saved');
    await box.getByLabel('Step name',{exact:true}).waitFor();
    await page.setViewportSize(SIZES.narrow);await box.getByLabel('Step name',{exact:true}).fill('Join the pieces');
    assert((await box.locator('footer').boundingBox()).height<160,'the footer leaves room for editing on a phone');
    await box.getByRole('button',{name:'Original',exact:true}).click();assert.match(await box.locator('.native-source').innerText(),/Fold the 🧶 pieces/);
    await shot(page,'source-card-original-320');await box.getByRole('button',{name:'Edit step',exact:true}).click();
    assert.equal(await box.getByLabel('Step name',{exact:true}).inputValue(),'Join the pieces');
    await box.getByRole('button',{name:'Use this name',exact:true}).click();await submit(page).click();
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}/document`)).document.review.classifications[0].label==='Join the pieces','step name saved');
    const field=box.getByLabel('Your wording',{exact:true});await field.focus();
    await field.evaluate(element=>{const at=element.value.indexOf('then');element.setSelectionRange(at,at)});
    await field.press('ArrowLeft');await field.press('ArrowRight');
    await box.getByRole('button',{name:'Split and save',exact:true}).click();
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}/document`)).document.review.classifications.filter(entry=>entry.span).length===2,'two saved steps');
    await box.locator('.native-item').filter({hasText:'Fold the'}).click();
    await box.getByRole('button',{name:'Join next step and save',exact:true}).click();
    const joined=await poll(async()=>{const value=await api(page,'GET',`/api/native-drafts/${draft.id}/document`);return value.document.review.classifications.filter(entry=>entry.span).length===1&&value},'joined source step');
    assert.deepEqual(joined.document.source,original.document.source);assert.deepEqual(joined.document.sizes,original.document.sizes);
    assert.equal(joined.document.sections.flatMap(section=>section.items).find(item=>item.decision).text,words);
    assert.equal(await box.getByRole('button',{name:'Join next step and save',exact:true}).isDisabled(),true);
    await box.getByLabel('Your wording',{exact:true}).scrollIntoViewIfNeeded();await measured(page,'card editor at 320 pixels');await shot(page,'source-card-edit-320');
    await page.setViewportSize(SIZES.desktop);
    const wording='Fold the pieces together, then mark the open edge.';
    await box.getByLabel('Your wording',{exact:true}).fill(wording);
    assert.equal(await box.getByLabel('Note (optional)',{exact:true}).inputValue(),'');
    await box.getByRole('button',{name:'Use this wording',exact:true}).click();await submit(page).click();
    await poll(async()=>box.getByRole('button',{name:'Use this pattern…',exact:true}).isEnabled(),'manual source steps can be reviewed for explicit approval');
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();await submit(page).click();
    const approved=await poll(async()=>{const value=await api(page,'GET',`/api/native-drafts/${draft.id}`);return value.status==='approved'&&value},'card approval',60);
    const project=await api(page,'POST','/api/projects',{recipe_id:recipe,revision_id:approved.approved_revision_id,name:'Assembly card work',creation_key:id()});
    const response=await send(page,'GET',`/api/projects/${project.id}/native`),bytes=await response.body();facts.cards={project:project.id,sha:sha(bytes)};
    const initial=await api(page,'GET',`/api/projects/${project.id}`);
    await page.reload();await page.locator('.app-shell').waitFor();await projectsPage(page);
    await page.locator('.project-card',{hasText:'Assembly card work'}).click();const toggle=page.locator('[data-native-toggle]');
    await poll(async()=>toggle.isEnabled(),'source card reader');if(await toggle.getAttribute('data-native-toggle')!=='native')await toggle.click();
    await page.locator('[data-native-reader]').getByText('Join the pieces',{exact:true}).first().waitFor();
    assert.equal(await page.locator('[data-native-step="work"] [data-native-words]').innerText(),wording);
    assert.deepEqual((await api(page,'GET',`/api/projects/${project.id}`)).counters,initial.counters);
    await page.context().close();
  });
}

// ── After the container was recreated, and again after a restore ───────────

async function sectionHeading(browser) {
  await step('a reviewed source heading starts a separate part and keeps work and counters intact',async()=>{
    const page=await open(browser,ana);
    const text='# Invented shoulder swatch\nCast on 4 sts.\nRow 1: k4 (4 sts).\nSHOULDER STRIP\nRow 1: p4 (4 sts).\n';
    const staged=await api(page,'POST','/api/import/text',{text,title:'Shoulder swatch',format:'plain'});
    const recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Shoulder swatch'})).recipe_id;
    const revision=(await api(page,'GET',`/api/recipes/${recipe}/extraction-sources`)).revisions[0];
    const extraction=await api(page,'POST',`/api/recipes/${recipe}/extractions`,{operation_id:id(),revision_id:revision.id,asset_id:revision.files.find(f=>f.kind==='text').asset_id});
    await poll(async()=>(await api(page,'GET',`/api/extractions/${extraction.id}`)).status==='complete','section extraction',60);
    const draft=await api(page,'POST',`/api/recipes/${recipe}/native-drafts`,{operation_id:id(),extraction_id:extraction.id,craft:'knitting',language:'en',terminology:'unknown',profile:'community-en/9'});
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}`)).status==='open','section draft',60);
    await pattern(page,facts.users.ana,recipe);await drafts(page);
    await draftRow(page).first().getByRole('button',{name:'Review',exact:true}).click(); await advancedReview(page);
    const box=dialog(page);
    await box.locator('.native-problems li[data-code=row_overlap]').waitFor();
    await box.locator('.native-problems li[data-code=unresolved_text] button').click();
    assert.equal(await box.getByRole('button',{name:'Use as a section heading',exact:true}).isDisabled(),true,'the source decision needs a note');
    await box.getByText('Does this start a new part?',{exact:false}).waitFor();
    await box.getByLabel('Note',{exact:true}).fill('The source starts a separate shoulder strip here.');
    await box.getByRole('button',{name:'Use as a section heading',exact:true}).click();
    await box.locator('.native-decisions li',{hasText:'Marked as a section heading'}).waitFor();
    await submit(page).click();
    await poll(async()=>box.getByRole('button',{name:'Use this pattern…',exact:true}).isEnabled(),'reviewed section can be approved');
    assert.equal(await box.locator('.native-problems li[data-code=row_overlap]').count(),0);
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();await submit(page).click();
    const approved=await poll(async()=>{const d=await api(page,'GET',`/api/native-drafts/${draft.id}`);return d.status==='approved'&&d;},'section approval',60);
    const project=await api(page,'POST','/api/projects',{recipe_id:recipe,revision_id:approved.approved_revision_id,name:'Shoulder swatch work',creation_key:id()});
    const response=await send(page,'GET',`/api/projects/${project.id}/native`),bytes=await response.body(),doc=JSON.parse(bytes);
    const part=doc.sections.find(s=>s.title==='SHOULDER STRIP');assert.equal(part.items[0].from,1);assert.deepEqual(part.items[0].computed,[4]);
    facts.headings={project:project.id,sha:sha(bytes)};
    const before=await api(page,'GET',`/api/projects/${project.id}`);
    await page.reload();await page.locator('.app-shell').waitFor();
    await projectsPage(page);
    await page.locator('.project-card',{hasText:'Shoulder swatch work'}).click();
    const toggle=page.locator('[data-native-toggle]');await poll(async()=>toggle.isEnabled(),'section reader can open');
    if(await toggle.getAttribute('data-native-toggle')!=='native')await toggle.click();
    await page.locator('[data-native-reader] [data-native-go="1"]').click();
    await page.locator('[data-native-reader] [data-native-go="1"]').click();
    await page.locator('.native-step-section',{hasText:'SHOULDER STRIP'}).waitFor();
    assert.equal(await page.locator('[data-native-reader]').getAttribute('data-native-node'),part.items[0].id,'the heading is not an extra work step');
    assert.deepEqual((await api(page,'GET',`/api/projects/${project.id}`)).counters,before.counters);
    await page.setViewportSize(SIZES.narrow);await measured(page,'section reading at 320 pixels');await shot(page,'section-heading-320');
    await page.context().close();
  });
}

async function sourceRoles(browser) {
  await step('listed glossary notes stay outside work and a marked phase is chosen before approval',async()=>{
    const page=await open(browser,ana);
    const fixture=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../backend/tests/fixtures/native/source-roles.stitch-native.json'),'utf8'));
    const text=fixture.source.regions.map(r=>r.text).join('\n\n');
    const staged=await api(page,'POST','/api/import/text',{text,title:'Source role swatch',format:'plain'});
    const recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Source role swatch'})).recipe_id;
    const revision=(await api(page,'GET',`/api/recipes/${recipe}/extraction-sources`)).revisions[0];
    const extraction=await api(page,'POST',`/api/recipes/${recipe}/extractions`,{operation_id:id(),revision_id:revision.id,asset_id:revision.files.find(f=>f.kind==='text').asset_id});
    await poll(async()=>(await api(page,'GET',`/api/extractions/${extraction.id}`)).status==='complete','role extraction',60);
    const draft=await api(page,'POST',`/api/recipes/${recipe}/native-drafts`,{operation_id:id(),extraction_id:extraction.id,craft:'knitting',language:'en',terminology:'unknown',profile:'community-en/11'});
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}`)).status==='open','role draft',60);
    const before=await api(page,'GET',`/api/native-drafts/${draft.id}/document`),review=structuredClone(before.document.review);
    for(const n of before.document.sections.flatMap(s=>s.items).filter(n=>n.type==='prose')){
      if(n.heading_candidate||n.text.includes('K Knit'))continue;
      review.classifications.push({id:'review-'+review.classifications.length,target:n.id,target_sha256:sha(Buffer.from(n.text)),
        as:n.text==='Bind off 4 sts.'?'work':'reference',reason:null,note:'Checked these exact source words.'});
    }
    await api(page,'POST',`/api/native-drafts/${draft.id}/save`,{operation_id:id(),base_version:before.version,base_sha256:before.document_sha256,review});
    await pattern(page,facts.users.ana,recipe);await drafts(page);await draftRow(page).first().getByRole('button',{name:'Review',exact:true}).click(); await advancedReview(page);
    const box=dialog(page);await box.locator('.native-problems li[data-code=unresolved_text] button').first().click();
    await box.getByLabel('Note',{exact:true}).fill('This is the source glossary definition, not a stitch to work.');
    await box.getByRole('button',{name:'Keep as a reference note',exact:true}).click();await submit(page).click();
    await poll(async()=>box.locator('.native-problems li[data-code=unresolved_text]').count().then(n=>n===1),'only the marked phase needs review');
    await box.locator('.native-problems li[data-code=unresolved_text] button').click();
    assert.equal(await box.getByRole('button',{name:'Use as a section heading',exact:true}).isDisabled(),true);
    await box.getByLabel('Note',{exact:true}).fill('This marked heading starts the final phase.');
    await box.getByRole('button',{name:'Use as a section heading',exact:true}).click();await submit(page).click();
    await poll(async()=>box.getByRole('button',{name:'Use this pattern…',exact:true}).isEnabled(),'roles can be reviewed for approval');
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();await submit(page).click();
    const approved=await poll(async()=>{const d=await api(page,'GET',`/api/native-drafts/${draft.id}`);return d.status==='approved'&&d;},'role approval',60);
    const project=await api(page,'POST','/api/projects',{recipe_id:recipe,revision_id:approved.approved_revision_id,name:'Source role work',creation_key:id()});
    const response=await send(page,'GET',`/api/projects/${project.id}/native`),bytes=await response.body(),doc=JSON.parse(bytes);
    facts.roles={project:project.id,sha:sha(bytes)};
    assert.equal(doc.sections.find(s=>s.title==='Stitch Abbreviations').items.filter(n=>n.type==='reference').length,2);
    assert.deepEqual(doc.sections.flatMap(s=>s.items).filter(n=>['setup','row','work'].includes(n.type)).map(n=>n.type),['setup','row','work']);
    const initial=await api(page,'GET',`/api/projects/${project.id}`);
    await page.reload();await page.locator('.app-shell').waitFor();await projectsPage(page);
    await page.locator('.project-card',{hasText:'Source role work'}).click();const toggle=page.locator('[data-native-toggle]');
    await poll(async()=>toggle.isEnabled(),'role reader');if(await toggle.getAttribute('data-native-toggle')!=='native')await toggle.click();
    await page.locator('[data-native-reader] [data-native-go="1"]').click();await page.locator('[data-native-reader] [data-native-go="1"]').click();
    await page.locator('.native-step-section',{hasText:'Bind Off'}).waitFor();
    assert.deepEqual((await api(page,'GET',`/api/projects/${project.id}`)).counters,initial.counters);
    await page.setViewportSize(SIZES.narrow);await page.locator('[data-native-step="work"]').scrollIntoViewIfNeeded();
    await measured(page,'source roles at 320 pixels');await shot(page,'source-roles-320');await page.context().close();
  });
}

async function originalCopy(browser,pdf){
  await step('a PDF opens immediately, zooms, and keeps an editable copy beside its pictured original',async()=>{
    const page=await open(browser,ana);
    const recipe=(await api(page,'POST','/api/recipes',undefined,{multipart:{title:'Read and edit',files:{name:'pictured.pdf',mimeType:'application/pdf',buffer:pdf}}})).id;
    await pattern(page,facts.users.ana,recipe);
    assert.equal(await page.locator('[role=dialog]:visible').count(),0,'reading never requires native review');
    await page.locator('[data-reading-page] img').first().waitFor();   // ST-157: the pages themselves, before anything else
    await editPattern(page);
    const block=page.locator('.pdf-page-block').first();await block.waitFor();
    const before=(await block.boundingBox()).width;
    await page.locator('[data-pdf-zoom]').getByRole('button',{name:'Zoom in',exact:true}).click();
    await poll(async()=>(await block.boundingBox()).width>before*1.2,'PDF zoom');
    const scroll=page.locator('.pdf-pages-wrap');await scroll.evaluate(el=>el.scrollLeft=60);assert(await scroll.evaluate(el=>el.scrollLeft>0));
    await page.locator('[data-editable-copy]').click();
    const panel=page.locator('.text-version-panel');await panel.locator('.recipe-reader').waitFor();
    await panel.locator('.text-version-actions').getByRole('button',{name:'Edit',exact:true}).click();
    const input=panel.locator('textarea');const edited=(await input.inputValue())+'\nMy own finishing note.\n';await input.fill(edited);
    for(const size of [{width:1024,height:768},SIZES.phone,SIZES.narrow]){
      await page.setViewportSize(size);await panel.locator('[data-copy-original]').click();
      const source=page.locator('[data-copy-original-preview]');await source.locator('img').waitFor();
      await source.getByRole('button',{name:'Zoom in',exact:true}).click();
      await source.locator('.copy-original-scroll').evaluate(el=>el.scrollLeft=60);
      assert(await source.locator('.copy-original-scroll').evaluate(el=>el.scrollLeft>0));
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
      await shot(page,'editable-original-'+size.width);
      await source.getByRole('button',{name:'Back to my pattern',exact:true}).click();
      await source.waitFor({state:'detached'});assert.equal(await input.inputValue(),edited,'the original panel preserves unsaved edits');
      assert.equal(await page.locator('[role=alertdialog]:visible').count(),0,'source controls never ask to discard editing');
    }
    await panel.locator('.text-version-actions').getByRole('button',{name:'Save Changes',exact:true}).click();
    await input.waitFor({state:'detached'});
    assert.equal((await api(page,'GET',`/api/recipes/${recipe}/text-version`)).content_markdown,edited);
    await page.setViewportSize(SIZES.desktop);await page.locator('[data-native-convert]:visible').click();
    await poll(async()=>!!(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run?.draft_id,'optional native suggestions');
    await page.context().close();
  });
}

async function referenceFigures(browser) {
  await step('a cropped source schematic stays in native reading and does not move work or counters',async()=>{
    const page=await open(browser,ana);
    const pdf=execFileSync('docker',['exec',container,'python','-c',[
      'import io,sys','from PIL import Image,ImageDraw','from reportlab.pdfgen import canvas','from reportlab.lib.utils import ImageReader',
      "im=Image.new('RGB',(120,80),'white');d=ImageDraw.Draw(im);d.rectangle((12,12,108,68),outline='black',width=2);d.line((12,40,108,40),fill='red',width=2)",
      "p=io.BytesIO();im.save(p,'PNG');out=io.BytesIO();c=canvas.Canvas(out,pagesize=(300,300),invariant=1)",
      "c.drawString(20,278,'Cast on 4 sts.');c.drawString(20,260,'Row 1: k4 (4 sts).');c.drawImage(ImageReader(io.BytesIO(p.getvalue())),60,60,width=120,height=80);c.save();sys.stdout.buffer.write(out.getvalue())",
    ].join('\n')]);
    await originalCopy(browser,pdf);
    const recipe=(await api(page,'POST','/api/recipes',undefined,{multipart:{title:'Diagram swatch',files:{name:'assembly.pdf',mimeType:'application/pdf',buffer:pdf}}})).id;
    const revision=(await api(page,'GET',`/api/recipes/${recipe}/extraction-sources`)).revisions[0];
    const extraction=await api(page,'POST',`/api/recipes/${recipe}/extractions`,{operation_id:id(),revision_id:revision.id,asset_id:revision.files.find(f=>f.kind==='pdf').asset_id});
    await poll(async()=>(await api(page,'GET',`/api/extractions/${extraction.id}`)).status==='complete','diagram extraction',60);
    const draft=await api(page,'POST',`/api/recipes/${recipe}/native-drafts`,{operation_id:id(),extraction_id:extraction.id,craft:'knitting',language:'en',terminology:'unknown',profile:'community-en/10'});
    await poll(async()=>(await api(page,'GET',`/api/native-drafts/${draft.id}`)).status==='open','diagram draft',60);
    await pattern(page,facts.users.ana,recipe);await drafts(page);await draftRow(page).first().getByRole('button',{name:'Review',exact:true}).click(); await advancedReview(page);
    const box=dialog(page);await box.locator('.native-problems li[data-code=graphics_not_interpreted] button').click();
    const picker=box.locator('[data-native-figure-picker]'),source=picker.locator('.native-figure-crop img');
    await source.waitFor();await poll(async()=>source.evaluate(im=>im.complete&&im.naturalWidth>0),'source picture ready');await source.scrollIntoViewIfNeeded();
    assert.equal(await picker.locator('[data-native-figure-add]').isDisabled(),true);
    const bounds=await source.boundingBox();
    await page.mouse.move(bounds.x+bounds.width*.2,bounds.y+bounds.height*(160/300));await page.mouse.down();
    await page.mouse.move(bounds.x+bounds.width*.6,bounds.y+bounds.height*.8,{steps:5});await page.mouse.up();
    assert(Math.abs(Number(await picker.getByLabel('Left (%)',{exact:true}).inputValue())-20)<.2);
    await picker.getByLabel('Top (%)',{exact:true}).fill('53.3');
    await picker.getByLabel('What does this show?',{exact:true}).fill('Joining the swatch');
    await picker.getByLabel('Note',{exact:true}).fill('My private drawing check.');
    await picker.getByRole('checkbox').check();await picker.locator('[data-native-figure-add]').click();
    const form=box.locator('.native-decide > .native-form');await form.locator('select').selectOption('graphics_schematic');
    await form.getByLabel('Note',{exact:true}).fill('Supporting drawings, not stitch charts.');await form.getByRole('button').click();
    await submit(page).click();await poll(async()=>box.getByRole('button',{name:'Use this pattern…',exact:true}).isEnabled(),'diagram can be reviewed for approval');
    await box.getByRole('button',{name:'Use this pattern…',exact:true}).click();await submit(page).click();
    const approved=await poll(async()=>{const d=await api(page,'GET',`/api/native-drafts/${draft.id}`);return d.status==='approved'&&d;},'diagram approval',60);
    const project=await api(page,'POST','/api/projects',{recipe_id:recipe,revision_id:approved.approved_revision_id,name:'Diagram swatch work',creation_key:id()});
    const response=await send(page,'GET',`/api/projects/${project.id}/native`),bytes=await response.body(),doc=JSON.parse(bytes);
    assert.equal(doc.figures.length,1);assert(doc.figures[0].image.width/doc.figures[0].image.height>1.4,'the native picture is the crop, not the square PDF page');
    facts.figures={project:project.id,sha:sha(bytes),png:doc.figures[0].image.sha256};
    const before=await api(page,'GET',`/api/projects/${project.id}`);
    await page.reload();await page.locator('.app-shell').waitFor();await projectsPage(page);
    await page.locator('.project-card',{hasText:'Diagram swatch work'}).click();const toggle=page.locator('[data-native-toggle]');
    await poll(async()=>toggle.isEnabled(),'diagram native view');if(await toggle.getAttribute('data-native-toggle')!=='native')await toggle.click();
    const node=await page.locator('[data-native-reader]').getAttribute('data-native-node');
    const panel=page.locator('[data-native-figures]');await panel.locator('summary').click();await panel.locator('img').scrollIntoViewIfNeeded();
    await poll(async()=>panel.locator('img').evaluate(im=>im.complete&&im.naturalWidth>0),'saved diagram decoded');
    await panel.getByRole('button',{name:'Show full size',exact:true}).click();
    assert.equal(await page.locator('[data-native-reader]').getAttribute('data-native-node'),node);
    assert.deepEqual((await api(page,'GET',`/api/projects/${project.id}`)).counters,before.counters);
    // ST-173: the end of the reader is in reach on a desktop and at 412 px as well, with and without motion: focused, it is
    // on the screen and nothing covers it, and an ordinary click works. Then the original 320 px click below.
    for(const motion of ['reduce','no-preference'])for(const size of [SIZES.desktop,{width:412,height:915}]){
      await page.emulateMedia({reducedMotion:motion});await page.setViewportSize(size);
      const fit=panel.getByRole('button',{name:'Fit to screen',exact:true});
      // The workbench takes its layout from a media query, after the resize: wait (bounded) until it shows the layout of this
      // size, the tools beside the pattern on a desktop and one column at 412 px, or focus scrolls for the layout before.
      const alone=size.width<900;
      await page.waitForFunction(alone=>document.querySelector('.workbench')?.classList.contains('workbench--alone')===alone,alone,{timeout:10000})
        .catch(error=>{throw new Error(`workbench at ${size.width} px, ${motion} never showed ${alone?'one column':'the tools beside the pattern'}: ${error.message}`);});
      // A fresh focus at each size: the same button stays focused from the size before, and focusing it again scrolls nothing.
      await page.evaluate(()=>document.activeElement?.blur());await fit.focus();
      // With motion, focusing scrolls smoothly: measure once the button has stopped moving (three still frames).
      await fit.evaluate(el=>new Promise(done=>{let last=null,still=0;const tick=()=>{const top=el.getBoundingClientRect().top;still=top===last?still+1:0;last=top;if(still>=3)done();else requestAnimationFrame(tick);};requestAnimationFrame(tick);}));
      const seen=await fit.evaluate(el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
        return {focused:document.activeElement===el,inside:r.top>=0&&r.bottom<=innerHeight,own:!!hit&&(hit===el||el.contains(hit)),hit:hit?.outerHTML.slice(0,80)};});
      assert.deepEqual([seen.focused,seen.inside,seen.own],[true,true,true],`Fit to screen at ${size.width} px, ${motion}: ${JSON.stringify(seen)}`);
      await fit.click();await panel.getByRole('button',{name:'Show full size',exact:true}).click();
    }
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.setViewportSize(SIZES.narrow);await panel.scrollIntoViewIfNeeded();await measured(page,'diagrams at 320 pixels');await shot(page,'diagram-320');
    await panel.getByRole('button',{name:'Fit to screen',exact:true}).click();await page.context().close();
  });
}

async function same(page) {
  await step('the draft and the approved version are as they were, and nothing runs by itself', async () => {
    const seen = await api(page, 'GET', `/api/native-drafts/${facts.draft}`);
    assert.deepEqual([seen.status, seen.version, seen.blocking, seen.approved_revision_id], ['approved', 3, 0, facts.approved.id]);
    const answer = await send(page, 'GET', `/api/recipes/${facts.recipe}/revisions/${facts.approved.id}/native`);
    assert.equal(sha(await answer.body()), facts.approved.sha);
    const listed = await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions`);
    assert.equal(listed.revisions.find(item => item.id === facts.approved.id).native.source_number, 1);
    assert.deepEqual(database("SELECT COUNT(*) FROM native_drafts WHERE status IN ('queued','running')")[0], [0]);
    const reference=await send(page,'GET',`/api/projects/${facts.reference.project}/native`);
    assert.equal(sha(await reference.body()),facts.reference.sha,'reference bytes survive recreation and restore');
    const headings=await send(page,'GET',`/api/projects/${facts.headings.project}/native`);
    assert.equal(sha(await headings.body()),facts.headings.sha,'reviewed sections survive recreation and restore');
    const figures=await send(page,'GET',`/api/projects/${facts.figures.project}/native`);const bytes=await figures.body();
    assert.equal(sha(bytes),facts.figures.sha,'source diagrams survive recreation and restore');
    assert.equal(JSON.parse(bytes).figures[0].image.sha256,facts.figures.png);
    const roles=await send(page,'GET',`/api/projects/${facts.roles.project}/native`);
    assert.equal(sha(await roles.body()),facts.roles.sha,'reviewed source roles survive recreation and restore');
    const cards=await send(page,'GET',`/api/projects/${facts.cards.project}/native`);
    assert.equal(sha(await cards.body()),facts.cards.sha,'source card boundaries and names survive recreation and restore');
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page);
  await step('a backup with the draft, its versions and the approved written pattern', async () => {
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 90);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'native-backup.zip'), await file.body());
  });
}

async function restored(browser) {
  const page = await open(browser, ana, 'phone');
  await same(page);
  await step('the restored library opens the approved draft on a phone', async () => {
    await pattern(page, await myId(page), facts.recipe);
    await drafts(page);
    await draftRow(page).first().locator('.extract-actions button').first().click(); await advancedReview(page);
    await dialog(page).locator('.native-outline').waitFor();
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
    const open = [...heard.keys()].filter(page => !page.isClosed());
    await Promise.all(open.map((page, index) => page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`), timeout: 5_000 }).catch(() => undefined)));
    throw error;
  } finally {
    await browser.close();
    proxy.server.closeAllConnections();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
