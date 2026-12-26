// ST-169: a member's own Ravelry library PDFs in My Library. Connected to Ravelry, a member finds Ravelry library PDFs
// among the collections, with each pattern's cover and files. Importing needs a permission of its own (PDF downloads),
// asked for on Ravelry's page with the library-pdf scope and nothing more; back in Connections it says so. A PDF the
// member chooses is imported, waits in the same review as any import, and once saved opens in the reader with its
// original. The same file again is already there. A slow download can be cancelled. Removing PDF downloads leaves the
// connection and the pattern. No answer the browser reads carries a token, the signed download address or its host.
// At 412 and 320 on a touch phone and on a desktop, through an HTTPS front, as Ravelry only returns to https.
//   node scripts/test-ravelry-library-browser.cjs <https front> <app's http address> <output dir>
//   JOURNEY_CONTAINER  the app's container, whose invented Ravelry (a test-only sitecustomize) the flags change
//   JOURNEY_KEY, JOURNEY_CERT  the front's self-signed certificate, made for this run
// The browser never reaches Ravelry: its authorization page is a route here. Every account and word is invented.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium, request: requests } = require('playwright');
const { setUp, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');

const [base, upstream, output] = process.argv.slice(2);
const container = process.env.JOURNEY_CONTAINER || '';
const admin = { username: 'library-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const CLIENT = { id: 'invented-client-id', secret: 'invented-client-secret-zz' };
const CALLBACK = `${base}/api/integrations/ravelry/callback`;
const PRIVATE = ['zz-never-crosses-zz', 'zz-access-', 'zz-refresh-', 'zz-signed-capability-zz', 'downloads.invented.test', 'signature=',
  CLIENT.secret, 'code_verifier', 'ravelry_download_url', 'thumbnail_url'];
const SIZES = { large: { width: 412, height: 915 }, narrow: { width: 320, height: 640 }, desktop: { width: 1280, height: 860 } };
const steps = [], problems = [], answers = [], authorizations = [];

async function step(name, work) {
  const started = Date.now();
  console.error(`step: ${name}`);
  let timer;
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started });
}
const ravelryLog = () => execFileSync('docker', ['exec', container, 'sh', '-c', 'cat /tmp/fake-ravelry/log 2>/dev/null || true']).toString();
const flag = (name, on) => execFileSync('docker', ['exec', container, 'sh', '-c', on ? `mkdir -p /tmp/fake-ravelry && touch /tmp/fake-ravelry/${name}` : `rm -f /tmp/fake-ravelry/${name}`]);
/** What the server kept of the member's Ravelry answers goes, so that the next import asks the invented Ravelry again. */
const forgetKept = () => execFileSync('docker', ['exec', '-u', '99:100', container, 'python', '-c',
  "import sqlite3; c = sqlite3.connect('/data/recipes.db', timeout=10); c.execute('DELETE FROM ravelry_member_cache'); c.commit(); c.close()"]);
/** An answer of the import's own status that says it is downloading: the server has it, whatever the page was told. */
const downloadingAnswer = page => page.waitForResponse(async response => /\/library\/imports\/lib-/.test(response.url()) && response.request().method() === 'GET'
  && response.status() === 200 && (await response.json()).status === 'downloading', { timeout: 30_000 });

/** The disposable HTTPS front: what a reverse proxy does, telling the app it was asked over https. */
function front() {
  const target = new URL(upstream);
  const server = https.createServer({ key: fs.readFileSync(process.env.JOURNEY_KEY), cert: fs.readFileSync(process.env.JOURNEY_CERT) }, (request, response) => {
    const onward = http.request({ hostname: target.hostname, port: target.port, path: request.url, method: request.method,
      headers: { ...request.headers, 'x-forwarded-proto': 'https', 'x-forwarded-for': '127.0.0.1' } }, answer => {
      response.writeHead(answer.statusCode, answer.headers);
      answer.pipe(response);
    });
    onward.on('error', () => { response.writeHead(502).end(); });
    request.pipe(onward);
  });
  return new Promise(resolve => { server.listen(Number(new URL(base).port), '127.0.0.1', () => resolve(server)); });
}

/** Ravelry's authorization page, invented. The ordinary connection asks offline_access, PDF downloads
 * offline_access library-pdf, and nothing else ever; an allowed PDF code ends in `.pdf-` for the invented token. */
