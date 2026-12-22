// Three people on one server, and nobody sees anything of the others: on no page, in no answer that their browser got, in
// none of six languages. Started by scripts/smoke_compose.py --suite privacy, which owns the disposable server. It can
// begin with an older image, in which a household shared everything ("earlier" runs there in place of "fresh", "hidden" after the upgrade and
// "given" after its records got their owners), and it recreates the container before "after".
//   node scripts/test-privacy-browser.cjs <fresh|earlier|hidden|given|before|after> <base url> <fixture.pdf> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { editPattern, readingMenu } = require('./reading.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
// `word` is in everything that a person makes, and nowhere else.
const owner = { username: 'privacy-owner', password: 'disposable-owner-password', word: 'thylacine' };
const ana = { username: 'ana', password: 'disposable-ana-password', word: 'zyxomma' };
const ben = { username: 'ben', password: 'disposable-ben-password', word: 'bandicoot' };
const PEOPLE = [owner, ana, ben];
const OLD = 'quagga';   // in what was shared before the upgrade
const LANGUAGES = { en: /household/i, de: /haushalt/i, es: /\bhogar/i, fr: /\bfoyer/i, hu: /háztartás/i, no: /husstand/i };
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [];
const problems = [];
const heard = new Map();   // page -> every answer of the server that it got
const id = () => crypto.randomUUID();

