// Sharing one thing with one person, read only: ana shares a yarn and a pattern with ben, and nobody else sees either. Started by
// scripts/smoke_compose.py --suite sharing, which owns the disposable server and recreates its container between the two phases.
//   node scripts/test-sharing-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { openReadingMenu } = require('./reading.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const admin = { username: 'share-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password', share: 'ana' };
const ben = { username: 'ben', password: 'disposable-ben-password', share: 'ben' };
const cara = { username: 'cara', password: 'disposable-cara-password', share: 'cara' };
// Only ana has these words, and only what she chose to show may leave her account.
const SECRET = ['okapi shelf', 'okapi note', '4006381333931'];
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const PERMISSION = 'The designer allows copies for friends';
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [];
const problems = [];
const heard = new Map();   // page -> every answer of the server that it got
const id = () => crypto.randomUUID();

async function step(name, work) {
  const started = Date.now();
  let result, timer;
  console.error(`step: ${name}`);
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { result = await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers ────────────────────────────────────────────────────────────────

function watch(page) {
  page.setDefaultTimeout(12_000);
  heard.set(page, []);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  page.on('response', answer => {
    const url = answer.url().slice(base.length);
    if (!url.startsWith('/api/') || !/json|text/.test(answer.headers()['content-type'] ?? '')) return;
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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `sharing-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data, more = {}) => page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()), ...more });
async function api(page, method, url, data, more) {
  const answer = await send(page, method, url, data, more);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function refused(page, method, url, status, code, data) {
  const answer = await send(page, method, url, data);
  assert.equal(answer.status(), status, `${method} ${url}: ${await answer.text()}`);
  if (code) assert.equal((await answer.json()).detail.code, code, `${method} ${url}`);
}
async function poll(check, what, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
async function show(page, me, view, place = {}) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, ...place, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
}
const text = page => page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('input,textarea,[aria-label],[title],img')].map(item => [item.value, item.getAttribute('aria-label'), item.title, item.alt, item.src].join(' ')).join('\n')}`);
const dialog = page => page.locator('.project-dialog[role=dialog]').last();
const submit = page => dialog(page).locator('footer button[type=submit]').click();
const myId = async page => (await api(page, 'GET', '/api/auth/me')).id;
async function measured(page, label) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.playState==='running' && item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture').flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
/** Neither on the screen nor in any answer that this window got since it was last asked. */
async function nothingOf(page, words, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
  return answers.length;
}
async function language(page, value) { await api(page, 'PUT', '/api/auth/settings', { theme: 'light', language: value, currency: 'EUR', colour_theme: 'studio' }); }
async function settingsAccount(page) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator('.settings-mobile-row:has(svg.lucide-lock)').click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator('.settings-nav-btn:has(svg.lucide-lock)').click();
  }
  // My Account is in sections; import assistance is one of them.
  await page.locator('[data-account-part=import]').click();
  await page.locator('[data-ai-settings-scope=personal]').waitFor();
  assert.equal(await page.locator('[data-sharing-name]').count(),0);
}
/** The viewer of one share on the Shared page. */
async function viewer(page, me, share) {
  await show(page, me, 'shared');
  await page.locator(`[data-share="${share}"]`).click();
  await dialog(page).locator('.shared-thing').waitFor();
}
async function sharePattern(page) {
  if(await page.locator('[data-viewer-action-menu]').isVisible())await openReadingMenu(page,'[data-share-pattern]');   // ST-159: its Share and export group
  await page.locator('[data-share-pattern]').click();
  // This journey exercises custom permissions and the optional preview.
  await dialog(page).locator('[data-share-options] > summary').click();
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = {};
  const pages = {};
  await step('four accounts can share using their signup usernames', async () => {
    const first = await open(browser);
    await setUp(first, admin);
    await first.locator('.login-btn').click();
    await first.locator('.app-shell').waitFor();
    for (const who of [ana, ben, cara]) await addMember(first, base, who);
    pages.admin = first;
    pages.ana = await open(browser, ana);
    pages.ben = await open(browser, ben, 'phone');
    pages.cara = await open(browser, cara);
    for (const who of ['admin', 'ana', 'ben', 'cara']) facts[who] = await myId(pages[who]);
    await show(pages.ana, facts.ana, 'shared');
    assert.equal((await api(pages.ana,'GET','/api/sharing/me')).name,'ana');
    assert.deepEqual(await api(pages.ana,'POST','/api/sharing/find',{name:'@ben'}),{name:'ben'});
  });

  await step('account usernames work without another identity or setup form', async () => {
    await settingsAccount(pages.ana);
    assert.equal(await pages.ana.locator('[data-sharing-name]').count(),0);
    await refused(pages.cara,'PUT','/api/sharing/name',409,'share_account_username',{name:'ANA.knits'});
    assert.deepEqual(await api(pages.ana,'POST','/api/sharing/find',{name:'BEN'}),{name:'ben'});
    await refused(pages.ana,'POST','/api/sharing/find',400,'share_name_invalid',{name:''});
    await refused(pages.ana,'POST','/api/sharing/find',409,'share_self',{name:ana.share});
    await refused(pages.ana,'POST','/api/sharing/find',404,'share_name_unknown',{name:'nobody'});
    await measured(pages.ana,'account without separate sharing setup');
  });

  await step('ana shares one yarn, and sees exactly what ben will see before she does', async () => {
    const page = pages.ana;
    const picture = (await api(page, 'POST', '/api/inventory/pictures', undefined, { multipart: { file: { name: 'okapi.png', mimeType: 'image/png', buffer: await page.screenshot({ clip: { x: 0, y: 0, width: 120, height: 120 } }) } } })).picture;
    facts.lot = (await api(page, 'POST', '/api/inventory', { type: 'yarn', unit: 'skein', name: 'Sea Cotton', brand: 'Harbour', colour: 'Harbour blue', dye_lot: 'A17',
      location: SECRET[0], notes: SECRET[1], barcode: SECRET[2], quantity: '5', picture, operation_id: id() })).id;
    await show(page, facts.ana, 'inventory');
    await page.locator(`[data-lot="${facts.lot}"]`).click();
    await page.locator('[data-share-item]').click();
    await dialog(page).locator('[data-recipient]').fill('BEN');
    for (const field of ['colour', 'picture']) await dialog(page).locator(`[data-fields] input[value=${field}]`).check();
    await submit(page);
    const look = dialog(page).locator('[data-preview]');
    await look.locator('[data-shown-item]', { hasText: 'Harbour blue' }).waitFor();
    const said = await look.innerText();
    for (const word of ['Brand', 'A17', ...SECRET]) assert(!said.includes(word), `the preview shows ${word}`);
    await shot(page, 'item-preview');
    await submit(page);
    await dialog(page).locator('[data-shared]').waitFor();
    await measured(page, 'item shared');
    await submit(page);
    facts.itemShare = (await api(page, 'GET', '/api/shares')).shares.find(item => item.kind === 'item').id;
  });

  await step('a lost answer: asking again makes one share, not two', async () => {
    const page = pages.ana;
    facts.pattern = (await (await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
      title: 'Harbour cowl', description: 'Worked in rounds', files: { name: 'cowl.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } })).json()).id;
    await show(page, facts.ana, 'recipes', { recipeId: facts.pattern });
    await sharePattern(page);
    await dialog(page).locator('[data-recipient]').fill('ben');
    await dialog(page).locator('[data-basis-choice] input[value=permitted]').check();
    await dialog(page).locator('[data-statement]').fill(PERMISSION);
    for (const right of ['copy', 'republish']) await dialog(page).locator(`[data-rights-choice] input[value=${right}]`).check();
    await submit(page);
    await dialog(page).locator('[data-preview] [data-shown-files]').waitFor();
    let lost = 0;
    await page.route('**/api/shares', async route => {
      if (route.request().method() !== 'POST' || lost++) return route.continue();
      await route.fetch();   // the server made it, and the answer never came
      return route.abort('connectionreset');
    });
    await submit(page);
    await dialog(page).locator('footer button[type=submit]', { hasText: 'Try now' }).waitFor();
    await shot(page, 'pattern-unsure');
    await submit(page);
    await dialog(page).locator('[data-shared]').waitFor();
    await page.unroute('**/api/shares');
    const shares = (await api(page, 'GET', '/api/shares')).shares.filter(item => item.kind === 'pattern');
    assert.equal(shares.length, 1, 'one share');
    facts.patternShare = shares[0].id;
    await submit(page);
  });

  await step('ben reads both, and nothing else of ana reaches his browser', async () => {
    const page = pages.ben;
    await show(page, facts.ben, 'shared');
    await page.locator('[data-with-me] [data-share]').nth(1).waitFor();
    await viewer(page, facts.ben, facts.itemShare);
    await dialog(page).locator('[data-shown-item]', { hasText: 'Harbour blue' }).waitFor();
    await poll(() => dialog(page).locator('img.shared-picture').evaluate(image => image.complete && image.naturalWidth > 0), 'the picture');
    await shot(page, 'item-ben');
    await viewer(page, facts.ben, facts.patternShare);
    // ST-188: the pattern first; what the owner said about it is one click away
    await poll(() => dialog(page).locator('.shared-sheet-cover img').evaluate(image => image.complete && image.naturalWidth > 0), 'its cover');
    assert.deepEqual(await dialog(page).locator('[data-rights] [data-right]').evaluateAll(list => list.map(item => item.dataset.right)), ['view', 'copy', 'republish']);
    assert.equal(await dialog(page).locator('[data-basis]').isVisible(), false, 'the owner\'s words wait behind About');
    await dialog(page).locator('[data-share-about] > summary').click();
    await dialog(page).locator('[data-basis=permitted]').waitFor();
    const pdf = await dialog(page).locator('a[data-share-pdf]').getAttribute('href');
    const file = await page.request.get(base + pdf);
    assert.equal(file.status(), 200);
    assert.match(file.headers()['content-type'], /pdf/);
    assert.match(file.headers()['cache-control'], /private/);
    facts.file = { url: pdf, etag: file.headers().etag };
    assert.equal((await page.request.get(base + pdf, { headers: { 'If-None-Match': facts.file.etag } })).status(), 304);
    await measured(page, 'ben, pattern');
    await shot(page, 'pattern-ben');
    return { answers: await nothingOf(page, SECRET, 'ben') };
  });

  await step('nobody else can read them: not another member, not the administrator, not a stranger', async () => {
    const urls = [`/api/shared/${facts.itemShare}`, `/api/shared/${facts.itemShare}/picture`, `/api/shared/${facts.patternShare}`, facts.file.url];
    for (const who of ['cara', 'admin', 'ana']) {
      for (const url of urls) {
        const [real, made] = [await send(pages[who], 'GET', url), await send(pages[who], 'GET', url.replace(/[0-9a-f-]{36}/, id()))];
        assert.deepEqual([real.status(), await real.text()], [404, await made.text()], `${who} ${url}: like a share that does not exist`);
      }
      await refused(pages[who], 'POST', `/api/shared/${facts.patternShare}/copy`, 404, undefined, { operation_id: id() });
      assert.equal((await api(pages[who], 'GET', '/api/shared')).shared.length, 0, who);
    }
    const stranger = await browser.newContext();
    for (const url of urls) assert.equal((await stranger.request.get(base + url)).status(), 401, url);
    await stranger.close();
    await show(pages.cara, facts.cara, 'shared');
    await pages.cara.locator('[data-empty]').waitFor();
    await nothingOf(pages.cara, ['Harbour', ...SECRET], 'cara');
  });

  await step('somebody else signs in at the same browser while a copy is on its way: nothing is copied', async () => {
    const context = await browser.newContext({ viewport: SIZES.desktop, reducedMotion: 'reduce' });
    const page = await context.newPage();
    watch(page);
    await page.goto(base);
    await signIn(page, ben);
    await viewer(page, facts.ben, facts.patternShare);
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/copy', async route => { await held; await route.continue(); });
    await submit(page);
    const tab = await context.newPage();
    watch(tab);
    await tab.goto(base);
    await tab.locator('.app-shell').waitFor();
    await tab.evaluate(async () => {
      const csrf = document.cookie.split('; ').find(item => item.startsWith('knitting_csrf='))?.slice(14);
      await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': decodeURIComponent(csrf ?? ''), 'Content-Type': 'application/json' }, body: '{}' });
    });
    assert.equal((await context.request.post(`${base}/api/auth/login`, { data: { username: cara.username, password: cara.password } })).status(), 200);
    heard.get(tab).length = 0;   // what this tab heard as ben, before the change; some of it is still open
    release();
    await tab.reload();
    await tab.locator('.app-shell').waitFor();
    await poll(async () => !(await text(page)).includes('Harbour cowl'), 'the first window lets go of what was shared with ben');
    for (const who of ['ben', 'cara']) assert.equal((await api(pages[who], 'GET', '/api/recipes')).recipes.length, 0, `nothing was copied for ${who}`);
    await nothingOf(tab, ['Harbour', ...SECRET], 'cara after ben');
    await context.close();
  });

  await step('ana changes her pattern: ben still sees and copies the version that she shared', async () => {
    const changed = await pages.ana.request.fetch(`${base}/api/recipes/${facts.pattern}`, { method: 'PUT', headers: await token(pages.ana.context()),
      multipart: { title: 'Harbour cowl, longer', description: 'Now in rows', categories: '', tags: '' } });
    assert(changed.ok(), await changed.text());
    await viewer(pages.ben, facts.ben, facts.patternShare);
    await dialog(pages.ben).locator('.shared-title', { hasText: /^Harbour cowl$/ }).waitFor();
    const said = await dialog(pages.ben).innerText();
    assert(said.includes('Worked in rounds') && !said.includes('longer') && !said.includes('Now in rows'), 'ben sees the changed pattern');
  });

  await step('ST-187: ben finds the pattern among his own patterns, and puts it in a folder of his', async () => {
    const page = pages.ben;
    const folder = await api(page, 'POST', '/api/pattern-folders', { id: id(), name: 'Gifts from ana' });
    await show(page, facts.ben, 'recipes');
    const group = page.locator('[data-shared-alongside]');
    const card = group.locator(`[data-shared-pattern="${facts.patternShare}"]`);
    await card.waitFor();
    assert.equal(await group.locator('[data-shared-pattern]').count(), 1, 'the pattern, not the yarn');
    assert.match(await card.innerText(), /Shared by ana/);
    assert.equal(await page.locator('.library-empty').count(), 0, 'no "nothing here yet" while something is shared with him');
    await poll(() => card.locator('img').evaluate(image => image.complete && image.naturalWidth > 0), 'its picture');
    await measured(page, 'ben, shared among his patterns');
    await shot(page, 'shared-in-library');
    assert.equal(await card.evaluate(node => node.classList.contains('recipe-card')), true, 'drawn as his own patterns are');
    const size = page.viewportSize();   // ST-188: how it looks on a desktop too
    await page.setViewportSize({ width: 1280, height: 860 });
    await shot(page, 'shared-in-library-desktop');
    // ST-190: as many columns as his own patterns would have at this width, straight under the folders.
    const columns = await group.locator('.recipe-grid').evaluate(grid => getComputedStyle(grid).gridTemplateColumns.split(' ').length);
    assert(columns >= 3, `the shared grid uses the width: ${columns} columns at 1280px (two when it stopped at 760px)`);
    // ST-191: every page of My Library stands in the frame of My patterns: its band at the top as wide and as far left.
    const band = () => page.evaluate(() => { const box = document.querySelector('.collection-toolbar, .library-frame > .projects-head').getBoundingClientRect(); return [Math.round(box.left), Math.round(box.right)]; });
    const mine = await band();
    for (const view of ['sharedPatterns', 'community']) {
      await show(page, facts.ben, view);
      await page.locator('.library-frame > .projects-head').waitFor();
      assert.deepEqual(await band(), mine, `${view} stands in the frame of My patterns`);
      await shot(page, `frame-${view}-desktop`);
    }
    await show(page, facts.ben, 'recipes');
    await card.waitFor();
    await card.click();
    await dialog(page).locator('.shared-thing').waitFor();
    // The More menu is a small menu: Escape closes it and leaves the window open.
    await dialog(page).locator('[data-share-more-button]').click();
    await dialog(page).locator('[data-report]').waitFor();
    await page.keyboard.press('Escape');
    await dialog(page).locator('[data-report]').waitFor({ state: 'detached' });
    assert.equal(await dialog(page).locator('.shared-thing').count(), 1, 'Escape closed only the menu');
    await dialog(page).locator('[data-share-more-button]').click();
    await dialog(page).locator('[data-report]').waitFor();
    await dialog(page).locator('.shared-title').click();
    await dialog(page).locator('[data-report]').waitFor({ state: 'detached' });
    assert.equal(await card.getAttribute('aria-describedby') !== null, true, 'the card says who shared it to a screen reader too');
    await poll(() => dialog(page).locator('.shared-sheet-cover img').evaluate(image => image.complete && image.naturalWidth > 0), 'its cover');
    await shot(page, 'shared-sheet-desktop');
    await page.setViewportSize(size);
    await shot(page, 'shared-sheet-phone');
    await dialog(page).locator('[data-shared-folder] select').selectOption(folder.id);
    await poll(async () => (await api(page, 'GET', '/api/shared')).shared.find(item => item.id === facts.patternShare)?.folder_id === folder.id, 'filed');
    await page.keyboard.press('Escape');
    await dialog(page).waitFor({ state: 'detached' });
    // A phone chooses the folder in one list, a wider screen with the folder buttons.
    const select = page.locator('[data-folder-select]');
    const phone = await select.isVisible();
    const choose = async (value, label) => {
      if (phone) await select.selectOption(value);
      else await page.locator(value && value !== '@unfiled' ? '.pattern-folder button' : '.pattern-folder-toolbar button', { hasText: label }).click();
    };
    if (phone) await poll(async () => /\b1\b/.test(await select.locator(`option[value="${folder.id}"]`).innerText()), 'the folder counts it');
    else await poll(async () => (await page.locator('.pattern-folder button', { hasText: 'Gifts from ana' }).locator('small').innerText()) === '1', 'the folder counts it');
    await choose(folder.id, 'Gifts from ana');
    await card.waitFor();
    assert.equal(await page.locator('.recipe-count').count(), 0, 'no "No patterns found" above what is shared');
    assert.equal(await page.locator('.library-meta').count() + await page.locator('.recipe-grid').count(), 1, 'no empty row or grid above what is shared (ST-190)');
    await choose('@unfiled', 'Unfiled');
    await card.waitFor({ state: 'detached' });
    await choose('', 'All');
    await card.waitFor();
    await api(page, 'POST', '/api/pattern-folders/move', { share_ids: [facts.patternShare], folder_id: null });
    await api(page, 'DELETE', `/api/pattern-folders/${folder.id}`, { version: folder.version });
  });

  await step('ben adds the pattern to his library once, and the copy says where it comes from', async () => {
    const page = pages.ben;
    await viewer(page, facts.ben, facts.patternShare);
    await submit(page);
    await dialog(page).locator('[data-copied]').waitFor();
    await viewer(page, facts.ben, facts.patternShare);
    await dialog(page).locator('[data-copied]').waitFor();
    const recipes = (await api(page, 'GET', '/api/recipes')).recipes;
    assert.equal(recipes.length, 1);
    facts.copy = recipes[0].id;
    await submit(page);   // open my copy
    await page.locator('[data-shared-origin]').first().waitFor({ state: 'attached' });
    assert.match(await page.locator('[data-shared-origin]').first().textContent(), /shared by ana\b/);
    const copied = await api(page, 'GET', `/api/recipes/${facts.copy}`);
    assert.equal(copied.title, 'Harbour cowl', 'the copy is of the shared version');
    await measured(page, 'ben, his copy');
    await shot(page, 'copy-ben');
  });

  await step('ben passes his copy on to cara: both see what it came with before they decide', async () => {
    const page = await open(browser, ben);
    await show(page, facts.ben, 'recipes', { recipeId: facts.copy });
    await sharePattern(page);
    await dialog(page).locator('[data-basis=shared_copy]').waitFor();
    await dialog(page).locator('[data-recipient]').fill('cara');
    await dialog(page).locator('[data-rights-choice] input[value=copy]').check();
    await submit(page);
    await dialog(page).locator('[data-preview] [data-inherited] [data-earlier="ana"]', { hasText: PERMISSION }).waitFor();
    await measured(page, 'ben, onward preview');
    await shot(page, 'onward-preview');
    await submit(page);
    await dialog(page).locator('[data-shared]').waitFor();
    facts.onward = (await api(page, 'GET', '/api/shares')).shares.find(item => item.state === 'active').id;
    await page.context().close();
    await viewer(pages.cara, facts.cara, facts.onward);
    assert.deepEqual(await dialog(pages.cara).locator('[data-rights] [data-right]').evaluateAll(list => list.map(item => item.dataset.right)), ['view', 'copy']);
    await dialog(pages.cara).locator('[data-share-about] > summary').click();
    await dialog(pages.cara).locator('[data-inherited] [data-earlier="ana"]', { hasText: PERMISSION }).waitFor();
    await shot(pages.cara, 'onward-cara');
  });

  await step('looking only: cara can read a pattern and cannot copy it', async () => {
    const offer = { kind: 'pattern', id: facts.pattern, recipient: 'cara', basis: 'unknown', statement: '', rights: { copy: false, derive: false, republish: false } };
    await refused(pages.ana, 'POST', '/api/sharing/preview', 409, 'rights_not_allowed', { ...offer, rights: { ...offer.rights, copy: true } });
    const { expect } = await api(pages.ana, 'POST', '/api/sharing/preview', offer);
    facts.viewShare = (await api(pages.ana, 'POST', '/api/shares', { ...offer, operation_id: id(), expect })).share.id;
    await viewer(pages.cara, facts.cara, facts.viewShare);
    await dialog(pages.cara).locator('[data-view-only]').waitFor();
    assert.equal(await dialog(pages.cara).locator('footer button[type=submit]').count(), 0);
    await refused(pages.cara, 'POST', `/api/shared/${facts.viewShare}/copy`, 409, 'share_copy_not_allowed', { operation_id: id() });
  });

  await step('ana ends her shares: ben loses them at once, and keeps his copy', async () => {
    const page = pages.ana;
    await show(page, facts.ana, 'shared');
    await page.locator('[data-tab=by]').click();
    for (const share of [facts.itemShare, facts.patternShare]) {
      await page.locator(`[data-made="${share}"] [data-end]`).click();
      await page.locator(`[data-made="${share}"]`).waitFor({ state: 'detached' });
    }
    await page.locator('.iw-details summary').click();
    await shot(page, 'ended');
    for (const url of [`/api/shared/${facts.itemShare}`, `/api/shared/${facts.itemShare}/picture`, `/api/shared/${facts.patternShare}`]) await refused(pages.ben, 'GET', url, 404);
    assert.equal((await pages.ben.request.get(base + facts.file.url, { headers: { 'If-None-Match': facts.file.etag } })).status(), 404, 'no 304 after the end');
    await api(pages.ben, 'GET', `/api/recipes/${facts.copy}`);
    await show(pages.ben, facts.ben, 'shared');
    await pages.ben.locator('[data-empty]').waitFor();
  });

  await step('six languages fit on a desktop, a phone and a narrow phone', async () => {
    const reader = pages.cara, giver = pages.ana;
    for (const value of LANGUAGES) {
      for (const one of [reader, giver]) await language(one, value);
      await show(giver, facts.ana, 'inventory');
      await giver.locator(`[data-lot="${facts.lot}"]`).click();
      await giver.locator('[data-share-item]').click();
      await dialog(giver).locator('[data-fields]').waitFor();
      for (const size of ['desktop', 'phone', 'narrow']) {
        await giver.setViewportSize(SIZES[size]);
        await measured(giver, `${value} ${size} item dialog`);
      }
      await giver.setViewportSize(SIZES.desktop);
      await viewer(reader, facts.cara, facts.onward);
      for (const size of ['desktop', 'phone', 'narrow']) {
        await reader.setViewportSize(SIZES[size]);
        await measured(reader, `${value} ${size} viewer`);
      }
      await show(reader, facts.cara, 'shared');
      await reader.locator('[data-tab=by]').click();
      await measured(reader, `${value} narrow shared page`);
      await reader.setViewportSize(SIZES.desktop);
      if (value === 'hu' || value === 'de') await shot(reader, `${value}-viewer`);
    }
    for (const one of [reader, giver]) await language(one, 'en');
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  for (const page of Object.values(pages)) await page.context().close();
}

// ── After the container was recreated from the image ───────────────────────

async function after(browser, facts) {
  await step('what was shared, ended and copied is the same in the new container', async () => {
    const [giver, reader, viewer_] = [await open(browser, ana), await open(browser, ben, 'narrow'), await open(browser, cara, 'phone')];
    const shares = (await api(giver, 'GET', '/api/shares')).shares;
    assert.deepEqual(shares.map(item => [item.id, item.state]).sort(), [[facts.itemShare, 'ended'], [facts.patternShare, 'ended'], [facts.viewShare, 'active']].sort());
    assert.equal((await api(reader, 'GET', '/api/shared')).shared.length, 0);
    await viewer(viewer_, facts.cara, facts.viewShare);
    await dialog(viewer_).locator('[data-view-only]').waitFor();
    await show(reader, facts.ben, 'recipes', { recipeId: facts.copy });
    await reader.locator('[data-shared-origin]').first().waitFor({ state: 'attached' });
    const exported = await send(reader, 'GET', `/api/recipes/${facts.copy}/export?format=json`);
    assert(exported.ok() && (await exported.text()).includes('ana'), 'the export of the copy credits ana');
    await measured(reader, 'narrow copy after the restart');
    await api(giver, 'POST', `/api/shares/${facts.viewShare}/end`);
    await refused(viewer_, 'GET', `/api/shared/${facts.viewShare}`, 404);
    for (const page of [giver, reader, viewer_]) await page.context().close();
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    await { before, after }[phase](browser, phase === 'before' ? undefined : JSON.parse(fs.readFileSync(factsFile, 'utf8')));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(context => context.pages()).entries()) await page.screenshot({ path: path.join(output, `FAILED-${phase}-${index}.png`) }).catch(() => undefined);
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
