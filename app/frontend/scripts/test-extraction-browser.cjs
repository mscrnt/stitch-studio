// Private source-text extraction in a real browser: choose a saved version and file, extract, read every page beside the
// original, see uncertain order and pages that need OCR, download text and JSON, cancel and retry, lost answers and held
// bodies across an account switch, six languages on a phone, a recreated container and a restored library. Invented
// pages only, drawn in the container. Optional --ocr-language-data installs a verified pack for one real local OCR flow;
// all earlier text-layer cases remain unchanged. No provider request is involved.
// Started by scripts/smoke_compose.py --suite extraction, which owns the disposable servers. "earlier" makes the accounts and
// the patterns (on the older image when it upgrades), "before" does the work, "after" runs in a recreated container and takes
// a backup, and "restored" runs in an empty volume that got that backup.
//   node scripts/test-extraction-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'extraction-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, tablet: { width: 820, height: 1180 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const steps = [], problems = [], heard = new Map();
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
// What only Ana may ever see: her pattern's title, a word of its text and two lines that her PDF draws.
const TITLE = 'Okapi sheet invented-private-title', WORD = 'quokkastitch';
facts.secrets = [TITLE, WORD, 'Invented Studio sample sheet', 'willow dune indigo nettle'];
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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `extraction-${name}.png`), animations: 'disabled' }); };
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
  const missing = (await page.locator('body').innerText()).match(/\bextract[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' }); }
/** The pattern, opened as the app opens it again after a reload. */
async function pattern(page, me, recipe) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value),
    [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: 'recipes', recipeId: recipe, initialViewMode: 'original', unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.viewer').waitFor();
}
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => dialog(page).locator('footer button[type=submit]');
/** The extraction dialog of the open pattern: the action in the bar, or on a phone in the menu of actions. */
async function extraction(page) {
  const direct = page.locator('.viewer-action-btn:has(svg.lucide-scan-text):visible');
  if (await direct.count()) await direct.first().click();
  else {
    await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
    await page.locator('.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-scan-text)').click();
  }
  await dialog(page).locator('.extract-sources, [role=status]').first().waitFor();
  return dialog(page);
}
/** Rows that extracting must leave as they are: stock, projects, the saved text and the search index. Saving a version adds
 *  revisions on purpose, so those are not here. */
const unrelated = () => JSON.stringify(['inventory_items', 'project_sessions', 'recipe_text_versions', 'pattern_search', 'recipes']
  .map(name => database(`SELECT * FROM ${name} ORDER BY rowid`)));
const job = row => dialog(row).locator('.extract-jobs li');
async function finished(extractionId, page, wanted = ['complete', 'partial', 'needs_ocr']) {
  return poll(async () => { const seen = await api(page, 'GET', `/api/extractions/${extractionId}`); return wanted.includes(seen.status) && seen; }, `extraction ${extractionId}`, 60);
}
/** A PDF drawn in the container from the invented pages of the backend tests. */
function fixture(code) {
  const source = fs.readFileSync(path.join(__dirname, '../../backend/tests/extraction_fixtures.py'), 'utf8');
  const script = `${source}\nimport base64, sys\nsys.stdout.write(base64.b64encode(${code}).decode())\n`;
  return Buffer.from(execFileSync('docker', ['exec', '-i', container, 'python', '-'], { input: script, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 }), 'base64');
}
async function uploadPdf(page, title, data) {
  const answer = await page.request.post(`${target}/api/recipes`, { headers: await token(page.context()),
    multipart: { title, files: { name: 'sheet.pdf', mimeType: 'application/pdf', buffer: data } } });
  assert(answer.ok(), await answer.text());
  return (await answer.json()).id;
}
async function saved(page, recipe, kind = 'pdf') {
  await api(page, 'POST', `/api/recipes/${recipe}/revisions`);
  const revision = (await api(page, 'GET', `/api/recipes/${recipe}/extraction-sources`)).revisions[0];
  return { revision: revision.id, asset: revision.files.find(file => file.kind === kind).asset_id };
}

// ── The accounts and patterns, on the version before when it upgrades ──────

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner, two members, Ana with a six-page PDF and a text pattern, Ben with two long PDFs', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana), other = await open(browser, ben);
    facts.sheet = await uploadPdf(page, TITLE, fixture('pdf(two_columns, single, three_columns, scan, margin_note, picture_and_text)'));
    const waiting = await api(page, 'POST', '/api/import/text', { text: `# Text sheet\n\nRow 1: ${WORD} 🧶 and é.\n\n\nRow 2: knit.\n`, title: 'Text sheet', format: 'markdown' });
    facts.text = (await api(page, 'POST', `/api/import/confirm/${waiting.recipe_id}`, { title: 'Text sheet' })).recipe_id;
    facts.long = [];
    for (const name of ['Long one', 'Long two']) facts.long.push(await uploadPdf(other, name, fixture('many_pages(480)')));
    await page.context().close();
    await other.context().close();
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const page = await open(browser, ana), other = await open(browser, ben), admin = await open(browser, owner);
  facts.users = { ana: await myId(page), ben: await myId(other) };

  await step('operator OCR status works with provider assistance off and stays private to administrators', async () => {
    assert.equal((await api(admin, 'GET', '/api/admin/ocr')).languages.length, 6);
    await refused(page, 'GET', '/api/admin/ocr', 403);
    await admin.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await admin.locator('.settings-nav-btn[data-settings-section="recipes"]').click();
    const status = admin.locator('[data-ocr-settings]');
    await status.locator('li').first().waitFor();
    assert.equal(await status.locator('li').count(), 6);
    assert.equal((await api(admin, 'GET', '/api/branding')).features.ai, false);
    for (const [language, size] of [['en','phone'],['de','narrow']]) {
      const phone = await open(browser, owner, size, language === 'de' ? 'dark' : 'light');
      await looks(phone, language, language === 'de' ? 'dark' : 'light');
      await phone.reload();
      await phone.locator('.mobile-nav-item-main').last().click();
      await phone.locator('.app-menu-item:has(svg.lucide-settings)').click();
      await phone.locator('.settings-mobile-row[data-settings-section="recipes"]').click();
      await phone.locator('[data-ocr-settings] li').first().waitFor();
      await phone.locator('[data-ocr-settings]').scrollIntoViewIfNeeded();
      await measured(phone, `OCR operator ${language}`);
      await shot(phone, `ocr-operator-${language}`);
      await looks(phone, 'en');
      await phone.context().close();
    }
  });

  await step('an upgraded library has no extraction; guests, other members and administrators reach nothing', async () => {
    assert.deepEqual(database('SELECT (SELECT COUNT(*) FROM extraction_jobs), (SELECT COUNT(*) FROM extraction_requests)')[0], [0, 0]);
    // Version 1 was saved before; she changes the pattern, so what is there now is not saved yet.
    await api(page, 'PUT', `/api/recipes/${facts.sheet}`, undefined, { multipart: { title: TITLE, description: 'Changed after version 1.' } });
    facts.unrelated = unrelated();
    const guest = await browser.newContext();
    for (const url of [`/api/recipes/${facts.sheet}/extractions`, `/api/recipes/${facts.sheet}/extraction-sources`, `/api/extractions/${id()}`])
      assert.equal((await guest.request.get(target + url)).status(), 401, url);
    await guest.close();
    for (const who of [other, admin]) {
      await refused(who, 'GET', `/api/recipes/${facts.sheet}/extraction-sources`, 404, 'pattern_not_found');
      await refused(who, 'GET', `/api/recipes/${facts.sheet}/extractions`, 404, 'pattern_not_found');
    }
  });

  await step('Ana saves the pattern as it is now, chooses its PDF, and an answer lost on the way repeats the same extraction', async () => {
    await pattern(page, facts.users.ana, facts.sheet);
    const box = await extraction(page);
    await box.locator('.extract-changed button').click();
    await box.getByText('Version 2', { exact: false }).first().waitFor();
    await box.locator('.extract-sources input[type=radio]:checked').waitFor();
    await box.getByText(/Original file/).first().waitFor();
    const lost = proxy.lose(entry => entry.method === 'POST' && entry.url.endsWith('/extractions'), 9);   // a browser may repeat a request by itself
    await submit(page).click();
    await box.locator('.stash-dialog-error').waitFor();
    lost.times = 0;
    await submit(page).click();
    await job(page).first().waitFor();
    const rows = database('SELECT id, status FROM extraction_jobs WHERE recipe_id=?', facts.sheet);
    assert.equal(rows.length, 1, 'one extraction although the request went twice');
    facts.first = rows[0][0];
    await finished(facts.first, page);
    await poll(async () => (await job(page).first().getAttribute('data-status')) === 'partial', 'it shows: partly done');
    await job(page).first().getByText(/6 pages · 1 with uncertain order · 1 need OCR/).waitFor();
    await shot(page, 'list');
  });

  await step('every page beside its original: two columns in order, uncertain order, OCR needed, margin and pictures', async () => {
    await job(page).first().getByRole('button', { name: 'Open' }).click();
    const box = dialog(page);
    await box.locator('.extract-compare[data-page="1"][data-layout=two_column]').waitFor();
    await box.locator('.extract-label').waitFor();
    await box.locator('.extract-original img').waitFor();
    const regions = () => box.locator('.extract-regions li p').allInnerTexts();
    const proposed = await regions();
    const left = proposed.findIndex(item => item.startsWith('10. ')), right = proposed.findIndex(item => item.startsWith('110. '));
    assert(left >= 0 && right > left && proposed[left].includes('\n11. '), 'the left column as one block, then the right one');
    await box.getByLabel('Order of the PDF tool').check();
    assert.notDeepEqual(await regions(), proposed, 'the order of the tool is there too');
    await box.getByLabel('Proposed order').check();
    // Text can be selected and copied.
    const selected = await box.locator('.extract-regions li p').nth(left).evaluate(node => {
      const range = document.createRange();
      range.selectNodeContents(node);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      return getSelection().toString();
    });
    assert.equal(selected, proposed[left]);
    const goTo = async number => { await box.locator('.extract-pager select').selectOption(String(number)); await box.locator(`.extract-compare[data-page="${number}"]`).waitFor(); };
    await goTo(3);
    await box.locator('.extract-note', { hasText: /reading order.*several columns or a table/ }).waitFor();
    await goTo(4);
    await box.locator('.extract-note', { hasText: 'still needs readable text' }).waitFor();
    await goTo(5);
    await box.locator('.extract-regions li[data-kind=margin]', { hasText: 'note' }).waitFor();
    await box.getByRole('button', { name: 'Next page' }).click();
    await box.locator('.extract-compare[data-page="6"]').waitFor();
    await box.locator('.extract-note', { hasText: 'pictures' }).waitFor();
    assert(await box.getByRole('button', { name: 'Next page' }).isDisabled(), 'the last page');
    await shot(page, 'result');
  });

  await step('the text and the JSON download, owner-only and labelled as extracted source text', async () => {
    const box = dialog(page);
    const [plain] = await Promise.all([page.waitForEvent('download'), box.getByRole('button', { name: 'Download text' }).click()]);
    assert.match(plain.suggestedFilename(), /source text v2\.txt$/);
    const written = fs.readFileSync(await plain.path(), 'utf8');
    assert(written.startsWith('Extracted source text. This is not a checked or converted pattern.'));
    assert.equal((written.match(/^===== Page \d\/6 =====$/gm) ?? []).length, 6);
    assert(written.includes('! No text layer'));
    const [json] = await Promise.all([page.waitForEvent('download'), box.getByRole('button', { name: 'Download JSON' }).click()]);
    const manifest = JSON.parse(fs.readFileSync(await json.path(), 'utf8'));
    assert.deepEqual([manifest.schema, manifest.version, manifest.status, manifest.pages.length, manifest.source.recipe_id], ['stitch-source', 1, 'partial', 6, facts.sheet]);
    assert.equal(manifest.conventions.offsets, 'unicode_code_points');
    for (const who of [other, admin]) {
      await refused(who, 'GET', `/api/extractions/${facts.first}/text`, 404, 'extraction_not_found');
      await refused(who, 'GET', `/api/extractions/${facts.first}/manifest`, 404, 'extraction_not_found');
    }
    const answer = await send(page, 'GET', `/api/extractions/${facts.first}/manifest`);
    assert.equal(answer.headers()['cache-control'], 'private, no-store');
    facts.result = database('SELECT result_sha256 FROM extraction_jobs WHERE id=?', facts.first)[0][0];
    await dialog(page).getByRole('button', { name: 'Back' }).click();
  });

  await step('a waiting extraction is cancelled, and extracting again reads the same file', async () => {
    for (const recipe of facts.long) {   // Ben keeps the worker busy for a while
      const chosen = await saved(other, recipe);
      await api(other, 'POST', `/api/recipes/${recipe}/extractions`, { operation_id: id(), revision_id: chosen.revision, asset_id: chosen.asset });
    }
    await submit(page).click();
    const waiting = job(page).first();
    await poll(async () => ['queued', 'running'].includes(await waiting.getAttribute('data-status')), 'it waits');
    await waiting.getByRole('button', { name: 'Cancel extraction' }).click();
    await poll(async () => (await job(page).first().getAttribute('data-status')) === 'cancelled', 'it is cancelled', 30);
    const cancelled = database("SELECT id, result_sha256, revision_id, asset_id FROM extraction_jobs WHERE status='cancelled' AND recipe_id=?", facts.sheet)[0];
    assert.equal(cancelled[1], null, 'no result');
    await job(page).first().getByRole('button', { name: 'Extract again' }).click();
    const retry = await poll(() => database("SELECT id, revision_id, asset_id FROM extraction_jobs WHERE recipe_id=? AND id NOT IN (?, ?)", facts.sheet, facts.first, cancelled[0])[0], 'the new extraction');
    assert.deepEqual(retry.slice(1), cancelled.slice(2), 'the same version and file');
    await finished(retry[0], page);
    facts.retry = retry[0];
  });

  await step('a body held across an account switch is never shown to the next person', async () => {
    await job(page).first().waitFor();
    let release;
    const held = new Promise(resolve => { release = resolve; });
    proxy.rules.push({ match: entry => entry.method === 'GET' && entry.url.startsWith(`/api/extractions/${facts.retry}/pages`), times: 1, hold: held });
    await job(page).first().getByRole('button', { name: 'Open' }).click();
    await poll(() => proxy.log.some(entry => entry.url.startsWith(`/api/extractions/${facts.retry}/pages`)), 'the pages were asked for');
    await page.context().clearCookies();
    await page.goto(base);
    await signIn(page, ben);
    heard.get(page).splice(0);
    release();
    await sleep(800);
    await nothingOf(page, [TITLE, WORD, '10. willow'], 'Ben after Ana');
    await refused(page, 'GET', `/api/extractions/${facts.retry}`, 404, 'extraction_not_found');
    await page.context().close();
  });

  await step('the text pattern keeps its text exactly, emoji and combining marks included', async () => {
    const reader = await open(browser, ana);
    const chosen = await saved(reader, facts.text, 'text');
    const made = await api(reader, 'POST', `/api/recipes/${facts.text}/extractions`, { operation_id: id(), revision_id: chosen.revision, asset_id: chosen.asset });
    await finished(made.id, reader);
    await pattern(reader, facts.users.ana, facts.text);
    const box = await extraction(reader);
    await job(reader).first().getByRole('button', { name: 'Open' }).click();
    const original = await box.locator('.extract-plain').innerText();
    assert(original.includes(`Row 1: ${WORD} 🧶 and é.`), original);
    facts.textExtraction = made.id;
    await reader.context().close();
  });

  await step('six languages on a phone, light and dark, and 320 pixels wide', async () => {
    for (const [index, language] of LANGUAGES.entries()) {
      const colour = index % 2 ? 'dark' : 'light';
      const phone = await open(browser, ana, index === LANGUAGES.length - 1 ? 'narrow' : 'phone', colour);
      await looks(phone, language, colour);
      await pattern(phone, facts.users.ana, facts.sheet);
      const box = await extraction(phone);
      await box.locator('.extract-jobs li').first().waitFor();
      await measured(phone, `${language} list`);
      await box.locator('.extract-jobs li[data-status=partial]').first().locator('.extract-actions button').first().click();
      await box.locator('.extract-compare[data-page="1"]').waitFor();
      await measured(phone, `${language} result`);
      if (index < 2) await shot(phone, `${language}-${colour}`);
      await looks(phone, 'en');
      await phone.context().close();
    }
    const tablet = await open(browser, ana, 'tablet');
    await pattern(tablet, facts.users.ana, facts.sheet);
    await extraction(tablet);
    await measured(tablet, 'tablet list');
    await tablet.context().close();
  });

  await step('nothing else changed: no stock, project, text or search row', async () => {
    assert.equal(unrelated(), facts.unrelated);
    const reader = await open(browser, ana);
    facts.replay = { url: `/api/recipes/${facts.text}/extractions`, body: await saved(reader, facts.text, 'text') };
    await reader.context().close();
  });
  await step('continued row values stay complete beside smaller side captions',async()=>{
    const reader=await open(browser,ana);
    const recipe=await uploadPdf(reader,'Invented continued rows',fixture('pdf(continued_rows_beside_captions)'));
    await pattern(reader,facts.users.ana,recipe);const box=await extraction(reader);await submit(reader).click();
    const listed=await poll(async()=>(await api(reader,'GET',`/api/recipes/${recipe}/extractions`)).items[0],'continued extraction');
    await finished(listed.id,reader,['complete']);const source=await api(reader,'GET',`/api/extractions/${listed.id}/manifest`);
    assert.equal(source.extractor.version,'1.5');facts.continuedExtraction=listed.id;facts.continuedManifest=JSON.stringify(source);
    await job(reader).first().getByRole('button',{name:'Open',exact:true}).click();await box.locator('.extract-regions li p').first().waitFor();
    const shown=await box.locator('.extract-regions li p').allInnerTexts();
    const row=shown.find(t=>t.startsWith('Row 1:'));assert(row.includes('below) 2 sc'));assert(!row.includes('Picture'));
    await reader.setViewportSize(SIZES.narrow);await box.locator('.extract-regions').scrollIntoViewIfNeeded();
    await measured(reader,'complete row at320');await shot(reader,'continued-row-320');
    // The ordinary native import receives the same complete source grouping.
    await api(reader,'POST',`/api/recipes/${recipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const v=(await api(reader,'GET',`/api/recipes/${recipe}/native-import`)).run;return v?.state==='review'&&v;},'continued native source',60);
    const native=await api(reader,'GET',`/api/native-drafts/${run.draft_id}/document`);
    assert.equal(native.document.source.extractor_version,'1.6-en');
    const original=native.document.source.regions.find(r=>r.text.startsWith('Row 1:'));
    assert(original.text.includes('below) 2 sc'));assert(!original.text.includes('Picture'));assert.equal(native.draft.approved_revision_id,null);
    await reader.context().close();
  });
  const ocrReader = await open(browser, ana);
  if ((await api(ocrReader, 'GET', `/api/recipes/${facts.sheet}/extraction-sources`)).ocr_languages?.includes('en')) {
    await step('an installed language reads a scan locally, shows its OCR warning and keeps source-linked numbers', async () => {
      const page = ocrReader;
      const recipe = await uploadPdf(page, 'Invented OCR stitch sheet', fixture('ocr_pattern()[0]'));
      facts.ocrRecipe = recipe;
      await pattern(page, facts.users.ana, recipe);
      const box = await extraction(page);
      await box.getByLabel(/Language for scanned pages/).selectOption('en');
      await submit(page).click();
      const listed = await poll(async () => { const rows = (await api(page, 'GET', `/api/recipes/${recipe}/extractions`)).items; return rows[0]; }, 'the OCR extraction');
      facts.ocrExtraction = listed.id;
      await finished(listed.id, page, ['complete']);
      const source = await api(page, 'GET', `/api/extractions/${listed.id}/manifest`);
      assert.equal(source.extractor.version, '1.6-en');
      assert.equal(source.pages[0].text_layer, false);
      assert.equal(source.pages[0].status, 'uncertain');
      assert.deepEqual(source.pages[0].lines.map(line => line.text).join(' ').match(/\d+/g), ['7','1','6','6','2','6','6']);
      facts.ocrManifest = JSON.stringify(source);
      await job(page).first().getByRole('button', {name:'Open',exact:true}).click();
      await box.locator('[data-ocr-notice]').waitFor();
      assert.match(await box.locator('[data-ocr-notice]').innerText(), /compare stitch names and numbers with the original/i);
      await page.setViewportSize(SIZES.narrow);
      await box.locator('[data-ocr-notice]').scrollIntoViewIfNeeded();
      await measured(page, 'OCR at 320 pixels');
      await shot(page, 'ocr-320');
      await page.setViewportSize(SIZES.desktop);
    });
    await step('ordered pictures open as native work with both originals available for review', async () => {
      const page = ocrReader;
      const form = new FormData();
      form.append('group_name', 'Invented picture instructions');
      for (let n = 0; n < 2; n++) form.append('files', new Blob([fixture(`picture_pattern()[0][${n}][1]`)], {type:'image/png'}), `page-${n + 1}.png`);
      const staged = await page.request.post(`${target}/api/import/upload-group`, { headers: await token(page.context()), multipart: form });
      assert(staged.ok(), await staged.text());
      const pending = (await staged.json()).recipe_id;
      const recipe = (await api(page, 'POST', `/api/import/confirm/${pending}`, {title:'Invented picture instructions',
        native_import:{craft:'crochet',language:'en',terminology:'us'}})).recipe_id;
      const run = await poll(async () => { const item = (await api(page, 'GET', `/api/recipes/${recipe}/native-import`)).run; return item.state === 'review' && item; }, 'pictures reach native review', 60);
      facts.pictureRun = run;
      facts.pictureManifest = JSON.stringify(await api(page, 'GET', `/api/extractions/${run.extraction_id}/manifest`));
      const loaded = await api(page, 'GET', `/api/native-drafts/${run.draft_id}/document`);
      facts.pictureDraft = loaded.document_sha256;
      const rows = loaded.document.sections.flatMap(section => section.items).filter(item => item.type === 'row');
      assert.deepEqual(rows.map(row => row.from), [1, 2]);
      assert.deepEqual(rows.map(row => row.computed), [[6], [6]]);
      assert.equal(loaded.document.summary.approvable, false);
      await pattern(page, facts.users.ana, recipe);
      await page.locator('[data-review-import]').click();
      const box = dialog(page);
      await box.locator('.native-outline').waitFor();
      await box.locator('.native-source img').waitFor();
      assert(await box.getByRole('button', {name:'Use this pattern…', exact:true}).isDisabled());
      const shown = page.waitForResponse(answer => answer.url().includes(`/api/native-drafts/${run.draft_id}/pages/2/picture`));
      await box.locator('.native-source select').selectOption('2');
      assert.equal((await shown).status(), 200);
      await poll(async () => (await box.locator('.native-source .extract-regions').innerText()).includes('Row 2'), 'second source picture');
      await page.setViewportSize(SIZES.narrow);
      await box.locator('[data-ocr-notice]').scrollIntoViewIfNeeded();
      await measured(page, 'picture-to-native review at 320 pixels');
      await shot(page, 'pictures-native-320');
      await page.setViewportSize(SIZES.desktop);
    });
  }
  await ocrReader.context().close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page) {
  const continued=await api(page,'GET',`/api/extractions/${facts.continuedExtraction}/manifest`);
  assert.equal(JSON.stringify(continued),facts.continuedManifest);
  await step('the extractions are as they were, and every page of the result still opens', async () => {
    const seen = await api(page, 'GET', `/api/extractions/${facts.first}`);
    assert.deepEqual([seen.status, seen.has_result, seen.page_count], ['partial', true, 6]);
    assert.equal(database('SELECT result_sha256 FROM extraction_jobs WHERE id=?', facts.first)[0][0], facts.result);
    const pages = await api(page, 'GET', `/api/extractions/${facts.first}/pages?first=6&count=1`);
    assert.equal(pages.pages[0].number, 6);
    assert.deepEqual(database("SELECT COUNT(*) FROM extraction_jobs WHERE status IN ('queued','running')")[0], [0], 'nothing runs by itself');
    if (facts.ocrExtraction) {
      assert.equal(JSON.stringify(await api(page, 'GET', `/api/extractions/${facts.ocrExtraction}/manifest`)), facts.ocrManifest,
        'OCR observations and source remain exact across recreate and restore');
    }
    if (facts.pictureRun) {
      assert.equal(JSON.stringify(await api(page, 'GET', `/api/extractions/${facts.pictureRun.extraction_id}/manifest`)), facts.pictureManifest);
      assert.equal((await api(page, 'GET', `/api/native-drafts/${facts.pictureRun.draft_id}/document`)).document_sha256, facts.pictureDraft);
      assert.equal((await api(page, 'GET', `/api/recipes/${facts.pictureRun.recipe_id}/native-import`)).run.state, 'review', 'restore never approves or reruns the conversion');
    }
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner), other = await open(browser, ben);
  await same(page);
  await step('a repeated request is answered the same after a restart', async () => {
    const body = { operation_id: id(), revision_id: facts.replay.body.revision, asset_id: facts.replay.body.asset };
    const first = await api(page, 'POST', facts.replay.url, body);
    await finished(first.id, page);
    const again = await api(page, 'POST', facts.replay.url, body);
    assert.equal(again.id, first.id);
    facts.replayed = { body, id: first.id };
  });
  await step('a backup while extractions wait; what waited is interrupted in the copy', async () => {
    for (const recipe of facts.long) {
      const chosen = await saved(other, recipe);
      await api(other, 'POST', `/api/recipes/${recipe}/extractions`, { operation_id: id(), revision_id: chosen.revision, asset_id: chosen.asset });
    }
    facts.open = database("SELECT id FROM extraction_jobs WHERE status IN ('queued','running')").map(row => row[0]);
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 90);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'extraction-backup.zip'), await file.body());
    for (const extraction of facts.open) await poll(() => !['queued', 'running'].includes(database('SELECT status FROM extraction_jobs WHERE id=?', extraction)[0][0]), 'it ends', 60);
    // Their results came after the backup.
    facts.unbacked = database(`SELECT result_sha256 FROM extraction_jobs WHERE result_sha256 IS NOT NULL AND id IN (${facts.open.map(() => '?').join(',') || "''"})`, ...facts.open)
      .map(([sha]) => `revisions/blobs/${sha.slice(0, 2)}/${sha}`);
  });
}

async function restored(browser) {
  const page = await open(browser, ana, 'phone');
  await same(page);
  if (facts.ocrRecipe) assert.deepEqual((await api(page, 'GET', `/api/recipes/${facts.ocrRecipe}/extraction-sources`)).ocr_languages, [],
    'language packs are deliberately outside managed backups');
  if (facts.pictureRun) await step('new picture reading without a restored language pack explains the next step', async () => {
    const run = facts.pictureRun;
    await api(page, 'POST', `/api/recipes/${run.recipe_id}/native-import/cancel`, {operation_id:id(), run:run.id});
    await api(page, 'POST', `/api/recipes/${run.recipe_id}/native-import/start`, {operation_id:id(), settings:{craft:'crochet',language:'en',terminology:'us'}});
    await poll(async () => (await api(page, 'GET', `/api/recipes/${run.recipe_id}/native-import`)).run.state === 'needs_source', 'missing pack stays explicit');
    await pattern(page, await myId(page), run.recipe_id);
    const message = page.locator('[data-native-import=needs_source]');
    await message.waitFor();
    assert.match(await message.innerText(), /Ask the person who runs your Stitch Studio to add an OCR language/);
    await measured(page, 'OCR next step on a restored phone');
  });
  await step('the restored library starts nothing by itself, keeps its results and answers old requests the same', async () => {
    const states = database(`SELECT status FROM extraction_jobs WHERE id IN (${facts.open.map(() => '?').join(',') || "''"})`, ...facts.open).map(row => row[0]);
    assert(states.every(state => ['interrupted', 'complete', 'partial', 'needs_ocr'].includes(state)), states.join());
    assert.equal((await api(page, 'POST', facts.replay.url, facts.replayed.body)).id, facts.replayed.id);
    await pattern(page, await myId(page), facts.sheet);
    const box = await extraction(page);
    await box.locator('.extract-jobs li[data-status=partial]').first().locator('.extract-actions button').first().click();
    await box.locator('.extract-compare[data-page="1"]').waitFor();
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
