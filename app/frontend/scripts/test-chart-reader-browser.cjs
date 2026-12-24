// Pinned chart reading, preserving old work and offline places. Invented PDFs/accounts only.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { measure } = require('./measure-page.cjs');
const { place } = require('./places.cjs');
const [phase, target, , output, container] = process.argv.slice(2);
const factsFile = path.join(output, 'facts.json'), profile = path.join(output, 'profile');
const facts = phase === 'earlier' ? { secrets: ['Invented chart cardigan', 'Chart work', 'Private source words'] } : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const owner = { username: 'chart-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' }, ben = { username: 'ben', password: 'disposable-ben-password' };
const steps = [], errors = [], pages = new Set(), proxy = startProxy(target); let base;
const id = () => crypto.randomUUID(), sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const db = (sql, ...values) => query(container, sql, ...values);
async function step(name, work) {
  const start = Date.now(); let timer;
  console.error(`step: ${name}`);
  try { await Promise.race([work(), new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(name + ' exceeded 2 min')), 120000); })]); }
  finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - start });
}
async function poll(check, why, seconds = 25) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) { if (await check()) return; }
  throw new Error(`Timed out: ${why}`);
}
function watch(page) { pages.add(page); page.setDefaultTimeout(12000); page.on('pageerror', error => errors.push(error.message)); }
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click(); await page.locator('.app-shell').waitFor();
}
async function open(browser, who, viewport = { width: 1280, height: 860 }) {
  const context = await browser.newContext({ viewport, acceptDownloads: true, reducedMotion: 'reduce' });
  const page = await context.newPage(); watch(page); await page.goto(base); if (who) await signIn(page, who); return page;
}
async function api(page, method, url, data) {
  const response = await page.request.fetch(target + url, { method, data, headers: await token(page.context()) });
  assert(response.ok(), `${url}: ${await response.text()}`); return response.json();
}
async function project(page, reload = true) {
  // ST-164: signing in and a new tab open the start page; only a reload in the same tab returns to the place the app
  // itself marked there (projects/placed.ts). So the project is opened as a person opens it, then reloaded as before.
  const title = page.locator('.workbench-title h1', { hasText: 'Chart work' });
  if (!(await title.isVisible())) {
    await place(page, 'projects');
    await page.locator('.projects-page .project-card', { hasText: 'Chart work' }).click();
    await title.waitFor();
  }
  if (reload) await page.reload();
  await title.waitFor();
}
async function keep(page) {
  await page.locator('.offline-control:not([data-keep="unknown"])').click();
  const box = page.getByRole('dialog', { name: 'Keep offline' }); await box.waitFor();
  const button = box.getByRole('button', { name: /^(Keep offline|Download again)$/ });
  if (await button.count()) await button.click();
  await page.locator('.offline-control[data-keep="ready"]').waitFor({ timeout: 40000 });
  await box.getByRole('button', { name: 'Close', exact: true }).last().click();
}
const shell = async () => (await (await fetch(target + '/sw.js')).text()).match(/"version":\s*"([0-9a-f]+)"/)?.[1];
const counter = page => page.locator('.workbench-counters [data-counter="row"]');
const events = () => db('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', facts.project)[0][0];
const stored = () => JSON.parse(db('SELECT chart FROM project_positions WHERE project_id=?', facts.project)[0][0] || 'null');
const box = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
async function launch() {
  const context = await chromium.launchPersistentContext(profile, { viewport: { width: 1280, height: 860 }, reducedMotion: 'reduce' });
  context.on('page', watch); context.pages().forEach(watch); return context;
}
async function earlier(browser) {
  const admin = await open(browser);
  await setUp(admin, owner); await admin.locator('.login-btn').click(); await admin.locator('.app-shell').waitFor();
  for (const who of [ana, ben]) await addMember(admin, target, who);
  const page = await open(browser, ana);
  await step('a real approved chart and project on the preceding image', async () => {
    const source = fs.readFileSync(path.join(__dirname, '../../backend/tests/chart_fixtures.py'), 'utf8');
    const drawn = JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-'], { input: source + '\nimport json,base64\ndata,meta=colourwork(GRID_A,PALETTE_A,24,120,200)\nprint(json.dumps({"pdf":base64.b64encode(data).decode(),"meta":meta,"palette":PALETTE_A}))', encoding: 'utf8' }));
    const response = await page.request.post(target + '/api/recipes', { headers: await token(page.context()), multipart: {
      title: facts.secrets[0], files: { name: 'invented.pdf', mimeType: 'application/pdf', buffer: Buffer.from(drawn.pdf, 'base64') } } });
    assert(response.ok(), await response.text()); facts.recipe = (await response.json()).id;
    const revision = (await api(page, 'POST', `/api/recipes/${facts.recipe}/revisions`)).id;
    const file = (await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions/${revision}/chart-sources`)).items.find(file => file.role === 'pdf');
    const draft = await api(page, 'POST', `/api/recipes/${facts.recipe}/chart-drafts`, { operation_id: id(), revision_id: revision, asset_id: file.id,
      selection: { page: 1, region: drawn.meta.region, legend_region: drawn.meta.legend_region, kind: 'auto' } });
    await poll(async () => (await api(page, 'GET', `/api/chart-drafts/${draft.id}`)).status === 'open', 'chart extraction');
    const read = await api(page, 'GET', `/api/chart-drafts/${draft.id}/document`);
    const helper = fs.readFileSync(path.join(__dirname, '../../backend/tests/chart_review.py'), 'utf8');
    const review = JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-c', helper + '\nimport json,sys\ninputs=json.load(sys.stdin)\nprint(json.dumps(complete(inputs["found"],inputs["palette"])))'], { input: JSON.stringify({ found: read.document.detection, palette: drawn.palette }), encoding: 'utf8' }));
    // Source palette names are taken from the actual invented fixture, not guessed by the app.
    assert(review.legend.every(entry => entry.label !== null), 'every colour bound to its actual printed legend');
    // Echo the server's detection identity; a JS JSON round trip need not retain 1.0 versus 1.
    review.grid = read.document.diagnostics.find(item => item.code === 'grid_unconfirmed').ref;
    review.sizes = { set: ['S', 'M'], applies: 'all' };
    review.repeats = [{ id: 'r1', axis: 'vertical', columns: [1, 8], rows: [1, 6], times: { per_size: [2, 3] }, order: 1, within: null, text: null }];
    const saved = await api(page, 'POST', `/api/chart-drafts/${draft.id}/save`, { operation_id: id(), base_version: read.version, base_sha256: read.document_sha256, review });
    assert.equal(saved.blocking, 0, JSON.stringify((await api(page, 'GET', `/api/chart-drafts/${draft.id}/document`)).document.diagnostics));
    const approved = await api(page, 'POST', `/api/chart-drafts/${draft.id}/approve`, { operation_id: id(), version: saved.version, document_sha256: saved.document_sha256,
      source_revision_id: revision, file_sha256: read.draft.file_sha256, source_reviewed: true });
    facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.recipe, revision_id: approved.revision.id, name: 'Chart work', creation_key: id() })).id;
    facts.chart = (await api(page, 'GET', `/api/recipes/${facts.recipe}/revisions/${approved.revision.id}/charts`)).items[0];
  });
  await page.context().close();
  await step('the older browser keeps unsent counts, a note and a running timer', async () => {
    facts.shell = await shell(); const context = await launch(), own = context.pages()[0] ?? await context.newPage();
    await own.goto(base); await signIn(own, ana); await project(own); await keep(own);
    proxy.up = false; await context.setOffline(true);
    for (let i = 0; i < 2; i++) await counter(own).getByRole('button', { name: /add one/ }).click();
    await own.locator('.notes-panel textarea').fill('Private source words'); await own.locator('.notes-panel textarea').blur();
    await own.locator('.timer-panel').getByRole('button', { name: 'Start', exact: true }).click();
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    await own.locator('[data-step-add]').click(); await box(own).locator('[data-step-field="body"]').fill('Step from the older app');
    await box(own).locator('footer button[type="submit"]').click();
    await own.getByRole('button', { name: 'Add a part', exact: true }).focus();
    await own.keyboard.press('Enter'); await own.keyboard.type('Old cuff'); await own.keyboard.press('Enter');
    await own.locator('[data-part="Old cuff"]').waitFor(); await own.keyboard.press('Escape');
    await own.locator('.save-state[data-save="device"]').waitFor();
    assert.equal(events(), 0); await context.close(); proxy.up = true;
  });
}
async function before(browser) {
  const hold = { match: entry => entry.url.startsWith('/api/') && entry.method !== 'GET', times: 1e6, status: 503 }; proxy.rules.push(hold);
  const context = await launch(), own = context.pages()[0] ?? await context.newPage();
  await own.goto(base); await project(own); const older = await context.newPage(); await older.goto(base); await project(older);
  await step('preserving IndexedDB upgrade: old windows stop and queued counts arrive once', async () => {
    if (facts.shell !== await shell()) {
      await own.evaluate(() => { window.beforeChartUpdate = true; });
      await own.evaluate(async () => (await navigator.serviceWorker.ready).update());
      await own.locator('.notice-bar p', { hasText: 'new version' }).getByRole('button', { name: 'Update now' }).click();
      await own.waitForFunction(() => !window.beforeChartUpdate); await project(own);
      await counter(older).getByRole('button', { name: /add one/ }).click();
      await older.locator('.save-state[data-save="unstored"]', { hasText: 'updated in another window' }).waitFor();
    }
    await older.close(); hold.times = 0;
    await own.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await poll(() => events() === 2, 'old counts once');
    await poll(async () => (await api(own, 'GET', `/api/projects/${facts.project}`)).notes.body === 'Private source words', 'old note');
    await own.locator('.timer-panel[data-timer="running"]').waitFor();
    await poll(async () => { const records = (await api(own, 'GET', `/api/projects/${facts.project}`)).records;
      return records.cues.some(item => item.body === 'Step from the older app') && records.parts.some(item => item.name === 'Old cuff'); }, 'old steps and parts');
  });
  await step('chart row, cell, repeat and size navigation does not count', async () => {
    await own.locator('[data-project-chart="0"]').click();
    await own.locator('[data-chart-reader][data-chart-where="0:6:8"]').waitFor();
    await own.getByRole('button', { name: 'Next cell', exact: true }).click();
    await own.locator('[data-chart-reader][data-chart-where="0:6:7"]').waitFor();
    await own.getByRole('button', { name: 'Next repeat turn', exact: true }).click();
    await poll(() => stored()?.repeats[0].turn === 1, 'repeat turn stored');
    await own.locator('[data-chart-reader] select').selectOption('1');
    await poll(() => stored()?.size === 1 && stored()?.repeats[0].turn === 1, 'new size keeps a valid repeat turn');
    await own.getByRole('button', { name: 'Next repeat turn', exact: true }).click();
    await own.locator('[data-chart-reader] select').selectOption('0');
    await own.locator('[data-chart-size-question]').waitFor();
    await own.locator('[data-chart-size-question]').getByRole('button', { name: 'Cancel', exact: true }).click();
    assert.equal(stored()?.size, 1);
    await own.locator('[data-chart-reader] select').selectOption('0');
    await own.locator('[data-chart-size-question]').getByRole('button', { name: /from the start|from start|Start/ }).click();
    await poll(() => stored()?.size === 0 && stored()?.repeats[0].turn === 0, 'explicit restart in another size');
    await own.locator('.chart-cells').focus(); await own.keyboard.press('+');
    assert.equal(events(), 2, 'chart zoom is not a counting key');
  });
  await step('a chart bookmark and working step return to this exact place', async () => {
    await own.locator('[data-bookmark-add]').click();
    await box(own).locator('[data-step-field="label"]').fill('Chart bookmark'); await box(own).locator('footer button[type="submit"]').click();
    await poll(() => db('SELECT COUNT(*) FROM project_bookmarks WHERE project_id=?', facts.project)[0][0] === 1, 'bookmark');
    await own.locator('[data-step-add]').click(); await box(own).locator('[data-step-field="body"]').fill('Check the colour');
    await box(own).locator('[data-step-place-here]').check(); await box(own).locator('footer button[type="submit"]').click();
    await poll(() => db('SELECT COUNT(*) FROM project_cues WHERE project_id=?', facts.project)[0][0] === 2, 'working step plus the older queued step');
    await own.locator('.steps-item-main', { hasText: 'Chart bookmark' }).click();
    await own.locator('[data-chart-reader]').waitFor();
    assert.equal(JSON.parse(db('SELECT chart FROM project_bookmarks WHERE project_id=?', facts.project)[0][0]).document, facts.chart.sha256);
  });
  await step('offline reload keeps the chart, its source and the unsent place', async () => {
    await keep(own); proxy.up = false; await context.setOffline(true);
    await own.getByRole('button', { name: 'Next cell', exact: true }).click();
    const where = await own.locator('[data-chart-reader]').getAttribute('data-chart-where');
    await own.locator('.save-state[data-save="device"]').waitFor(); await own.reload();
    await own.locator(`[data-chart-reader][data-chart-where="${where}"]`).waitFor();
    await own.locator('[data-chart-reader] details').filter({ has: own.locator('[data-chart-source-file]') }).locator('summary').click();
    await poll(() => own.locator('.chart-crop').evaluate(img => img.complete && img.naturalWidth > 0), 'offline source crop');
    proxy.up = true; await context.setOffline(false); await own.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await poll(() => stored() && `${stored().size}:${stored().row}:${stored().column}` === where, 'offline place arrives');
    facts.place = stored(); assert.equal(events(), 2);
  });
  await context.close();
  await step('six languages, phone layout, pinned file access and an account switch', async () => {
    for (const [at, language] of ['en', 'de', 'fr', 'es', 'hu', 'no'].entries()) {
      const page = await open(browser, ana, { width: at === 5 ? 320 : 390, height: 844 });
      await api(page, 'PUT', '/api/auth/settings', { language, theme: at % 2 ? 'dark' : 'light', currency: 'EUR', colour_theme: 'studio' });
      await project(page); await page.locator('[data-chart-reader]').waitFor();
      const report = await page.evaluate(measure, { phone: true });
      const issues = Object.entries(report).filter(([kind]) => kind !== 'onPicture').flatMap(([, entries]) => entries);
      assert.deepEqual(issues, [], JSON.stringify(report));
      assert(!/projectChart[A-Z]/.test(await page.locator('body').innerText()), 'no missing text');
      await page.screenshot({ path: path.join(output, `chart-reader-${language}.png`) });
      await page.context().close();
    }
    let release;
    const content = new Promise(resolve => { release = resolve; });
    const address = `/api/projects/${facts.project}/assets/chart-${facts.chart.sha256}`;
    const delayed = { match: entry => entry.method === 'GET' && entry.url === address, times: 10, content };
    proxy.rules.push(delayed);
    const late = await open(browser, ana); await project(late);
    await poll(() => proxy.log.some(entry => entry.url === address && entry.begun), 'a chart body is still arriving');
    await late.context().clearCookies(); await late.goto(base); await signIn(late, ben);
    delayed.times = 0; release(); await sleep(800);
    assert.equal(await late.locator('[data-chart-reader]').count(), 0, 'no late chart for Ben');
    assert(!(await late.locator('body').innerText()).includes(facts.secrets[0]));
    await late.context().close();
    const page = await open(browser, ben);
    const bad = await page.request.get(target + `/api/projects/${facts.project}/assets/chart-${facts.chart.sha256}`, { headers: await token(page.context()) });
    assert.equal(bad.status(), 404); assert(!(await page.locator('body').innerText()).includes(facts.secrets[0]));
    await page.context().close();
  });
}
async function after(browser) {
  const page = await open(browser, ana); assert.deepEqual(stored(), facts.place);
  await project(page); await page.locator('[data-chart-reader]').waitFor();
  const admin = await open(browser, owner); const before = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
  await api(admin, 'POST', '/api/admin/backups', {}); let run;
  await poll(async () => { const runs = (await api(admin, 'GET', '/api/admin/backups')).runs; run = runs[0]; return runs.length > before && run.status === 'succeeded'; }, 'backup', 90);
  const download = await admin.request.get(target + `/api/admin/backups/${run.id}/download`, { headers: await token(admin.context()) });
  assert.equal(download.status(), 200); fs.writeFileSync(path.join(output, 'chart-reader-backup.zip'), await download.body());
}
async function restored(browser) {
  const page = await open(browser, ana, { width: 390, height: 844 }); await project(page);
  await page.locator('[data-chart-reader]').waitFor(); assert.deepEqual(stored(), facts.place); assert.equal(events(), 2);
}
(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => proxy.server.listen(phase === 'earlier' ? 0 : facts.port, '127.0.0.1', resolve));
  facts.port = proxy.server.address().port; base = `http://127.0.0.1:${facts.port}`;
  const browser = await chromium.launch();
  try { await { earlier, before, after, restored }[phase](browser); fs.writeFileSync(factsFile, JSON.stringify(facts)); assert.deepEqual(errors, []); console.log(JSON.stringify({ phase, steps })); }
  catch (error) {
    for (const [at, page] of [...pages].filter(page => !page.isClosed()).entries()) {
      await page.screenshot({ path: path.join(output, `failure-${phase}-${at}.png`) }).catch(() => undefined);
      const shown = await page.locator('body').innerText().catch(() => ''); fs.writeFileSync(path.join(output, `failure-${phase}-${at}.txt`), shown);
    }
    throw error;
  }
  finally { await Promise.allSettled([...new Set([...pages].map(page => page.context()))].map(context => context.close())); await browser.close(); proxy.server.closeAllConnections(); proxy.server.close(); }
})().catch(error => { console.error(error); process.exit(1); });