async function step(name, work) {
  const started = Date.now();
  let result;
  try { result = await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers ────────────────────────────────────────────────────────────────

/** Also remembers what the server says to this window, whether or not the page shows it. */
function watch(page) {
  page.setDefaultTimeout(12_000);
  heard.set(page, []);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  page.on('response', answer => {
    const url = answer.url().slice(base.length);
    if (!url.startsWith('/api/') || !/json|text|csv/.test(answer.headers()['content-type'] ?? '')) return;
    heard.get(page).push(answer.text().then(text => ({ url, text }), () => ({ url, text: '' })));
  });
}
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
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
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `privacy-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data, more = {}) => page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()), ...more });
async function api(page, method, url, data, more) {
  const answer = await send(page, method, url, data, more);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function poll(check, what, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
/** Shows one page of the app the way a person comes back to it. */
async function show(page, me, view, place = {}) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, ...place, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await page.waitForTimeout(200);
}
const press = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' }).filter({ visible: true }).first().click();
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title],img')].map(item => [item.value, item.getAttribute('aria-label'), item.title, item.alt].join(' ')).join('\n')}`);
const question = page => page.locator('[role=alertdialog]');
async function pattern(page, title, more = {}) {
  const made = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
    title, ...more, files: { name: 'p.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
  assert(made.ok(), await made.text());
  return (await made.json()).id;
}
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
/** The private notes box of the pattern on the screen (ST-157), opening the panel first if it is not already beside it. */
async function notesBox(page) {
  const box = page.locator('[data-pattern-notes-box]:visible').first();
  if (await box.count() === 0) {
    await readingMenu(page, '[data-read-notes]');   // in the reader's menu (ST-157)
    await page.waitForTimeout(250);
  }
  await box.waitFor();
  return box;
}
/** Everything fits, has a name and can be read. Nothing speaks of a household any more. */
async function measured(page, label, language = 'en') {
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture').flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  assert.doesNotMatch(await page.locator('main').innerText(), LANGUAGES[language], label);
}
/** Neither on the screen nor in what the server sent, at any time since this was last asked. Returns how many answers that was. */
async function nothingOf(page, words, label, besides) {
  const shown = await text(page);
  const answers = (await Promise.all(heard.get(page).splice(0))).filter(({ url }) => !besides?.test(url));
  for (const word of words) {
    assert(!shown.toLowerCase().includes(word), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word), `${label}: ${url} tells "${word}"`);
  }
  return answers.length;
}
const others = who => PEOPLE.filter(item => item !== who).map(item => item.word);

/** One of everything, each with the word of its person. They all bought the same yarn and have the same file. */
async function equip(page, { word }) {
  const ids = { me: await myId(page) };
  ids.pattern = await pattern(page, `${word} pattern`, { tags: `${word}-tag`, categories: `${word} category`, description: `${word} note` });
  // The name of a picture says something, too, and every address that is asked for is in the server's log.
  const picture = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
    title: `${word} picture`, files: { name: `${word} front.png`, mimeType: 'image/png', buffer: await page.screenshot({ clip: { x: 0, y: 0, width: 200, height: 200 } }) } } });
  assert(picture.ok(), await picture.text());
  ids.picture = `/api/recipes/${(await picture.json()).id}/images/${word}%20front.png`;
  assert.equal((await page.request.get(base + ids.picture)).status(), 200);
  ids.yarn = (await api(page, 'POST', '/api/yarns', undefined, { multipart: { name: `${word} yarn`, seller: `${word} shop` } })).id;
  ids.lot = (await api(page, 'POST', '/api/inventory', { type: 'yarn', unit: 'skein', name: `${word} cotton`, barcode: '4006381333931', location: `${word} shelf`, yarn_id: ids.yarn, quantity: '5', operation_id: id() })).id;
  ids.project = (await api(page, 'POST', '/api/projects', { recipe_id: ids.pattern, name: `${word} project`, status: 'active', creation_key: id() })).id;
  const at = `/api/projects/${ids.project}`;
  await api(page, 'POST', `${at}/counter-events`, { event_id: id(), kind: 'delta', counter: 'row', delta: 7 });
  await api(page, 'PUT', `${at}/notes`, { base_revision: 0, body: `${word} thought` });
  await api(page, 'PUT', `${at}/materials/${ids.lot}`, { operation_id: id(), quantity: '2', expected: '0' });
  await api(page, 'POST', `${at}/materials/${ids.lot}/use`, { operation_id: id(), quantity: '1', note: word });
  await api(page, 'POST', `${at}/records`, { op_id: id(), kind: 'reminder', id: id(), base_version: 0, set: { note: `${word} reminder`, due_at: '2026-01-01T10:00:00.000Z' } });
  await api(page, 'POST', '/api/shopping', { name: `${word} wish`, quantity: '3', unit: 'skein', basis: 'estimated', item_id: ids.lot, project_id: ids.project, operation_id: id() });
  await api(page, 'POST', '/api/import/text', { text: `${word} import`, title: `${word} import`, format: 'plain' });
  return ids;
}
const viewsOf = ids => ({
  home: {}, projects: {}, workbench: { activeView: 'projects', projectId: ids.project }, recipes: {}, pattern: { activeView: 'recipes', recipeId: ids.pattern },
  community: {}, inventory: {}, yarnDatabase: {}, yarn: { activeView: 'yarnDatabase', yarnId: ids.yarn }, shopping: {}, calculators: {}, stats: {}, help: {}, settings: {},
});
/** Every page, and where a person is offered things to choose from. */
async function tour(page, who, ids) {
  let answers = 0;
  for (const [view, place] of Object.entries(viewsOf(ids))) {
    await show(page, ids.me, view, place);
    answers += await nothingOf(page, others(who), `${who.username}, ${view}`);
  }
  const choices = [
    ['filters', 'recipes', {}, 'Filters'], ['new project', 'projects', {}, 'New project'], ['stash entry', 'inventory', {}, new RegExp(`${who.word} cotton`)],
    ['received', 'shopping', {}, 'Received'], ['waiting import', 'recipes', {}, /^Add pattern/],
  ];
  if (who === owner) choices.push(...['User Management', 'Backups', 'Live Logs', 'Pattern PDFs'].map(name => [name, 'settings', {}, new RegExp(`^${name}`)]));
  for (const [name, view, place, label] of choices) {
    await show(page, ids.me, view, place);
    await press(page, label);
    await page.waitForLoadState('networkidle').catch(() => undefined);
    await page.waitForTimeout(250);
    if (name === 'Live Logs') {   // they are there, and say what kind of request it was
      await page.request.get(base + ids.picture);
      await page.locator('.log-tab', { hasText: 'API' }).click();
      await page.locator('.log-line', { hasText: 'GET /api/recipes/{recipe_id}/images/{filename} HTTP/1.1" 200' }).first().waitFor();
      await shot(page, 'live-logs');
      const said = (await api(page, 'GET', '/api/admin/logs?source=uvicorn&lines=1000')).lines.join('\n');
      assert.match(said, /recipes\/\{recipe_id\}\/images\/\{filename\}/);
      for (const word of [...others(who), who.word, 'front.png']) assert(!said.includes(word), `the log tells "${word}"`);
    }
    answers += await nothingOf(page, others(who), `${who.username}, ${name}`);
  }
  // Their own things are there, so the pages were not just empty.
  await show(page, ids.me, 'inventory');
  await page.locator(`[data-lot="${ids.lot}"]`, { hasText: `${who.word} cotton` }).waitFor();
  assert(answers > 30, `only ${answers} answers were looked at`);
  return answers;
}

