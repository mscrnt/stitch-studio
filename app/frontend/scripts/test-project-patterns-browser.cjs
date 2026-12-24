// ST-160: a pattern is added to a project from its reader, never by reading it. More actions, Add to project opens a
// chooser of one's own projects with New project; a project that has the pattern offers Open project. In the project the
// added pattern is read from the copy saved when it was added, with its own place, zoom, source and chart place, and the
// project's own pattern, counts, notes, steps and place stay as they were: its keys do nothing on an added pattern, only
// fullscreen. At 320 and 412 on a touch phone and on a desktop. A copy kept on the device has every pattern added before
// it was ready, also one added during the download, never one taken out meanwhile; one added later is called not kept
// until Download again keeps it too.
//   node scripts/test-project-patterns-browser.cjs <base url> <six invented PDFs> <output dir>
//   JOURNEY_CONTAINER  the app's container, for the invented chart (made as the chart reader suite makes it)
//   JOURNEY_STEPS      only these steps, by key (the first always runs), such as keys,keep for a red control
// Every account, word and picture here is invented.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { readingMenu, editorAction } = require('./reading.cjs');
const { place } = require('./places.cjs');
const { chooseTools } = require('./workbench.cjs');

const [base, ...rest] = process.argv.slice(2);
const output = rest.pop(), fixtures = rest;
const container = process.env.JOURNEY_CONTAINER || '';
const only = process.env.JOURNEY_STEPS ? new Set(process.env.JOURNEY_STEPS.split(',')) : null;
const admin = { username: 'link-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const SIZES = { narrow: { width: 320, height: 640 }, large: { width: 412, height: 915 }, desktop: { width: 1280, height: 860 } };
const PATTERNS = [['hat', 'Invented hat'], ['scarf', 'Invented scarf'], ['cowl', 'Invented cowl'], ['mitts', 'Invented mitts'], ['socks', 'Invented socks'], ['gloves', 'Invented gloves']];
const steps = [], skipped = [], problems = [], requests = [];
const sleep = ms => new Promise(resolve => { setTimeout(resolve, ms); });

async function step(key, name, work) {
  if (only && steps.length && !only.has(key)) { skipped.push(key); return; }
  const started = Date.now();
  console.error(`step: ${name}`);
  let timer;
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ key, name, ms: Date.now() - started });
}
async function poll(check, why, seconds = 20) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) { if (await check()) return; }
  throw new Error(`timed out: ${why}`);
}

async function open(browser, size) {
  const touch = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: touch, hasTouch: touch, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => {
    const url = request.url();
    if (/^https?:/.test(url) && !url.startsWith(base)) problems.push(`external request: ${url}`);
    else if (url.startsWith(`${base}/api/`)) requests.push(`${request.method()} ${new URL(url).pathname}`);
  });
  await page.goto(base);
  await page.locator('.login-page #username').fill(ana.username);
  await page.locator('.login-page #password').fill(ana.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
  return page;
}
const send = async (page, method, url, data) => page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
const shot = (page, name) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' });
const chooser = page => page.locator('[data-project-chooser]');
/** The first page picture of `scope` is there and drawn, not only in the page. */
async function painted(page, scope) {
  const picture = page.locator(`${scope} .pattern-page img`).first();
  await picture.waitFor();
  await page.waitForFunction(element => element.complete && element.naturalWidth > 0, await picture.elementHandle(), { timeout: 15_000 });
}
const row = (page, id) => chooser(page).locator(`[data-chooser-project="${id}"]`);
const scope = link => `[data-added-pattern="${link}"]`;
const blur = page => page.evaluate(() => { if (document.activeElement instanceof HTMLElement) document.activeElement.blur(); });
/** What a project is apart from the patterns added to it: it must not change when one is added or read. */
const own = ({ counters, notes, position, revision, recipe_id, name, status }) => JSON.stringify({ counters, notes, position, revision: revision.id, recipe_id, name, status });

