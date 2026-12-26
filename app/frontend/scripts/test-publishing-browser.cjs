// Remixes and reviewed Community publication: ben remixes a starter, ana offers her own pattern, the administrator asks for changes and
// approves what she sent again, and nobody else sees anything of it on the way. Started by scripts/smoke_compose.py --suite publishing,
// which owns the disposable server and recreates its container between the two phases.
//   node scripts/test-publishing-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { randomUUID } = require('node:crypto');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { openReadingMenu, readingMenu } = require('./reading.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const admin = { username: 'publish-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const cara = { username: 'cara', password: 'disposable-cara-password' };
// Only ana's library has these words until an administrator approves what she sent.
const WAITING = 'Okapi lace';
const PRIVATE = ['okapi private note'];
const STARTER = 'stitch-studio/amigurumi-ball';
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [];
const problems = [];
const heard = new Map();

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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `publishing-${name}.png`), animations: 'disabled' }); };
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
// Known before this change, and disclosed: the pattern page has its own hidden <h1>, and RecipeReader shows a pattern's "# title" as a second one.
// Only the pages of a pattern with such a title leave that one check out.
const KNOWN_ON_PATTERN_PAGES = ['headings'];
async function measured(page, label, known = []) {
  // Closing More actions cancels its hover transitions. An idle transition's new
  // `finished` promise never settles; only running, finite motion can affect this measurement.
  // A running one can stay unsettled too, such as an icon's transition when its menu closes: each is waited for
  // no longer than it has left to run, and a moment more.
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.playState === 'running' && item.effect.getComputedTiming().endTime !== Infinity).map(item => {
    const left = Math.max(0, item.effect.getComputedTiming().endTime - (Number(item.currentTime) || 0));
    return Promise.race([item.finished.catch(() => undefined), new Promise(done => setTimeout(done, left + 250))]);
  })));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture' && !known.includes(kind)).flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