// ── On the version before, in which everything was shared ──────────────────

async function accounts(browser) {
  const admin = await open(browser);
  await setUp(admin, owner);
  await admin.locator('.login-btn').click();
  await admin.locator('.app-shell').waitFor();
  for (const who of [ana, ben]) await addMember(admin, base, who);
  return admin;
}

// Without an older image there is nothing from before: only the three people.
async function fresh(browser) {
  await step('three accounts', async () => {
    await accounts(browser);
    fs.writeFileSync(factsFile, '{}');
  });
}

async function earlier(browser) {
  await step('a household that shares its patterns and stock', async () => {
    const admin = await accounts(browser);
    const [second, third] = [await open(browser, ana), await open(browser, ben)];
    const facts = { blanket: await pattern(admin, `${OLD} blanket`, { tags: `${OLD}-tag` }), cowl: await pattern(second, `${OLD} cowl`) };
    facts.lot = (await api(admin, 'POST', '/api/inventory', { type: 'yarn', unit: 'skein', name: `${OLD} wool`, quantity: '8', operation_id: id() })).id;
    facts.project = (await api(second, 'POST', '/api/projects', { recipe_id: facts.blanket, name: `${ana.word} older`, status: 'active', creation_key: id() })).id;
    await api(second, 'POST', `/api/projects/${facts.project}/counter-events`, { event_id: id(), kind: 'delta', counter: 'row', delta: 12 });
    await api(second, 'PUT', `/api/projects/${facts.project}/materials/${facts.lot}`, { operation_id: id(), quantity: '3', expected: '0' });
    await api(second, 'POST', `/api/projects/${facts.project}/materials/${facts.lot}/use`, { operation_id: id(), quantity: '1', note: `${ana.word} sleeve` });
    facts.entry = (await api(third, 'POST', '/api/shopping', { name: `${OLD} buttons`, quantity: '5', unit: 'each', basis: 'estimated', operation_id: id() })).entries[0].id;
    for (const [who, page] of [[owner, admin], [ana, second], [ben, third]]) facts[who.username] = await myId(page);
    const seen = (await api(third, 'GET', '/api/recipes')).recipes.map(item => item.title).sort();
    fs.writeFileSync(factsFile, JSON.stringify(facts));
    return { ben_saw: seen };
  });
}

// ── After the upgrade, before anybody said whose the old records are ───────