/** The page fits its width, and on a phone every control of `within` is at least 44 pixels high. */
async function fits(page, within, label) {
  const width = page.viewportSize().width;
  assert(await page.evaluate(() => document.documentElement.scrollWidth) <= width, `${label}: wider than the screen`);
  const box = await within.boundingBox();
  assert(box && box.x >= 0 && box.x + box.width <= width + 0.5, `${label}: outside the screen ${JSON.stringify(box)}`);
  if (width >= 900) return;
  const small = await within.locator('button:visible, select:visible, input:visible').evaluateAll(items => items
    .map(item => [item.getAttribute('aria-label') || item.textContent.trim() || item.tagName, Math.round(item.getBoundingClientRect().height)])
    .filter(([, height]) => height < 44));
  assert.deepEqual(small, [], `${label}: controls under 44 pixels`);
}

async function openPattern(page, title) {
  await place(page, 'recipes');
  await page.locator('.recipe-card', { hasText: title }).first().click();
  await page.locator('[data-reading-page] img').first().waitFor();
}
async function openProject(page) {
  await place(page, 'projects');
  await page.locator('.projects-list .project-card', { hasText: 'Invented winter set' }).click();
  await page.locator('.workbench .pattern-page img').first().waitFor();
}
/** The link of `recipe` in the winter set, added through the API when an earlier step that adds it did not run. */
async function linkOf(page, facts, recipe) {
  const found = (await api(page, 'GET', `/api/projects/${facts.project}`)).patterns.find(item => item.recipe_id === recipe);
  return found ? found.id : (await api(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: recipe })).pattern.id;
}
const linkAt = (facts, link) => `/api/projects/${facts.project}/patterns/${link}`;
/** One finger, put down and lifted where the pattern is: the tap of a person reading. */
async function tap(touch, where) {
  await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: where.x, y: where.y, id: 0 }] });
  await sleep(60);
  await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
}
const middle = async locator => { const box = await locator.boundingBox(); return { x: box.x + box.width / 2, y: box.y + box.height / 2 }; };

/** Holds the first file of the download until `release` is called, so that the project can change meanwhile. */
async function holdFirstFile(page, match) {
  let release, seen;
  const held = new Promise(resolve => { seen = resolve; });
  const gate = new Promise(resolve => { release = resolve; });
  let first = true;
  await page.route(url => /\/assets\//.test(url.pathname) && match(url.pathname), async route => {
    if (!first || route.request().resourceType() !== 'fetch') return route.continue();
    first = false;
    seen(route.request().url());
    await gate;
    await route.continue();
  });
  return { held, release: () => release() };
}
const keepBox = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
async function keepFrom(page, label) {
  await page.locator('.offline-control:not([data-keep="unknown"])').click();
  await keepBox(page).getByRole('button', { name: label, exact: true }).click();
}
async function closeKeep(page) {
  await page.locator('.offline-control[data-keep=ready]').waitFor({ timeout: 45_000 });
  await keepBox(page).getByRole('button', { name: 'Close', exact: true }).last().click();
}

/** An invented colourwork chart, read and reviewed as the chart reader suite does it, ready to be approved. */
async function inventChart(page) {
  assert(container, 'JOURNEY_CONTAINER names the app container for the invented chart');
  const source = fs.readFileSync(path.join(__dirname, '../../backend/tests/chart_fixtures.py'), 'utf8');
  const drawn = JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-'], { input: source + '\nimport json,base64\ndata,meta=colourwork(GRID_A,PALETTE_A,24,120,200)\nprint(json.dumps({"pdf":base64.b64encode(data).decode(),"meta":meta,"palette":PALETTE_A}))', encoding: 'utf8' }));
  const response = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
    title: 'Invented chart yoke', files: { name: 'yoke.pdf', mimeType: 'application/pdf', buffer: Buffer.from(drawn.pdf, 'base64') } } });
  assert(response.ok(), await response.text());
  const recipe = (await response.json()).id;
  const revision = (await api(page, 'POST', `/api/recipes/${recipe}/revisions`)).id;
  const file = (await api(page, 'GET', `/api/recipes/${recipe}/revisions/${revision}/chart-sources`)).items.find(item => item.role === 'pdf');
  const draft = await api(page, 'POST', `/api/recipes/${recipe}/chart-drafts`, { operation_id: crypto.randomUUID(), revision_id: revision, asset_id: file.id,
    selection: { page: 1, region: drawn.meta.region, legend_region: drawn.meta.legend_region, kind: 'auto' } });
  await poll(async () => (await api(page, 'GET', `/api/chart-drafts/${draft.id}`)).status === 'open', 'chart extraction', 60);
  const read = await api(page, 'GET', `/api/chart-drafts/${draft.id}/document`);
  const helper = fs.readFileSync(path.join(__dirname, '../../backend/tests/chart_review.py'), 'utf8');
  const review = JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-c', helper + '\nimport json,sys\ninputs=json.load(sys.stdin)\nprint(json.dumps(complete(inputs["found"],inputs["palette"])))'], { input: JSON.stringify({ found: read.document.detection, palette: drawn.palette }), encoding: 'utf8' }));
  review.grid = read.document.diagnostics.find(item => item.code === 'grid_unconfirmed').ref;
  review.sizes = { set: ['S', 'M'], applies: 'all' };
  review.repeats = [{ id: 'r1', axis: 'vertical', columns: [1, 8], rows: [1, 6], times: { per_size: [2, 3] }, order: 1, within: null, text: null }];
  const saved = await api(page, 'POST', `/api/chart-drafts/${draft.id}/save`, { operation_id: crypto.randomUUID(), base_version: read.version, base_sha256: read.document_sha256, review });
  assert.equal(saved.blocking, 0);
  return { recipe, draft: draft.id };
}
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();