async function sizes(page, label, known = []) {
  for (const size of ['desktop', 'phone', 'narrow']) {
    console.error(`measure: ${label} ${size}`);
    await page.setViewportSize(SIZES[size]);
    await measured(page, `${label} ${size}`, known);
  }
  await page.setViewportSize(SIZES.desktop);
}
/** Neither on the screen nor in any answer that this window got since it was last asked. */
async function nothingOf(page, words, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
async function language(page, value, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language: value, currency: 'EUR', colour_theme: 'studio' }); }
async function tab(page, me, name) {
  await show(page, me, 'community');
  await page.locator(`[data-tab=${name}]`).click();
}
async function curatorTab(page, me, name) {
  await show(page, me, 'community');
  await page.locator('[data-manage]').click();
  await page.locator(`[data-tab=${name}]`).click();
}
/** Fills the submit dialog that is open, and looks at the preview. */
async function offer(page, summary) {
  const box = dialog(page);
  await box.locator('[data-publish-credit]').waitFor();
  await box.locator('[data-publish-options] > summary').click();
  const basis=box.locator('[data-publish-basis] input[value=own_work]');
  if(await basis.count()){
    await basis.check();
  }
  await box.locator('[data-publish-credit]').fill('Ana Invented Designs');
  await box.locator('[data-publish-summary]').fill(summary);
  await box.locator('.stash-row select').first().selectOption('crochet');
  await box.locator('[data-publish-terms-name]').fill('Invented terms');
  await box.locator('[data-publish-terms]').fill('Invented terms text: credit Ana Invented Designs.');
  await submit(page);
  await box.locator('[data-publish-preview]').waitFor();
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  // Nothing of these may reach the server's logs: a private note, feedback meant for ana, and ben's credit.
  const facts = { secrets: [...PRIVATE, 'please name the hook size', 'Ben Invented'] };
  const pages = {};
  await step('four accounts', async () => {
    const first = await open(browser);
    await setUp(first, admin);
    await first.locator('.login-btn').click();
    await first.locator('.app-shell').waitFor();
    for (const who of [ana, ben, cara]) await addMember(first, base, who);
    pages.admin = first;
    pages.ana = await open(browser, ana);
    pages.ben = await open(browser, ben, 'phone');
    pages.cara = await open(browser, cara, 'narrow');
    for (const name of ['admin', 'ana', 'ben', 'cara']) facts[name] = await myId(pages[name]);
  });

  await step('ben remixes a starter: his own private pattern, crediting everybody, and the starter stays as it was', async () => {
    const page = pages.ben;
    await show(page, facts.ben, 'community');
    await page.locator(`[data-entry="${STARTER}"]`).click();
    await dialog(page).locator('[data-remix]').click();
    const box = dialog(page);
    await box.locator('[data-lineage] [data-step=community]').waitFor();
    assert.equal(await box.locator('[data-remix-credit]').inputValue(), '', 'nothing of the account is filled in');
    await box.locator('[data-remix-credit]').fill('Ben Invented');
    await box.locator('[data-remix-changes]').fill('A bigger ball');
    await submit(page);
    await box.locator('[data-remixed]').waitFor();
    await submit(page);   // open it
    await page.locator('[data-remix-origin] [data-step=remix]').first().waitFor({ state: 'attached' });
    const { recipes } = await api(page, 'GET', '/api/recipes?per_page=50');
    facts.remix = recipes.find(item => item.title.includes('(remix)')).id;
    const kept = await api(page, 'GET', `/api/recipes/${facts.remix}`);
    assert.deepEqual(kept.remix.lineage.map(item => item.kind), ['community', 'remix']);
    assert.equal(kept.remix.credit, 'Ben Invented');
    const json = await (await send(page, 'GET', `/api/recipes/${facts.remix}/export?format=text`)).text();
    assert(json.includes('Remix by: Ben Invented') && json.includes('Permission is hereby granted'), 'the export carries every credit and the terms');
    await shot(page, 'remix-origin');
  });

  await step('ana offers her own pattern: she sees exactly what is sent, and confirms it', async () => {
    const page = pages.ana;
    const made = await api(page, 'POST', '/api/recipes', undefined, { multipart: { title: WAITING, files: { name: 'lace.md', mimeType: 'text/markdown', buffer: Buffer.from('# Okapi lace\n\nRound 1: 6 sc.\nRound 2: inc in each.\n') } } });
    facts.recipe = made.id;
    await api(page, 'PUT', `/api/recipes/${facts.recipe}`, undefined, { multipart: { title: WAITING, description: PRIVATE[0] } });
    await show(page, facts.ana, 'recipes', { recipeId: facts.recipe });
    await openReadingMenu(page, '[data-offer-pattern]');   // ST-159: in the menu's Share and export group
    assert(await page.locator('[data-offer-pattern]').first().evaluate(button=>{
      const rect=button.getBoundingClientRect(),hit=document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2);
      return Boolean(hit&&(hit===button||button.contains(hit)));
    }),'the More actions list is visible above the reader, without toolbar clipping');
    await page.locator('[data-offer-pattern]').first().click();
    await offer(page, 'An invented lace summary');
    const preview = dialog(page).locator('[data-publish-preview]');
    assert((await preview.innerText()).includes('Round 2'), 'the preview shows the words that are sent');
    await preview.locator('[data-audience]').waitFor();
    for (const word of [ana.username, facts.ana, facts.recipe, PRIVATE[0]]) assert(!(await preview.innerText()).includes(word), `the preview does not tell ${word}`);
    assert(await dialog(page).locator('footer button[type=submit]').isDisabled(), 'nothing is sent before she confirms');
    await sizes(page, 'en submit preview');
    await preview.locator('[data-publish-confirm] input').check();
    await submit(page);
    await dialog(page).locator('[data-submitted]').waitFor();
    await shot(page, 'submitted');
    await submit(page);
    facts.submission = (await api(page, 'GET', '/api/publishing/submissions')).submissions[0].id;
  });

  await step('nobody else finds what waits: not another member, not Community, not a stranger', async () => {
    for (const who of ['ben', 'cara']) {
      const page = pages[who];
      await refused(page, 'GET', `/api/publishing/submissions/${facts.submission}`, 404, 'submission_not_found');
      await refused(page, 'GET', `/api/admin/submissions/${facts.submission}`, 403);
      await show(page, facts[who], 'community');
      await page.locator(`[data-entry="${STARTER}"]`).waitFor();
      await tab(page, facts[who], 'mine');
      await page.locator('[data-my-submissions]').waitFor();
      await nothingOf(page, [WAITING, ...PRIVATE], who);
    }
    const stranger = await open(browser);
    await refused(stranger, 'GET', `/api/publishing/submissions/${facts.submission}`, 401);
    await stranger.context().close();
  });

  await step('the administrator asks for changes; ana reads why and sends it again', async () => {
    const page = pages.admin;
    await curatorTab(page, facts.admin, 'queue');
    await page.locator('[data-queue] [data-reviewed=pending] button').first().click();
    const box = dialog(page);
    await box.locator('[data-snapshot=text]').waitFor();
    assert(await box.locator('[data-decide=request_changes]').isDisabled(), 'a note is needed first');
    await box.locator('[data-feedback-field]').fill('Invented: please name the hook size');
    await sizes(page, 'en review');
    await box.locator('[data-decide=request_changes]').click();
    await box.locator('[data-decide]').first().waitFor({ state: 'detached' });
    await box.locator('header button').click();

    const mine = pages.ana;
    const words = await api(mine, 'GET', `/api/recipes/${facts.recipe}/text-version`);
    await api(mine, 'PUT', `/api/recipes/${facts.recipe}/text-version`, { content_markdown: `${words.content_markdown}\nUse a 4 mm hook.\n`, base_updated_at: words.updated_at });
    await tab(mine, facts.ana, 'mine');
    await mine.locator('[data-submission=changes_requested] button').click();
    await dialog(mine).locator('[data-feedback="1"]').waitFor();
    assert((await dialog(mine).innerText()).includes('please name the hook size'));
    await sizes(mine, 'en my submission');
    await dialog(mine).locator('[data-again]').click();
    await offer(mine, 'An invented lace summary, with the hook');
    assert((await dialog(mine).locator('[data-publish-preview]').innerText()).includes('4 mm hook'));
    await dialog(mine).locator('[data-publish-confirm] input').check();
    await submit(mine);
    await dialog(mine).locator('[data-submitted]').waitFor();
    await submit(mine);
  });

  await step('approving publishes exactly the second round, once, untested; others can add it', async () => {
    const page = pages.admin;
    await curatorTab(page, facts.admin, 'queue');
    await page.locator('[data-queue] [data-reviewed=pending] button').first().click();
    const box = dialog(page);
    await box.locator('[data-snapshot=text]').waitFor();
    assert((await box.innerText()).includes('4 mm hook'), 'the reviewer sees the second round');
    await box.locator('[data-decide=approve]').click();
    await box.locator('[data-decide]').first().waitFor({ state: 'detached' });
    const decided = await api(page, 'GET', `/api/admin/submissions/${facts.submission}`);
    assert.equal(decided.state, 'approved');
    facts.entry = decided.entry_id;
    const shown = await api(pages.cara, 'GET', `/api/community/entries/${facts.entry}`);
    assert.equal(shown.tested, false);
    assert.equal(shown.attribution, 'Ana Invented Designs');
    assert(shown.content.includes('4 mm hook'));
    await show(pages.cara, facts.cara, 'community');
    await pages.cara.locator(`[data-entry="${facts.entry}"]`).click();
    await dialog(pages.cara).locator('[data-allows]').waitFor();
    await submit(pages.cara);
    await dialog(pages.cara).locator('[role=status]').first().waitFor();
    await nothingOf(pages.cara, PRIVATE, 'cara after approval');
  });

  // ST-179: as a Ravelry pattern shows its photo. Cara sends it, so that what ana sent stays exactly facts.sent.
  await step('a PDF pattern shows its first page on its Community card and first when it opens; a text one has no picture', async () => {
    const sender = pages.cara, curator = pages.admin, reader = pages.ben;
    const made = await api(sender, 'POST', '/api/recipes', undefined, { multipart: { title: 'Pictured tapir ball', files: { name: 'ball.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    const choices = { recipe: made.id, basis: 'own_work', credit: 'Cara Invented Designs', summary: 'An invented pictured summary', craft: 'crochet', language: 'en',
                      terms_name: 'Invented terms', terms: 'Invented terms text.', others_may: { remix: false, publish: false } };
    const seen = await api(sender, 'POST', '/api/publishing/preview', choices);
    const sent = (await api(sender, 'POST', '/api/publishing/submissions', { ...choices, op_id: randomUUID(), expect: seen.expect, confirm: true })).submission;
    const looked = await api(curator, 'GET', `/api/admin/submissions/${sent.id}`);
    const entry = (await api(curator, 'POST', `/api/admin/submissions/${sent.id}/decision`, { version: looked.version, round: looked.round, action: 'approve' })).entry_id;
    facts.pictured = entry;
    await show(reader, facts.ben, 'community');
    const card = reader.locator(`.community-card[data-entry="${entry}"]`);
    await card.waitFor();
    const loaded = selector => reader.waitForFunction(found => { const image = document.querySelector(found); return Boolean(image?.complete && image.naturalWidth > 0); }, selector);
    await loaded(`.community-card[data-entry="${entry}"] .recipe-card-thumb img`);
    // ST-193: the cover is asked for under its own mark, and then kept by the browser for a day without asking again.
    const coverAddress = await card.locator('.recipe-card-thumb img').getAttribute('src');
    assert.match(coverAddress, /\/community\/covers\/.+\?v=[0-9a-f]{20}$/);
    const coverAnswer = await reader.evaluate(async address => (await fetch(address)).headers.get('cache-control'), coverAddress);
    assert.equal(coverAnswer, 'private, max-age=86400');
    assert.match(await card.innerText(), /Cara Invented Designs/);
    // ST-183: a text pattern has no picture, only the same quiet box as every card, so that every card is the same size.
    assert.equal(await reader.locator(`.community-card[data-entry="${STARTER}"] .recipe-card-thumb img`).count(), 0, 'a text pattern has no picture');
    assert.equal(await reader.locator(`.community-card[data-entry="${STARTER}"] .recipe-card-placeholder`).count(), 1, 'a text pattern has no quiet square (ST-191: the card\'s own placeholder)');
    await card.click();
    const box = dialog(reader);
    await loaded('[data-community-cover] img');
    const order = await box.evaluate(node => [...node.querySelectorAll('[data-community-cover], .community-facts, [data-community-files]')]
      .map(part => part.matches('[data-community-cover]') ? 'cover' : part.matches('.community-facts') ? 'facts' : 'files'));
    assert.deepEqual(order, ['cover', 'facts', 'files'], 'the picture first, then the facts, the file last');
    await shot(reader, 'community-pdf-cover');
    await reader.keyboard.press('Escape');
    await box.waitFor({ state: 'detached' });
  });

  // ST-181: a link to paste on Facebook or Discord. The page it leads to tells what a guest may see, and the app opens the pattern.
  await step('a pattern\'s link: copied from its dialog, it opens the pattern for a member, and for a guest only while guests may see Community', async () => {
    const entry = facts.pictured, reader = pages.ben, admin = pages.admin;
    const link = `${base}/community/patterns/${entry.split('/').map(encodeURIComponent).join('/')}`;
    await reader.context().grantPermissions(['clipboard-read', 'clipboard-write'], { origin: base });
    await show(reader, facts.ben, 'community');
    await reader.locator(`.community-card[data-entry="${entry}"]`).click();
    const box = dialog(reader);
    await box.locator('[data-copy-link]').click();
    await box.locator('[data-copy-link]', { hasText: 'Copied' }).waitFor();
    assert.equal(await reader.evaluate(() => navigator.clipboard.readText()), link);
    await reader.keyboard.press('Escape');
    await box.waitFor({ state: 'detached' });
    await reader.goto(link);
    await reader.locator('.app-shell').waitFor();
    await dialog(reader).locator('[data-community-cover] img').waitFor();
    assert.match(await dialog(reader).innerText(), /Pictured tapir ball/);
    assert.equal(new URL(reader.url()).pathname + new URL(reader.url()).hash, '/', 'the address forgets the pattern once it is open');
    await reader.keyboard.press('Escape');
    await dialog(reader).waitFor({ state: 'detached' });
    await reader.reload();
    await reader.locator('.app-shell').waitFor();
    await reader.waitForLoadState('networkidle').catch(() => undefined);
    assert.equal(await dialog(reader).count(), 0, 'a reload does not open it again');
    const before = await api(admin, 'GET', '/api/admin/access');
    const stranger = await open(browser, null);
    const head = async () => (await (await stranger.request.get(link)).text()).split('</head>')[0];
    try {
      await stranger.goto(link);
      await stranger.locator('.login-page #username').waitFor();
      assert(!(await head()).includes('tapir'), 'nothing of the pattern while guests may not see Community');
      await api(admin, 'PUT', '/api/admin/access', { revision: before.revision, registration_mode: before.registration_mode, allow_guest_browsing: true, community_visible_to_guests: true });
      assert.match(await head(), /<meta property="og:title" content="Pictured tapir ball"/);
      await stranger.goto(link);
      const guestBox = dialog(stranger);
      await guestBox.locator('[data-community-cover] img').waitFor();
      assert.match(await guestBox.innerText(), /Pictured tapir ball/);
      await shot(stranger, 'guest-pattern-link');
    } finally {
      const now = await api(admin, 'GET', '/api/admin/access');
      await api(admin, 'PUT', '/api/admin/access', { revision: now.revision, registration_mode: before.registration_mode, allow_guest_browsing: before.allow_guest_browsing,
        community_visible_to_guests: before.community_visible_to_guests });
      await stranger.context().close();
    }
  });

  await step('a share that allows publishing shows exactly what Community may show of it, and nothing of a private network', async () => {
    const owner = pages.ana, reader = pages.ben;
    for (const [page, name] of [[owner, 'ana'], [reader, 'ben']]) await api(page, 'PUT', '/api/sharing/name', { name });
    const made = await api(owner, 'POST', '/api/recipes', undefined, { multipart: { title: 'Shared tapir lace', files: { name: 'tapir.md', mimeType: 'text/markdown', buffer: Buffer.from('# Shared tapir lace\n\nRound 1: 6 sc.\n') } } });
    const stated = source => api(owner, 'PUT', `/api/recipes/${made.id}`, undefined, { multipart: { title: 'Shared tapir lace', details: JSON.stringify({ designer: 'Ida Invented', source_url: source }) } });
    const body = { kind: 'pattern', id: made.id, recipient: 'ben', basis: 'permitted', statement: 'Invented letter: Ida said yes', rights: { copy: true, derive: true, publish: true },
                   public_credit: 'Ana Public Alias', public_conditions: 'Invented condition: credit Ida Invented' };
    await stated('https://intranet.local/tapir');
    await refused(owner, 'POST', '/api/sharing/preview', 409, 'share_reference_private', body);
    await stated('https://patterns.example.org/tapir');
    await refused(owner, 'POST', '/api/sharing/preview', 400, 'share_public_conditions_needed', { ...body, public_conditions: '' });   // a stated permission needs them
    const preview = await api(owner, 'POST', '/api/sharing/preview', body);
    assert.deepEqual(preview.shown.public_reference, { title: 'Shared tapir lace', designer: 'Ida Invented', source_url: 'https://patterns.example.org/tapir',
                                                       conditions: 'Invented condition: credit Ida Invented' });
    const shared = (await api(owner, 'POST', '/api/shares', { ...body, operation_id: randomUUID(), expect: preview.expect })).share;
    await show(reader, facts.ben, 'shared');
    await reader.locator(`[data-share="${shared.id}"]`).click();
    await dialog(reader).locator('[data-share-about] > summary').click();   // ST-188: behind About this share
    const line = dialog(reader).locator('[data-public-reference]');
    await line.waitFor();
    for (const word of ['Shared tapir lace', 'Ida Invented', 'patterns.example.org/tapir']) assert((await line.innerText()).includes(word), `the line names ${word}`);
    assert((await dialog(reader).locator('[data-public-conditions]').innerText()).includes('Invented condition: credit Ida Invented'), 'the conditions are shown');
    await sizes(reader, 'en share with its public reference');
    await shot(reader, 'public-reference');
    await dialog(reader).locator('header button').first().click();   // close (ST-188: More is beside it)
  });

  await step('an update sent before ana withdrew her entry cannot offer it again, and the reviewer is told why', async () => {
    const page = pages.ana, curator = pages.admin;
    const made = await api(page, 'POST', '/api/recipes', undefined, { multipart: { title: 'Bound tapir lace', files: { name: 'bound.md', mimeType: 'text/markdown', buffer: Buffer.from('# Bound tapir lace\n\nRound 1: 6 sc.\n') } } });
    const choices = { recipe: made.id, basis: 'own_work', credit: 'Ana Invented Designs', summary: 'An invented bound summary', craft: 'crochet', language: 'en',
                      terms_name: 'Invented terms', terms: 'Invented terms text.', others_may: { remix: false, publish: false } };
    const sent = async more => {
      const seen = await api(page, 'POST', '/api/publishing/preview', { ...choices, ...more });
      return (await api(page, 'POST', '/api/publishing/submissions', { ...choices, ...more, op_id: randomUUID(), expect: seen.expect, confirm: true })).submission;
    };
    const first = await sent({});
    const looked = await api(curator, 'GET', `/api/admin/submissions/${first.id}`);
    const entry = (await api(curator, 'POST', `/api/admin/submissions/${first.id}/decision`, { version: looked.version, round: looked.round, action: 'approve' })).entry_id;
    const update = await sent({ target_entry: entry, summary: 'An invented queued summary' });
    facts.sent = [facts.submission, first.id, update.id];   // everything ana sent, in order
    await api(page, 'POST', `/api/publishing/entries/withdraw/${entry}`, { confirm: true });
    await curatorTab(curator, facts.admin, 'queue');
    await curator.locator('[data-queue] [data-reviewed=pending] button').first().click();
    const box = dialog(curator);
    await box.locator('[data-target-changed]').waitFor();
    assert(await box.locator('[data-decide=approve]').isDisabled(), 'an update for an entry that changed cannot be approved');
    await sizes(curator, 'en stale update');
    await shot(curator, 'stale-update');
    const now = await api(curator, 'GET', `/api/admin/submissions/${update.id}`);
    await refused(curator, 'POST', `/api/admin/submissions/${update.id}/decision`, 409, 'submission_target_changed', { version: now.version, round: now.round, action: 'approve' });
    await box.locator('[data-feedback-field]').fill('Invented: send it again if you want it offered');
    await box.locator('[data-decide=request_changes]').click();
    await box.locator('[data-decide]').first().waitFor({ state: 'detached' });
    await box.locator('header button').click();
    await refused(pages.cara, 'GET', `/api/community/entries/${entry}`, 404, 'community_not_found');
  });

  await step('six languages, light and dark, fit on a desktop, a phone and a narrow phone', async () => {
    for (const [index, value] of LANGUAGES.entries()) {
      const theme = index % 2 ? 'dark' : 'light';
      for (const who of ['ana', 'admin', 'ben']) await language(pages[who], value, theme);
      await show(pages.ana, facts.ana, 'recipes', { recipeId: facts.recipe });
      await readingMenu(pages.ana, '[data-offer-pattern]');
      await dialog(pages.ana).locator('[data-publish-credit]').waitFor();
      await sizes(pages.ana, `${value} submit dialog`);
      await tab(pages.ana, facts.ana, 'mine');
      await pages.ana.locator('[data-my-submissions] [data-submission]').first().waitFor();
      await sizes(pages.ana, `${value} my submissions`);
      await curatorTab(pages.admin, facts.admin, 'queue');
      await pages.admin.locator('[data-queue]').waitFor();
      await sizes(pages.admin, `${value} queue`);
      await show(pages.ben, facts.ben, 'recipes', { recipeId: facts.remix });
      await pages.ben.locator('[data-remix-origin]').first().waitFor({ state: 'attached' });
      await sizes(pages.ben, `${value} remix origin`, KNOWN_ON_PATTERN_PAGES);
      if (value === 'hu' || value === 'de') await shot(pages.ana, `${value}-my-submissions`);
    }
    for (const who of ['ana', 'admin', 'ben']) await language(pages[who], 'en');
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  for (const page of Object.values(pages)) await page.context().close();
}

// ── After the container was recreated from the image ───────────────────────

async function after(browser, facts) {
  await step('the entry, the remix and the submissions are the same in the new container', async () => {
    const [mine, remixer, reader] = [await open(browser, ana), await open(browser, ben, 'narrow'), await open(browser, cara, 'phone')];
    const sent = await api(mine, 'GET', `/api/publishing/submissions/${facts.submission}`);
    assert.deepEqual([sent.state, sent.round], ['approved', 2]);
    assert((await api(reader, 'GET', `/api/community/entries/${facts.entry}`)).content.includes('4 mm hook'));
    const kept = await api(remixer, 'GET', `/api/recipes/${facts.remix}`);
    assert.deepEqual(kept.remix.lineage.map(item => item.kind), ['community', 'remix']);
    await show(remixer, facts.ben, 'recipes', { recipeId: facts.remix });
    await remixer.locator('[data-remix-origin]').first().waitFor({ state: 'attached' });
    await measured(remixer, 'narrow remix after the restart', KNOWN_ON_PATTERN_PAGES);
    const exported = await (await send(mine, 'GET', '/api/publishing/export')).json();
    assert.deepEqual(exported.submissions.map(item => item.id), facts.sent);
    await refused(reader, 'GET', `/api/publishing/submissions/${facts.submission}`, 404, 'submission_not_found');
    for (const page of [mine, remixer, reader]) await page.context().close();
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
