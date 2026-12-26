// Community patterns in a real browser: looking around, taking a copy that nobody else sees, working with it, and looking
// after the catalog. Started by scripts/smoke_compose.py --suite community, which owns the disposable server. It prepares the
// accounts in "earlier", recreates the container before "after", and restores the
// backup of that phase into an empty volume for "restored".
//   node scripts/test-community-browser.cjs <earlier|before|after|restored> <base url> <fixture.pdf> <output dir>
// COMMUNITY_STEPS=text runs only the steps of "before" whose name has that text, after the first one.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { editPattern, readingMenu } = require('./reading.cjs');

/** My patterns: My Workshop opens them (ST-157). Found by its place in the menu, so any language will do. */
async function myPatterns(p) {
  await openPlace(p, 'library');   // ST-159: My Library, found by its data-nav
}
const { measure } = require('./measure-page.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, base, fixture, output] = process.argv.slice(2);
const owner = { username: 'community-owner', password: 'disposable-smoke-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, roomy: { width: 412, height: 915 }, narrow: { width: 320, height: 640 } };
const STARTERS = {
  'stitch-studio/amigurumi-ball': /ball/i, 'stitch-studio/drawstring-pouch': /pouch/i, 'stitch-studio/granny-square': /granny/i,
  'stitch-studio/moss-dishcloth': /dishcloth/i, 'stitch-studio/ribbed-headband': /headband/i, 'stitch-studio/sc-mug-rug': /mug rug/i,
};
const RUG = 'stitch-studio/sc-mug-rug', SQUARE = 'stitch-studio/granny-square', BALL = 'stitch-studio/amigurumi-ball', CLOTH = 'stitch-studio/moss-dishcloth';
const steps = [];
const problems = [];

async function step(name, work) {
  // COMMUNITY_STEPS=text runs only the steps of "before" whose name has that text (or one of several, between |),
  // after the first one, as the phone suite does.
  if (process.env.COMMUNITY_STEPS && phase === 'before' && steps.length && !process.env.COMMUNITY_STEPS.split('|').some(part => name.includes(part))) return;
  const started = Date.now();
  let result;
  try { result = await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', acceptDownloads: true });
  const page = await context.newPage();
  watch(page);
  await page.goto(base);
  if (who) await signIn(page, who);
  return page;
}
function watch(page) {
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `community-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data) => page.request.fetch(base + url, { method, data, headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const card = (page, entry) => page.locator(`.community-card[data-entry="${entry}"]`);
const box = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => box(page).locator('footer button[type=submit]');
const closeBox = async page => { await box(page).locator('header .project-icon-button').click(); await page.locator('.project-dialog').waitFor({ state: 'detached' }); };
// The PDF that everybody has already is called like one of the starters. A copy of a starter is a text.
const copies = async page => (await api(page, 'GET', '/api/recipes?per_page=200')).recipes.filter(item => item.file_type === 'text');
const copyCards = page => page.locator('.recipe-card').filter({ has: page.locator('.recipe-type-badge', { hasText: 'TXT' }) });
const focused = page => page.evaluate(() => { const at = document.activeElement; return `${at.tagName} ${at.className} ${at.dataset.entry ?? ''}`.trim(); });

/** By the menu, and not by the place that was saved last: My Workshop, its patterns, then Community patterns. */
async function community(page) {
  await page.locator('.app-shell').waitFor();
  // ST-159: from Edit the first Back goes to reading, and the next one closes the pattern.
  for (let step = 0; step < 2 && await page.locator('.viewer').count(); step += 1) await page.locator('.mobile-nav-back:visible, .viewer-back:visible').first().click();
  await place(page, 'community');   // ST-159: a collection of My Library
  await page.locator('.community-page').waitFor();
}
/** The choices that narrow the list live behind one button now: this opens them, if they are not open already. */
async function filters(page) {
  if (await page.locator('[data-filters]').getAttribute('aria-expanded') === 'false') await page.locator('[data-filters]').click();
  await page.locator('#community-filter-panel').waitFor();
}
/** A page of the app, wherever the menu happens to keep it: the place this window comes back to, and a fresh look. */
async function openView(page, view, shown) {
  const me = (await api(page, 'GET', '/api/auth/me')).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.locator(shown).waitFor();
}
/** Not in the words of the page, and not in anything it names or loads either. */
async function nothingOf(page, word) {
  const said = await page.evaluate(() => `${document.body.innerText}\n${[...document.querySelectorAll('[aria-label],[title],img,a')]
    .map(item => [item.getAttribute('aria-label'), item.title, item.getAttribute('src'), item.getAttribute('href')].join(' ')).join('\n')}`);
  assert(!said.toLowerCase().includes(word.toLowerCase()), `the page shows "${word}"`);
}
async function look(page, entry) {
  await card(page, entry).click();
  await box(page).locator('.community-text').waitFor();
}
async function poll(check, what, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
/** The reader has always shown the main heading of a text as one, below the one of the page. `besides` names that. */
async function measured(page, label, phone, besides = '') {
  await page.waitForTimeout(150);   // and until what fades in is there
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone })).filter(([kind]) => kind !== 'onPicture' && kind !== besides).flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}

// ── The accounts ───────────────────────────────────────────────────────────

async function earlier(browser) {
  const page = await open(browser);
  await step('three people who each have a pattern of their own already', async () => {
    await setUp(page, owner);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(page, base, who);
    const pattern = async one => {
      const made = await one.request.post(`${base}/api/recipes`, { headers: await token(one.context()), multipart: {
        title: 'Single Crochet Mug Rug', tags: 'market', categories: 'Home', files: { name: 'p.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
      assert(made.ok(), await made.text());
      return (await made.json()).id;
    };
    await pattern(page);
    await pattern(await open(browser, ben));
    const member = await open(browser, ana);
    const project = await api(member, 'POST', '/api/projects', { recipe_id: await pattern(member), name: 'An older project', status: 'active', creation_key: crypto.randomUUID() });
    await api(member, 'POST', `/api/projects/${project.id}/counter-events`, { event_id: crypto.randomUUID(), kind: 'delta', counter: 'row', delta: 7 });
  });
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = {};
  const admin = await open(browser, owner);
  const page = await open(browser, ana);
  const other = await open(browser, ben);

  await step('nobody got a copy by itself', async () => {
    for (const who of [admin, page, other]) {
      const { recipes } = await api(who, 'GET', '/api/recipes');
      assert.deepEqual(recipes.map(item => [item.title, item.file_type]), [['Single Crochet Mug Rug', 'pdf']]);
    }
  });

  // ST-164: signing in opens My Library, so an empty library shows the way there (Library.jsx), not on Social.
  await step('somebody with an empty library is shown the way', async () => {
    const own = url => new URL(url).pathname === '/api/recipes';
    await page.route(own, async route => { const answer = await route.fetch(); await route.fulfill({ response: answer, json: { ...await answer.json(), recipes: [], total: 0, pages: 0 } }); });
    await page.reload();
    await page.locator('[data-nav=library]:visible').click();
    await page.locator('.library-empty').waitFor();
    await measured(page, 'first use', false);
    await shot(page, 'desktop-01-first-use');
    await page.unroute(own);
    await button(page.locator('.library-empty'), 'Browse Community patterns').click();
    await page.locator('.community-page').waitFor();
  });

  await step('six starters, found by words and by kind', async () => {
    await community(page);
    for (const [entry, name] of Object.entries(STARTERS)) assert.match(await card(page, entry).innerText(), name);
    assert.equal(await page.locator('.community-card').count(), 6);
    assert.equal(await page.locator('.community-card', { hasText: 'Not physically tested' }).count(), 6);
    assert.equal(await page.locator('[data-manage]').count(), 0, 'a member does not look after the catalog');
    await shot(page, 'desktop-02-all');
    const shown = count => page.waitForFunction(number => document.querySelectorAll('.community-card').length === number, count);
    await page.locator('.community-search input[type=search]').fill('MUG rug');
    await shown(1);
    await page.locator('.community-search input[type=search]').fill('there is no such thing');
    await shown(0);
    await shot(page, 'desktop-03-nothing-found');
    await button(page, 'Clear Filters').click();
    await shown(6);
    // ST-157: the choices wait behind one button, which says how many of them are on. They narrow the list as before.
    assert.equal(await page.locator('[data-filter=difficulty]').count(), 0, 'the choices are not drawn before they are asked for');
    await filters(page);
    await page.locator('[data-filter=difficulty]').selectOption('beginner');
    await page.waitForFunction(() => { const at = document.querySelectorAll('.community-card').length; return at > 0 && at < 6; });
    for (const filter of ['craft', 'language', 'terminology']) assert.equal(await page.locator(`[data-filter=${filter}] option`).count(), 2, filter);
    assert.equal(await page.locator('[data-filters] .collection-filter-count').innerText(), '1', 'the button says how many are on');
    await page.locator('[data-filters]').click();
    await page.locator('#community-filter-panel').waitFor({ state: 'detached' });
    await page.waitForFunction(() => { const at = document.querySelectorAll('.community-card').length; return at > 0 && at < 6; });
    assert.equal(await page.locator('[data-filters] .collection-filter-count').innerText(), '1', 'a closed panel keeps its choices');
    await filters(page);
    await page.locator('[data-filter=difficulty]').selectOption('');
    await shown(6);
    assert.equal(await page.locator('[data-filters] .collection-filter-count').count(), 0, 'nothing is on again');
    await measured(page, 'the list', false);
  });

  // Needs the invented Ravelry of the ST-157 harness; a run without it never asks Ravelry anything.
  await step('Ravelry patterns stand beside native content on Home and in Community', async () => {
    if (!process.env.RAVELRY_FIXTURE) return { left_out: 'no invented Ravelry in this run' };
    const mark = 'notforthebrowser';   // every value the fixture pads its answers with
    const saved = await api(admin, 'GET', '/api/admin/integrations/ravelry');
    await api(admin, 'PUT', '/api/admin/integrations/ravelry', { version: saved.version, enabled: true,
      username: 'invented-readonly', password: 'disposable-ravelry-password', ttl_minutes: 15 });
    assert.deepEqual(await api(page, 'GET', '/api/integrations/ravelry'), { enabled: true, source: 'app', reconnect: false });   // ST-153: and by which way
    // Something of this household's own for them to stand next to.
    const own = await api(page, 'POST', '/api/social/posts', { op_id: crypto.randomUUID(), audience: 'public', body: 'Okapi blanket, finished', pictures: [] });
    const list = await api(page, 'GET', '/api/integrations/ravelry/discover');
    assert.deepEqual([list.enabled, list.items.length, list.unavailable], [true, 12, '']);
    assert(!JSON.stringify(list).includes(mark), 'the answer carries something that must stay on Ravelry');
    assert((await api(page, 'GET', '/api/integrations/ravelry/discover')).cached, 'the same list again, without asking Ravelry again');

    // Her window was open before any of this: a fresh look at Home asks anew.
    await openView(page, 'home', '[data-social-home]');
    const feed = page.locator('.social-list[data-timeline=all]');
    // The feed's More (ST-165/ST-167) stands in the end block under the list, which says what happens, not inside the list.
    const MORE = '[data-social-home] [data-feed-end] [data-more]';
    await feed.locator(`[data-post="${own.id}"]`).waitFor();
    await poll(async () => (await feed.locator('[data-ravelry-item]').count()) === 10, 'the dated patterns are in Latest');
    const order = await feed.evaluate(item => [...item.querySelectorAll('[data-post],[data-ravelry-item]')].map(entry => entry.dataset.post ? 'post' : entry.dataset.published || 'no day'));
    assert.equal(order[0], 'post', "what was posted today comes before patterns published today");
    assert.deepEqual([...order.slice(1)].sort().reverse(), order.slice(1), `by their own day, newest first: ${order.join(' ')}`);
    assert.equal(await feed.locator('[data-ravelry-item][data-source=ravelry]').count(), 10, 'each one says where it comes from');
    assert.equal(await feed.locator('[data-ravelry-item] img').count(), 0, 'a picture from Ravelry');
    // ST-198: through the read-only app there are no pictures; each card says that connecting one's own Ravelry shows them.
    assert.deepEqual([...new Set(await feed.locator('[data-ravelry-item] [data-ravelry-connect-picture]').allInnerTexts())], ['Connect Ravelry to see pictures']);
    assert.equal(await feed.locator('[data-ravelry-item] [data-ravelry-connect-picture]').count(), 10, 'on every card');
    const suggestions = page.locator('[data-ravelry-suggestions]');
    await suggestions.locator('[data-ravelry-item]').first().waitFor();
    assert.equal(await suggestions.locator('[data-ravelry-item][data-published=""]').count(), 2, 'patterns without a day are suggestions, never dated activity');
    // ST-157: a plain heading and the one line about where they come from. Nothing explains how Ravelry keeps its dates.
    assert.equal(await page.locator('[data-ravelry-suggestions] > p').count(), 0, 'the group explains itself to the reader');
    await nothingOf(page, 'publication date');
    await page.locator('[data-ravelry-note]').first().waitFor();
    const links = await page.locator('[data-ravelry-item] a').evaluateAll(all => all.map(one => [one.href, one.target, one.rel]));
    assert.equal(links.length, 12);
    assert(links.every(([href, target, rel]) => href.startsWith('https://www.ravelry.com/patterns/library/') && target === '_blank' && rel.includes('noreferrer')), JSON.stringify(links[0]));
    await nothingOf(page, mark);
    await measured(page, 'Home with both sources', false);
    await shot(page, 'desktop-17-home-both-sources');
    // ST-158: Latest narrowed to one craft, at once and from what is here. A post says no craft, so it waits under All.
    const homeAsked = [];
    const homeListen = request => { if (/\/api\/(integrations\/ravelry|social\/timeline)/.test(request.url())) homeAsked.push(new URL(request.url()).pathname); };
    page.on('request', homeListen);
    await page.locator('[data-craft-filter] select').selectOption('knitting');
    await feed.locator(`[data-post="${own.id}"]`).waitFor({ state: 'detached' });
    assert.deepEqual(await feed.locator('[data-ravelry-item]').evaluateAll(all => all.map(one => one.dataset.craft)), Array(5).fill('knitting'), 'the dated knitting patterns');
    assert.deepEqual(await page.locator('[data-ravelry-suggestions] [data-ravelry-item]').evaluateAll(all => all.map(one => one.dataset.craft)), ['knitting']);
    // ST-198: each is a post's size, its picture square over the card's whole width and the words under it.
    const shapes = await feed.locator('.ravelry-card--feed').evaluateAll(all => all.map(card => {
      const own = card.getBoundingClientRect(), thumb = card.querySelector('.recipe-card-thumb').getBoundingClientRect(),
        title = card.querySelector('.recipe-card-title').getBoundingClientRect(), style = getComputedStyle(card),
        inner = own.width - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
      return [Math.round(thumb.width / thumb.height * 100) / 100, Math.abs(thumb.width - inner) < 1, title.top >= thumb.bottom - 1]; }));
    assert.deepEqual(shapes, Array(5).fill([1, true, true]), JSON.stringify(shapes));
    // Posts have no known craft, so none is shown; the knitting patterns fill the list, and More stays there when there is more.
    assert.equal(await page.locator('[data-empty-craft]').count(), 0, 'the list is not empty, so it does not say so');
    for (const more of await page.locator(MORE).all()) assert(await more.isEnabled(), 'More stays usable');
    await shot(page, 'desktop-17b-home-knitting');
    await page.locator('[data-craft-filter] select').selectOption('');
    await feed.locator(`[data-post="${own.id}"]`).waitFor();
    await poll(async () => (await feed.locator('[data-ravelry-item]').count()) === 10, 'All restores Latest');
    page.off('request', homeListen);
    assert.deepEqual(homeAsked, [], 'choosing a craft asked again');

    // ST-158 r2: a craft whose patterns from Ravelry all lack a day. They stand among the suggestions, so Latest does not
    // say there is nothing of that craft, and More still reaches the posts further back. Then a craft with nothing at all.
    // Both answers are invented in the browser, so the server and its cache are not involved.
    const invent = (id, craft, published) => ({ id, name: `Invented ${published ? 'dated' : 'undated'} ${craft} ${id}`, credit: `Invented ${craft} designer`,
      url: `https://www.ravelry.com/patterns/library/invented-${id}`, free: true, craft, published, price: null, currency: null });
    let invented = [invent(901, 'crochet', '2024-01-01'), invent(902, 'crochet', '2024-02-01'), invent(903, 'knitting', null), invent(904, 'knitting', null)];
    const further = [];
    const discovered = route => route.fulfill({ json: { enabled: true, items: invented, unavailable: '' } });
    const timelined = async route => {
      const before = new URL(route.request().url()).searchParams.get('before');
      if (before === 'invented-cursor') { further.push(before); return route.fulfill({ json: { posts: [], next: null } }); }
      const real = await route.fetch();
      return route.fulfill({ response: real, json: { ...(await real.json()), next: 'invented-cursor' } });
    };
    const isDiscover = url => url.pathname === '/api/integrations/ravelry/discover';
    const isTimeline = url => url.pathname === '/api/social/timeline';
    await page.route(isDiscover, discovered);
    await page.route(isTimeline, timelined);
    try {
      await openView(page, 'home', '[data-social-home]');
      await feed.locator(`[data-post="${own.id}"]`).waitFor();
      await page.locator('[data-craft-filter] select').selectOption('knitting');
      await page.locator(`[data-post="${own.id}"]`).waitFor({ state: 'detached' });
      assert.deepEqual(await page.locator('[data-ravelry-suggestions] [data-ravelry-item]').evaluateAll(all => all.map(one => one.dataset.craft)), ['knitting', 'knitting'], 'the knitting patterns without a day stay');
      assert.equal(await page.locator('[data-empty-craft]').count(), 0, 'Latest says there is nothing of this craft while its patterns are shown');
      await shot(page, 'desktop-17c-home-knitting-undated');
      // ST-165: the end of this short list is in view, so the posts further back are asked for by themselves (endless
      // loading) and nobody has to press More. Then the end says that is everything, and no More is left.
      await poll(async () => further.length === 1, 'the posts further back are asked for');
      await page.locator('[data-social-home] [data-feed-end=end]').waitFor();
      assert.equal(await page.locator(MORE).count(), 0, 'no More once everything has come');
      // Nothing of this craft at all: Latest says so, the posts further back are still reached, and All is still there.
      invented = invented.filter(item => item.craft === 'crochet');
      await openView(page, 'home', '[data-social-home]');
      await feed.locator(`[data-post="${own.id}"]`).waitFor();
      await page.locator('[data-craft-filter] select').selectOption('knitting');
      await page.locator('[data-empty-craft]').waitFor();
      assert.equal(await page.locator('[data-ravelry-item]').count(), 0, 'no crochet pattern under Knitting');
      await poll(async () => further.length === 2, 'the posts further back are still asked for when nothing of this craft is loaded');
      await page.locator('[data-social-home] [data-feed-end=end]').waitFor();
      await shot(page, 'desktop-17d-home-knitting-none');
      await page.locator('[data-craft-filter] select').selectOption('');
      await page.locator(`[data-post="${own.id}"]`).waitFor();
      assert.equal(await page.locator('[data-empty-craft]').count(), 0);
    } finally {
      await page.unroute(isTimeline, timelined);
      await page.unroute(isDiscover, discovered);
    }

    await openView(page, 'community', '.community-page');
    await page.locator('[data-ravelry-from] [data-ravelry-item]').first().waitFor();
    assert.equal(await page.locator('[data-ravelry-from] [data-ravelry-item]').count(), 12);
    assert.equal(await page.locator('.community-card').count(), 6, 'the Community patterns are as they were');
    assert.equal(await page.locator('.community-card[data-ravelry-item], [data-ravelry-item].community-card').count(), 0, 'a Ravelry pattern is no Community pattern');
    await nothingOf(page, mark);
    await measured(page, 'Community with both sources', false);
    await shot(page, 'desktop-18-community-both-sources');

    // ST-158: the page's choices narrow both lists at once, from what is already here: no search to submit and nothing
    // asked again. The owner chose Crochet and still saw a knitting pattern from Ravelry.
    const asked = [];
    const listen = request => { if (request.url().includes('/api/integrations/ravelry')) asked.push(new URL(request.url()).pathname); };
    page.on('request', listen);
    const from = page.locator('[data-ravelry-from] [data-ravelry-item]');
    const crafts = () => from.evaluateAll(all => all.map(one => one.dataset.craft || 'unknown'));
    const natives = () => page.locator('.community-card').evaluateAll(all => all.map(one => one.dataset.craft));
    const native = [...new Set(await natives())];
    assert.equal(native.length, 1, `the starters are of one craft: ${native}`);
    await filters(page);
    await page.locator('[data-filter=craft]').selectOption('crochet');
    await poll(async () => (await crafts()).every(craft => craft === 'crochet'), 'only crochet patterns from Ravelry under Crochet');
    assert.deepEqual(await crafts(), Array(6).fill('crochet'), 'six crochet patterns from Ravelry, and no knitting one');
    assert.deepEqual([...new Set(await natives())], ['crochet'], 'the Community patterns under Crochet');
    assert.equal(await page.locator('[data-ravelry-from] [data-ravelry-item][data-craft=crochet]').count(), 6, 'ST-191: each says its craft');
    await page.locator('[data-filter=craft]').selectOption('knitting');
    await poll(async () => (await crafts()).length === 6 && (await crafts()).every(craft => craft === 'knitting'), 'only knitting from Ravelry under Knitting');
    assert.equal(await page.locator('.community-card').count(), 0, 'no Community pattern is knitting');
    // ST-158 r2: six patterns match, so the page does not say that nothing does. The Community group says it has none,
    // in one line, and the way back stays.
    assert.equal(await page.locator('.projects-empty').count(), 0, 'a page-wide empty state while six patterns match');
    await nothingOf(page, 'No patterns match this search');
    await page.locator('[data-none-here] [data-clear-filters]').waitFor();
    await shot(page, 'desktop-19-community-knitting');
    await page.locator('[data-filter=craft]').selectOption('');
    await poll(async () => (await from.count()) === 12 && (await page.locator('.community-card').count()) === 6, 'All restores both lists');
    // A choice that Ravelry's patterns cannot be known to match leaves them out rather than show them as matching.
    const spoken = await page.locator('[data-filter=language] option').evaluateAll(all => all.map(one => one.value).filter(Boolean));
    await page.locator('[data-filter=language]').selectOption(spoken[0]);
    await page.locator('[data-ravelry-from]').waitFor({ state: 'detached' });
    assert.equal(await page.locator('.community-card').count(), 6);
    await nothingOf(page, 'metadata');
    await page.locator('[data-filter=language]').selectOption('');
    await poll(async () => (await from.count()) === 12, 'All again');
    // Words narrow Ravelry's patterns too, by name and designer.
    await page.locator('.community-search-field input').fill('knitting designer');
    await poll(async () => (await from.count()) === 6, 'the words of the search');
    await page.locator('.community-search-field input').fill('');
    await poll(async () => (await from.count()) === 12, 'no words');
    // ST-158 r2: nothing anywhere: then the page says so, with the way back to both lists.
    await page.locator('.community-search-field input').fill('no such pattern anywhere');
    await page.locator('[data-ravelry-from]').waitFor({ state: 'detached' });
    await page.locator('.projects-empty [data-clear-filters]').click();
    await poll(async () => (await from.count()) === 12 && (await page.locator('.community-card').count()) === 6, 'Clear filters restores both lists');
    page.off('request', listen);
    assert.deepEqual(asked, [], 'choosing asked Ravelry, or this server, for anything');
    // The price a pattern is listed at, when Ravelry says it; a free one says Free and nothing else. ST-165: a card's facts
    // are its chips.
    const told = await from.evaluateAll(all => all.map(one => [one.dataset.price ?? '', one.querySelector('.recipe-card-chips')?.textContent ?? '']));
    assert.equal(told.filter(([price]) => price === '5.00').length, 10, JSON.stringify(told));
    assert(told.every(([price, text]) => (price ? text.includes('Listed at $5.00') && !text.includes('Free') : text.includes('Free'))), JSON.stringify(told));
    await page.locator('[data-filters]').click();   // closed again, as the rest of this run expects
    await page.locator('#community-filter-panel').waitFor({ state: 'detached' });

    for (const size of ['roomy', 'narrow']) {
      const hand = await open(browser, ana, size);
      await openView(hand, 'home', '[data-social-home]');
      await hand.locator('.social-list [data-ravelry-item]').first().waitFor();
      await measured(hand, `${size} Home with both sources`, true);
      await shot(hand, `${size}-17-home-both-sources`);
      await openView(hand, 'community', '.community-page');
      await hand.locator('[data-ravelry-from] [data-ravelry-item]').first().waitFor();
      await measured(hand, `${size} Community with both sources`, true);
      await shot(hand, `${size}-18-community-both-sources`);
      await hand.context().close();
    }

    // The operator switches it off again: the pages are the household's own, with nothing missing and nothing broken.
    const now = await api(admin, 'GET', '/api/admin/integrations/ravelry');
    await api(admin, 'PUT', '/api/admin/integrations/ravelry', { version: now.version, enabled: false, username: now.username, password: '', ttl_minutes: now.ttl_minutes });
    assert.deepEqual(await api(page, 'GET', '/api/integrations/ravelry'), { enabled: false, source: '', reconnect: false });
    await openView(page, 'home', '[data-social-home]');
    await page.locator(`[data-post="${own.id}"]`).waitFor();
    assert.equal(await page.locator('[data-ravelry-item], [data-ravelry-note], [data-ravelry-quiet]').count(), 0, 'something of Ravelry is left');
    assert.equal(await page.locator('.project-error').count(), 0, 'a wall where discovery was');
    await openView(page, 'community', '.community-page');
    await card(page, RUG).waitFor();
    assert.deepEqual([await page.locator('.community-card').count(), await page.locator('[data-ravelry-from]').count()], [6, 0]);
    return { patterns: list.items.length, dated: order.length - 1 };
  });

  await step('each starter can be read in full before anything is added', async () => {
    for (const entry of Object.keys(STARTERS)) {
      await look(page, entry);
      const text = await box(page).innerText();
      for (const words of ['Not physically tested', 'Your yarn, hook and gauge will affect the finished size.', 'Stitch Studio starter collection', 'US terms', 'English', 'Crochet', 'Terms of use: MIT License']) assert(text.includes(words), `${entry}: ${words}`);
      assert(await box(page).locator('.community-text').evaluate(item => item.textContent.length) > 900, entry);
      await shot(page, `desktop-04-${entry.split('/')[1]}`);
      if (entry === RUG) {
        await box(page).locator('.community-terms summary').click();
        await box(page).locator('.community-terms-text', { hasText: 'Permission is hereby granted' }).waitFor();
        await measured(page, 'the preview', false);
      }
      await closeBox(page);
    }
    assert.equal((await copies(page)).length, 0, 'looking adds nothing');
  });

  await step('keyboard alone: open, add, and go on to the copy', async () => {
    await page.locator('.community-search input[type=search]').focus();
    for (let at = 0; at < 30 && !(await focused(page)).includes(RUG); at += 1) await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    await box(page).locator('.community-text').waitFor();
    assert(await box(page).evaluate(item => item.contains(document.activeElement)));
    await page.keyboard.press('Escape');
    await page.locator('.project-dialog').waitFor({ state: 'detached' });
    assert((await focused(page)).includes(RUG), 'the keyboard is back where it was');
    await page.keyboard.press('Enter');
    await box(page).locator('.community-text').waitFor();
    await page.keyboard.press('Shift+Tab');
    for (let at = 0; at < 8 && !await submit(page).evaluate(item => item === document.activeElement); at += 1) await page.keyboard.press('Shift+Tab');
    assert.equal(await submit(page).innerText(), 'Add to my library');
    await page.keyboard.press('Enter');
    await box(page).getByRole('status').filter({ hasText: 'This copy is yours alone' }).waitFor();
    assert.equal(await submit(page).innerText(), 'Open my copy');
    assert((await focused(page)).startsWith('P project-note'), 'what happened is read out first');
    await shot(page, 'desktop-05-added');
    await closeBox(page);
    await card(page, RUG).getByText('In your library').waitFor();
    [{ id: facts.rug }] = await copies(page);
  });

  await step('a lost answer and a second try make one copy, also after closing the dialog', async () => {
    const asked = [];
    await page.route('**/api/community/adoptions', async route => {
      asked.push(route.request().postDataJSON().operation_id);
      if (asked.length === 1) { await route.fetch(); await route.abort(); } else await route.continue();
    });
    await look(page, SQUARE);
    await submit(page).click();
    await box(page).getByRole('alert').filter({ hasText: "it won't be added twice" }).waitFor();
    assert.equal((await copies(page)).length, 2, 'the server did it');
    await shot(page, 'desktop-06-no-answer');
    await closeBox(page);
    // Losing the answer looks like losing the connection, and the page loads its list again when that is back.
    await look(page, SQUARE);
    const action = await submit(page).innerText();
    if (action !== 'Open my copy') { await submit(page).click(); await box(page).getByRole('status').filter({ hasText: 'You have a copy' }).or(box(page).getByText('This copy is yours alone')).waitFor(); }
    assert.equal(new Set(asked).size, 1, 'the second try is the same request');
    assert.equal((await copies(page)).length, 2);
    await page.unroute('**/api/community/adoptions');
    await closeBox(page);
    return { requests: asked.length };
  });

  await step('two windows, and two clicks at once', async () => {
    const second = await page.context().newPage();
    watch(second);
    await second.goto(base);
    await community(second);
    for (const who of [page, second]) await look(who, BALL);
    await Promise.all([page, second].map(who => submit(who).evaluate(item => { item.click(); item.click(); })));
    for (const who of [page, second]) await poll(async () => await submit(who).innerText() === 'Open my copy', 'added');
    const mine = (await copies(page)).filter(item => /ball/i.test(item.title));
    assert.equal(mine.length, 1);
    await second.close();
    await closeBox(page);
    await api(page, 'DELETE', `/api/recipes/${mine[0].id}`);
    await page.reload();
    await community(page);
    assert.equal(await card(page, BALL).getByText('In your library').count(), 0, 'it can be added again');
  });

  await step('the copy is an ordinary pattern that nobody else sees', async () => {
    await look(page, RUG);
    await submit(page).click();
    await page.locator('.viewer').waitFor();
    // The copy opens to read; where it came from is with its details, one press away (ST-157).
    await readingMenu(page, '[data-read-info]');
    const origin = page.locator('.copy-origin:visible').first();
    await origin.getByText('In My patterns',{exact:true}).waitFor();
    await origin.getByText('version 1').waitFor();
    await origin.getByText('Not physically tested').waitFor();
    await measured(page, 'the copy', false, 'headings');
    await shot(page, 'desktop-07-my-copy');
    await editPattern(page);   // ST-157: changing the words of a pattern belongs to Edit
    // A copy's own text has its Edit in the "Editable copy" header (stale here before ST-157).
    await button(page.locator('.text-version-header'), 'Edit').click();
    const text = await page.locator('.text-version-editor').inputValue();
    await page.locator('.text-version-editor').fill(`${text}\nMy own border: crab stitch around.\n`);
    await button(page.locator('.text-version-actions'), 'Save Changes').click();
    await page.locator('.text-version-panel .recipe-markdown', { hasText: 'My own border: crab stitch' }).waitFor();
    // A new word for it stays one's own, also while it is only typed.
    await readingMenu(page, 'button[aria-label="Edit pattern"]');   // in More actions with the pattern's other actions
    await page.locator('.edit-modal .taxonomy-open-btn').last().click();
    await page.locator('.taxonomy-search').fill('surprise for ben');
    await page.locator('.taxonomy-search').press('Enter');
    await page.locator('.taxonomy-card-check').waitFor();
    assert(!(await (await send(other, 'GET', '/api/tags?all=true')).text()).includes('surprise'));
    await page.locator('.taxonomy-done').click();
    await button(page.locator('.edit-modal'), 'Save Changes').click();
    await page.locator('.edit-modal').waitFor({ state: 'detached' });
    await page.locator('.viewer-sidebar .meta-pill', { hasText: 'surprise for ben' }).waitFor();

    // Back goes where the copy came from, Community; the copy itself waits in My patterns (ST-157).
    await page.locator('.viewer-back:visible').click();
    await page.locator('.community-page').waitFor();
    await myPatterns(page);
    await copyCards(page).first().waitFor();
    assert.equal(await page.locator('.recipe-card').count(), 3);
    await measured(page, 'the library', false);
    await shot(page, 'desktop-08-library');
    for (const who of [other, admin]) {
      const name = who === admin ? 'an administrator' : 'a member';
      await who.reload();
      await myPatterns(who);   // the "Patterns" menu item was stale before ST-157
      await who.locator('.recipe-card').first().waitFor();
      assert.equal(await who.locator('.recipe-card').count(), 1, name);
      for (const url of ['/api/recipes?search=crab', '/api/recipes?search=surprise', '/api/tags?all=true&details=true', '/api/work-queue', ...(who === admin ? ['/api/admin/user-actions?limit=1000', '/api/admin/community'] : [])]) {
        const answer = await (await send(who, 'GET', url)).text();
        for (const secret of [facts.rug, 'surprise', 'crab']) assert(!answer.includes(secret), `${name}: ${secret} in ${url}`);
      }
      for (const [method, url] of [['GET', ''], ['PUT', ''], ['DELETE', ''], ['GET', '/export?format=zip'], ['PUT', '/text-version'], ['GET', '/originals'], ['GET', '/revisions'], ['PUT', '/favorite']]) {
        const [hidden, missing] = await Promise.all([facts.rug, 'never-there'].map(id => send(who, method, `/api/recipes/${id}${url}`, method === 'GET' ? undefined : {})));
        assert.deepEqual([hidden.status(), await hidden.text()], [404, await missing.text()], `${name}: ${method} ${url}`);
      }
      const { recipes: [own] } = await api(who, 'GET', '/api/recipes');
      const mixed = await send(who, 'PUT', '/api/recipes/bulk-update', { ids: [own.id, facts.rug], tags: ['bulk'], categories: [] });
      assert.deepEqual([mixed.status(), (await mixed.json()).detail.recipe_ids], [404, [facts.rug]], name);
      assert(!(await api(who, 'GET', `/api/recipes/${own.id}`)).tags.includes('bulk'), 'all of them or none');
    }
  });

  await step('a project from the copy: kept on the device, worked on without a connection, sent once', async () => {
    await copyCards(page).filter({ hasText: /mug rug/i }).click();
    await readingMenu(page, '[data-read-project]');   // Add to project is an explicit choice in the reader's menu (ST-157, ST-160)
    await page.locator('[data-chooser-new]').click();   // a new project starts from its chooser
    await page.locator('.project-dialog input').first().fill('Rugs for the market');
    await page.locator('.project-dialog button[type=submit]').click();
    await page.locator('.workbench-title h1', { hasText: 'Rugs for the market' }).waitFor();
    await page.locator('.pattern-list--text .recipe-markdown', { hasText: 'crab stitch' }).waitFor();
    await page.locator('.offline-control').click();
    await button(box(page), 'Keep offline').click();
    await page.locator('.offline-control[data-keep=ready]').waitFor({ timeout: 45_000 });
    await button(box(page), 'Close').last().click();
    await page.context().setOffline(true);
    await page.reload();
    await page.locator('.pattern-list--text .recipe-markdown', { hasText: 'crab stitch' }).waitFor();
    for (let clicks = 0; clicks < 3; clicks += 1) await page.locator('.workbench-counters [data-counter=row] .counter-step--add').click();
    await page.locator('.workbench-notes textarea').fill('Written without a connection');
    await page.locator('.save-state[data-save=device]').waitFor();
    await shot(page, 'desktop-09-offline');
    // Community lives in My Workshop's patterns (the "Community" menu item was stale before ST-157).
    // Offline, the projects kept on the device still open; the patterns need a connection, and say so.
    // ST-159: My Library still opens the patterns offline, and says they need a connection; it never opens My Studio instead.
    await page.locator('[data-nav=library]:visible').click();
    await page.locator('.needs-connection').waitFor();
    await page.context().setOffline(false);
    await page.locator('[data-pattern-select]').selectOption('community', { timeout: 30_000 });   // ST-165: the heading chooses
    await page.locator('.community-page .community-card').first().waitFor({ timeout: 30_000 });
    const project = (await api(page, 'GET', '/api/projects')).projects.find(item => item.name === 'Rugs for the market');
    facts.project = project.id;
    const state = () => api(page, 'GET', `/api/projects/${facts.project}`);
    await poll(async () => (await state()).notes.body === 'Written without a connection', 'the note arrives', 30);
    assert.equal((await state()).counters.items.find(item => item.key === 'row').value, 3, 'counted once');
    // Changing the copy afterwards leaves the project with the text it began with.
    const { updated_at } = await api(page, 'GET', `/api/recipes/${facts.rug}/text-version`);
    await api(page, 'PUT', `/api/recipes/${facts.rug}/text-version`, { content_markdown: '# My rug\n\nRow 1: all of it rewritten.\n', base_updated_at: updated_at });
  });

  await step('losing the connection in the middle of reading', async () => {
    await look(page, CLOTH);
    await page.context().setOffline(true);
    await box(page).getByRole('alert').filter({ hasText: 'needs a connection' }).waitFor({ timeout: 30_000 });
    assert(await submit(page).isDisabled());
    await page.context().setOffline(false);
    await poll(async () => !await submit(page).isDisabled(), 'it goes on', 30);
    await closeBox(page);
  });

  await step('terms and origin are in an exported file', async () => {
    await look(page, RUG);
    await submit(page).click();
    await page.locator('.viewer').waitFor();
    await readingMenu(page, '[data-export-pattern]');   // ST-159: in the menu's Share and export group
    await box(page).getByText('The terms of use go along with the file').waitFor();
    for (const [format, words] of [['markdown', ['all of it rewritten', 'Permission is hereby granted', 'Stitch Studio starter collection']], ['json', [RUG, 'MIT License', 'Permission is hereby granted']]]) {
      await box(page).locator(`[data-format="${format}"] input`).check();
      const [file] = await Promise.all([page.waitForEvent('download'), button(box(page), 'Save file').click()]);
      const text = fs.readFileSync(await file.path(), 'utf8');
      for (const part of words) assert(text.includes(part), `${format}: ${part}`);
    }
    await shot(page, 'desktop-10-export');
    await closeBox(page);
  });

  await step('somebody else signs in while an Add is on its way, or the sign-in ends', async () => {
    const tab = await open(browser, ana);
    await community(tab);
    await look(tab, CLOTH);
    let go;
    const held = new Promise(resolve => { go = resolve; });
    let arrived;
    const reached = new Promise(resolve => { arrived = resolve; });
    await tab.route('**/api/community/adoptions', async route => { arrived(); await held; await route.continue(); });
    const before = (await copies(page)).length;
    await submit(tab).click();
    await reached;
    const next = await tab.context().newPage();
    watch(next);
    await next.goto(base);
    await next.evaluate(() => fetch('/api/auth/me'));
    await next.request.post(`${base}/api/auth/logout`, { headers: await token(tab.context()), data: {} });
    await next.reload();
    await signIn(next, ben);
    go();
    await next.waitForTimeout(1500);
    assert.equal((await copies(other)).length, 0, 'the next person has nothing from it');
    assert((await copies(page)).length <= before + 1);
    await community(next);
    assert.equal(await next.getByText('In your library').count(), 0);
    await poll(async () => !await tab.getByText('This copy is yours alone').count(), 'nothing is told to the wrong person');
    for (const copy of (await copies(page)).filter(item => /dishcloth/i.test(item.title))) await api(page, 'DELETE', `/api/recipes/${copy.id}`);
    await tab.context().close();

    const late = await open(browser, ana);
    await community(late);
    await look(late, CLOTH);
    await late.context().clearCookies();
    await submit(late).click();
    await late.locator('.notice-bar', { hasText: 'Sign in again' }).waitFor();
    assert.equal((await copies(page)).length, before, 'a sign-in that is over adds nothing');
    await closeBox(late);
    await button(late.locator('.notice-bar'), 'Sign in again').click();
    const again = late.locator('.sign-in-again-box');
    await again.locator('#username').fill(ana.username);
    await again.locator('#password').fill(ana.password);
    await again.locator('.login-btn').click();
    await again.waitFor({ state: 'detached' });
    await look(late, CLOTH);
    await submit(late).click();
    await box(late).getByText('This copy is yours alone').waitFor();
    const mine = (await copies(page)).filter(item => /dishcloth/i.test(item.title));
    assert.equal(mine.length, 1);
    await api(page, 'DELETE', `/api/recipes/${mine[0].id}`);
    await late.context().close();
  });

  await step('an administrator writes a pattern, offers it, changes it and archives another', async () => {
    const fillIn = async values => { for (const [name, value] of Object.entries(values)) await box(admin).locator(`[data-field="${name}"]`).fill(value); };
    await community(admin);
    await admin.locator('[data-manage]').click();
    await admin.locator('.community-new').click();
    await fillIn({ title: 'Shell edging', summary: 'A row of shells for any blanket.', content: 'Row 1: *sk 2, 5 dc in next st, sk 2, sc* repeat.' });
    assert(await submit(admin).isDisabled(), 'whose it is and on which terms has to be said');
    await fillIn({ attribution: 'Nora Example', permission: 'She wrote it and allowed it.', terms_name: 'Household use', terms: 'Only for this household. Do not sell it.' });
    await measured(admin, 'the form', false);
    await shot(admin, 'desktop-11-new-entry');
    await submit(admin).click();
    await box(admin).locator('.project-badge', { hasText: 'Draft' }).waitFor();
    await community(other);
    await card(other, RUG).waitFor();
    assert.equal(await other.getByText('Shell edging').count(), 0, 'a draft is not offered');
    await shot(admin, 'desktop-12-draft');
    await submit(admin).click();
    await box(admin).locator('.project-badge', { hasText: 'Offered' }).waitFor();
    await closeBox(admin);
    facts.edging = await admin.locator('.community-card', { hasText: 'Shell edging' }).getAttribute('data-entry');
    const at = `/api/admin/community/entries/${facts.edging}`;

    await other.reload();
    await community(other);
    await look(other, facts.edging);
    assert((await box(other).innerText()).includes('Row 1: *sk 2, 5 dc'), 'plain text is shown as it was written');

    // Two administrators: the second one is told, sees the other text, and nothing gets lost.
    await card(admin, facts.edging).click();
    await button(box(admin), 'Edit').click();
    await box(admin).locator('[data-field=content]').fill('Row 1: *sk 2, 7 dc in next st, sk 2, sc* repeat.');
    const current = await api(admin, 'GET', at);
    const written = Object.fromEntries(['title', 'summary', 'content', 'craft', 'language', 'details', 'tested', 'attribution', 'permission', 'terms_name', 'terms'].map(key => [key, current[key]]));
    await api(admin, 'PUT', at, { ...written, format: 'plain', content: 'Row 1: the other administrator was here.', revision: current.revision });
    await submit(admin).click();
    await box(admin).getByRole('alert').filter({ hasText: 'Another administrator has changed this' }).waitFor();
    await box(admin).locator('.community-other', { hasText: 'the other administrator was here' }).waitFor();
    await shot(admin, 'desktop-13-two-administrators');
    await submit(admin).click();
    await box(admin).getByText('Version 1 is offered. Version 3 is waiting.').waitFor();
    await measured(admin, 'the entry', false);
    await shot(admin, 'desktop-14-waiting-version');
    await submit(admin).click();
    await box(admin).getByText('is waiting').waitFor({ state: 'detached' });
    await closeBox(admin);

    // Who has the older one on the screen is shown the newer one before anything is added.
    await submit(other).click();
    await box(other).getByRole('alert').filter({ hasText: 'There is a newer version' }).waitFor();
    assert.equal((await copies(other)).length, 0);
    await box(other).getByText('7 dc in next st').waitFor();
    await submit(other).click();
    await box(other).getByText('This copy is yours alone').waitFor();
    [{ id: facts.bens }] = await copies(other);
    await closeBox(other);

    const square = await api(admin, 'GET', `/api/admin/community/entries/${SQUARE}`);
    await api(admin, 'PUT', `/api/admin/community/entries/${SQUARE}`, { ...Object.fromEntries(Object.keys(written).map(key => [key, square[key]])), format: 'markdown', title: 'Granny Square, shorter', revision: square.revision });
    await api(admin, 'PUT', `/api/admin/community/state/${SQUARE}`, { revision: square.revision + 1, action: 'publish', version: 2 });
    await card(admin, RUG).click();
    await admin.locator('[data-archive]').click();
    await button(admin.getByRole('alertdialog'), 'Archive').click();
    await box(admin).locator('.project-badge', { hasText: 'Archived' }).waitFor();
    await closeBox(admin);
    await shot(admin, 'desktop-15-manage');
    await page.reload();
    await community(page);
    await card(page, facts.edging).waitFor();
    assert.equal(await card(page, RUG).count(), 0, 'archived entries are not offered');
    assert((await copies(page)).some(item => item.id === facts.rug), 'and copies stay');
    await look(page, SQUARE);
    await box(page).getByText('Yours is from version 1, and this is version 2').waitFor();
    await shot(page, 'desktop-16-newer-version');
    await closeBox(page);
  });

  await step('six languages, light and dark, on 390 and 320 px', async () => {
    const small = await open(browser, ana, 'phone');
    const narrow = await open(browser, owner, 'narrow');
    for (const [language, theme] of [['en', 'dark'], ['no', 'light'], ['de', 'dark'], ['fr', 'light'], ['es', 'dark'], ['hu', 'light']]) {
      for (const who of [small, narrow]) {
        const label = `${language} ${theme} ${who === small ? 390 : 320}`;
        await api(who, 'PUT', '/api/auth/settings', { language, theme });
        await who.reload();
        await community(who);
        await card(who, CLOTH).waitFor();
        await measured(who, label, true);
        if (['en', 'de'].includes(language)) await shot(who, `${who === small ? 'phone' : 'narrow'}-${language}-${theme}-list`);
        await look(who, CLOTH);
        await box(who).locator('.community-terms summary').click();
        await measured(who, `${label} preview`, true);
        if (['en', 'hu'].includes(language)) await shot(who, `${who === small ? 'phone' : 'narrow'}-${language}-${theme}-preview`);
        await closeBox(who);
        if (who === small) continue;
        await who.locator('[data-manage]').click();
        await card(who, facts.edging).waitFor();
        await measured(who, `${label} manage`, true);
        await card(who, facts.edging).click();
        await box(who).locator('.community-text').waitFor();
        await measured(who, `${label} entry`, true);
        if (language === 'de') await shot(who, 'narrow-de-dark-entry');
        await closeBox(who);
        await who.locator('.community-new').click();
        await measured(who, `${label} form`, true);
        if (language === 'de') await shot(who, 'narrow-de-dark-form');
        await closeBox(who);
      }
    }
    for (const who of [small, narrow]) await api(who, 'PUT', '/api/auth/settings', { language: 'en', theme: 'light' });
    // The copy and the library on a phone.
    await small.reload();
    await myPatterns(small);   // the phone's "Patterns" item became My Workshop, which opens on the patterns
    await copyCards(small).first().waitFor();
    await measured(small, 'phone library', true);
    await shot(small, 'phone-library');
    await copyCards(small).filter({ hasText: /mug rug/i }).click();
    await small.locator('.viewer').waitFor();
    await small.evaluate(() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'info' })));
    await small.locator('.mobile-panel--info .copy-origin').waitFor();
    await measured(small, 'phone copy', true, 'headings');
    await shot(small, 'phone-copy');
    await small.context().close();
    await narrow.context().close();
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
}