async function run() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  const facts = {};
  try {
    await step('setup', 'an administrator and one member with six patterns and a project with counts, a note and two steps', async () => {
      const context = await browser.newContext({ viewport: SIZES.desktop });
      const first = await context.newPage();
      await first.goto(base);
      await setUp(first, admin);
      await first.locator('.login-btn').click();
      await first.locator('.app-shell').waitFor();
      await addMember(first, base, ana);
      await context.close();
      const page = await open(browser, 'desktop');
      for (const [index, [key, title]] of PATTERNS.entries()) {
        const answer = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()),
          multipart: { title, files: { name: `${key}.pdf`, mimeType: 'application/pdf', buffer: fs.readFileSync(fixtures[index]) } } });
        assert(answer.ok(), await answer.text());
        facts[key] = (await answer.json()).id;
      }
      // The scarf has a written text as well, so that its added copy has two sources to switch between.
      await api(page, 'PUT', `/api/recipes/${facts.scarf}/text-version`, { content_markdown: '# Invented scarf\n\nRow 1: knit across.\n\nRow 2: purl across.\n' });
      facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.hat, name: 'Invented winter set' })).id;
      await api(page, 'POST', `/api/projects/${facts.project}/counter-events`, { event_id: crypto.randomUUID(), kind: 'delta', counter: 'row', delta: 2 });
      await api(page, 'PUT', `/api/projects/${facts.project}/notes`, { base_revision: 0, body: 'Invented note of the winter set' });
      for (const [position, body] of [[1, 'Invented first step'], [2, 'Invented second step']]) {
        await api(page, 'POST', `/api/projects/${facts.project}/records`, { op_id: crypto.randomUUID(), kind: 'cue', id: crypto.randomUUID(), base_version: 0, set: { body, position } });
      }
      facts.before = own(await api(page, 'GET', `/api/projects/${facts.project}`));
      await page.context().close();
    });

    for (const size of ['narrow', 'large', 'desktop']) {
      await step('sizes', `${size}: Add to project from the reader, then the added pattern in the project`, async () => {
        const page = await open(browser, size);
        await openPattern(page, 'Invented scarf');
        const from = requests.length;
        await readingMenu(page, '[data-read-project]');
        await chooser(page).waitFor();
        await row(page, facts.project).waitFor();
        await fits(page, chooser(page), `${size} chooser`);
        await shot(page, `${size}-chooser`);
        if (!facts.link) {
          await row(page, facts.project).locator('[data-chooser-add]').click();
          await row(page, facts.project).locator('[data-chooser-open]').waitFor();
          const link = (await api(page, 'GET', `/api/projects/${facts.project}`)).patterns;
          assert.equal(link.length, 1);
          facts.link = link[0].id;
          // Pressed again, or a request repeated after its answer was lost: the same link, never a second one.
          const again = await send(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: facts.scarf });
          assert.deepEqual([again.status(), (await again.json()).pattern.id], [200, facts.link]);
          await shot(page, `${size}-chooser-added`);
        } else {
          assert.equal(await row(page, facts.project).locator('[data-chooser-add]').count(), 0, 'a project that has it offers Add');
        }
        const made = requests.slice(from).filter(line => line.startsWith('POST '));
        assert(!made.includes('POST /api/projects'), 'reading or choosing started a project');
        assert(made.filter(line => line.endsWith('/patterns')).length <= 1, 'added more than once');
        await row(page, facts.project).locator('[data-chooser-open]').click();
        await page.locator('.workbench').waitFor();
        const choice = page.locator('[data-pattern-switch]');
        await choice.waitFor();
        await page.locator('.workbench .pattern-page img').first().waitFor();   // its own pattern first
        await choice.selectOption(facts.link);
        await painted(page, scope(facts.link));
        await fits(page, page.locator('.workbench-pattern'), `${size} added pattern`);
        await shot(page, `${size}-added-pattern`);
        await choice.selectOption('');
        await page.locator('[data-added-pattern]').waitFor({ state: 'detached' });
        await page.locator('.workbench .pattern-page img').first().waitFor();
        await page.locator('[data-project-back]').click();
        await page.locator('.projects-list .project-card').first().waitFor();
        assert.equal(own(await api(page, 'GET', `/api/projects/${facts.project}`)), facts.before, 'the project itself changed');
        await page.context().close();
      });
    }

    await step('new', 'desktop: a new project from the chooser, and the search once there are more than three', async () => {
      const page = await open(browser, 'desktop');
      const earlier = new Set((await api(page, 'GET', '/api/projects')).projects.map(item => item.id));
      await openPattern(page, 'Invented cowl');
      await readingMenu(page, '[data-read-project]');
      await chooser(page).locator('[data-chooser-new]').click();
      const form = page.locator('.project-dialog[role=dialog]').last();
      await form.locator('footer button[type=submit]').click();
      await page.locator('.workbench').waitFor();
      const made = (await api(page, 'GET', '/api/projects')).projects.filter(item => !earlier.has(item.id));
      assert.deepEqual(made.map(item => [item.recipe_id, item.pattern_ids]), [[facts.cowl, [facts.cowl]]], 'one new project of its own pattern');
      facts.cowlProject = made[0].id;
      for (const name of ['Invented spring socks', 'Invented summer top']) await api(page, 'POST', '/api/projects', { recipe_id: facts.hat, name });
      await openPattern(page, 'Invented cowl');
      await readingMenu(page, '[data-read-project]');
      await row(page, facts.cowlProject).locator('[data-chooser-open]').waitFor();
      assert.equal((await chooser(page).locator('li[data-chooser-project]').first().getAttribute('data-chooser-project')), facts.cowlProject, 'the one that has it comes first');
      await chooser(page).locator('input[type=search]').fill('winter');
      assert.deepEqual(await chooser(page).locator('li[data-chooser-project]').evaluateAll(items => items.map(item => item.dataset.chooserProject)), [facts.project]);
      await shot(page, 'desktop-chooser-search');
      await page.keyboard.press('Escape');
      await chooser(page).waitFor({ state: 'detached' });
      await page.context().close();
    });

    // R1 of ST-160-FIX-001: the project's keys are about its own pattern. On an added one they count, undo, step and
    // choose nothing, and do not switch away; back on its own pattern they work as before.
    await step('keys', 'desktop: the keys count and step on the own pattern, and do nothing on an added one', async () => {
      const page = await open(browser, 'desktop');
      facts.link ??= await linkOf(page, facts, facts.scarf);
      await openProject(page);
      await chooseTools(page, { helpers: true, steps: true, counters: true });
      const keys = page.locator('[data-keys]');
      if (await keys.getAttribute('data-keys') === 'off') await keys.click();
      await page.locator('[data-keys="on"]').waitFor();
      await blur(page);
      if (!/count/i.test(await keys.innerText()) || /choose/i.test(await keys.innerText())) await page.keyboard.press(']');
      await page.locator('[data-keys="on"]', { hasText: 'Keys count' }).waitFor();
      const state = async () => { const now = await api(page, 'GET', `/api/projects/${facts.project}`); return { counters: JSON.stringify(now.counters), cue: now.position.cue ?? null }; };
      const start = await state();
      await blur(page);
      await page.keyboard.press('PageDown');
      await poll(async () => (await state()).cue !== start.cue, 'a step chosen by its key on the own pattern');
      await page.keyboard.press('+');
      await poll(async () => (await state()).counters !== start.counters, 'a count by its key on the own pattern');
      await sleep(900);   // the step and the count are sent and at rest
      const primary = await state();
      await page.locator('[data-pattern-switch]').selectOption(facts.link);
      await painted(page, scope(facts.link));
      await blur(page);
      await page.locator(`${scope(facts.link)} .pattern-scroll`).focus();   // the reader itself, as a person reading has it
      for (const key of ['+', 'ArrowUp', 'Space', 'ArrowDown', '-', 'PageDown', 'PageUp', 'Control+z', 'Control+y', ']', '[']) await page.keyboard.press(key);
      await blur(page);
      for (const key of ['+', 'PageDown', 'Control+z', ']']) await page.keyboard.press(key);
      await sleep(1200);
      assert.deepEqual(await state(), primary, 'a key on the added pattern changed the own pattern, its counts or its step');
      assert.equal(await page.locator('[data-pattern-switch]').inputValue(), facts.link, 'a key switched away from the added pattern');
      await page.locator(scope(facts.link)).waitFor();
      await shot(page, 'desktop-keys-on-added');
      await page.locator('[data-pattern-switch]').selectOption('');
      await page.locator('[data-added-pattern]').waitFor({ state: 'detached' });
      await page.locator('.workbench .pattern-page img').first().waitFor();
      await blur(page);
      await page.keyboard.press('+');
      await poll(async () => (await state()).counters !== primary.counters, 'the key counts again on the own pattern');
      await sleep(900);
      facts.before = own(await api(page, 'GET', `/api/projects/${facts.project}`));
      await page.context().close();
    });

    // R3 of ST-160-FIX-001: the added pattern has its own zoom, source and place, shown at once and kept; two fingers zoom
    // it, a tap goes to fullscreen and its button comes out again, as on the own pattern.
    await step('reader', 'large: the added pattern zooms, changes source, pinches, goes fullscreen and keeps its place', async () => {
      const page = await open(browser, 'large');
      facts.link ??= await linkOf(page, facts, facts.scarf);
      const at = scope(facts.link);
      const saved = async () => (await api(page, 'GET', linkAt(facts, facts.link))).position;
      const zoom = async () => Number(await page.locator(`${at} .pattern-zoom`).getAttribute('data-zoom'));
      await openProject(page);
      await page.locator('[data-pattern-switch]').selectOption(facts.link);
      await painted(page, at);
      const first = await zoom();
      await page.locator(at).getByRole('button', { name: 'Zoom in', exact: true }).click();
      await poll(async () => (await zoom()) > first, 'the zoom shown at once', 1);
      const bigger = await zoom();
      await poll(async () => Math.abs((await saved()).zoom - bigger) < 0.01, 'the zoom kept on the server');
      await poll(async () => (await page.locator(at).getAttribute('data-added-save')) === 'saved', 'the place saved, and it says so');
      await page.locator(at).getByRole('button', { name: 'Zoom out', exact: true }).click();
      await poll(async () => (await zoom()) === first, 'the zoom back at once', 1);
      // Its text, then its PDF again: each as it was pinned.
      const sources = page.locator(`${at} .pattern-source button`);
      assert.deepEqual(await sources.allInnerTexts(), ['PDF', 'Text']);
      await sources.filter({ hasText: 'Text' }).click();
      await page.locator(`${at} .pattern-list--text`, { hasText: 'Row 1: knit across' }).waitFor();
      await poll(async () => (await saved()).source === 'text', 'the text kept as its source');
      await shot(page, 'large-added-text');
      await sources.filter({ hasText: 'PDF' }).click();
      await painted(page, at);
      await poll(async () => (await saved()).source === 'pdf', 'the PDF kept as its source');
      // Two fingers on the pattern, through the browser's own touch input.
      const touch = await page.context().newCDPSession(page);
      const box = await page.locator(`${at} .pattern-scroll`).boundingBox();
      const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
      const fingers = gap => [{ x: cx - gap, y: cy, id: 0 }, { x: cx + gap, y: cy, id: 1 }];
      await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: fingers(40) });
      for (const gap of [52, 64, 76, 88, 100]) { await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: fingers(gap) }); await sleep(30); }
      const during = await zoom();
      await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      assert(during > 2.2 && during < 2.8, `the zoom between the fingers: ${during}`);
      await poll(async () => Math.abs((await saved()).zoom - 2.5) < 0.01, 'the pinched zoom kept on the server');
      // A tap is the way into fullscreen; its own button is the way out, and the reading is as it was.
      await sleep(400);
      await tap(touch, await middle(page.locator(`${at} .pattern-scroll`)));
      await page.locator('[data-focus]').waitFor();
      assert.equal(await page.locator('[data-pattern-switch]').isVisible(), false, 'the pattern switch in fullscreen');
      assert.equal(await page.locator(`${at} .added-pattern-about`).isVisible(), false, 'the version line in fullscreen');
      await shot(page, 'large-added-fullscreen');
      const bar = page.locator(`${at} .pattern-bar`);
      if (await bar.getAttribute('data-reading-controls') === 'hidden') {
        await tap(touch, await middle(page.locator(`${at} .pattern-scroll`)));
        await poll(async () => (await bar.getAttribute('data-reading-controls')) === 'shown', 'a tap brought the buttons back');
      }
      await page.locator('[data-focus-exit]').click();
      await page.locator('[data-focus]').waitFor({ state: 'detached' });
      await page.locator('[data-pattern-switch]').waitFor();
      assert.equal(await zoom(), 2.5, 'fullscreen changed the zoom');
      // Opened again: its own place, and the own pattern's is as it was.
      await page.reload();
      await page.locator('.workbench .pattern-page img').first().waitFor();
      await page.locator('[data-pattern-switch]').selectOption(facts.link);
      await painted(page, at);
      assert.equal(await zoom(), 2.5, 'the zoom after opening it again');
      assert.equal(await page.locator(`${at} .pattern-source button[aria-pressed=true]`).innerText(), 'PDF');
      assert.equal(own(await api(page, 'GET', `/api/projects/${facts.project}`)), facts.before, 'reading the added pattern changed the project');
      await page.context().close();
    });

    // R3.3: an added pattern whose pinned version has an approved chart reads it, from exactly that version's files.
    // The chart is approved where a person approves it, and its Add to project adds that version, not the pattern as it
    // is now (which has no chart).
    await step('chart', 'desktop: a chart approved and added to the project from its result reads from that version and keeps the chart place', async () => {
      const page = await open(browser, 'desktop');
      const chart = await inventChart(page);
      // Another project has the yoke already, as it was before the chart: it keeps that version.
      const earlier = facts.cowlProject ?? (await api(page, 'POST', '/api/projects', { recipe_id: facts.cowl, name: 'Invented cowl project' })).id;
      const plain = (await api(page, 'POST', `/api/projects/${earlier}/patterns`, { recipe_id: chart.recipe })).pattern;
      // The pattern was made through the API after My Library (the start page) had already read its list, so the page is
      // reloaded first, as a person refreshes it; the app's own upload refreshes the list by itself.
      await page.reload();
      await openPattern(page, 'Invented chart yoke');
      if (await page.locator('[data-read-chart]:visible').count()) await page.locator('[data-read-chart]:visible').first().click();
      else await editorAction(page, '[data-read-chart]', 'layout-grid');
      await dialog(page).locator('.chart-drafts').waitFor({ state: 'attached' });
      await dialog(page).getByRole('button', { name: 'Open draft', exact: true }).first().click();
      await dialog(page).getByRole('button', { name: 'Use this chart…', exact: true }).click();
      await dialog(page).locator('input[type=checkbox]').check();
      await dialog(page).locator('footer button[type=submit]').click();
      await dialog(page).locator('[data-chart-add-project]').click();
      await chooser(page).waitFor();
      await row(page, earlier).locator('[data-chooser-saved]').waitFor();   // Open project, and it says which version it opens
      assert.equal(await row(page, earlier).locator('[data-chooser-add]').count(), 0);
      assert.equal(await row(page, facts.project).locator('[data-chooser-saved]').count(), 0);
      await shot(page, 'desktop-chart-chooser');
      await row(page, facts.project).locator('[data-chooser-add]').click();
      await row(page, facts.project).locator('[data-chooser-open]').waitFor();
      const approved = (await api(page, 'GET', `/api/chart-drafts/${chart.draft}`)).approved_revision_id;
      const added = (await api(page, 'GET', `/api/projects/${facts.project}`)).patterns.find(item => item.recipe_id === chart.recipe);
      assert.equal(added.revision_id, approved, 'the approved version was added, not the pattern as it is now');
      facts.chartLink = added.id;
      const pinned = await api(page, 'GET', linkAt(facts, facts.chartLink));
      assert.equal(pinned.revision.charts.length, 1, 'the added version has its chart');
      facts.chartSha = pinned.revision.charts[0].sha256;
      assert.equal(await row(page, facts.project).locator('[data-chooser-saved]').count(), 0, 'the version just added is not an older one');
      // The other project still has the version it had; asking it for the approved one changes nothing.
      const refused = await send(page, 'POST', `/api/projects/${earlier}/patterns`, { recipe_id: chart.recipe, revision_id: approved });
      assert.deepEqual([refused.status(), (await refused.json()).detail.code], [409, 'pattern_added_other_version']);
      assert.equal((await api(page, 'GET', `/api/projects/${earlier}`)).patterns.find(item => item.id === plain.id).revision_id, plain.revision_id);
      await row(page, facts.project).locator('[data-chooser-open]').click();
      await page.locator('.workbench').waitFor();
      await page.locator('[data-pattern-switch]').selectOption(facts.chartLink);
      const at = scope(facts.chartLink);
      await page.locator(`${at} [data-added-chart="0"]:not([disabled])`).click();
      const reader = page.locator(`${at} [data-chart-reader]`);
      await reader.waitFor();
      const where = await reader.getAttribute('data-chart-where');
      await page.locator(at).getByRole('button', { name: 'Next cell', exact: true }).click();
      await poll(async () => (await reader.getAttribute('data-chart-where')) !== where, 'the next cell');
      facts.chartWhere = await reader.getAttribute('data-chart-where');
      await poll(async () => { const chart = (await api(page, 'GET', linkAt(facts, facts.chartLink))).position.chart;
        return chart && chart.document === facts.chartSha && chart.view === 'chart' && `${chart.size}:${chart.row}:${chart.column}` === facts.chartWhere; }, 'the chart place kept for the added pattern');
      await shot(page, 'desktop-added-chart');
      // Every chart file came through the added pattern's own way, never the project's own.
      const files = requests.filter(line => line.includes(`/patterns/${facts.chartLink}/assets/`));
      assert(files.length > 0, 'the chart read through the added pattern');
      await page.locator(`${at} [data-added-chart-close]`).click();
      await painted(page, at);
      await page.locator(`${at} [data-added-chart="0"]`).click();
      await page.locator(`${at} [data-chart-reader][data-chart-where="${facts.chartWhere}"]`).waitFor();
      assert.equal(own(await api(page, 'GET', `/api/projects/${facts.project}`)), facts.before, 'the chart of an added pattern changed the project');
      await page.context().close();
    });

    // R2: a pattern added while the copy is being made is kept with it; the copy is ready only when it has all of them.
    await step('keep', 'desktop: a pattern added during the download is kept too; offline every added pattern reads', async () => {
      const page = await open(browser, 'desktop');
      facts.link ??= await linkOf(page, facts, facts.scarf);
      await openProject(page);
      const hold = await holdFirstFile(page, () => true);
      await keepFrom(page, 'Keep offline');
      await hold.held;
      const later = await send(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: facts.cowl });
      assert.equal(later.status(), 201);
      facts.later = (await later.json()).pattern.id;
      await sleep(300);
      assert.notEqual(await page.locator('.offline-control').getAttribute('data-keep'), 'ready', 'ready before its files');
      hold.release();
      await closeKeep(page);
      await page.unrouteAll({ behavior: 'ignoreErrors' });
      assert.equal(await page.locator('[data-keep-partial]').count(), 0);
      await page.context().setOffline(true);
      await page.reload();
      await page.locator('.workbench .pattern-page img').first().waitFor();
      for (const [link, name] of [[facts.link, 'the scarf, added before'], [facts.later, 'the cowl, added during the download']]) {
        await page.locator('[data-pattern-switch]').selectOption(link);
        await painted(page, scope(link)).catch(error => { throw new Error(`offline, ${name} does not read: ${error.message}`); });
        assert.equal(await page.locator(`${scope(link)} [data-added-not-kept]`).count(), 0);
      }
      assert.equal(await page.locator('[data-added-remove]').count(), 0, 'Take out without a connection');
      await shot(page, 'desktop-added-offline');
      if (facts.chartLink) {
        await page.locator('[data-pattern-switch]').selectOption(facts.chartLink);
        await page.locator(`${scope(facts.chartLink)} [data-chart-reader][data-chart-where="${facts.chartWhere}"]`).waitFor();
        await shot(page, 'desktop-added-chart-offline');
      }
      await page.context().setOffline(false);
      facts.keeper = page;   // the copy is in this browser's own storage: the next steps go on in it
    });

    await step('partial', 'desktop: one added after the copy is called not kept, and Download again keeps it', async () => {
      const page = facts.keeper;
      assert(page, 'the browser that kept the copy');
      const mitts = await send(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: facts.mitts });
      assert.equal(mitts.status(), 201);
      facts.mitts_link = (await mitts.json()).pattern.id;
      await openProject(page);
      await page.locator('.offline-control[data-keep=partial]').waitFor();
      await page.locator('[data-pattern-switch]').selectOption(facts.mitts_link);
      await page.locator(`${scope(facts.mitts_link)} [data-added-not-kept]`).waitFor();
      await painted(page, scope(facts.mitts_link));
      await shot(page, 'desktop-added-not-kept');
      await keepFrom(page, 'Download again');
      await closeKeep(page);
      await page.locator(`${scope(facts.mitts_link)} [data-added-not-kept]`).waitFor({ state: 'detached' });
      await page.context().setOffline(true);
      await page.reload();
      await page.locator('.workbench .pattern-page img').first().waitFor();
      await page.locator('[data-pattern-switch]').selectOption(facts.mitts_link);
      await painted(page, scope(facts.mitts_link));
      await page.context().setOffline(false);
    });

    await step('remove', 'desktop: one taken out during the download goes, one added meanwhile is kept, and the copy is complete', async () => {
      const page = facts.keeper;
      assert(page, 'the browser that kept the copy');
      const socks = (await api(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: facts.socks })).pattern.id;
      await openProject(page);
      await page.locator('.offline-control[data-keep=partial]').waitFor();
      const hold = await holdFirstFile(page, pathname => pathname.includes(`/patterns/${socks}/assets/`));
      await keepFrom(page, 'Download again');
      await hold.held;
      assert.equal((await send(page, 'DELETE', linkAt(facts, socks))).status(), 200);
      facts.gloves_link = (await api(page, 'POST', `/api/projects/${facts.project}/patterns`, { recipe_id: facts.gloves })).pattern.id;
      hold.release();
      await closeKeep(page);
      await page.unrouteAll({ behavior: 'ignoreErrors' });
      await page.context().setOffline(true);
      await page.reload();
      await page.locator('.workbench .pattern-page img').first().waitFor();
      const offered = await page.locator('[data-pattern-switch] option').evaluateAll(items => items.map(item => item.value));
      assert(!offered.includes(socks), 'the one taken out is still offered');
      assert(offered.includes(facts.gloves_link), 'the one added meanwhile is missing');
      for (const link of [facts.gloves_link, facts.link]) {
        await page.locator('[data-pattern-switch]').selectOption(link);
        await painted(page, scope(link));
      }
      await page.context().setOffline(false);
    });

    await step('out', 'desktop: taken out again, the pattern stays in the library and the project as it was', async () => {
      const page = facts.keeper ?? await open(browser, 'desktop');
      facts.link ??= await linkOf(page, facts, facts.scarf);
      await openProject(page);
      await page.locator('[data-pattern-switch]').selectOption(facts.link);
      await page.locator(`${scope(facts.link)} [data-added-remove]`).click();
      await page.locator('.project-dialog.question .project-button--danger').click();
      await page.locator(scope(facts.link)).waitFor({ state: 'detached' });
      assert(!(await api(page, 'GET', `/api/projects/${facts.project}`)).patterns.some(item => item.id === facts.link));
      assert.equal((await send(page, 'GET', `/api/recipes/${facts.scarf}`)).status(), 200, 'the pattern stays in the library');
      assert.equal(own(await api(page, 'GET', `/api/projects/${facts.project}`)), facts.before, 'the project itself changed');
      await page.context().close();
    });
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(output, 'journey.json'), JSON.stringify({ steps, skipped, problems, requests }, null, 1));
  }
  assert.deepEqual(problems, [], 'problems in the browser');
  console.log(`${steps.length} steps passed${skipped.length ? `, ${skipped.length} not asked for` : ''}`);
}

run().catch(error => { console.error(error); process.exitCode = 1; });
