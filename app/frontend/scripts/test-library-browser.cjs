// Importing, finding, reading, editing, pinning and exporting patterns in a real browser against the built container.
// Started by scripts/smoke_compose.py --suite library, which owns the disposable server, runs a pretend pattern site next
// to it, recreates the server between the phases and looks inside the downloaded files afterwards.
//   node scripts/test-library-browser.cjs <before|after> <base url> <fixture folder> <output dir>
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { editPattern, readingMenu } = require('./reading.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, base, fixtures, output] = process.argv.slice(2);
const owner = { username: 'library-owner', password: 'disposable-smoke-password' };
const member = { username: 'library-member', password: 'another-disposable-smoke-password' };
const factsFile = path.join(output, 'facts.json');
const downloads = path.join(output, 'downloads');
const steps = [];
const problems = [];
const fixture = name => ({ name, mimeType: 'application/octet-stream', buffer: fs.readFileSync(path.join(fixtures, name)) });
const sha = data => createHash('sha256').update(data).digest('hex');

const WHALE = 'Tiny whale *US terms*\nHook size: 3,5 mm\n\nRnd 1: 6 sc in MR [6]\n   *sc 1, inc* × 6 – blå 🧶\n\n'
  + Array.from({ length: 60 }, (_, index) => `Rnd ${index + 2}: sc around in jellyfish yarn (12)`).join('\n\n') + '\n';
const HOSTILE = '# Strømpe\n\n<script>window.stolen = 1</script><img src=x onerror="window.stolen = 2">\n\n[go](javascript:window.stolen=3) ![p](http://10.0.0.5/y.png)\n\n'
  + '| Rnd | Sts |\n|---|---|\n| 1 | 6 |\n\n1. Ch 4\n2. Turn\n';

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, who, { mobile = false } = {}) {
  const context = await browser.newContext({ viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 860 }, isMobile: mobile, hasTouch: mobile });
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
const shot = async (page, name) => { await page.waitForTimeout(350); await page.screenshot({ path: path.join(output, `library-${name}.png`), animations: 'disabled' }); };
async function fits(page, label) {
  const wide = await page.evaluate(() => {
    const boxes = [document.documentElement, ...document.querySelectorAll('.project-dialog, .project-dialog-body, .iw-modal, .iw-form, .add-patterns, .iw-text, .workbench, .pattern-scroll, .text-version-panel, .mobile-panel-body, .iw-footer')];
    return boxes.filter(box => box.clientWidth && box.scrollWidth > box.clientWidth + 1).map(box => `${box.className || box.tagName} ${box.scrollWidth} > ${box.clientWidth}`);
  });
  assert.deepEqual(wide, [], `${label}: wider than the screen`);
}
async function send(page, method, url, data) {
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'knitting_csrf');
  return page.request.fetch(base + url, { method, data, headers: csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf.value) } : {} });
}
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
/** One way to add patterns: a button on a wide screen, a labelled choice on a phone (ST-135). */
async function way(box, label) {
  const choice = box.locator('[data-import-way-select] select');
  await choice.waitFor({ state: 'attached' });   // both are drawn together; the screen's width decides which is shown
  if (await choice.isVisible()) await choice.selectOption({ label }); else await button(box, label).click();
}
const dialog = (page, title) => page.getByRole('dialog', { name: title, exact: true });
const menu = (page, label) => page.locator('.desktop-nav-item:visible', { hasText: label }).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
const card = (page, title) => page.locator('.recipe-card', { has: page.locator('.recipe-card-title', { hasText: new RegExp(`^${title}$`) }) });
const wizard = page => page.locator('.iw-modal');
const title = page => page.locator('#iw-title');
const article = page => page.locator('.text-version-panel .recipe-markdown');

/** On a phone an open pattern has its own bar in place of the menu. */
async function leavePattern(page) {
  // ST-159: from Edit the first Back goes to reading, and the next one closes the pattern.
  for (let step = 0; step < 2 && await page.locator('.viewer').count(); step += 1) await page.locator('.mobile-nav-back:visible, .viewer-back:visible').first().click();
}
async function library(page) {
  await leavePattern(page);
  if(await page.locator('.library').isVisible())return;
  await workshop(page,'recipes');
  await page.locator('.library-meta .recipe-count').waitFor();
}
async function workshop(page,section){
  await place(page,section);   // ST-159: the patterns in My Library, the projects in My Studio
}
async function pattern(page, name) {
  await library(page);
  await card(page, name).click();
  await page.locator('.viewer').waitFor();
  // These cases exercise original files and their edits: in Edit since ST-157; native import is checked by the import suite.
  await editPattern(page);
  const source = page.locator('[data-native-source]');
  if (await source.count()) await source.click();
}
async function startImport(page) {
  await library(page);
  await page.locator('button:visible', { hasText: 'Add Pattern' }).first().click();
  await wizard(page).waitFor();
}
/** Saves the item that is shown, whatever its place in the queue. */
async function save(page, name) {
  await page.waitForFunction(value => document.querySelector('#iw-title')?.value === value, name);
  await button(wizard(page), /Save (?:& next|and open)/).click();
  await page.waitForFunction(value => document.querySelector('#iw-title')?.value !== value, name);
}
const finish = async page => {
  await page.waitForFunction(()=>!document.querySelector('.iw-modal')||document.querySelector('.iw-modal .iw-centered .iw-btn-primary'));
  if(await wizard(page).count())await wizard(page).locator('.iw-btn-primary',{hasText:'Close'}).click();
};