async function ravelry(route) {
  const asked = new URL(route.request().url());
  const given = Object.fromEntries(asked.searchParams);
  authorizations.push(given);
  const pdf = given.scope === 'offline_access library-pdf';
  const fine = asked.pathname === '/oauth2/auth' && given.response_type === 'code' && given.client_id === CLIENT.id && given.redirect_uri === CALLBACK
    && (given.scope === 'offline_access' || pdf) && given.code_challenge_method === 'S256' && /^[\w-]{43}$/.test(given.code_challenge || '')
    && (given.state || '').length >= 32 && !('code_verifier' in given) && !('client_secret' in given);
  if (!fine) problems.push(`authorization asked wrongly: ${JSON.stringify(given)}`);
  const back = extra => `${CALLBACK}?${new URLSearchParams({ ...extra, state: given.state })}`;
  const allow = back({ code: `invented.${given.code_challenge}.${pdf ? 'pdf-' : ''}${crypto.randomBytes(6).toString('hex')}` });
  await route.fulfill({ status: 200, contentType: 'text/html', body: `<!doctype html><meta name=viewport content="width=device-width"><title>Invented Ravelry</title>
    <h1>Invented Ravelry</h1><p>${pdf ? 'Allow Stitch Studio to download PDFs from your library?' : 'Allow Stitch Studio to use your account?'}</p>
    <p><a id=allow href="${allow}">Allow</a> <a id=deny href="${back({ error: 'access_denied' })}">Deny</a></p>` });
}

async function addMember(page, who) {
  const made = await page.request.post(`${base}/api/admin/users`, { headers: await token(page.context()), data: { username: who.username } });
  assert.equal(made.status(), 200, await made.text());
  const { temporary_password } = await made.json();
  const own = await requests.newContext({ baseURL: base, ignoreHTTPSErrors: true });
  try {
    const entered = await own.post('/api/auth/login', { data: { username: who.username, password: temporary_password } });
    assert.equal(entered.status(), 200, await entered.text());
    const changed = await own.put('/api/auth/change-password', { headers: await token(own), data: { old_password: temporary_password, new_password: who.password } });
    assert.equal(changed.status(), 200, await changed.text());
    await own.post('/api/auth/logout', { headers: await token(own), data: {} });
  } finally { await own.dispose(); }
}

async function open(browser, size, who = ana) {
  const touch = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: touch, hasTouch: touch, reducedMotion: 'reduce', ignoreHTTPSErrors: true });
  await context.route('**/*', route => {
    const url = route.request().url();
    if (url.startsWith(base) || url.startsWith('data:') || url.startsWith('blob:')) return route.continue();
    if (url.startsWith('https://auth.ravelry.com/')) return ravelry(route);
    problems.push(`external request: ${url}`);
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('response', response => {
    const url = response.url();
    if (url.startsWith(`${base}/api/`) && /ravelry|import|recipes/.test(url) && !/\/covers\/|\/pdf-pages|\/originals\/|\/file/.test(url))
      answers.push(response.text().then(text => ({ url, status: response.status(), text, headers: response.headers() }), () => null));
  });
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
const shot = (page, name) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled', fullPage: true });
async function measured(page, label) {
  await page.waitForTimeout(200);
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 700 })).filter(([kind]) => kind !== 'onPicture')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert.ok(wide <= 0, `${label}: the page is ${wide}px wider than the screen`);
}
async function settings(page, section) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator(`.settings-mobile-row[data-settings-section="${section}"]`).click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator(`.settings-nav-btn[data-settings-section="${section}"]`).click();
  }
}
async function connections(page) {
  await settings(page, 'account');
  const panel = page.locator('[data-account-panel="connections"]');
  if (!await panel.count()) await page.locator('[data-account-part="connections"]:visible').click();
  await panel.waitFor();
  return page.locator('[data-ravelry-connection]');
}
/** Straight to a place of the app, as a saved place is opened. */
async function openView(page, view, shown) {
  const me = (await (await page.request.get(`${base}/api/auth/me`)).json()).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.locator(shown).waitFor();
}
/** On Ravelry's page, Allow; back in Connections with the outcome, which the address no longer has. */
async function allowOnRavelry(page, outcome) {
  await page.waitForURL(/^https:\/\/auth\.ravelry\.com\/oauth2\/auth\?/);
  await page.locator('#allow').click();
  await page.locator(`[data-ravelry-outcome="${outcome}"]`).waitFor();
  assert.equal(new URL(page.url()).hash, '');
  assert.ok(!/code=|state=/.test(page.url()));
  return page.locator('[data-ravelry-connection]');
}
const links = () => ravelryLog().split('\n').filter(line => line.startsWith('api: download link') && !line.includes('refused')).length;
/** A card of the library, also one of a later page, which the list brings as one scrolls. */
async function volumeCard(page, id) {
  const card = page.locator(`[data-ravelry-volume="${id}"]`);
  for (let tries = 0; tries < 12 && !await card.count(); tries += 1) {
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await page.waitForTimeout(500);
  }
  await card.waitFor();
  return card;
}
/** Loses the answer of the next import POST: the server still gets it (and answers it into the void), the page gets a
 * failed request, as when a phone's connection drops while the download runs. */
