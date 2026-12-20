// Charts in a real browser: choose a region on a page of one's own PDF by dragging, read it into a chart draft, review it
// beside the source (grid, construction, craft and terms, the legend's words, rows), approve it into a new version that no
// project takes, read and download it from History, refusals for others, six languages on a phone in light and dark, a
// recreated container and a restored library. An invented PDF drawn by the backend's fixtures; no provider, OCR or model.
// Started by scripts/smoke_compose.py --suite charts, which owns the disposable servers. "earlier" makes the accounts, the
// pattern and a project (on the older image when it upgrades), "before" does the work, "after" runs in a recreated container
// and takes a backup, and "restored" runs in an empty volume that got that backup.
//   node scripts/test-charts-browser.cjs <earlier|before|after|restored> <container url> <unused> <output dir> <container name>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');

const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'charts-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const factsFile = path.join(output, 'facts.json');
const steps = [], problems = [], heard = new Map();
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target);
const TITLE = 'Quokka mittens invented-private-title';
facts.secrets = [TITLE, 'A: Cream', 'B: Teal', 'C: Rust'];   // the title and words of the legend
let base = '';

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
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
async function open(browser, who, size = 'desktop', colour = 'light') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', colorScheme: colour, acceptDownloads: true });
  const page = await context.newPage();
  watch(page);
  await page.goto(base);
  if (who) await signIn(page, who);
  return page;
}
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title]')].map(item => [item.value, item.getAttribute('aria-label'), item.title].join(' ')).join('\n')}`);
async function nothingOf(page, words, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
/** A rectangle dragged over the page picture, in the page's points. */
async function drag(page, box) {
  const picture = dialog(page).locator('.chart-page img');
  await picture.waitFor();
  await poll(async () => (await picture.evaluate(img => img.complete && img.naturalWidth)) > 0, 'the page picture');
  await picture.evaluate(img => img.scrollIntoView({ block: 'start' }));
  const shown = await picture.boundingBox();
  const scale = shown.width / 595.28;   // A4 in points, as the fixture draws it
  const at = (x, y) => [shown.x + x * scale, shown.y + y * scale];
  await page.mouse.move(...at(box[0], box[1]));
  await page.mouse.down();
  await page.mouse.move(...at((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), { steps: 4 });
  await page.mouse.move(...at(box[2], box[3]), { steps: 4 });
  await page.mouse.up();
}
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `charts-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data, extra = {}) => page.request.fetch(target + url, { method, ...(data === undefined ? {} : { data }), ...extra, headers: await token(page.context()) });
async function api(page, method, url, data, extra) {
  const answer = await send(page, method, url, data, extra);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status, code) {
  const answer = await send(page, method, url);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
  if (code) assert.equal((await answer.json()).detail.code, code, `${method} ${url}`);
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
async function measured(page, label) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const missing = (await page.locator('body').innerText()).match(/\b(chart|native|extract)[A-Z_]\w+/);
  assert.equal(missing, null, `${label}: a text is missing`);
}
async function looks(page, language, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' }); }
async function pattern(page, me) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value),
    [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: 'recipes', recipeId: facts.recipe, initialViewMode: 'original', unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.viewer').waitFor();
}
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => dialog(page).locator('footer button[type=submit]');
/** The pattern's charts: the viewer's button on a desktop, its row in the phone's actions. */
async function charts(page) {
  const direct = page.locator('[data-read-chart]:visible');
  if (await direct.count()) await direct.first().click();
  else {
    await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
    await page.locator('.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-layout-grid)').click();
  }
  await dialog(page).locator('.chart-drafts').waitFor({ state: 'attached' });
  return dialog(page);
}
async function history(page) {
  const direct = page.locator('.viewer-action-btn:has(svg.lucide-history):visible');
  if (await direct.count()) await direct.first().click();
  else {
    await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
    await page.locator('.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-history)').click();
  }
  await dialog(page).locator('[data-read-charts]').first().click();
  await dialog(page).locator('[data-open-chart]').first().waitFor();
  return dialog(page);
}
/** The invented colourwork chart of the backend tests, drawn by reportlab in the container. */
function fixture() {
  const source = fs.readFileSync(path.join(__dirname, '../../backend/tests/chart_fixtures.py'), 'utf8');
  const script = `${source}\nimport base64, json, sys\ndata, meta = colourwork(GRID_A, PALETTE_A, 24, 120, 200)\n`
    + 'sys.stdout.write(json.dumps({"pdf": base64.b64encode(data).decode(), "meta": meta, "palette": PALETTE_A}))\n';
  return JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-'], { input: script, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 }));
}
/** Rows that reading and approving a chart must leave as they are. Approving adds a revision on purpose. */
const unrelated = () => JSON.stringify(['inventory_items', 'recipe_text_versions', 'recipes', 'project_sessions', 'project_counters']
  .map(name => database(`SELECT * FROM ${name} ORDER BY rowid`)));

// ── The accounts, the pattern and a project, on the version before when it upgrades ──

async function earlier(browser) {
  const admin = await open(browser);
  await step('an owner, two members; Ana with a PDF pattern that has a chart, saved as a version, and a project on it', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana);
    const drawn = fixture();
    facts.meta = drawn.meta;
    facts.palette = drawn.palette;
    const answer = await page.request.post(`${target}/api/recipes`, { headers: await token(page.context()),
      multipart: { title: TITLE, files: { name: 'charts-private.pdf', mimeType: 'application/pdf', buffer: Buffer.from(drawn.pdf, 'base64') } } });
    assert(answer.ok(), await answer.text());
    facts.recipe = (await answer.json()).id;
    facts.revision = (await api(page, 'POST', `/api/recipes/${facts.recipe}/revisions`)).id;
    facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.recipe, name: 'Before charts', status: 'active', creation_key: id() })).id;
    await page.context().close();
  });
}

// ── The new version ────────────────────────────────────────────────────────

async function before(browser) {
  const page = await open(browser, ana), other = await open(browser, ben), admin = await open(browser, owner);
  facts.users = { ana: await myId(page) };
  facts.unrelated = unrelated();
  facts.pinned = database('SELECT revision_id FROM project_sessions WHERE id=?', facts.project)[0][0];

  await step('nobody else sees that the pattern has charts or drafts', async () => {
    for (const who of [other, admin]) {
      await refused(who, 'GET', `/api/recipes/${facts.recipe}/chart-drafts`, 404, 'pattern_not_found');
      await refused(who, 'GET', `/api/recipes/${facts.recipe}/revisions/${facts.revision}/chart-sources`, 404);
      await refused(who, 'GET', `/api/chart-drafts/${id()}`, 404, 'chart_draft_not_found');
    }
  });

  await step('a region without a ruled grid is refused, then another region of the same draft is read', async () => {
    await pattern(page, facts.users.ana);
    const box = await charts(page);
    await box.getByText('No chart drafts yet.').waitFor();
    await submit(page).click();
    await drag(page, [360, 200, 560, 340]);   // blank paper beside the chart
    await submit(page).click();
    const row = dialog(page).locator('.chart-drafts li').first();
    await poll(async () => (await row.getAttribute('data-status')) === 'failed', 'the empty region is refused', 60);
    await row.getByText("We couldn't find a ruled grid here. Try framing the chart a little more closely.").waitFor();
    facts.draft = database('SELECT id FROM chart_drafts WHERE recipe_id=?', facts.recipe)[0][0];
    await row.getByRole('button', { name: 'Choose another region' }).click();
    await drag(page, facts.meta.region);
    const corners = dialog(page).locator('.chart-numbers').first().locator('input');
    const drawn = await Promise.all([0, 1, 2, 3].map(async at => Number(await corners.nth(at).inputValue())));
    drawn.forEach((value, at) => assert(Math.abs(value - facts.meta.region[at]) < 3, `corner ${at}: ${value} for ${facts.meta.region[at]}`));
    // The legend: a box drawn roughly, then its corners typed exactly.
    const legend = facts.meta.legend_region;
    await dialog(page).getByLabel('Its legend (optional)').check();
    await drag(page, [legend[0] + 2, legend[1] + 2, legend[2] - 2, legend[3] - 2]);
    const typed = dialog(page).locator('.chart-numbers').nth(1).locator('input');
    for (const [at, value] of legend.entries()) await typed.nth(at).fill(String(value));
    await shot(page, 'region');
    await submit(page).click();
    await poll(async () => (await row.getAttribute('data-status')) === 'open', 'the draft is read', 60);
    assert.deepEqual(database('SELECT COUNT(*) FROM chart_drafts WHERE recipe_id=?', facts.recipe)[0], [1], 'the same draft');
    const seen = await api(page, 'GET', `/api/chart-drafts/${facts.draft}`);
    assert.deepEqual(seen.selection.legend_region, legend.map(value => Math.round(value * 100) / 100));
    assert.equal(seen.selection.kind, 'auto');
    facts.read = seen.version;
  });

  await step('reviewed beside the source: grid, flat, knitting without stitch terms, the legend words, every row', async () => {
    await dialog(page).locator('.chart-drafts li').first().getByRole('button', { name: 'Open draft', exact:true }).click();
    const review = dialog(page);
    await review.locator('.chart-cells').waitFor();
    await review.getByText('Shape your chart beside the original.', {exact:false}).waitFor();
    assert(await review.getByRole('button', { name: 'Use this chart…' }).isDisabled(), 'nothing is approvable before a decision');
    await review.locator('[data-confirm-grid]').click();
    await review.locator('.chart-settings input[name=chart-construction]').first().check();
    await review.locator('.chart-settings select').nth(0).selectOption('knitting');
    await review.locator('.chart-settings select').nth(1).selectOption('not_applicable');
    const { document } = await api(page, 'GET', `/api/chart-drafts/${facts.draft}/document`);
    const checks=review.locator('[data-chart-review-checks]');
    const blocking=document.diagnostics.filter(item=>item.severity==='blocking');
    assert(blocking.length>5,'the existing fixture exercises the long list');
    assert.equal(await checks.getAttribute('open'),null,'checks do not crowd out the chart');
    assert.equal(await checks.locator('.native-problems > li').count(),blocking.length,'all checks remain available');
    await checks.locator('summary').click();await checks.locator('.native-problems').waitFor();
    await checks.locator('summary').click();
    const near = rgb => Object.values(facts.palette).map(([name, colour]) => [name, colour.reduce((sum, v, i) => sum + (v - rgb[i]) ** 2, 0)]).sort((a, b) => a[1] - b[1])[0][0];
    for (const item of document.detection.observed) {
      const entry = review.locator(`.chart-bindings li[data-observed="${item.id}"]`);
      await entry.locator('select').first().selectOption('colour');
      const name = near(item.rgb);
      const words = entry.locator('select').nth(1);
      const value = await words.evaluate((select, wanted) => [...select.options].find(option => option.text.includes(wanted))?.value, name);
      assert(value, `legend words for ${name}`);
      await words.selectOption(value);
    }
    // A key left blank is refused before anything is sent, and saving waits for it.
    const firstKey = review.locator('.chart-bindings li').first().locator('.chart-inline input').first();
    assert.equal(await firstKey.inputValue(), 'A', 'colours start with letters as their keys');
    await firstKey.fill('');
    assert(await submit(page).isDisabled(), 'no save with a blank key');
    await review.getByText('Choose a symbol for each legend entry so you can find it in the chart.').waitFor();
    await firstKey.fill('A');
    await review.locator('.chart-cells').focus();
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('ArrowDown');
    assert.match(await review.locator('.chart-said').innerText(), /^Row 2, column 2: /);
    await review.getByRole('button', { name: 'Use this direction for all rows' }).click();
    await review.locator('[aria-labelledby="chart-rows"] summary').click();
    await review.getByLabel('Printed row number', { exact: true }).first().fill('20');
    await review.locator('.chart-settings').getByLabel(/^Sizes/).fill('S, M');
    await review.locator('.chart-settings').getByLabel(/^Sizes/).blur();
    await review.locator('.chart-repeat-form').getByLabel(/^Times/).fill('2, ?');
    await review.getByRole('button', { name: 'Add repeat', exact: true }).click();
    await review.getByText('across: columns 1–8, rows 1–6, S: 2, M: unknown times', { exact: true }).waitFor();
    const counts = review.locator('[data-chart-stated-counts]');
    await counts.getByLabel('Stitches', { exact: true }).fill('12');
    assert(await counts.getByRole('button', { name: 'Add this count' }).isDisabled(), 'a stated count needs source words');
    await counts.locator('select').last().selectOption({ index: 1 });
    await counts.getByRole('button', { name: 'Add this count' }).click();
    await counts.getByRole('button', { name: 'Remove', exact: true }).click(); // no stated count is claimed by this colourwork fixture
    await shot(page, 'review');
    await submit(page).click();
    await review.getByText('Draft '+(facts.read+1),{exact:true}).waitFor();
    assert((await api(page,'GET','/api/chart-drafts/'+facts.draft+'/document')).document.summary.approvable);
    await measured(page, 'desktop review');
  });

  await step('approved into a new version bound to what was compared; the project stays where it was', async () => {
    const review = dialog(page);
    await review.getByRole('button', { name: 'Use this chart…' }).click();
    assert(await submit(page).isDisabled(), 'approval waits for the comparison');
    const answer=await api(page,'GET','/api/chart-drafts/'+facts.draft+'/document');
    const advisory=answer.document.diagnostics.filter(item=>item.severity==='advisory');
    if(advisory.length){
      const notes=dialog(page).locator('[data-chart-final-notes]');
      assert.equal(await notes.getAttribute('open'),null);
      assert.equal(await notes.locator('.native-problems > li').count(),advisory.length);
    }
    await dialog(page).getByLabel("I've checked this chart against the original").check();
    await submit(page).click();
    await dialog(page).getByText(/^Saved as version 2 of this pattern\./).waitFor();
    const [row] = database('SELECT r.id, r.number, c.chart_sha256, c.source_number FROM pattern_revisions r JOIN pattern_revision_chart c ON c.revision_id=r.id WHERE r.recipe_id=?', facts.recipe);
    facts.approved = { id: row[0], number: row[1], sha: row[2] };
    assert.deepEqual([row[1], row[3]], [2, 1]);
    assert.equal(database('SELECT revision_id FROM project_sessions WHERE id=?', facts.project)[0][0], facts.pinned);
    for (const who of [other, admin]) await refused(who, 'GET', `/api/recipes/${facts.recipe}/revisions/${facts.approved.id}/charts`, 404);
    await page.keyboard.press('Escape');
  });

  await step('History reads the approved chart and downloads exactly what was approved', async () => {
    await pattern(page, facts.users.ana);
    const view = await history(page);
    await view.locator('[data-open-chart]').first().click();
    await view.locator('.chart-cells').waitFor();
    await view.locator('.chart-rows li').nth(5).waitFor();
    await view.locator('[data-chart-repeat-summary]').getByText(/S: 2, M: unknown/).waitFor();
    assert.match(await view.locator('.chart-rows li').first().innerText(), /Row 20/);
    const [download] = await Promise.all([page.waitForEvent('download'), view.getByRole('button', { name: 'Download chart' }).click()]);
    const data = fs.readFileSync(await download.path());
    assert.equal(sha(data), facts.approved.sha);
    assert.match(download.suggestedFilename(), / - v2 chart 1\.stitch-chart\.json$/);
    assert(!data.toString('utf8').includes(facts.recipe) && !data.toString('utf8').includes(facts.users.ana), 'no private id in the portable file');
    await shot(page, 'history');
    await measured(page, 'desktop history');
  });

  await step('six languages on a phone, light and dark, and 320 pixels wide', async () => {
    for (const [index, language] of LANGUAGES.entries()) {
      const colour = index % 2 ? 'dark' : 'light';
      const phone = await open(browser, ana, index === LANGUAGES.length - 1 ? 'narrow' : 'phone', colour);
      await looks(phone, language, colour);
      await pattern(phone, facts.users.ana);
      await charts(phone);
      await dialog(phone).locator('.chart-drafts li[data-status=approved]').waitFor();
      await measured(phone, `${language} drafts`);
      await dialog(phone).locator('.chart-drafts li .extract-actions button').first().click();
      await dialog(phone).locator('.chart-cells').waitFor();
      await dialog(phone).locator('[data-approved]').waitFor();
      await measured(phone, `${language} review`);
      if (index < 2) await shot(phone, `${language}-${colour}`);
      await looks(phone, 'en');
      await phone.context().close();
    }
  });

  await step('a body held across an account switch is never shown to the next person', async () => {
    const page = await open(browser, ana);
    await pattern(page, facts.users.ana);
    await charts(page);
    let release;
    const held = new Promise(resolve => { release = resolve; });
    const asked = entry => entry.method === 'GET' && entry.url.startsWith(`/api/chart-drafts/${facts.draft}/document`);
    proxy.rules.push({ match: asked, times: 1, hold: held });
    await dialog(page).locator('.chart-drafts li .extract-actions button').first().click();
    await poll(() => proxy.log.some(asked), 'the document was asked for');
    await page.context().clearCookies();
    await page.goto(base);
    await signIn(page, ben);
    heard.get(page).splice(0);
    release();
    await sleep(800);
    await nothingOf(page, facts.secrets, 'Ben after Ana');
    await refused(page, 'GET', `/api/chart-drafts/${facts.draft}`, 404, 'chart_draft_not_found');
    await page.context().close();
  });

  await step('nothing else changed: no stock, text, pattern, project or counter row', async () => {
    assert.equal(unrelated(), facts.unrelated);
  });
  await page.context().close();
}

// ── After the container was recreated, and again after a restore ───────────

async function same(page) {
  await step('the draft and the approved chart are as they were, and nothing runs by itself', async () => {
    const seen = await api(page, 'GET', `/api/chart-drafts/${facts.draft}`);
    assert.deepEqual([seen.status, seen.version, seen.blocking, seen.approved_revision_id], ['approved', facts.read + 1, 0, facts.approved.id]);
    const listed = await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions/${facts.approved.id}/charts`);
    assert.deepEqual(listed.items.map(item => [item.position, item.sha256]), [[0, facts.approved.sha]]);
    assert.deepEqual(database("SELECT COUNT(*) FROM chart_drafts WHERE status IN ('queued','running')")[0], [0]);
  });
}

async function after(browser) {
  const page = await open(browser, ana), admin = await open(browser, owner);
  await same(page);
  await step('a backup with the draft, its versions and the approved chart', async () => {
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const newest = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > known && runs[0].status === 'succeeded' && runs[0]; }, 'the backup', 90);
    const file = await admin.request.get(`${target}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'charts-backup.zip'), await file.body());
  });
}

async function restored(browser) {
  const page = await open(browser, ana, 'phone');
  await same(page);
  await step('the restored library shows the approved chart from History on a phone', async () => {
    await pattern(page, await myId(page));
    const view = await history(page);
    await view.locator('[data-open-chart]').first().click();
    await view.locator('.chart-cells').waitFor();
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