async function openExport(page, mobile) {
  if (mobile) { await page.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'actions' }))); await page.locator('.mobile-panel--open .mobile-action-row', { hasText: 'Export' }).click(); }
  else {
    await readingMenu(page, '.viewer-action-btn[aria-label="Export"]');   // ST-159: in the Share and export group while reading
  }
  await dialog(page, 'Export').waitFor();
}
/** Downloads through the dialog and keeps the file under a name of our own. */
async function download(page, format, as) {
  const box = dialog(page, 'Export');
  await box.locator(`[data-format="${format}"] input`).check();
  const [file] = await Promise.all([page.waitForEvent('download'), button(box, 'Save file').click()]);
  await box.getByText('The file was handed to your browser to save.').waitFor();
  const target = path.join(downloads, as);
  await file.saveAs(target);
  return { name: file.suggestedFilename(), data: fs.readFileSync(target) };
}
const close = box => button(box.locator('footer'), /^(Close|Cancel)$/).click();

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  fs.mkdirSync(downloads, { recursive: true });
  const page = await open(browser);
  const facts = { whale: sha(WHALE), hostile: sha(HOSTILE) };

  await step('setup: two people, no AI', async () => {
    await setUp(page, owner);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
    await addMember(page, base, member);
  });

  await step('choose files: kinds, limits and what is left out', async () => {
    await startImport(page);
    const input = wizard(page).locator('input[type=file][accept]').first();
    await input.setInputFiles([
      { name: 'whale.txt', mimeType: 'text/plain', buffer: Buffer.from(WHALE) },
      { name: 'stocking.md', mimeType: 'text/markdown', buffer: Buffer.from(HOSTILE) },
      fixture('pattern.pdf'), fixture('scanned.pdf'),
      { name: 'huge.txt', mimeType: 'text/plain', buffer: Buffer.alloc(1_100_000, 'sc ') },
      { name: 'broken.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 nothing here') },
      { name: 'letter.docx', mimeType: 'application/octet-stream', buffer: Buffer.from('PK') },
    ]);
    await wizard(page).getByText('Patterns found: 6').waitFor();
    await wizard(page).getByRole('alert').filter({ hasText: 'letter.docx' }).waitFor();
    await fits(page, 'chosen files');
    await shot(page, 'desktop-01-files');
    await button(wizard(page), 'Start import').click();
    const failures = wizard(page).getByRole('alert').filter({ hasText: 'huge.txt' });
    await failures.waitFor({ timeout: 60_000 });
    assert.deepEqual((await failures.locator('li').allInnerTexts()).map(text => text.split(':')[0]).sort(), ['broken.pdf', 'huge.txt']);
    await shot(page, 'desktop-02-failures');
    await button(failures, 'Continue').click();
    await title(page).waitFor();
    assert.equal(await page.locator('.iw-queue-item').count(), 4);
  });

  await step('nothing is in the library before it is confirmed, and another person cannot reach it', async () => {
    assert.equal((await api(page, 'GET', '/api/recipes')).total, 0);
    facts.waiting = (await api(page, 'GET', '/api/import/queue')).items.map(item => item.recipe_id);
    const other = await open(browser, member);
    for (const id of facts.waiting) for (const part of ['', '/text-version', '/export?format=json', '/originals', '/thumbnail']) {
      assert.equal((await send(other, 'GET', `/api/recipes/${id}${part}`)).status(), 404, part);
    }
    assert.deepEqual((await api(other, 'GET', '/api/import/queue')).items, []);
    await other.context().close();
  });

  await step('look through: drafts are kept, details are stated by the person', async () => {
    await page.locator('.iw-queue-item', { hasText: 'whale' }).click();
    await page.waitForFunction(() => document.querySelector('.iw-text .pattern-plain')?.textContent.includes('*sc 1, inc* × 6 – blå 🧶'));
    assert.equal(await page.locator('[data-detail=hook_sizes]').inputValue(), '3,5 mm', 'proposed from the text');
    assert.equal(await page.locator('[data-detail=designer]').inputValue(), '', 'unknown stays unknown');
    await title(page).fill('Tiny whale');
    await page.locator('[data-detail=designer]').fill('Ida Berg');
    await page.locator('[data-detail=difficulty]').selectOption('easy');
    await fits(page, 'text review');
    await shot(page, 'desktop-03-review-text');
    await page.locator('.iw-queue-item', { hasText: 'scanned' }).click();
    await wizard(page).getByText('These pages are pictures.').waitFor();
    await page.locator('.iw-queue-item', { hasText: 'Tiny whale' }).click();
    assert.equal(await title(page).inputValue(), 'Tiny whale');
    assert.equal(await page.locator('[data-detail=designer]').inputValue(), 'Ida Berg');
    await save(page, 'Tiny whale');
    for (const [at, name] of [['stocking', 'Stocking'], ['pattern', 'Square'], ['scanned', 'Old scan']]) {
      await page.locator('.iw-queue-item', { hasText: at }).click();
      await title(page).fill(name);
      if (at === 'pattern') await wizard(page).getByText('The text in this PDF can be read and searched.').waitFor();
      await save(page, name);
    }
    await wizard(page).getByText('All done!').waitFor();
    await finish(page);
    assert.equal((await api(page, 'GET', '/api/recipes')).total, 4);
  });

  await step('pictures become the ordered pages of one pattern', async () => {
    await startImport(page);
    await wizard(page).locator('input[type=file][accept]').first().setInputFiles(['page-10.png', 'page-2.webp', 'page-1.jpg'].map(fixture));
    await wizard(page).getByText('page-1.jpg, page-2.webp, page-10.png').waitFor();
    await button(wizard(page), 'Start import').click();
    await title(page).waitFor();
    await title(page).fill('Photo shawl');
    await button(wizard(page), 'Rotate right').click();
    await page.waitForLoadState('networkidle');
    await save(page, 'Photo shawl');
    await finish(page);
  });

  await step('paste text: the same content again is noticed', async () => {
    await startImport(page);
    await way(wizard(page), 'Paste text');
    await wizard(page).getByLabel('Pattern name').fill('Pasted whale');
    await wizard(page).getByLabel('Pattern text').fill(WHALE);
    await shot(page, 'desktop-04-paste');
    await button(wizard(page), 'Look at it first').click();
    await title(page).waitFor();
    await button(wizard(page), /Save (?:& next|and open)/).click();
    const question = page.locator('.iw-dup-warning');
    await question.locator('[data-duplicate=content_duplicates]', { hasText: 'Tiny whale' }).waitFor();
    await shot(page, 'desktop-05-duplicate');
    await button(question, 'Open').click();
    await page.locator('.viewer-read-title:visible', { hasText: 'Tiny whale' }).waitFor();   // it opens to read (ST-157)
    // The other one still waits, and can be given up or kept.
    await startImport(page);
    await page.waitForFunction(() => document.querySelector('#iw-title')?.value === 'Pasted whale');
    await button(wizard(page), 'Skip').click();
    await wizard(page).locator('.iw-skip-confirm .iw-btn-danger').click();
    await wizard(page).getByText('All done!').waitFor();
    await finish(page);
    assert.equal((await api(page, 'GET', '/api/recipes')).total, 5);
  });

  await step('web address: blocked, login, empty, missing and unsupported pages import nothing', async () => {
    await startImport(page);
    await way(wizard(page), 'Web address');
    const address = wizard(page).getByLabel('Address of a pattern page or file');
    for (const [route, outcome] of [['robot', 'blocked'], ['members', 'login'], ['empty', 'no_text'], ['nothing', 'missing'], ['film.mp4', 'unsupported']]) {
      await address.fill(`http://patterns.test/${route}`);
      await button(wizard(page), 'Look at it first').click();
      await wizard(page).locator(`[data-outcome=${outcome}]`).waitFor();
      if (outcome === 'login') await shot(page, 'desktop-06-login-page');
    }
    await address.fill('http://127.0.0.1:8080/api/health');
    await button(wizard(page), 'Look at it first').click();
    await wizard(page).getByRole('alert').filter({ hasText: 'cannot be opened from your server' }).waitFor();
    assert.deepEqual((await api(page, 'GET', '/api/import/queue')).items, []);
  });

  await step('web address: preview, edit, confirm', async () => {
    await wizard(page).getByLabel('Address of a pattern page or file').fill('http://patterns.test/sunburst');
    await button(wizard(page), 'Look at it first').click();
    await title(page).waitFor();
    assert.equal(await title(page).inputValue(), 'Sunburst square');
    await wizard(page).getByText('Pictures on the page that are not copied: 2').waitFor();
    assert.equal(await page.locator('[data-detail=designer]').inputValue(), 'Nora Lind');
    assert.equal(await page.locator('[data-detail=source_url]').inputValue(), 'http://patterns.test/sunburst');
    const text = await page.locator('.iw-text .recipe-markdown').innerText();
    assert(text.includes('Round 3:') && !/window\.|Newsletter|hidden words/.test(text), text.slice(0, 400));
    await shot(page, 'desktop-07-page-preview');
    await button(wizard(page), 'Edit text').click();
    const field = page.locator('.iw-text textarea');
    const originalText = await field.inputValue();
    const scope = wizard(page).getByLabel('Text to bring in', {exact:true});
    await scope.selectOption({label:'Instructions'});
    const chosen = await field.inputValue();
    assert(chosen.startsWith('## Instructions\n'), 'code-point offsets include the emoji before this section');
    assert(chosen.includes('Round 3:') && !chosen.includes('Background outside'));
    assert.equal(await page.locator('[data-detail=hook_sizes]').inputValue(), '4 mm', 'other pattern details stay');
    await field.fill(chosen+'A personal finishing note.\n');
    const editedText = await field.inputValue();
    await scope.selectOption('all');
    const replace = page.getByRole('alertdialog').filter({has:page.getByRole('heading',{name:'Replace your edited text?',exact:true})});
    await replace.waitFor(); await button(replace, 'Cancel').click();
    assert.equal(await field.inputValue(),editedText);
    assert.equal(await scope.inputValue(),'edited');
    await scope.selectOption('all');
    await button(replace, 'Use this text').click();
    assert.equal(await field.inputValue(),originalText);
    await scope.selectOption({label:'Instructions'});
    assert.equal(await field.inputValue(),chosen);
    await page.setViewportSize({width:320,height:780});
    await fits(page,'website section choice at 320 pixels');
    assert((await scope.boundingBox()).height>=44);
    await shot(page,'page-section-320');
    await page.setViewportSize({width:1280,height:900});
    await field.fill(`${await field.inputValue()}\nFasten off neatly.\n`);
    await save(page, 'Sunburst square');
    await finish(page);
    // A direct file address takes the same path.
    await startImport(page);
    await way(wizard(page), 'Web address');
    await wizard(page).getByLabel('Address of a pattern page or file').fill('http://patterns.test/files/cowl.pdf');
    await button(wizard(page), 'Look at it first').click();
    await title(page).waitFor();
    await title(page).fill('Cowl');
    await save(page, 'Cowl');
    await finish(page);
  });

  for (const recipe of (await api(page, 'GET', '/api/recipes')).recipes) facts[recipe.title] = recipe.id;

  // ST-157: My Workshop used to open the projects, so somebody looking for something to read first met a list of work.
  // Nothing else asserts where that button lands, or that reading a pattern costs no record.
  await step('My Workshop opens the patterns, and reading one starts no project', async () => {
    await leavePattern(page);
    await menu(page, 'Social').click();
    await page.locator('[data-social-home]').waitFor();
    const started = (await api(page, 'GET', '/api/projects')).projects.length;
    await menu(page, 'My Library').click();
    await page.locator('[data-workshop=library]').waitFor();
    assert.equal(await page.locator('[data-pattern-select]').inputValue(), 'recipes', 'My Library opens the patterns');
    // ST-159: the projects are one button away, in My Studio, and not a second section of My Library.
    assert.equal(await page.locator('[data-workshop-section]').count(), 0, 'no Studio sections in My Library');
    assert.equal(await page.locator('[data-nav=studio]:visible').count(), 1, 'the projects stay one button away');
    await page.locator('.library-meta .recipe-count').waitFor();
    await page.locator('.collection-search-input').fill('');
    await card(page, 'Tiny whale').click();
    await page.locator('.viewer').waitFor();
    await article(page).waitFor();
    assert.equal((await api(page, 'GET', '/api/projects')).projects.length, started, 'reading a pattern starts no project');
  });

  await step('find by words inside the pattern, details and favorites', async () => {
    await library(page);
    const search = page.locator('.collection-search-input');
    for (const [words, found] of [['JELLYFISH', ['Tiny whale']], ['ida berg', ['Tiny whale']], ['magic ring', ['Cowl', 'Square']], ['fasten neatly', ['Sunburst square']], ['strompe', ['Stocking']]]) {
      await search.fill(words);
      await page.waitForFunction(names => JSON.stringify([...document.querySelectorAll('.recipe-card-title')].map(item => item.textContent)) === names, JSON.stringify(found));
    }
    await search.fill('jellyfish');
    await page.locator('.recipe-card-found', { hasText: 'jellyfish' }).waitFor();
    await page.locator('.recipe-type-badge', { hasText: 'TXT' }).waitFor();
    await shot(page, 'desktop-08-found');
    await search.fill('');
    await card(page, 'Tiny whale').click();
    await page.locator('[data-viewer-action-menu] > summary').click();
    await button(page.locator('.viewer-topbar'), 'Favorite').click();
    await page.locator('.viewer-action-btn--favorite[aria-pressed=true]').waitFor({state:'attached'});
    await library(page);
    await page.locator('.collection-filter-btn').click();
    await page.locator('.pill-favorites').click();
    await page.waitForFunction(() => document.querySelectorAll('.recipe-card').length === 1 && document.querySelector('.recipe-favorite-badge'));
    await page.locator('.pill-favorites').click();
    await page.locator('.collection-filter-btn').click();
  });

  await step('ST-158: one search, with Ravelry patterns only while Include Ravelry is ticked', async () => {
    // An invented Ravelry: the server's own answer is replaced in the browser, so nothing leaves this machine.
    const asked = [];
    let held = null;
    let failing = false;
    const row = (id, name) => ({ id, name, credit: 'Invented Designer', url: `https://www.ravelry.com/patterns/library/invented-${id}`, free: id % 2 === 0 });
    const enabled = route => route.request().method() === 'GET' ? route.fulfill({ json: { enabled: true } }) : route.continue();
    const search = async route => {
      const body = route.request().postDataJSON();
      asked.push({ url: route.request().url(), body });
      if (held) await held.promise;
      if (failing) return route.fulfill({ status: 503, json: { detail: 'Ravelry is not answering right now.' } });
      const at = body.page;
      return route.fulfill({ json: { items: [row(at * 10 + 1, `Invented ${body.query} ${at}a`), row(at * 10 + 2, `Invented ${body.query} ${at}b`)], page: at, pages: 3, total: 6 } });
    };
    const natives = () => page.evaluate(() => [...document.querySelectorAll('.recipe-card-title')].filter(item => !item.closest('[data-ravelry-item]')).map(item => item.textContent));   // ST-191: Ravelry cards are drawn alike
    const soon = async (done, what) => { for (let i = 0; i < 60 && !done(); i += 1) await page.waitForTimeout(100); assert(done(), what); };
    await page.route('**/api/integrations/ravelry', enabled);
    await page.route('**/api/integrations/ravelry/search', search);
    try {
      await page.reload();
      await library(page);
      const box = page.locator('[data-include-ravelry] input');
      await box.waitFor();
      assert.equal(await box.isChecked(), false, 'Include Ravelry starts unticked');
      const words = page.locator('.collection-search-input');
      await words.fill('magic ring');
      await page.waitForFunction(() => JSON.stringify([...document.querySelectorAll('.recipe-card-title')].map(item => item.textContent)) === '["Cowl","Square"]');
      await page.waitForTimeout(1000);
      assert.equal(asked.length, 0, 'unticked, the words go nowhere');
      assert.equal(await page.locator('[data-ravelry-search]').count(), 0);

      await box.check();
      await page.locator('[data-ravelry-search] [data-ravelry-item="11"]').waitFor();
      assert.deepEqual(asked.map(item => item.body), [{ kind: 'patterns', query: 'magic ring', page: 1 }], 'ticking sends the words already typed, once');
      assert.equal(await page.locator('[data-ravelry-search] h2').innerText(), 'From Ravelry');
      assert.deepEqual(await natives(), ['Cowl', 'Square'], 'the library\'s own results stay as they were');
      assert.equal(await page.locator('.ravelry-alongside [data-ravelry-item]').evaluateAll(cards => cards.every(card => !card.closest('.recipe-card'))), true, 'Ravelry cards stay apart');
      await shot(page, 'desktop-08b-include-ravelry');

      await button(page.locator('[data-ravelry-search] .ravelry-pages'), 'Next page').click();
      await page.locator('[data-ravelry-search] [data-ravelry-item="21"]').waitFor();
      assert.deepEqual(asked.at(-1).body, { kind: 'patterns', query: 'magic ring', page: 2 }, 'Ravelry has pages of its own');
      assert.deepEqual(await natives(), ['Cowl', 'Square'], 'another Ravelry page leaves the library\'s own results alone');

      // Words on their way when the box is unticked: the late answer is dropped.
      let release;
      held = { promise: new Promise(resolve => { release = resolve; }) };
      await words.fill('fasten neatly');
      await soon(() => asked.length === 3, 'the new words go after a short pause');
      assert.deepEqual(asked.at(-1).body, { kind: 'patterns', query: 'fasten neatly', page: 1 });
      await page.locator('[data-ravelry-search] [data-ravelry-loading]').waitFor();
      await box.uncheck();
      await page.locator('[data-ravelry-search]').waitFor({ state: 'detached' });
      release();
      held = null;
      await page.waitForTimeout(700);
      assert.equal(await page.locator('[data-ravelry-search]').count(), 0, 'an answer that comes after unticking is never shown');
      assert.equal(asked.length, 3, 'unticking sends nothing');
      assert.deepEqual(await natives(), ['Sunburst square']);

      // A problem with Ravelry stays in its group.
      failing = true;
      await words.fill('magic ring');
      await box.check();
      await page.locator('[data-ravelry-search] [data-ravelry-error]').waitFor();
      // The library's own search waits for a pause in typing; Ravelry's problem does not hold it up.
      await page.waitForFunction(() => JSON.stringify([...document.querySelectorAll('.recipe-card-title')].map(item => item.textContent)) === '["Cowl","Square"]');
      assert.equal(await page.locator('[data-ravelry-search] [data-ravelry-error]').count(), 1, 'the problem stays in the Ravelry group');
      failing = false;
      assert(asked.every(item => item.url.endsWith('/api/integrations/ravelry/search') && !item.url.includes('magic')), 'the words are in no address');
      await box.uncheck();
      await words.fill('');
    } finally {
      await page.unroute('**/api/integrations/ravelry/search', search);
      await page.unroute('**/api/integrations/ravelry', enabled);
    }
  });

  await step('read: every space and line break of plain text, and Markdown without its traps', async () => {
    await pattern(page, 'Tiny whale');
    assert(await page.locator('.text-origin').innerText().then(text => text.includes('Original text')));
    const shown = await article(page).evaluate(box => [...box.children].map(item => item.textContent).join('\n\n'));
    assert.equal(shown.replace(/\n+$/, ''), WHALE.replace(/\n+$/, ''));
    assert.equal(await page.locator('.viewer-mode-tabs[role=tablist] .viewer-mode-tab').count(), 0, 'there are no original pages to switch to');
    assert.equal(await page.locator('.recipe-reading-fullscreen').count(), 0);
    await page.locator('.pattern-details:visible', { hasText: 'Ida Berg' }).first().waitFor();
    await shot(page, 'desktop-09-text-pattern');
    await pattern(page, 'Stocking');
    await article(page).locator('table').waitFor();
    const traps = await article(page).evaluate(box => [box.querySelectorAll('script, iframe, [onerror], img').length, [...box.querySelectorAll('a')].filter(link => /^javascript/i.test(link.getAttribute('href') ?? '')).length, window.stolen ?? null]);
    assert.deepEqual(traps, [0, 0, null]);
  });

  await step('PDF text is told apart from the pages, and a scan is not presented as text', async () => {
    await pattern(page, 'Square');
    await page.locator('[data-editable-copy]').click();
    await page.locator('.text-origin[data-origin=extracted]').waitFor();
    await article(page).getByText('Round 1: 6 sc in magic ring').waitFor();
    await page.locator('[data-native-source]').click();
    await pattern(page, 'Old scan');
    await page.locator('.pdf-page-block canvas, .pdf-page-block img').first().waitFor();
    assert.equal(await page.locator('.viewer-mode-tabs[role=tablist] .viewer-mode-tab').count(), 0);
    const note = page.locator('.viewer-sidebar [data-text-state=none]');
    await note.waitFor();
    await shot(page, 'desktop-10-scan');
    await button(note, 'Type the text').click();
    assert.equal(await page.getByText(/\bAI\b/).filter({ visible: true }).count(), 0, 'no AI is offered');
    await page.locator('.text-version-editor').fill('Rnd 1: typed by hand, with a *star*');
    await button(page.locator('.text-version-actions'), 'Save Changes').click();
    await page.locator('.text-origin[data-origin=edited]').waitFor();
    await article(page).getByText('with a *star*').waitFor();
    await library(page);
    await page.locator('.collection-search-input').fill('typed by hand');
    await page.waitForFunction(() => document.querySelectorAll('.recipe-card').length === 1);
    await card(page, 'Old scan').waitFor();
    await page.locator('.collection-search-input').fill('');
  });

  await step('a project from the first version of a text', async () => {
    await pattern(page, 'Tiny whale');
    await page.locator('.ps-btn--start:visible').click();
    await page.locator('.project-dialog input').first().fill('Blue whale');
    await page.locator('.project-dialog button[type=submit]').click();
    await page.locator('.workbench-title h1', { hasText: 'Blue whale' }).waitFor();
    await page.locator('.pattern-list--text .recipe-markdown').waitFor();
    await page.locator('.workbench-notes textarea').fill('Private: for Nora');
    await page.locator('.pattern-scroll').hover();
    await page.mouse.wheel(0, 2400);
    await page.locator('.save-state[data-save=saved]').waitFor();
    await page.waitForTimeout(900);
    const { projects } = await api(page, 'GET', '/api/projects');
    facts.project = projects[0].id;
    const place = (await api(page, 'GET', `/api/projects/${facts.project}`)).position;
    assert.equal(place.source, 'text');
    assert(place.page > 10, `at paragraph ${place.page}`);
    facts.place = place.page;
    await shot(page, 'desktop-11-project');
  });

  await step('editing the text makes a new version; two devices cannot undo each other unseen', async () => {
    const other = await open(browser, owner);
    for (const who of [page, other]) {
      await pattern(who, 'Tiny whale');
      await button(who.locator('.recipe-reader'), 'Text actions').click();
      await button(who.locator('.text-version-panel'), 'Edit').click();
      await who.locator('.text-version-editor').waitFor();
    }
    facts.edited = WHALE.replace('Tiny whale', 'Tiny whale, corrected');
    assert.equal(await page.locator('.text-version-editor').inputValue(), WHALE);
    await page.locator('.text-version-editor').fill(facts.edited);
    await button(page.locator('.text-version-actions'), 'Save Changes').click();
    await page.locator('.text-origin[data-origin=edited]').waitFor();
    await other.locator('.text-version-editor').fill('My version');
    await button(other.locator('.text-version-actions'), 'Save Changes').click();
    await other.getByRole('alert').filter({ hasText: 'This text was changed elsewhere' }).waitFor();
    await other.getByText('Show the other text').click();
    await other.locator('.project-question pre', { hasText: 'Tiny whale, corrected' }).waitFor();
    await shot(other, 'desktop-12-changed-elsewhere');
    await button(other, 'Use the other text').click();
    await article(other).getByText('Tiny whale, corrected').waitFor();
    assert.equal((await api(page, 'GET', `/api/recipes/${facts['Tiny whale']}/text-version`)).content_markdown, facts.edited);
    await other.context().close();
  });

  await step('history: the original and both versions', async () => {
    await editPattern(page);   // ST-159: the versions are in the editor's menu, behind Edit in My Studio
    await page.locator('[data-viewer-action-menu] > summary').click();
    await button(page.locator('.viewer-topbar'), 'Originals and versions').click();
    const box = dialog(page, 'Originals and versions');
    await box.locator('[data-revision="2"]', { hasText: 'As it is now' }).waitFor();
    await box.getByText('whale.txt').waitFor();
    await shot(page, 'desktop-13-history');
    await button(box.locator('[data-revision="1"]'), 'Read text').click();
    await box.locator('.pattern-plain', { hasText: 'Tiny whale *US terms*' }).waitFor();
    assert(!(await box.innerText()).includes('corrected'));
    await button(box, 'Back').click();
    await button(box.locator('[data-revision="1"]'), 'Export').click();
    const old = await download(page, 'text', 'whale-version-1.txt');
    assert.equal(old.data.toString(), WHALE);
    await close(dialog(page, 'Export'));
    await close(box);
  });

  await step('exports through the dialog', async () => {
    const names = {};
    const take = async (name, formats) => {
      await pattern(page, name);
      await openExport(page);
      for (const [format, as] of formats) names[as] = (await download(page, format, as)).name;
      if (name === 'Tiny whale') await shot(page, 'desktop-14-export');
      await close(dialog(page, 'Export'));
    };
    await take('Tiny whale', [['original', 'whale.txt'], ['text', 'whale-now.txt'], ['markdown', 'whale.md'], ['pdf', 'whale.pdf'], ['zip', 'whale.zip'], ['json', 'whale.json']]);
    await take('Stocking', [['original', 'stocking.md'], ['pdf', 'stocking.pdf'], ['zip', 'stocking.zip']]);
    await take('Square', [['original', 'square.pdf'], ['pdf', 'square-print.pdf'], ['text', 'square.txt'], ['textpdf', 'square-text.pdf'], ['zip', 'square.zip']]);
    await take('Photo shawl', [['original', 'shawl-originals.zip'], ['pdf', 'shawl.pdf'], ['zip', 'shawl.zip']]);
    await take('Sunburst square', [['original', 'sunburst.html'], ['zip', 'sunburst.zip']]);
    assert.equal(sha(fs.readFileSync(path.join(downloads, 'whale.txt'))), facts.whale);
    assert.equal(sha(fs.readFileSync(path.join(downloads, 'stocking.md'))), facts.hostile);
    assert.equal(fs.readFileSync(path.join(downloads, 'whale-now.txt'), 'utf8'), facts.edited);
    assert(fs.readFileSync(path.join(downloads, 'square.pdf')).equals(fs.readFileSync(path.join(fixtures, 'pattern.pdf'))));
    assert.equal(names['whale.txt'], 'whale.txt');
    assert.equal(names['whale.pdf'], 'Tiny whale (Stitch Studio).pdf');
    facts.names = names;
    // Pictures have no text to export, and say so.
    await pattern(page, 'Photo shawl');
    await openExport(page);
    for (const format of ['text', 'markdown', 'textpdf']) assert(await page.locator(`[data-format=${format}] input`).isDisabled(), format);
    await page.locator('[data-format=text]', { hasText: 'no text to export' }).waitFor();
    await close(dialog(page, 'Export'));
  });

  await step('text project: keep offline, work without a connection, send later, then export it', async () => {
    const openProject = async () => {
      await workshop(page,'projects');
      await page.locator('.projects-page .project-card', { hasText: 'Blue whale' }).click();
      await page.locator('.pattern-list--text .recipe-markdown').waitFor();
    };
    await openProject();
    assert((await page.locator('.pattern-list--text').innerText()).startsWith('Tiny whale *US terms*'), 'still the first version');
    await page.getByText('This project uses saved version 1').or(page.locator('.workbench-messages .project-note')).first().waitFor();
    await page.waitForFunction(at => {
      const box = document.querySelector('.pattern-scroll'), item = document.querySelector('.pattern-list--text .recipe-markdown').children[at];
      return Math.abs(item.offsetTop - box.scrollTop) < item.offsetHeight + 30;
    }, facts.place);
    await page.locator('.offline-control').click();
    await button(dialog(page, 'Keep offline'), 'Keep offline').click();
    await page.locator('.offline-control[data-keep=ready]').waitFor({ timeout: 45_000 });
    await button(dialog(page, 'Keep offline'), 'Close').last().click();
    await page.context().setOffline(true);
    await page.reload();
    await page.locator('.workbench-title h1', { hasText: 'Blue whale' }).waitFor();
    await page.locator('.pattern-list--text .recipe-markdown', { hasText: '*sc 1, inc* × 6 – blå 🧶' }).waitFor();
    for (let clicks = 0; clicks < 3; clicks += 1) await page.locator('.workbench-counters [data-counter=round] .counter-step--add').click();
    await page.locator('.save-state[data-save=device]').waitFor();
    assert.equal(await page.locator('.workbench-title').getByRole('button', { name: 'Export' }).count(), 0, 'an export needs the server');
    await shot(page, 'desktop-15-offline');
    await page.context().setOffline(false);
    await page.locator('.save-state[data-save=saved]').waitFor({ timeout: 30_000 });
    // An unsent change is sent before the export, and named if that fails.
    await page.route('**/counter-events', route => route.abort());
    await page.locator('.workbench-counters [data-counter=round] .counter-step--add').click();
    await button(page.locator('.workbench-title'), 'Export').click();
    await dialog(page, 'Export').locator('[data-unsent="1"]').waitFor();
    await shot(page, 'desktop-16-unsent');
    await close(dialog(page, 'Export'));
    await page.unroute('**/counter-events');
    await button(page.locator('.workbench-title'), 'Export').click();
    await dialog(page, 'Export').getByText('Includes the version this project was started with').waitFor();
    await download(page, 'zip', 'project.zip');
    await download(page, 'json', 'project.json');
    await shot(page, 'desktop-17-project-export');
    await close(dialog(page, 'Export'));
    const saved = JSON.parse(fs.readFileSync(path.join(downloads, 'project.json'), 'utf8'));
    assert.equal(saved.project.counters.find(item => item.key === 'round').value, 4);
    assert.equal(saved.revision.number, 1);
    assert.equal(saved.text.content, WHALE);
    facts.round = 4;
  });

  await step('labels for several patterns: all of them or none, and what is gone is named', async () => {
    const made = {};
    for (const name of ['Coaster A', 'Coaster B']) {
      const { recipe_id } = await api(page, 'POST', '/api/import/text', { text: `${name}: 6 sc`, title: name, format: 'plain' });
      made[name] = (await api(page, 'POST', `/api/import/confirm/${recipe_id}`, { title: name })).recipe_id;
    }
    const tags = async name => (await api(page, 'GET', `/api/recipes/${made[name]}`)).tags;
    // Made through the API behind the page's back, so the list is read again, as after any reload.
    await page.reload();
    await library(page);
    // ST-165: every card has its own checkbox, "Select <title>"; there is no Select mode to enter first.
    for (const name of Object.keys(made)) await page.getByRole('checkbox', { name: `Select ${name}`, exact: true }).check();
    const bar = page.locator('.selection-toolbar');
    await button(bar, 'Add tags').click();
    await bar.locator('.taxonomy-open-btn').first().click();
    await page.locator('.taxonomy-search').fill('coasters');
    await page.locator('.taxonomy-search').press('Enter');
    await page.locator('.taxonomy-card-check').waitFor();
    await page.locator('.taxonomy-done').click();
    await page.waitForTimeout(800);   // a new tag must not load the list again, which would clear the selection
    await api(page, 'DELETE', `/api/recipes/${made['Coaster B']}`);   // as another device could, in the meantime
    await button(bar, 'Apply').click();
    await bar.getByRole('alert').getByText('Nothing was changed').waitFor();
    assert.deepEqual(await tags('Coaster A'), []);
    assert.match(await bar.locator('.selection-count').innerText(), /^\s*1 /);
    await shot(page, 'desktop-18-labels-refused');
    await button(bar, 'Apply').click();
    await button(bar, 'Done!').waitFor();
    assert.equal(await bar.getByRole('alert').count(), 0);
    assert.deepEqual(await tags('Coaster A'), ['coasters']);
    await button(bar, 'Cancel').first().click();
    await api(page, 'DELETE', `/api/recipes/${made['Coaster A']}`);
    await api(page, 'DELETE', '/api/tags/coasters');
  });

  await require('./test-pattern-organisation.cjs')({page,api,send,library,pattern,step,shot,facts,open,browser,member});
  await require('./test-pattern-creation.cjs')({page,api,library,startImport,step,shot});
  // One import stays open on purpose: it must survive the new container.
  await step('an import that is not finished', async () => {
    await startImport(page);
    await way(wizard(page), 'Paste text');
    await wizard(page).getByLabel('Pattern name').fill('Unfinished');
    await wizard(page).getByLabel('Pattern text').fill('Rnd 1: 6 sc\n');
    const staged=page.waitForResponse(answer=>answer.url().endsWith('/api/import/text')&&answer.request().method()==='POST',{timeout:60000});
    await button(wizard(page), 'Look at it first').click();
    const answer=await staged;assert(answer.ok(),`staging an unfinished import: ${answer.status()} ${await answer.text()}`);
    await title(page).waitFor({timeout:20000});
  });
  facts.originals = {};
  for (const name of ['Tiny whale', 'Stocking', 'Square', 'Old scan', 'Photo shawl', 'Sunburst square', 'Cowl']) {
    facts.originals[name] = (await api(page, 'GET', `/api/recipes/${facts[name]}/originals`)).originals.map(item => item.sha256);
  }
  assert.deepEqual(facts.originals['Photo shawl'], ['page-1.jpg', 'page-2.webp', 'page-10.png'].map(name => sha(fixture(name).buffer)), 'turning a page left the original alone');
  fs.writeFileSync(factsFile, JSON.stringify(facts));
}