// ── After the container was recreated, and again after a restore ───────────

async function same(browser, facts, prefix) {
  const page = await open(browser, ana), other = await open(browser, ben), admin = await open(browser, owner);
  await step('both copies, the project, the catalog and its terms are as they were', async () => {
    assert((await copies(page)).some(item => item.id === facts.rug));
    assert.deepEqual((await copies(other)).map(item => item.id), [facts.bens]);
    assert.equal((await copies(admin)).length, 0);
    for (const [who, hidden] of [[page, facts.bens], [other, facts.rug], [admin, facts.rug], [admin, facts.bens]]) assert.equal((await send(who, 'GET', `/api/recipes/${hidden}`)).status(), 404);
    const copy = await api(page, 'GET', `/api/recipes/${facts.rug}`);
    assert.equal(copy.community.entry_id, RUG);
    assert(copy.community.terms.includes('Permission is hereby granted'));
    assert.deepEqual(copy.tags, ['surprise for ben']);
    assert((await api(page, 'GET', `/api/recipes/${facts.rug}/text-version`)).content_markdown.includes('all of it rewritten'));
    const bens = await api(other, 'GET', `/api/recipes/${facts.bens}`);
    assert.deepEqual([bens.community.version, bens.community.terms], [3, 'Only for this household. Do not sell it.']);
    const state = Object.fromEntries((await api(admin, 'GET', '/api/admin/community')).entries.map(item => [item.id, [item.state, item.version, item.title]]));
    assert.deepEqual([state[RUG][0], state[SQUARE], state[facts.edging]], ['archived', ['published', 2, 'Granny Square, shorter'], ['published', 3, 'Shell edging']]);
    await community(page);
    await card(page, facts.edging).waitFor();
    assert.equal(await card(page, RUG).count(), 0, 'what was archived stays archived');
    await place(page, 'projects');   // ST-159: Projects are in My Studio
    await page.locator('.projects-page .project-card', { hasText: 'Rugs for the market' }).click();
    await page.locator('.pattern-list--text .recipe-markdown', { hasText: 'crab stitch' }).waitFor();   // the version it began with
    await page.locator('.workbench-counters [data-counter=row] .counter-value', { hasText: /^3$/ }).waitFor();
    await shot(page, `${prefix}-project`);
  });
  return { page, other, admin };
}

async function after(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const { admin } = await same(browser, facts, 'after');
  await step('a backup to take away', async () => {
    const before = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    let newest;
    await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); newest = runs[0]; return runs.length > before && newest.status === 'succeeded'; }, 'the backup', 60);
    const file = await admin.request.get(`${base}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'community-backup.zip'), await file.body());
  });
}

async function restored(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const { page } = await same(browser, facts, 'restored');
  await step('deleting the copy waits for its project, and afterwards it can be added anew', async () => {
    const square = (await copies(page)).find(item => item.id !== facts.rug);
    assert.equal((await send(page, 'DELETE', `/api/recipes/${facts.rug}`)).status(), 409);
    await api(page, 'DELETE', `/api/recipes/${square.id}`);
    await community(page);
    await look(page, SQUARE);
    await submit(page).click();
    await box(page).getByText('This copy is yours alone').waitFor();
    const again = (await copies(page)).find(item => item.id !== facts.rug);
    assert(again.id !== square.id && again.title === 'Granny Square, shorter');
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    await { earlier, before, after, restored }[phase](browser);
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