async function loseNextImport(page) {
  const lost = { body: null, status: 0, done: null };
  await page.route(`${base}/api/integrations/ravelry/library/imports`, async route => {
    if (route.request().method() !== 'POST' || lost.body) return route.fallback();
    lost.body = route.request().postDataJSON();
    lost.done = route.fetch({ timeout: 120_000 }).then(answer => { lost.status = answer.status(); }, () => { lost.status = -1; });
    await route.abort('failed');
  });
  return lost;
}
const api = async (page, address) => { const answer = await page.request.get(`${base}/api${address}`); assert.equal(answer.status(), 200, `${address}: ${await answer.text()}`); return answer.json(); };

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const server = await front();
  const browser = await chromium.launch();
  try {
    let operator;
    await step('the first administrator, a member and the OAuth app', async () => {
      operator = await open(browser, 'desktop', null);
      await setUp(operator, admin);
      await operator.locator('.login-btn').click();
      await operator.locator('.app-shell').waitFor();
      await addMember(operator, ana);
      await settings(operator, 'server');
      const setup = operator.locator('[data-ravelry-accounts]');
      await setup.waitFor();
      await setup.locator('input[name=ravelry_client_id]').fill(CLIENT.id);
      await setup.locator('input[name=ravelry_client_secret]').fill(CLIENT.secret);
      await setup.locator('input[name=ravelry_origin]').fill(base);
      await setup.locator('button[type=submit]').click();
      await setup.locator('[data-ravelry-ready="yes"]').waitFor();
    });

    await step('412: connected to Ravelry, PDF downloads are not allowed yet', async () => {
      const page = await open(browser, 'large');
      let section = await connections(page);
      await section.locator('.project-button--main').click();
      section = await allowOnRavelry(page, 'connected');
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await section.locator('[data-ravelry-pdf="none"]').waitFor();
      assert.equal(authorizations.at(-1).scope, 'offline_access', 'the ordinary connection asks for no PDF downloads');
      await shot(page, 'connections-pdf-none-412');
      await measured(page, 'connections, pdf none, 412');
      await page.context().close();
    });

    await step('412: Ravelry library PDFs is a collection of My Library, with covers and files', async () => {
      const page = await open(browser, 'large');
      await openView(page, 'recipes', '[data-pattern-select]');
      await page.locator('[data-pattern-select] option[value="ravelryLibrary"]').waitFor({ state: 'attached' });   // once the connection is known
      const choices = await page.locator('[data-pattern-select] option').evaluateAll(options => options.map(option => option.value));
      assert.ok(choices.includes('ravelryLibrary'), `My Library offers it: ${choices}`);
      await page.locator('[data-pattern-select]').selectOption('ravelryLibrary');
      const library = page.locator('[data-ravelry-library]');
      await library.locator('[data-library-list] [data-ravelry-volume]').first().waitFor();
      assert.ok([3, 6].includes(await library.locator('[data-ravelry-volume]').count()), 'one page of three, or both as the list goes on');
      await library.locator('[data-pdf-permission="none"]').waitFor();
      await library.locator('[data-ravelry-volume] [data-cover-state="shown"]').first().waitFor();
      // ST-199: a PDF's own photo that came without a number of its own is painted under its volume's number.
      const numberless = library.locator('[data-ravelry-volume="8111"] [data-cover="8111"]');
      await numberless.scrollIntoViewIfNeeded();
      await numberless.locator('img').waitFor();
      assert.equal(await numberless.getAttribute('data-cover-state'), 'shown');
      assert.ok(await numberless.locator('img').evaluate(img => img.complete && img.naturalWidth > 0 && img.src.startsWith('blob:')),
        'its picture is painted, from the local route');
      await page.evaluate(() => window.scrollTo(0, 0));
      const first = library.locator('[data-ravelry-volume]').first();
      await first.locator('[data-files-of]').click();
      await first.locator('[data-ravelry-file]').nth(1).waitFor();
      assert.equal(await first.locator('[data-import]').count(), 0, 'no Import before PDF downloads are allowed');
      await shot(page, 'library-not-allowed-412');
      await measured(page, 'library, not allowed, 412');
      await page.context().close();
    });

    await step('412: allowing PDF downloads on Ravelry, with library-pdf, back in Connections', async () => {
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-pdf-permission="none"]');
      await page.locator('[data-pdf-permission] button').click();
      const section = await allowOnRavelry(page, 'pdf_allowed');
      assert.equal(authorizations.at(-1).scope, 'offline_access library-pdf', 'PDF downloads ask for library-pdf, and nothing more');
      await section.locator('[data-ravelry-pdf="allowed"]').waitFor();
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await shot(page, 'connections-pdf-allowed-412');
      await measured(page, 'connections, pdf allowed, 412');
      await page.context().close();
    });

    let recipe = '';
    await step('412: importing one chosen PDF, reviewing it, and reading its original', async () => {
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      assert.equal(await page.locator('[data-pdf-permission]').count(), 0, 'nothing more to allow');
      const first = page.locator('[data-ravelry-volume]').first();
      await first.locator('[data-files-of]').click();
      const file = first.locator('[data-ravelry-file]').first();
      assert.equal(await first.locator('[data-ravelry-file]').nth(1).locator('[data-import]').count(), 0, 'a file that is no PDF has no Import');
      await measured(page, 'files, allowed, 412');
      await file.locator('[data-import]').click();
      await file.locator('[data-import-next]').waitFor({ timeout: 60_000 });
      assert.equal(await file.getAttribute('data-import-state'), 'staged');
      await shot(page, 'library-imported-412');
      await measured(page, 'imported, 412');
      const waiting = await api(page, '/import/queue');
      assert.equal(waiting.items.length, 1);
      recipe = waiting.items[0].recipe_id;
      assert.deepEqual([waiting.items[0].proposed.source_name, waiting.items[0].proposed.designer], ['Ravelry', 'Invented library designer']);
      await file.locator('[data-import-next]').click();
      const save = page.locator('.iw-footer .iw-btn-primary');
      await save.waitFor();
      await shot(page, 'library-review-412');
      await save.click();
      await page.locator('[data-ravelry-library]').waitFor({ state: 'detached', timeout: 30_000 });
      const kept = await api(page, '/recipes');
      const list = Array.isArray(kept) ? kept : kept.recipes || kept.items || [];
      const mine = list.find(item => (item.title || '').startsWith('Invented library pattern'));
      assert.ok(mine, `the pattern is in My Library: ${JSON.stringify(list).slice(0, 300)}`);
      recipe = mine.id;
      const originals = await api(page, `/recipes/${recipe}/originals`);
      const files = Array.isArray(originals) ? originals : originals.originals || originals.items || [];
      assert.ok(files.some(item => item.kind === 'pdf' || /pdf/.test(item.media_type || '')), `its original PDF is kept: ${JSON.stringify(originals).slice(0, 300)}`);
      await page.locator('[data-reading-surface] [data-reading-page]').first().waitFor({ timeout: 30_000 });   // the original's page, in the reader
      assert.equal(await page.locator('.pdf-convert-prompt').count(), 0, 'nothing is left to convert');
      await shot(page, 'library-reader-412');
      const projects = await api(page, '/projects');
      assert.equal((projects.projects || projects.items || projects).length, 0, 'no project was made');
      await page.context().close();
    });

    await step('412: the same file again is already in My Library', async () => {
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      const first = page.locator('[data-ravelry-volume]').first();
      await first.locator('[data-files-of]').click();
      const file = first.locator('[data-ravelry-file]').first();
      await file.locator('[data-import]').click();
      await first.locator('[data-ravelry-file][data-import-state="already"]').waitFor({ timeout: 30_000 });
      const links = ravelryLog().split('\n').filter(line => line.startsWith('api: download link') && !line.includes('refused'));
      assert.equal(links.length, 1, `one download link for one import: ${links}`);
      await page.context().close();
    });

    await step('320: a slow download is cancelled, and the page fits', async () => {
      flag('slow-download', true);
      const page = await open(browser, 'narrow');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      const second = page.locator('[data-ravelry-volume]').nth(1);
      await second.locator('[data-files-of]').click();
      const file = second.locator('[data-ravelry-file]').first();
      await file.locator('[data-import]').click();
      await file.locator('[data-import-cancel]').waitFor();
      await shot(page, 'library-downloading-320');
      await measured(page, 'downloading, 320');
      await page.waitForTimeout(800);
      await file.locator('[data-import-cancel]').click();
      await second.locator('[data-ravelry-file][data-import-state="failed"] [role=alert]').waitFor({ timeout: 30_000 });
      assert.match(await file.locator('[role=alert]').textContent(), /cancelled/);
      assert.equal((await api(page, '/import/queue')).items.length, 0, 'nothing waits after a cancelled import');
      assert.ok(ravelryLog().includes('download host: cancelled'));
      await shot(page, 'library-cancelled-320');
      await measured(page, 'cancelled, 320');
      flag('slow-download', false);
      await page.context().close();
    });

    await step('412: an answer lost while the download runs is followed to the one waiting import', async () => {
      flag('slow-download', true);
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      const card = await volumeCard(page, 8120);
      await card.locator('[data-files-of]').click();
      const file = card.locator('[data-ravelry-file]').first();
      const before = links(), waiting = (await api(page, '/import/queue')).items.length;
      const lost = await loseNextImport(page);
      const followed = downloadingAnswer(page);
      await file.locator('[data-import]').click();
      await file.locator('[data-import-cancel]').waitFor();
      const running = await followed;   // the page, told nothing, asked the server, which has the import and says it is downloading
      assert.equal((await running.json()).op_id, lost.body.op_id, 'the same import the page asked for');
      assert.equal(lost.status, 0, 'its answer has not come yet: the download is still running');
      await file.locator('[data-import-next]').waitFor({ timeout: 60_000 });
      assert.equal(await file.getAttribute('data-import-state'), 'staged');
      await lost.done;
      assert.equal(lost.status, 200, 'the server finished the import whose answer was lost');
      assert.equal(links() - before, 1, 'one download link, one download');
      assert.equal((await api(page, '/import/queue')).items.length, waiting + 1, 'one waiting import');
      await shot(page, 'library-lost-answer-staged-412');
      flag('slow-download', false);
      await page.context().close();
    });

    await step('412: cancelled while its answer is lost, then a deliberate retry is a new import', async () => {
      flag('slow-download', true);
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      const card = await volumeCard(page, 8121);
      await card.locator('[data-files-of]').click();
      const file = card.locator('[data-ravelry-file]').first();
      const lost = await loseNextImport(page);
      const followed = downloadingAnswer(page);
      await file.locator('[data-import]').click();
      await followed;   // the page knows the import only from the server now, which says it is downloading
      const cancelled = page.waitForResponse(response => response.request().method() === 'DELETE' && /\/library\/imports\/lib-/.test(response.url()));
      await file.locator('[data-import-cancel]').click();
      assert.equal((await (await cancelled).json()).status, 'cancelled');
      await file.locator('[role=alert]').waitFor({ timeout: 30_000 });
      assert.equal(await file.getAttribute('data-import-state'), 'failed');
      assert.match(await file.locator('[role=alert]').textContent(), /cancelled/);
      await lost.done;
      assert.equal(lost.status, 409, 'the lost import ended as cancelled on the server');
      flag('slow-download', false);
      const retried = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/library/imports'));
      await file.locator('[data-import]').click();
      const body = (await retried).postDataJSON();
      assert.notEqual(body.op_id, lost.body.op_id, 'a deliberate retry is a new import');
      await file.locator('[data-import-next]').waitFor({ timeout: 60_000 });
      assert.equal(await file.getAttribute('data-import-state'), 'staged');
      await page.context().close();
    });

    await step('412: cancelled while Ravelry is still asked whose the file is: no download link, and the page says so', async () => {
      const page = await open(browser, 'large');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      const card = await volumeCard(page, 8111);
      await card.locator('[data-files-of]').click();
      const file = card.locator('[data-ravelry-file]').first();
      await file.locator('[data-import]').waitFor();
      forgetKept();
      flag('slow-details', true);
      const before = links();
      const posted = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/library/imports'));
      const answered = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/library/imports'), { timeout: 60_000 });
      await file.locator('[data-import]').click();
      const { op_id } = (await posted).postDataJSON();
      for (let tries = 0; tries < 50 && !ravelryLog().includes('api: details held'); tries += 1) await page.waitForTimeout(100);
      assert.ok(ravelryLog().includes('api: details held'), 'the server is asking Ravelry whose the file is');
      const known = await page.request.get(`${base}/api/integrations/ravelry/library/imports/${op_id}`);
      assert.deepEqual([known.status(), (await known.json()).status], [200, 'downloading'], 'known to the server before Ravelry answered');
      await file.locator('[data-import-cancel]').waitFor();
      await shot(page, 'library-held-details-412');
      const cancelled = page.waitForResponse(response => response.request().method() === 'DELETE' && response.url().endsWith(`/library/imports/${op_id}`));
      await file.locator('[data-import-cancel]').click();
      assert.equal((await (await cancelled).json()).status, 'cancelled');
      flag('slow-details', false);
      const late = await answered;
      assert.deepEqual([late.status(), (await late.json()).detail.code], [409, 'ravelry_import_cancelled'], 'the held import ended as cancelled');
      await card.locator('[data-ravelry-file][data-import-state="failed"] [role=alert]').waitFor({ timeout: 30_000 });
      assert.match(await file.locator('[role=alert]').textContent(), /cancelled/);
      assert.equal(links() - before, 0, 'no download link for a cancelled import');
      assert.equal((await (await page.request.get(`${base}/api/integrations/ravelry/library/imports/${op_id}`)).json()).status, 'cancelled');
      await measured(page, 'held and cancelled, 412');
      await page.context().close();
    });

    await step('two tabs: the second follows the import the first started, and nothing is downloaded twice', async () => {
      flag('slow-download', true);
      const one = await open(browser, 'large'), two = await open(browser, 'desktop');
      for (const page of [one, two]) await openView(page, 'ravelryLibrary', '[data-library-list]');
      const first = (await volumeCard(one, 8111)), second = (await volumeCard(two, 8111));
      for (const card of [first, second]) await card.locator('[data-files-of]').click();
      const before = links();
      await first.locator('[data-ravelry-file] [data-import]').first().click();
      await first.locator('[data-import-cancel]').waitFor();
      await one.waitForTimeout(800);
      const running = two.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/library/imports'));
      await second.locator('[data-ravelry-file] [data-import]').first().click();
      const refusal = await (await running).json();
      assert.equal(refusal.detail.code, 'ravelry_import_running');
      assert.match(refusal.detail.op_id, /^lib-/);
      for (const card of [first, second]) await card.locator('[data-ravelry-file][data-import-state="staged"]').waitFor({ timeout: 60_000 });
      assert.equal(links() - before, 1, 'one download for both tabs');
      await shot(two, 'library-followed-other-tab-desktop');
      flag('slow-download', false);
      await one.context().close();
      await two.context().close();
    });

    await step('desktop: removing PDF downloads keeps the connection and the pattern', async () => {
      const page = await open(browser, 'desktop');
      await openView(page, 'ravelryLibrary', '[data-library-list]');
      await shot(page, 'library-desktop');
      await measured(page, 'library, desktop');
      const section = await connections(page);
      await section.locator('[data-ravelry-pdf="allowed"] button').click();
      await section.locator('[data-ravelry-pdf="none"]').waitFor();
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await shot(page, 'connections-pdf-removed-desktop');
      await openView(page, 'ravelryLibrary', '[data-pdf-permission="none"]');
      const kept = await page.request.get(`${base}/api/recipes/${recipe}`);
      assert.equal(kept.status(), 200, 'the imported pattern stays');
      await page.context().close();
    });

    const seen = (await Promise.all(answers)).filter(Boolean);
    for (const answer of seen) {
      for (const word of PRIVATE) assert.ok(!answer.text.includes(word), `${answer.url} carries ${word}`);
      if (/\/api\/integrations\/ravelry\/(connect|connection)|\/library\/\d+\/\d+$/.test(answer.url)) assert.match(answer.headers['cache-control'] || '', /no-store/, `${answer.url} may be kept`);
    }
    assert.ok(!ravelryLog().includes('signature'), 'the invented host never names the signature');
    assert.deepEqual(problems, []);
    fs.writeFileSync(path.join(output, 'steps.json'), JSON.stringify({ steps, authorizations: authorizations.map(given => given.scope), answers: seen.length }, null, 1));
    console.log(`ravelry library journey: ${steps.length} steps, ${authorizations.length} authorizations, ${seen.length} answers read`);
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