// ── After the container was recreated ──────────────────────────────────────

async function after(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const page = await open(browser, owner, { mobile: true });

  await step('phone: the unfinished import is still waiting, and goes on', async () => {
    await startImport(page);
    await title(page).waitFor();
    assert.equal(await title(page).inputValue(), 'Unfinished');
    await fits(page, 'phone review');
    await shot(page, 'phone-01-review');
    await page.locator('.iw-form [data-detail=source_url]').scrollIntoViewIfNeeded().catch(() => undefined);
    await button(wizard(page), 'Skip').click();
    await wizard(page).locator('.iw-skip-confirm .iw-btn-danger').click();
    await finish(page);
    assert.equal((await api(page, 'GET', '/api/recipes')).total, 7);
    const kept=(await api(page,'GET','/api/pattern-folders')).folders.find(folder=>folder.id===facts.organisation.folder);
    assert.equal(kept.name,'Winter makes');assert.equal(kept.count,2);
    assert.equal((await api(page,'GET','/api/social/posts/'+facts.organisation.post)).patterns.length,2);
  });

  await step('phone: the three ways to add a pattern', async () => {
    await startImport(page);
    await fits(page, 'phone files');
    await shot(page, 'phone-02-files');
    await way(wizard(page), 'Paste text');
    await fits(page, 'phone paste');
    await way(wizard(page), 'Web address');
    await wizard(page).getByLabel('Address of a pattern page or file').fill('http://patterns.test/members');
    await button(wizard(page), 'Look at it first').click();
    await wizard(page).locator('[data-outcome=login]').waitFor();
    await fits(page, 'phone web address');
    await shot(page, 'phone-03-web-address');
    const small = await wizard(page).locator('button:visible').evaluateAll(items => items.filter(item => item.getBoundingClientRect().height < 40).map(item => item.textContent || item.getAttribute('aria-label')));
    assert.deepEqual(small.filter(name => name !== 'Close' && name !== 'Add more'), [], 'large enough to touch');
    await button(wizard(page), 'Close').click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Discard' }).click();   // an address was typed
  });

  await step('phone: read, details, history and export after the new container', async () => {
    await pattern(page, 'Tiny whale');
    await article(page).getByText('Tiny whale, corrected').waitFor();
    await fits(page, 'phone text');
    await shot(page, 'phone-04-text');
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'info' })));
    await page.locator('.mobile-panel--info .pattern-details', { hasText: 'Ida Berg' }).waitFor();
    await shot(page, 'phone-05-info');
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'actions' })));
    await page.locator('.mobile-panel--open .mobile-action-row', { hasText: 'Originals and versions' }).click();
    await dialog(page, 'Originals and versions').locator('[data-revision="1"]').waitFor();
    await fits(page, 'phone history');
    await shot(page, 'phone-06-history');
    await close(dialog(page, 'Originals and versions'));
    await openExport(page, true);
    const again = await download(page, 'original', 'whale-after.txt');
    assert.equal(sha(again.data), facts.whale);
    await fits(page, 'phone export');
    await shot(page, 'phone-07-export');
    await close(dialog(page, 'Export'));
    for (const [name, hashes] of Object.entries(facts.originals)) {
      assert.deepEqual((await api(page, 'GET', `/api/recipes/${facts[name]}/originals`)).originals.map(item => item.sha256), hashes, name);
    }
  });

  await step('phone: edit the details of a pattern', async () => {
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'actions' })));
    await page.locator('.mobile-panel--open .mobile-action-row', { hasText: 'Edit pattern' }).click();
    await page.locator('.edit-modal [data-detail=materials]').fill('Blue cotton\nWhite cotton');
    await shot(page, 'phone-08-edit');
    await button(page.locator('.edit-modal'), 'Save Changes').click();
    await page.locator('.edit-modal').waitFor({ state: 'detached' });
    const saved = await api(page, 'GET', `/api/recipes/${facts['Tiny whale']}`);
    assert.equal(saved.details.materials, 'Blue cotton\nWhite cotton');
    assert.equal(saved.details.designer, 'Ida Berg');
  });

  await step('phone: the project still has its version, place and counters', async () => {
    await leavePattern(page);
    await workshop(page,'projects');
    await page.locator('.projects-page .project-card', { hasText: 'Blue whale' }).click();
    await page.locator('.pattern-list--text .recipe-markdown').waitFor();
    assert((await page.locator('.pattern-list--text').innerText()).startsWith('Tiny whale *US terms*'));
    await page.waitForFunction(at => {
      const box = document.querySelector('.pattern-scroll'), item = document.querySelector('.pattern-list--text .recipe-markdown').children[at];
      return Math.abs(item.offsetTop - box.scrollTop) < item.offsetHeight + 30;
    }, facts.place);
    await button(page, 'Zoom in').click();
    await page.waitForTimeout(500);
    await fits(page, 'phone project');
    await shot(page, 'phone-09-project');
    const state = await api(page, 'GET', `/api/projects/${facts.project}`);
    assert.equal(state.counters.items.find(item => item.key === 'round').value, facts.round);
    assert.equal(state.notes.body, 'Private: for Nora');
  });

  await step('another person, an administrator and a stranger', async () => {
    const other = await open(browser, member);
    for (const part of ['/export?format=json', '', '/originals', '/revisions', '/text-version', '/thumbnail', '/pdf']) {
      const [hidden, missing] = await Promise.all([facts['Tiny whale'], 'never-there'].map(id => send(other, 'GET', `/api/recipes/${id}${part}`)));
      assert.deepEqual([hidden.status(), await hidden.text()], [404, await missing.text()], part);
    }
    for (const query of ['search=whale', 'search=nora', 'favorites=true', '']) assert.equal((await api(other, 'GET', `/api/recipes?${query}`)).total, 0, query);
    const refused = await send(other, 'POST', '/api/projects', { recipe_id: facts.Stocking, name: 'Not mine', status: 'active', creation_key: 'creation-member-0' });
    assert.equal(refused.status(), 404, 'no project from a pattern of somebody else');
    const made = await other.request.post(`${base}/api/recipes`, { headers: await token(other.context()), multipart: { title: 'Stocking', files: { name: 'p.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(fixtures, 'pattern.pdf')) } } });
    assert(made.ok(), await made.text());
    const theirs = await api(other, 'POST', '/api/projects', { recipe_id: (await made.json()).id, name: 'Member socks', status: 'active', creation_key: 'creation-member-1' });
    for (const format of ['zip', 'json', 'original', 'text']) {
      assert.equal((await send(other, 'GET', `/api/projects/${facts.project}/export?format=${format}`)).status(), 404, format);
      assert.equal((await send(page, 'GET', `/api/projects/${theirs.id}/export?format=${format}`)).status(), 404, `${format}, asked by an administrator`);
    }
    assert.equal((await send(other, 'GET', `/api/projects/${theirs.id}/export?format=json`)).status(), 200, 'their own');
    const stranger = await browser.newContext();
    for (const url of [`/api/recipes/${facts['Tiny whale']}/export?format=original`, `/api/projects/${facts.project}/export?format=zip`, '/api/import/queue', `/api/recipes/${facts['Tiny whale']}/originals`]) {
      assert.equal((await stranger.request.get(base + url)).status(), 401, url);
    }
    await stranger.close();
    await other.context().close();
  });

  await require('./test-admin-preview.cjs')({page,api,step,shot,library,open,browser,member});

  // This changes the language of the account, so it comes last.
  await step('six languages fit a phone', async () => {
    await page.setViewportSize({width:390,height:844});
    for (const language of ['no', 'de', 'fr', 'es', 'hu']) {
      await api(page, 'PUT', '/api/auth/settings', { language });
      await leavePattern(page);   // an open pattern opens again after loading, which could be between two clicks
      await page.locator('.viewer').waitFor({ state: 'detached' });
      await page.reload();
      await languageTour(page, language);
    }
  });
}

/** Opens what this ticket added, by its place and not by its words. */
async function languageTour(page, language) {
  await page.locator('.mobile-nav-item-main:visible, .mobile-nav-back:visible').first().waitFor();
  await leavePattern(page);
  await place(page,'recipes');   // ST-159: My Library, by its data-nav
  await page.locator('.recipe-card-title', { hasText: /^Tiny whale$/ }).click();
  await page.locator('.viewer').waitFor();
  const source = page.locator('[data-native-source]');
  if (await source.count()) await source.click();
  await article(page).waitFor();
  await fits(page, `${language} text`);
  for (const [icon, name] of [['download', 'export'], ['history', 'history']]) {
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'actions' })));
    await page.locator(`.mobile-panel--open .mobile-action-row:has(svg.lucide-${icon})`).click();
    await page.locator('.project-dialog').waitFor();
    await fits(page, `${language} ${name}`);
    await shot(page, `phone-language-${language}-${name}`);
    await page.locator('.project-dialog header .project-icon-button').click();
  }
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    await (phase === 'before' ? before : after)(browser);
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    for (const [index, context] of browser.contexts().entries()) {
      for (const page of context.pages()) await page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`) }).catch(() => undefined);
    }
    throw error;
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