const WAITING = 'have no known owner yet';
async function hidden(browser, facts) {
  const small = phase !== 'before';
  for (const who of PEOPLE) {
    await step(`${who.username} sees nothing of what was shared`, async () => {
      const page = await open(browser, who, small ? 'phone' : 'desktop');
      for (const view of ['recipes', 'inventory', 'shopping', 'yarnDatabase', 'stats', 'settings']) {
        await show(page, facts[who.username], view);
        // A project keeps the name of the version that it is pinned to, and it was hers all the time.
        await nothingOf(page, [OLD], `${who.username}, ${view}`, who === ana ? /^\/api\/projects\?/ : undefined);
      }
      await show(page, facts[who.username], 'recipes');
      assert.equal(await page.getByText(WAITING).count(), who === owner ? 1 : 0, 'only an administrator is told that something waits');
      await measured(page, `${who.username}, empty library`);
      await shot(page, `hidden-${who.username}`);
      await page.context().close();
    });
  }
  await step('the notice about old records, in six languages', async () => {
    const page = await open(browser, owner, 'narrow');
    for (const language of Object.keys(LANGUAGES)) {
      await api(page, 'PUT', '/api/auth/settings', { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' });
      await show(page, facts[owner.username], 'recipes');
      const said = await page.locator('.library-empty .project-note').innerText();
      assert.match(said, /python -m app\.cli ownership-report/);
      assert.equal(await page.evaluate(() => document.documentElement.lang), language);
      await measured(page, `${language}: old records wait`, language);
      if (language === 'de') await shot(page, 'hidden-de-narrow');
    }
    await api(page, 'PUT', '/api/auth/settings', { theme: 'light', language: 'en', currency: 'EUR', colour_theme: 'studio' });
    await page.context().close();
  });
  await step('a project from that time goes on, with its own version of the pattern', async () => {
    const page = await open(browser, ana);
    await show(page, facts.ana, 'projects', { projectId: facts.project });
    await page.locator('.workbench-title h1', { hasText: `${ana.word} older` }).waitFor();
    await page.getByText('The pattern is not in your library.').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Open pattern' }).count(), 0);
    await page.locator('.workbench-pattern img').first().waitFor();
    const note = await page.locator('[data-earlier=skein]').innerText();
    assert.match(note, /Held: 2 skeins\. Used: 1 skein\./);
    assert.equal(await page.locator('.material[data-material]').count(), 0);
    const row = page.locator('.workbench-counters [data-counter=row]');
    await row.locator('.counter-step--add').click();
    await row.locator('.counter-value', { hasText: '13' }).waitFor();
    await page.locator('[data-save=saved]').waitFor();
    await measured(page, 'an older project');
    await shot(page, 'hidden-project');
    await page.context().close();
  });
}

/** What the mapping of scripts/smoke_compose.py gave: blanket and wool to the administrator, the cowl to ana, the buttons to ben. */
async function given(browser, facts) {
  await step('everybody has what was given to them, and only that', async () => {
    const have = { [owner.username]: ['blanket', 'wool'], ana: ['cowl'], ben: ['buttons'] };
    for (const who of PEOPLE) {
      const page = await open(browser, who);
      const all = [];
      for (const view of ['recipes', 'inventory', 'shopping']) {
        await show(page, facts[who.username], view);
        all.push(await page.locator('main').innerText());
      }
      const words = ['blanket', 'cowl', 'wool', 'buttons'].filter(word => all.join('\n').includes(`${OLD} ${word}`));
      assert.deepEqual(words.sort(), have[who.username].sort(), who.username);
      assert.equal(await page.getByText(WAITING).count(), 0);
      if (who === owner) {
        await show(page, facts[who.username], 'inventory');
        await page.locator(`[data-lot="${facts.lot}"]`).click();
        await page.locator('.lot-entry', { hasText: 'entered by somebody else while the stash was shared' }).first().waitFor();
        await nothingOf(page, [ana.word, 'ana,'], 'the history of a lot that was shared');
        await shot(page, 'given-lot');
      }
      await page.context().close();
    }
  });
  await step('a project whose pattern went to somebody else can be deleted where it is', async () => {
    const page = await open(browser, ana, 'phone');
    await show(page, facts.ana, 'projects', { projectId: facts.project });
    await page.getByText('The pattern is not in your library.').waitFor();
    await page.locator('.workbench-more').click();
    await press(page, 'Delete this project');
    await question(page).waitFor();
    await shot(page, 'given-delete');
    await question(page).getByRole('button', { name: 'Delete this project' }).click();
    await page.locator('.projects-page').waitFor();
    assert.equal((await send(page, 'GET', `/api/projects/${facts.project}`)).status(), 404);
    assert(!(await text(page)).includes(`${ana.word} older`));
    await page.context().close();
    const admin = await open(browser, owner);
    assert.equal((await send(admin, 'GET', `/api/recipes/${facts.blanket}`)).status(), 200, 'the pattern is its owner’s as before');
    await admin.context().close();
  });
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser, facts) {
  const pages = {};
  await step('three people with the same things', async () => {
    for (const who of PEOPLE) {
      pages[who.username] = await open(browser, who, who === ben ? 'phone' : 'desktop');
      facts[`has-${who.username}`] = await equip(pages[who.username], who);
    }
    fs.writeFileSync(factsFile, JSON.stringify(facts));
  });
  await step('no page and no answer tells anything of the others', async () => ({
    answers: Object.fromEntries(await Promise.all(PEOPLE.map(async who => [who.username, await tour(pages[who.username], who, facts[`has-${who.username}`])]))) }));

  await step('what is not yours answers like what does not exist', async () => {
    const theirs = facts['has-ana'];
    for (const who of [owner, ben]) for (const at of ['/api/recipes/', '/api/projects/', '/api/inventory/', '/api/yarns/']) {
      const kind = { '/api/recipes/': 'pattern', '/api/projects/': 'project', '/api/inventory/': 'lot', '/api/yarns/': 'yarn' }[at];
      const [real, made] = [await send(pages[who.username], 'GET', at + theirs[kind]), await send(pages[who.username], 'GET', `${at}${id()}`)];
      assert.deepEqual([real.status(), await real.text()], [404, await made.text()], `${who.username} ${at}`);
    }
  });

  await step('a pattern in use says how many projects of one’s own it has, and a project can be deleted from its page', async () => {
    const page = pages.ana, ids = facts['has-ana'];
    const extra = (await api(page, 'POST', '/api/projects', { recipe_id: ids.pattern, name: `${ana.word} second`, status: 'active', creation_key: id() })).id;
    await show(page, ids.me, 'recipes', { recipeId: ids.pattern });
    // In the viewer's "More actions" menu since e5d7b5e (stale selector, fixed with ST-156, which changes this suite).
    await editPattern(page);   // ST-159: Delete is in the editor's menu, behind Edit in My Studio
    await page.locator('[data-viewer-action-menu] > summary').click();
    await press(page, 'Delete pattern');
    await question(page).waitFor();
    // Since e5d7b5e the question offers to keep or delete them; the count is still only of her own projects.
    assert.match(await question(page).innerText(), /Projects using this pattern: 2\. They can keep their saved version\./);
    await shot(page, 'delete-in-use');
    await page.keyboard.press('Escape');
    await show(page, ids.me, 'projects', { projectId: extra });
    await press(page, 'Delete this project');
    await question(page).getByRole('button', { name: 'Delete this project' }).click();
    await page.locator('.projects-page').waitFor();
    assert.equal(await page.locator('.project-card', { hasText: `${ana.word} second` }).count(), 0);
    assert.equal((await send(page, 'GET', `/api/projects/${extra}`)).status(), 404);
  });

  await step('private notes on a pattern need no project, come back after a reload, and are nobody else’s', async () => {
    const page = pages.ana, ids = facts['has-ana'];
    const alone = await pattern(page, `${ana.word} unstarted`);   // nothing was ever started on this one
    facts.notesAlone = alone;
    await show(page, ids.me, 'recipes', { recipeId: alone });
    await (await notesBox(page)).fill(`${ana.word} errata: round 7 is 12 sc`);
    await poll(async () => (await api(page, 'GET', `/api/recipes/${alone}/notes`)).body.includes('round 7'), 'the note reaches the server');
    await shot(page, 'pattern-notes');
    await show(page, ids.me, 'recipes', { recipeId: alone });
    assert.match(await (await notesBox(page)).inputValue(), /errata: round 7 is 12 sc/);
    assert.deepEqual((await api(page, 'GET', `/api/projects?recipe_id=${alone}`)).projects, [], 'reading and noting needs no project');
    // ben finds nothing of it, cannot write on it, and her words are in no answer his browser gets.
    for (const [method, data] of [['GET', undefined], ['PUT', { base_revision: 0, body: 'mine now' }]]) {
      assert.equal((await send(pages.ben, method, `/api/recipes/${alone}/notes`, data)).status(), 404, method);
    }
    await show(pages.ben, facts['has-ben'].me, 'recipes', { recipeId: facts['has-ben'].pattern });
    await nothingOf(pages.ben, [ana.word], 'ben at his own pattern');
  });

  await step('notes on a text pattern, and the newest words kept through another window, a lost answer and the limit', async () => {
    const page = pages.ana, ids = facts['has-ana'];
    // ST-157 review R2: a pattern that is only text has its notes too, beside the text.
    const made = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
      title: `${ana.word} written`, files: { name: 'written.txt', mimeType: 'text/plain', buffer: Buffer.from('Row 1: ch 20\nRow 2: sc across') } } });
    assert(made.ok(), await made.text());
    const written = (await made.json()).id;
    const at = `/api/recipes/${written}/notes`;
    const saved = async () => (await api(page, 'GET', at)).body;
    await show(page, ids.me, 'recipes', { recipeId: written });
    await page.locator('.text-version-panel').filter({ hasText: 'ch 20' }).waitFor();
    const box = await notesBox(page);
    const state = () => page.locator('[data-pattern-notes-state]').getAttribute('data-pattern-notes-state');
    // R1: a save held on its way, newer words typed meanwhile, and another window that changed the notes before it
    // arrived. The other window is the test's own request, which the page's route does not see.
    let release, puts = 0, hold = true;
    let held = new Promise(resolve => { release = resolve; });
    await page.route(`**${at}`, async route => {
      if (route.request().method() === 'PUT') { puts += 1; if (hold) { hold = false; await held; } }
      await route.continue();
    });
    await box.fill('first words');
    await poll(async () => puts === 1, 'the first save is on its way');
    await box.fill('first words, and newer ones');
    await api(page, 'PUT', at, { base_revision: 0, body: 'from another window' });
    release();
    const both = 'from another window\n\nfirst words, and newer ones';
    await poll(async () => (await saved()) === both, 'both texts, with the newer words, on the server', 15);
    await poll(async () => (await state()) === 'saved', 'saved');
    assert.equal(await box.inputValue(), both, 'the newer words left the box');
    // A save that arrives but whose answer is lost: asked again, and nothing is added twice.
    await page.unroute(`**${at}`);
    let lost = 0;
    await page.route(`**${at}`, async route => {
      if (route.request().method() === 'PUT' && lost === 0) { lost += 1; await route.fetch(); await route.abort('connectionreset'); return; }
      await route.continue();
    });
    await box.fill('one line, sent once');
    await poll(async () => (await state()) === 'offline', 'the answer never came');
    assert.equal(await saved(), 'one line, sent once', 'the lost answer was a save all the same');
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await poll(async () => (await state()) === 'saved', 'saved again');
    assert.equal(await saved(), 'one line, sent once', 'asked twice, added twice');
    assert.equal(await box.inputValue(), 'one line, sent once');
    // Two long versions are over the limit together: kept whole, shown as too long, and nothing goes until it is shorter.
    await page.unroute(`**${at}`);
    puts = 0; hold = true;
    held = new Promise(resolve => { release = resolve; });
    await page.route(`**${at}`, async route => {
      if (route.request().method() === 'PUT') { puts += 1; if (hold) { hold = false; await held; } }
      await route.continue();
    });
    const theirs = 'b'.repeat(60_000), mine = 'a'.repeat(50_000);
    const before = (await api(page, 'GET', at)).revision;
    await box.fill(mine);
    await poll(async () => puts === 1, 'the long save is on its way');
    await api(page, 'PUT', at, { base_revision: before, body: theirs });
    release();
    await poll(async () => (await state()) === 'long', 'too long, said so');
    assert.equal((await box.inputValue()).length, theirs.length + 2 + mine.length, 'the two together were cut');
    await page.waitForTimeout(1500);
    assert.equal(puts, 1, 'a text over the limit was sent');
    assert.equal(await saved(), theirs);
    await box.fill('short again');
    await poll(async () => (await saved()) === 'short again', 'the shorter text is saved');
    await page.unroute(`**${at}`);
    // Closed, opened again and reloaded, it is still there; no project; and another pattern has its own notes.
    await page.locator('[data-reading-notes] .reading-aside-head button').click();
    assert.equal(await (await notesBox(page)).inputValue(), 'short again');
    await show(page, ids.me, 'recipes', { recipeId: written });
    await page.locator('.text-version-panel').filter({ hasText: 'ch 20' }).waitFor();
    assert.equal(await (await notesBox(page)).inputValue(), 'short again');
    assert.deepEqual((await api(page, 'GET', `/api/projects?recipe_id=${written}`)).projects, [], 'notes on a text need no project');
    await show(page, ids.me, 'recipes', { recipeId: facts.notesAlone });
    assert.match(await (await notesBox(page)).inputValue(), /errata: round 7 is 12 sc$/, 'another pattern shows these notes');
    await shot(page, 'pattern-notes-text');
  });

  await step('somebody else at the same browser: what was on its way is refused, and nothing stays behind', async () => {
    const context = await browser.newContext({ viewport: SIZES.desktop, reducedMotion: 'reduce' });
    const page = await context.newPage();
    watch(page);
    await page.goto(base);
    await signIn(page, ana);
    await show(page, facts['has-ana'].me, 'shopping');
    await press(page, 'Add an entry');
    const form = page.locator('.project-dialog[role=dialog]').last();
    await form.getByLabel('What').first().fill(`${ana.word} late`);
    await form.getByRole('spinbutton').or(form.locator('input[inputmode=decimal]')).first().fill('1');
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/shopping', async route => { if (route.request().method() === 'POST') await held; await route.continue(); });
    await form.locator('footer button[type=submit]').click();
    // ben signs in, in another tab of the same browser, while ana's entry is still on its way.
    const tab = await context.newPage();
    watch(tab);
    await tab.goto(base);
    await tab.locator('.app-shell').waitFor();
    await tab.evaluate(async () => {
      const csrf = document.cookie.split('; ').find(item => item.startsWith('knitting_csrf='))?.slice(14);
      await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': decodeURIComponent(csrf ?? ''), 'Content-Type': 'application/json' }, body: '{}' });
    });
    const entered = await context.request.post(`${base}/api/auth/login`, { data: { username: ben.username, password: ben.password } });
    assert.equal(entered.status(), 200);
    heard.get(tab).length = 0;
    await Promise.all(heard.get(page).splice(0));
    release();
    await tab.reload();
    await tab.locator('.app-shell').waitFor();
    for (const view of ['shopping', 'inventory', 'projects', 'recipes']) {
      await show(tab, facts['has-ben'].me, view);
      await nothingOf(tab, others(ben), `ben after ana, ${view}`);
    }
    await page.waitForTimeout(500);
    await nothingOf(page, [], 'the first window');
    await poll(async () => !(await text(page)).includes(`${ana.word} wish`), 'the first window does not go on showing the list of ana');
    for (const who of [ana, ben]) assert(!(await (await send(pages[who.username], 'GET', '/api/shopping')).text()).includes('late'), `nothing was added to the list of ${who.username}`);
    await context.close();
  });

  await step('six languages fit on a phone, and none speaks of a household', async () => {
    const admin = await open(browser, owner, 'phone');
    const page = await open(browser, ana, 'phone');
    for (const language of Object.keys(LANGUAGES)) {
      for (const one of [admin, page]) await api(one, 'PUT', '/api/auth/settings', { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' });
      for (const view of ['inventory', 'shopping', 'stats', 'workbench', 'recipes', 'help']) {
        await show(page, facts['has-ana'].me, view, viewsOf(facts['has-ana'])[view]);
        if (view === 'workbench') await page.locator('.workbench-tabs [data-panel="materials"]').click();   // shown on a phone once the project's yarn is known (ST-156)
        for (const size of ['phone', 'narrow']) {
          await page.setViewportSize(SIZES[size]);
          await page.waitForTimeout(120);
          await measured(page, `${language} ${size} ${view}`, language);
        }
        await page.setViewportSize(SIZES.phone);
        if (['shopping', 'stats', 'workbench'].includes(view)) await shot(page, `${language}-${view}`);
      }
      await show(admin, facts['has-privacy-owner'].me, 'settings');
      await admin.locator('.settings-page button', { hasText: { en: 'User Management', de: /Benutzer/, es: /Usuarios|usuarios/, fr: /utilisateurs/i, hu: /Felhasználó/, no: /Bruker/ }[language] }).first().click();
      await admin.locator('.household-list').waitFor();
      await measured(admin, `${language} users`, language);
    }
    for (const one of [admin, page]) { await api(one, 'PUT', '/api/auth/settings', { theme: 'light', language: 'en', currency: 'EUR', colour_theme: 'studio' }); await one.context().close(); }
  });
}

async function after(browser, facts) {
  await step('in the new container everything is there, and still nobody sees the others', async () => ({
    answers: Object.fromEntries(await Promise.all(PEOPLE.map(async who => [who.username, await tour(await open(browser, who, who === ben ? 'desktop' : 'phone'), who, facts[`has-${who.username}`])]))) }));
  await step('files that a person takes along have only what is theirs', async () => {
    for (const who of PEOPLE) {
      const page = await open(browser, who), ids = facts[`has-${who.username}`];
      for (const url of ['/api/inventory/export.csv', '/api/shopping/export.csv', `/api/projects/${ids.project}/materials.csv`, `/api/recipes/${ids.pattern}/export?format=json`]) {
        const answer = await send(page, 'GET', url);
        const content = await answer.text();
        assert(answer.ok() && content.includes(who.word), `${who.username} ${url}: ${answer.status()}`);
        for (const word of others(who)) assert(!content.includes(word), `${who.username} ${url} has "${word}"`);
      }
      await page.context().close();
    }
  });
  await step('nothing without signing in', async () => {
    const stranger = await browser.newContext();
    for (const url of ['/api/recipes', '/api/projects', '/api/inventory', '/api/shopping', '/api/stats', `/api/recipes/${facts['has-ana'].pattern}/pdf`, `/api/recipes/${facts['has-ana'].pattern}/thumbnail`]) {
      assert.equal((await stranger.request.get(base + url)).status(), 401, url);
    }
    await stranger.close();
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    await { fresh, earlier, hidden, given, before, after }[phase](browser, ['fresh', 'earlier'].includes(phase) ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8')));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(context => context.pages()).entries()) await page.screenshot({ path: path.join(output, `FAILED-${phase}-${index}.png`) }).catch(() => undefined);
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
