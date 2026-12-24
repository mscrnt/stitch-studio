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
  const me = (await api(page, 'GET', '/api/auth/me')).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`,
    JSON.stringify({ activeView: 'projects', projectId: facts.project, updatedAt: Date.now() })]);
  if (reload) await page.reload();
  await page.locator('.workbench-title h1', { hasText: facts.project === facts.copyProject ? 'Independent chart copy' : 'Chart work' }).waitFor();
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
  facts.revision = (await api(page, 'GET', `/api/projects/${facts.project}`)).revision.id;
  await api(page, 'PUT', '/api/sharing/name', { name: 'ana' });
  const other = await open(browser, ben); await api(other, 'PUT', '/api/sharing/name', { name: 'ben' });
  const body = { kind: 'pattern', id: facts.recipe, recipient: 'ben', basis: 'own_work', rights: { copy: true, derive: true, republish: true } };
  const looked = await api(page, 'POST', '/api/sharing/preview', body);
  facts.share = (await api(page, 'POST', '/api/shares', { ...body, operation_id: id(), expect: looked.expect })).share.id;
  await page.context().close(); await other.context().close();
}
async function show(page, view) {
  const me = (await api(page, 'GET', '/api/auth/me')).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, updatedAt: Date.now() })]);
  await page.reload(); await page.locator('.app-shell').waitFor();
}
const submit = page => box(page).locator('footer button[type=submit]').click();
async function readPassed(page) {
  await page.locator('[data-passed-chart-open]').click(); await page.locator('[data-chart-reader]').waitFor();
  assert(!((await page.locator('[data-chart-reader]').innerText()).includes('PRIVATE')));
}
/** ee596c2: the optional sharing details (rights, the written pattern, the charts) are under "More options", opened as a
 * person opens them; a dialog that already shows them is left as it is. */
async function moreOptions(dialog) {
  const options = dialog.locator('[data-share-options]');
  if (!(await options.evaluate(details => details.open))) await options.locator(':scope > summary').click();
}
async function before(browser) {
  const page = await open(browser, ana), other = await open(browser, ben);
  await step('deliberate chart choice, exact native preview, original-file consent and share replacement', async () => {
    await show(page, 'shared'); await page.locator('[data-tab=by]').click();
    await page.locator(`[data-made="${facts.share}"] [data-change]`).click();
    const dialog=box(page); await moreOptions(dialog); await dialog.locator('[data-chart-pick]').first().waitFor();
    assert.equal(await dialog.locator('[data-chart-pick]:checked').count(),0);
    await dialog.locator('[data-chart-pick]').first().check(); await dialog.locator('[data-chart-source-warning]').waitFor();
    await submit(page); await readPassed(page);
    assert(await dialog.locator('footer button[type=submit]').isDisabled(), 'the source-file choice must be confirmed');
    await dialog.locator('[data-chart-source-confirm]').check(); await submit(page); await dialog.locator('[data-shared]').waitFor(); await submit(page);
    facts.share=(await api(page,'GET','/api/shares')).shares.find(row=>row.state==='active').id;
  });
  await step('a recipient reads and copies the native chart without counting', async()=> {
    await show(other,'shared'); await other.locator(`[data-share="${facts.share}"]`).click(); await readPassed(other);
    const before=db('SELECT COUNT(*) FROM project_counter_events')[0][0];
    for(let n=0;n<3;n++) await other.getByRole('button',{name:'Next cell',exact:true}).click();
    assert.equal(db('SELECT COUNT(*) FROM project_counter_events')[0][0],before);
    await submit(other); await box(other).locator('[data-copied-native]').waitFor();
    facts.copy=(await api(other,'GET',`/api/shared/${facts.share}`)).copy;
    const version=(await api(other,'GET',`/api/recipes/${facts.copy}/revisions`)).revisions.find(row=>row.charts);
    facts.copyRevision=version.id;
    facts.copyProject=(await api(other,'POST','/api/projects',{recipe_id:facts.copy,revision_id:version.id,creation_key:id(),name:'Independent chart copy'})).id;
    facts.copyChart=(await api(other,'GET',`/api/projects/${facts.copyProject}`)).revision.charts[0];
  });
  await step('six languages at desktop and phone widths, native chart controls and no horizontal page overflow',async()=> {
    for(const language of ['en','no','de','fr','es','hu']) {
      await api(other,'PUT','/api/auth/settings',{language,theme:language==='en'?'light':'dark',currency:'EUR',colour_theme:'studio'});
      for(const width of [1280,390,320]) {
        await other.setViewportSize({width,height:860}); await other.reload(); await other.locator('.app-shell').waitFor();
        await other.locator(`[data-share="${facts.share}"]`).click(); await readPassed(other);
        const size=await other.evaluate(()=>({body:document.body.scrollWidth,view:innerWidth})); assert(size.body<=size.view+1,JSON.stringify({language,width,...size}));
        await box(other).locator('header button').first().click();
      }
    }
  });
  await step('ending checks before 304 while the independent copy stays readable',async()=> {
    await api(other,'PUT','/api/auth/settings',{language:'en',theme:'light',currency:'EUR',colour_theme:'studio'});
    await other.setViewportSize({width:1280,height:860});
    const url=`/api/shared/${facts.share}/charts/0`; const response=await other.request.get(target+url); assert.equal(response.status(),200);
    const tag=response.headers().etag; await api(page,'POST',`/api/shares/${facts.share}/end`);
    assert.equal((await other.request.get(target+url,{headers:{'If-None-Match':tag}})).status(),404);
    facts.placeProject=facts.project; facts.project=facts.copyProject;
    const chartPath=`/api/projects/${facts.copyProject}/assets/${encodeURIComponent(facts.copyChart.file.id)}`;
    let releaseChart;
    const chartHeld=new Promise(resolve=>{releaseChart=resolve;});
    const chartRequested=other.waitForRequest(request=>new URL(request.url()).pathname===chartPath);
    await other.route('**'+chartPath,async route=>{await chartHeld;await route.continue();});
    try {
      await project(other); await chartRequested;
      assert(await other.locator('[data-project-chart="0"]').isDisabled(),'wait for the chart before choosing its saved place');
    } finally {releaseChart();}
    await other.locator('[data-project-chart="0"]').click(); await other.locator('[data-chart-reader]').waitFor();
    await other.unroute('**'+chartPath);
    await poll(async()=>Boolean(db('SELECT chart FROM project_positions WHERE project_id=?',facts.copyProject)[0][0]),'saved native chart choice');
    await keep(other); await other.setViewportSize({width:390,height:844}); await other.context().setOffline(true); await other.reload(); await other.locator('[data-chart-reader]').waitFor();
    await other.context().setOffline(false); facts.project=facts.placeProject;
  });
}
async function same(browser) {
  const page=await open(browser,ben); const detail=await api(page,'GET',`/api/projects/${facts.copyProject}`);
  assert.equal(detail.revision.charts[0].schema,'stitch-chart-transfer'); assert.equal(detail.revision.charts[0].sha256,facts.copyChart.sha256);
  facts.placeProject=facts.project; facts.project=facts.copyProject; await project(page); await page.locator('[data-chart-reader]').waitFor(); facts.project=facts.placeProject;
  return page;
}
async function after(browser) {
  await step('recreated container retains the independent chart and its source',async()=>{await same(browser);});
  const admin=await open(browser,owner); const count=(await api(admin,'GET','/api/admin/backups')).runs.length;
  await api(admin,'POST','/api/admin/backups',{}); let run;
  await poll(async()=>{const runs=(await api(admin,'GET','/api/admin/backups')).runs;run=runs[0];return runs.length>count&&run.status==='succeeded';},'backup',90);
  const download=await admin.request.get(target+`/api/admin/backups/${run.id}/download`);assert.equal(download.status(),200);
  fs.writeFileSync(path.join(output,'chart-transfer-backup.zip'),await download.body());
}
async function restored(browser) {await step('managed restore retains the chart transfer and exact source files',async()=>{await same(browser);});}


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
