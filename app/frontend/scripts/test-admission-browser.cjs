// Guests, registration, requests and invitations in real browsers against the built container. Started by
// scripts/smoke_compose.py --suite admission, which owns the disposable server and recreates the container before "after".
// Every browser goes through a small proxy that notes what is asked for and can lose an answer or the connection.
//   node scripts/test-admission-browser.cjs <before|after> <base url> <fixture.pdf> <output dir> <container>
// ADMISSION_STEPS=text runs only the steps of "before" whose name has that text, after the first one.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio
const { startProxy, database: query } = require('./proxy.cjs');

const [phase, target, fixture, output, container] = process.argv.slice(2);
const proxy = startProxy(target);
let base = '';
let browser;
const owner = { username: 'admission-owner', password: 'disposable-owner-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const person = name => ({ username: name, password: `disposable-${name}-password` });
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const LANGUAGES = { en: 'Browse Community patterns', nb: 'Se fellesskapets oppskrifter', de: 'Community-Anleitungen ansehen', fr: 'Voir les modèles de la communauté', es: 'Ver los patrones de la comunidad', hu: 'Közösségi minták böngészése' };
const RUG = 'stitch-studio/sc-mug-rug', BALL = 'stitch-studio/amigurumi-ball';
const steps = [];
const problems = [];
/** Codes of invitations. They may be in no address, no log and not on the device. */
const secrets = [];
const database = (statement, ...values) => query(container, statement, ...values);

async function step(name, work) {
  if (process.env.ADMISSION_STEPS && phase === 'before' && steps.length && !name.includes(process.env.ADMISSION_STEPS)) return;
  const started = Date.now();
  try { await work(); } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(item => item.pages()).entries()) await page.screenshot({ path: path.join(output, `failed-${index}.png`) }).catch(() => undefined);
    throw new Error(`${name}: ${error.message}`, { cause: error });
  }
  steps.push({ name, ms: Date.now() - started });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, who, { size = 'desktop', at = '', locale = 'en-GB' } = {}) {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', locale });
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base + at);
  if (who) { await fillIn(page, who); await inside(page); }
  return page;
}
async function fillIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
}
const inside = page => page.locator('.app-shell').waitFor();
const card = (page, text) => page.locator('.login-card', { hasText: text });
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const dialog = page => page.locator('.project-dialog[role=dialog]:not([inert])').last();
const submit = page => dialog(page).locator('footer button[type=submit]');
const gone = page => page.locator('.project-dialog').waitFor({ state: 'detached' });
const entry = (page, id) => page.locator(`.community-card[data-entry="${id}"]`);
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `admission-${name}.png`), animations: 'disabled' }); };
const send = async (page, method, url, data) => page.request.fetch(base + url, { method, data, headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
/** Status and code of an answer. */
async function answer(page, method, url, data) {
  const got = await send(page, method, url, data);
  return [got.status(), (await got.json().catch(() => null))?.detail?.code ?? null];
}
async function poll(check, what, seconds = 12) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 120); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
async function measured(page, label, phone) {
  await page.waitForTimeout(200);
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone })).filter(([kind]) => kind !== 'onPicture').flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
async function settings(page, section) {
  // Settings from the menu always opens afresh (App.jsx, navigateApp). When this section is open already, stay in it, so a
  // choice made here and not saved yet is still there for the step that saves it.
  const phone = page.viewportSize().width < 700;
  const open = phone ? page.locator('.settings-page--section-open .settings-title', { hasText: section })
    : page.locator('.settings-page .settings-nav-btn.active', { hasText: section });
  if (await open.count()) return;
  if (phone) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item', { hasText: 'Settings' }).click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator('.settings-mobile-row', { hasText: section }).click();
  } else {
    await page.locator('.desktop-nav-item', { hasText: 'Settings' }).click();
    await page.locator('.settings-nav-btn', { hasText: section }).click();
  }
}
/** The three settings, by clicking. Anything left out stays. */
async function allow(page, { mode, guests, community }) {
  await settings(page, 'Guests and registration');
  await page.locator('[data-effective]').waitFor();
  if (mode) await page.locator(`.access-section input[value="${mode}"]`).check();
  if (guests !== undefined) await page.locator('.access-section input[name=guests]').setChecked(guests);
  if (community !== undefined) await page.locator('.access-section input[name=community]').setChecked(community);
  const save = page.locator('.access-section form button[type=submit]');
  if (await save.isEnabled()) { await save.click(); await page.locator('.access-saved').waitFor(); }
}
const effective = page => page.locator('[data-effective]').innerText();
const applicant = (page, name) => page.locator(`[data-applicant="${name}"]`);
async function choose(page, who, again = who.password) {
  await page.getByLabel('New Password', { exact: true }).fill(who.password);
  await page.getByLabel('Confirm New Password', { exact: true }).fill(again);
}
async function join(page, who) {
  if (who.username) await page.locator('#join-username').fill(who.username);
  await choose(page, who);
  await page.locator('.login-btn').click();
}
async function ask(browser, who) {
  const page = await open(browser);
  await page.locator('[data-join]').click();
  await join(page, who);
  await card(page, 'Your request is waiting').waitFor();
  return page;
}
/** Makes an invitation by clicking. Returns its link. */
async function invitation(admin, name) {
  await settings(admin, 'Guests and registration');
  await button(admin.locator('.access-section'), 'Invite somebody').click();
  if (name) await dialog(admin).getByLabel(/^Username/).fill(name);
  await submit(admin).click();
  const link = await dialog(admin).locator('.invite-link code').innerText();
  const code = link.split('invite_token=')[1];
  assert(link.startsWith(`${base}/#invite_token=`) && code.length >= 43, link.replace(code, '…'));
  secrets.push(code);
  return link;
}
const closeBox = async page => { await dialog(page).locator('header .project-icon-button').click(); await gone(page); };
/** Everybody here comes from one address, which may ask ten times in a quarter of an hour. Only a restart forgets that. */
async function restart() {
  execFileSync('docker', ['restart', container]);
  await poll(() => fetch(`${target}/api/access`).then(got => got.ok, () => false), 'the server is back', 40);
}
const noSession = async page => assert.equal((await page.context().cookies()).filter(item => item.name === 'knitting_session').length, 0, 'no session');
/** What a browser without an account gets from the private side. */
async function nothingPrivate(page) {
  for (const url of ['/api/auth/me', '/api/community', `/api/community/entries/${RUG}`, '/api/recipes', '/api/projects', '/api/admin/users', '/api/admin/access', '/api/admin/invitations']) {
    assert.equal((await page.request.get(base + url)).status(), 401, url);
  }
}
const onDevice = page => page.evaluate(async () => {
  const keep = { ...localStorage };
  const found = await new Promise((resolve, reject) => { const request = indexedDB.open('stitch-studio'); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); });
  const rows = {};
  for (const name of found.objectStoreNames) rows[name] = await new Promise(done => { const all = found.transaction(name).objectStore(name).getAll(); all.onsuccess = () => done(all.result); });
  found.close();
  return { keep, rows };
});

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = {};
  const admin = await open(browser);
  await step('nothing can be joined before the server is set up, and afterwards everything is closed', async () => {
    const early = await open(browser, null, { at: '/#invite_token=nothing-was-made-yet' });
    await early.locator('#setup-username').waitFor();
    assert.equal(new URL(early.url()).hash, '');
    assert.deepEqual(await answer(early, 'POST', '/api/access/register', person('early')), [409, 'setup_first']);
    assert.equal(await early.locator('[data-join], [data-guest], [data-invitation]').count(), 0);
    await early.context().close();

    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await inside(admin);
    await addMember(admin, base, ana);
    const visitor = await open(browser);
    await card(visitor, 'New members need an invitation from an administrator.').waitFor();
    assert.equal(await visitor.locator('[data-join], [data-guest]').count(), 0);
    await measured(visitor, 'the sign-in page', false);
    await shot(visitor, '01-closed');
    assert.deepEqual(await api(visitor, 'GET', '/api/access'), { registration_mode: 'invite_only', community: false, social: false, open_signup: false, recovery: false });
    assert.deepEqual(await answer(visitor, 'POST', '/api/access/register', person('early')), [403, 'registration_closed']);
    await nothingPrivate(visitor);
    for (const id of ['', `/entries/${RUG}`, '/entries/nothing-like-this']) assert.deepEqual(await answer(visitor, 'GET', `/api/public/community${id}`), [403, 'community_not_public']);
    await visitor.goto(`${base}/#community`);
    await visitor.reload();
    await visitor.getByText('Sign in to explore the Community patterns on this server.').waitFor();
    assert.equal(await visitor.locator('.community-card').count(), 0);
    await button(visitor, 'Sign in').click();
    await visitor.locator('#username').waitFor();
    assert.equal(new URL(visitor.url()).hash, '');
    await visitor.context().close();
  });

  await step('guests need both settings, and see only what is published', async () => {
    const made = await api(admin, 'POST', '/api/admin/community', { key: crypto.randomUUID(), title: 'Hidden draft edging', summary: 'Nobody may see this yet.', content: 'Row 1: sc.', format: 'plain', craft: 'crochet', language: 'en', details: {}, tested: false, attribution: 'Nora Example', permission: 'She allowed it.', terms_name: 'Household use', terms: 'Only for this household.' });
    facts.draft = made.id;
    const ball = await api(admin, 'GET', `/api/admin/community/entries/${BALL}`);
    await api(admin, 'PUT', `/api/admin/community/state/${BALL}`, { revision: ball.revision, action: 'archive' });

    await settings(admin, 'Guests and registration');
    await admin.locator('.access-section input[name=community]').check();
    await admin.locator('[data-no-effect]').waitFor();
    await shot(admin, '02-no-effect');
    await allow(admin, {});
    assert.match(await effective(admin), /need an invitation\. Guests need to sign in to see patterns\./);
    const visitor = await open(browser);
    await card(visitor, 'New members need an invitation').waitFor();
    assert.equal(await visitor.locator('[data-guest]').count(), 0, 'one of two settings opens nothing');

    await allow(admin, { guests: true });
    assert.match(await effective(admin), /Guests can look at the published Community patterns\./);
    await measured(admin, 'the settings', false);
    await shot(admin, '03-guests-allowed');

    await visitor.reload();
    await visitor.locator('[data-guest]').click();
    await entry(visitor, RUG).waitFor();
    assert.equal(await visitor.locator('.community-card').count(), 5);
    const seen = await visitor.locator('.guest-page').innerText();
    for (const word of ['Hidden draft', 'Nora Example', owner.username, 'ana']) assert(!seen.includes(word), word);
    await measured(visitor, 'the page for guests', false);
    await shot(visitor, '04-guest-page');
    const listed = await api(visitor, 'GET', '/api/public/community');
    assert.deepEqual(Object.keys(listed), ['entries']);
    assert(!JSON.stringify(listed).match(/draft|archived|"version|revision|created_by|mine/));
    const missing = [];
    for (const id of [facts.draft, BALL, 'nothing-like-this']) {
      const got = await visitor.request.get(`${base}/api/public/community/entries/${id}`);
      missing.push([got.status(), await got.text()]);
    }
    assert(missing.every(item => item[0] === 404 && item[1] === missing[0][1]), 'draft, archived and unknown get one answer');

    // With the keyboard alone: search, open, read, and close again.
    await visitor.getByRole('searchbox').fill('mug');
    await poll(async () => await visitor.locator('.community-card').count() === 1, 'the search');
    await entry(visitor, RUG).focus();
    await visitor.keyboard.press('Enter');
    await dialog(visitor).locator('.community-text').waitFor();
    assert.equal(await dialog(visitor).getByText('Version', { exact: true }).count(), 0);
    await measured(visitor, 'the preview', false);
    await shot(visitor, '05-guest-preview');
    await visitor.keyboard.press('Escape');
    await gone(visitor);
    assert.equal(await visitor.evaluate(() => document.activeElement.dataset.entry), RUG, 'the keyboard is back where it was');
    await nothingPrivate(visitor);
    assert.deepEqual(await answer(visitor, 'POST', '/api/community/adoptions', { entry_id: RUG, version: 1, creation_key: crypto.randomUUID() }), [401, null]);

    await visitor.reload();
    await entry(visitor, RUG).click();
    await button(dialog(visitor), 'Sign in to add it').click();
    await visitor.locator('#username').waitFor();
    assert.equal(new URL(visitor.url()).hash, '');
    await visitor.context().close();
  });

  await step('what is closed or withdrawn disappears from a page that was already open', async () => {
    const visitor = await open(browser, null, { at: '/#community', size: 'phone' });
    await entry(visitor, RUG).waitFor();
    await measured(visitor, 'the page for guests on a phone', true);
    await shot(visitor, '06-guest-phone');
    const rug = await api(admin, 'GET', `/api/admin/community/entries/${RUG}`);
    const archived = await api(admin, 'PUT', `/api/admin/community/state/${RUG}`, { revision: rug.revision, action: 'archive' });
    await entry(visitor, RUG).click();
    await dialog(visitor).getByText('This pattern is not offered any more.').waitFor();
    assert.equal(await dialog(visitor).locator('.community-text').count(), 0);
    await closeBox(visitor);
    await entry(visitor, RUG).waitFor({ state: 'detached' });
    await api(admin, 'PUT', `/api/admin/community/state/${RUG}`, { revision: archived.revision ?? rug.revision + 1, action: 'publish', version: 1 });

    // A browser keeps none of it, and says nothing of it when there is no connection.
    proxy.up = false;
    await visitor.reload().catch(() => undefined);
    await visitor.locator('.login-card, .guest-page').first().waitFor();
    assert.equal(await visitor.locator('.community-card').count(), 0, 'no copy without a connection');
    proxy.up = true;
    await visitor.goto(`${base}/#community`);
    await visitor.reload();
    await entry(visitor, RUG).waitFor();
    assert(!JSON.stringify(await onDevice(visitor)).includes('Mug Rug'));
    const cached = await visitor.evaluate(async () => (await Promise.all((await caches.keys()).map(async name => (await (await caches.open(name)).keys()).map(item => item.url)))).flat());
    assert.deepEqual(cached.filter(url => url.includes('/api/')), []);

    await allow(admin, { guests: false });
    await visitor.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await visitor.getByText('Sign in to explore the Community patterns on this server.').waitFor();
    assert.equal(await visitor.locator('.community-card').count(), 0);
    await shot(visitor, '07-guest-closed');
    await allow(admin, { guests: true });
    await visitor.context().close();
  });

  // Answers that overtake each other. The proxy holds the body of one back, when its first lines have arrived already.
  const LIST = '/api/public/community', SQUARE = 'stitch-studio/granny-square';
  const PAGE = '/api/public/community/page';   // ST-167: the guest list comes a page at a time
  const late = async (page, url, ask) => {
    let release;
    const from = proxy.log.length;
    proxy.rules.push({ match: item => item.url === url, times: 1, content: new Promise(resolve => { release = resolve; }) });
    await ask();
    const held = () => proxy.log.slice(from).find(item => item.url === url && item.begun);
    await poll(held, 'the answer that is held back');
    return async () => { release(); await page.waitForTimeout(600); return held().status; };
  };
  const back = page => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));   // as when the tab is shown again
  const isClosed = page => page.getByText('Sign in to explore the Community patterns on this server.').waitFor();
  const guests = async on => {
    const { effective: _, ...policy } = await api(admin, 'GET', '/api/admin/access');
    await api(admin, 'PUT', '/api/admin/access', { ...policy, allow_guest_browsing: on, community_visible_to_guests: true });
  };
  const offer = async (id, action) => {
    const { revision } = await api(admin, 'GET', `/api/admin/community/entries/${id}`);
    await api(admin, 'PUT', `/api/admin/community/state/${id}`, { revision, action, ...(action === 'publish' ? { version: 1 } : {}) });
  };
  const visit = async () => { await guests(true); const page = await open(browser, null, { at: '/#community' }); await entry(page, RUG).waitFor(); return page; };

  await step('late: an older list does not undo that guests are shut out', async () => {
    const page = await visit();
    const release = await late(page, PAGE, () => back(page));
    await guests(false);
    await back(page);
    await isClosed(page);
    assert.equal(await release(), 200);
    await isClosed(page);
    assert.equal(await page.locator('.community-card').count(), 0, 'the older list came back');
    await page.context().close();
  });

  await step('late: an older refusal does not close what was opened again', async () => {
    const page = await visit();
    await guests(false);
    const release = await late(page, PAGE, () => back(page));
    await guests(true);
    await back(page);
    await page.waitForTimeout(400);
    assert.equal(await release(), 403);
    assert.equal(await page.locator('.project-note[role=status]').count(), 0, 'the older refusal closed the page');
    await entry(page, RUG).waitFor();
    // And from a closed page it opens again.
    await guests(false);
    await back(page);
    await isClosed(page);
    await guests(true);
    await back(page);
    await entry(page, RUG).waitFor();
    await page.context().close();
  });

  await step('withdrawn while its preview is open, and offered again', async () => {
    const page = await visit();
    await entry(page, RUG).click();
    await dialog(page).locator('.community-text').waitFor();
    await offer(RUG, 'archive');
    try {
      await back(page);
      await dialog(page).getByText('This pattern is not offered any more.').waitFor();
      assert.equal(await page.locator('.community-text').count(), 0, 'the withdrawn text is still there');
      assert.equal(await entry(page, RUG).count(), 0);
      await shot(page, '20-withdrawn-while-open');
    } finally { await offer(RUG, 'publish'); }
    await back(page);
    await dialog(page).locator('.community-text').waitFor();
    assert.equal(await dialog(page).getByRole('alert').count(), 0);
    await closeBox(page);
    await entry(page, RUG).waitFor();
    await page.context().close();
  });

  await step('late: a preview that was closed, left or shut out does not come back', async () => {
    const page = await visit(), at = `${LIST}/entries/${RUG}`;
    let release = await late(page, at, () => entry(page, RUG).click());
    await closeBox(page);
    await entry(page, SQUARE).click();
    await dialog(page).locator('.community-text').waitFor();
    await release();
    assert.match(await dialog(page).locator('h2').first().innerText(), /Granny/);
    await closeBox(page);

    release = await late(page, at, () => entry(page, RUG).click());
    await guests(false);
    await back(page);
    await isClosed(page);
    await release();
    assert.equal(await page.locator('.project-dialog, .community-text, .community-card').count(), 0);

    // The refusal of an older preview against a newer list.
    await guests(true);
    await back(page);
    await entry(page, RUG).waitFor();
    await guests(false);
    release = await late(page, at, () => entry(page, RUG).click());
    await guests(true);
    await back(page);
    await dialog(page).locator('.community-text').waitFor();
    assert.equal(await release(), 403);
    assert.equal(await dialog(page).locator('.community-text').count(), 1);
    await closeBox(page);

    release = await late(page, PAGE, () => back(page));
    await button(page, 'Sign in').click();
    await page.locator('#username').waitFor();
    await release();
    assert.equal(await page.locator('.guest-page').count(), 0);
    await page.context().close();
  });

  await step('two administrators do not overrule each other without knowing', async () => {
    await guests(true);
    await admin.reload();   // its page is from before the steps above
    await inside(admin);
    const second = await open(browser, owner);
    await settings(second, 'Guests and registration');
    await second.locator('[data-effective]').waitFor();
    await allow(admin, { mode: 'approval_required' });
    await second.locator('.access-section input[value="open"]').check();
    await second.locator('.access-section form button[type=submit]').click();
    await second.getByRole('alert').filter({ hasText: 'These settings changed while you were editing' }).waitFor();
    assert.equal(await second.locator('.access-section input[value="approval_required"]').isChecked(), true);
    assert.match(await effective(second), /an administrator decides/);
    await shot(second, '08-changed-meanwhile');
    await second.context().close();
  });

  await step('a request waits, opens nothing, and becomes an ordinary member after a yes', async () => {
    const bea = person('bea');
    const page = await open(browser, null, { size: 'phone' });
    await page.locator('[data-join]').click();
    await card(page, 'Ask for an account').waitFor();
    await page.locator('#join-username').fill(bea.username);
    await choose(page, bea, 'something-else-entirely');
    await page.locator('.login-btn').click();
    await page.locator('.login-error').waitFor();
    await choose(page, bea);
    await measured(page, 'asking for an account', true);
    await page.locator('.login-btn').click();
    await card(page, 'Your request is waiting').waitFor();
    await measured(page, 'waiting', true);
    await shot(page, '09-waiting-phone');
    await noSession(page);
    await nothingPrivate(page);
    assert.deepEqual(await answer(page, 'GET', `/api/public/community/entries/${RUG}`), [200, null], 'the same as for every guest');
    await button(page, 'Look again').click();
    await page.getByText('Your request is still waiting for review.').waitFor();
    assert(!JSON.stringify(await onDevice(page)).includes(bea.password), 'the password is not stored');

    // Later, in another browser: the right password is told how it stands, and a wrong one nothing.
    const later = await open(browser);
    await fillIn(later, { ...bea, password: 'disposable-wrong-password' });
    await later.locator('.login-error', { hasText: 'The username or password is not right.' }).waitFor();
    await fillIn(later, bea);
    await card(later, 'Your request is waiting').waitFor();
    await noSession(later);

    await admin.reload();
    await inside(admin);
    await settings(admin, 'User Management');
    await applicant(admin, bea.username).waitFor();
    assert.equal(await admin.locator('.settings-nav-btn .settings-count').innerText(), '1');
    assert.equal(await admin.locator('[data-members] > li').count(), 2, 'a request is no member');
    await measured(admin, 'a request', false);
    await shot(admin, '10-request');
    await applicant(admin, bea.username).locator('[data-action=admit]').click();
    await submit(admin).click();
    await gone(admin);
    await admin.locator('[data-members] > li', { hasText: bea.username }).waitFor();
    assert.equal(await admin.locator('.settings-count').count(), 0);

    await button(page, 'Look again').click();
    await inside(page);
    const me = await api(page, 'GET', '/api/auth/me');
    assert.deepEqual([me.username, me.is_admin, me.admission], ['bea', false, undefined]);
    assert.equal((await send(page, 'GET', '/api/admin/users')).status(), 403);
    await settings(page, 'My Account').catch(() => undefined);
    assert.equal(await page.locator('.settings-mobile-row', { hasText: 'Guests and registration' }).count(), 0);
    await page.context().close();
    await later.context().close();
  });

  await step('a no is told to whoever knows the password, and can be taken back', async () => {
    const carl = person('carl'), page = await ask(browser, carl);
    const second = await open(browser, owner);
    for (const tab of [admin, second]) { await settings(tab, 'User Management'); await tab.reload(); await inside(tab); await settings(tab, 'User Management'); await applicant(tab, 'carl').waitFor(); }
    await applicant(admin, 'carl').locator('[data-action=decline]').click();
    await submit(admin).click();
    await gone(admin);
    // The other administrator still has the request on the screen.
    await applicant(second, 'carl').locator('[data-action=admit]').click();
    await submit(second).click();
    await dialog(second).getByRole('alert').filter({ hasText: 'Another administrator has already decided' }).waitFor();
    await closeBox(second);
    await second.locator('.access-requests summary', { hasText: 'Declined (1)' }).waitFor();

    await button(page, 'Look again').click();
    await card(page, 'Your request was declined').waitFor();
    await measured(page, 'declined', false);
    await shot(page, '11-declined');
    await button(page, 'Back to sign in').click();
    await fillIn(page, carl);
    await card(page, 'Your request was declined').waitFor();
    await noSession(page);
    await nothingPrivate(page);

    await second.locator('.access-requests summary').click();
    await applicant(second, 'carl').locator('[data-action=forget]').click();
    await submit(second).click();
    await gone(second);
    await second.locator('.access-requests').waitFor({ state: 'detached' });
    await button(page, 'Back to sign in').click();
    await fillIn(page, carl);
    await page.locator('.login-error', { hasText: 'The username or password is not right.' }).waitFor();
    await page.context().close();
    await second.context().close();
    // One more stays undecided, for after the restart.
    await (await ask(browser, person('waits'))).context().close();
  });

  // With a mail server it opens, see test-mail-browser.cjs.
  await step('open to everybody lets nobody in as long as no mail server is set up', async () => {
    await allow(admin, { mode: 'open' });
    assert.match(await effective(admin), /nobody can make an account yet/);
    await admin.locator('[data-no-mail]').waitFor();
    const page = await open(browser);
    await page.locator('[data-no-signup]').waitFor();
    assert.equal(await page.locator('[data-join], [data-enroll]').count(), 0);
    assert.deepEqual(await answer(page, 'POST', '/api/access/register', person('dora')), [409, 'email_proof_needed']);
    await noSession(page);
    assert.equal(database("SELECT COUNT(*) FROM users WHERE username='dora'")[0][0], 0);
    await page.context().close();
    await allow(admin, { mode: 'invite_only' });
  });

  await step('an invitation for one name: shown once, used once, in no address', async () => {
    const eager = await open(browser);
    await poll(async () => (await answer(eager, 'POST', '/api/access/register', person('eager')))[1] === 'too_many_attempts', 'there is an end to trying');
    await fillIn(eager, ana);
    await inside(eager);   // who tried too often to join can still sign in
    await eager.context().close();
    await restart();
    const emil = person('emil'), link = await invitation(admin, emil.username);
    await measured(admin, 'the new invitation', false);
    await admin.locator('.invite-link code').evaluate(item => { item.textContent = 'https://stitch.example/#invite_token=…'; });
    await shot(admin, '13-invitation');
    await closeBox(admin);
    const row = admin.locator('[data-invitations=open] > li', { hasText: 'emil' });
    await row.waitFor();
    assert(!(await admin.locator('.access-section').innerText()).includes(secrets.at(-1)), 'it is shown only once');

    const page = await open(browser, null, { at: link.slice(base.length), size: 'phone' });
    await card(page, 'You have an invitation').waitFor();
    assert.equal(new URL(page.url()).hash, '', 'the code is out of the address');
    await page.locator('#join-bound').waitFor();
    assert.deepEqual([await page.locator('#join-username').inputValue(), await page.locator('#join-username').isEditable()], ['emil', false]);
    await measured(page, 'an invitation', true);
    await shot(page, '14-invited-phone');
    const lost = proxy.lose(item => item.url === '/api/access/register', 9);
    await join(page, { password: emil.password });
    await page.locator('.login-error', { hasText: 'Your account may exist already' }).waitFor();
    await shot(page, '12-no-answer');
    lost.times = 0;
    await page.locator('.login-btn').click();
    await inside(page);   // the invitation is used up, and it was by this person
    assert.equal((await api(page, 'GET', '/api/auth/me')).is_admin, false);
    assert.equal(await page.locator('.project-dialog').count(), 0, 'nothing is left of the invitation');
    await page.context().close();

    const again = await open(browser, null, { at: link.slice(base.length) });
    await again.locator('.login-error', { hasText: 'This invitation does not work.' }).waitFor();
    await measured(again, 'a used invitation', false);
    await shot(again, '15-used');
    await button(again, 'Back to sign in').click();
    await again.locator('#username').waitFor();
    await again.context().close();
    await settings(admin, 'User Management');
    await settings(admin, 'Guests and registration');
    await admin.locator('.access-past summary').click();
    await admin.locator('[data-invitations=past] > li', { hasText: 'Used by emil' }).waitFor();
  });

  await step('a code typed in, and one that was withdrawn', async () => {
    const link = await invitation(admin);
    await closeBox(admin);
    const page = await open(browser);
    for (const typed of [` ${link.split('=')[1]} `, `Come in! ${link}`]) {
      await page.locator('[data-invitation]').click();
      await page.locator('#invitation').fill(typed);
      await page.locator('.login-btn').click();
      await page.locator('#join-username').waitFor();
      if (typed.startsWith(' ')) await button(page, 'Back to sign in').click();
    }

    await admin.locator('[data-invitations=open] > li').getByRole('button').click();
    await submit(admin).click();
    await gone(admin);
    await join(page, person('late'));
    await page.locator('.login-error', { hasText: 'This invitation does not work.' }).waitFor();
    assert.equal(await page.locator('#join-username').count(), 0);
    await noSession(page);
    assert.equal(database("SELECT COUNT(*) FROM users WHERE username='late'")[0][0], 0);
    await page.context().close();
  });

  await step('an invitation never replaces the person who is signed in, nor their unsent work', async () => {
    const link = await invitation(admin);
    await closeBox(admin);
    const page = await open(browser, ana);
    const added = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: { title: 'Cowl of Ana', files: { name: 'cowl.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    assert(added.ok(), await added.text());
    const project = await api(page, 'POST', '/api/projects', { recipe_id: (await added.json()).id, name: 'Blue cowl of Ana', status: 'active', creation_key: crypto.randomUUID() });
    const row = () => database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', project.id)[0][0];
    await page.reload();
    await inside(page);
    await place(page, 'projects');
    await page.locator('.project-card', { hasText: 'Blue cowl of Ana' }).click();
    const plus = page.locator('.workbench-counters [data-counter="row"]').getByRole('button', { name: /add one/ });
    await plus.waitFor();
    await page.locator('.save-state[data-save="saved"]').waitFor();
    const counted = row();

    await page.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
    await dialog(page).getByText('You are signed in as ana.').waitFor();
    assert.equal(new URL(page.url()).hash, '');
    await measured(page, 'an invitation while signed in', false);
    await shot(page, '16-signed-in-already');
    await closeBox(page);
    assert.equal((await api(page, 'GET', '/api/auth/me')).username, 'ana');

    // Work that was not sent: signing out for the invitation asks first.
    proxy.up = false;
    await plus.click();
    await page.locator('.save-state[data-save="device"]').waitFor();
    await page.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
    await submit(page).click();
    const question = page.getByRole('dialog', { name: 'Sign Out' });
    await question.getByText('1 unsent').waitFor();
    await button(question, 'Cancel').click();
    assert.equal(await page.locator('.workbench-counters').count(), 1, 'the work is still open');
    await dialog(page).getByText('You are signed in as ana.').waitFor();   // and the invitation still waits for an answer
    await closeBox(page);

    // The sign-in ends with that work on the device. Guests and new members see nothing of it, and it stays.
    database("DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username='ana')");
    const waiting = JSON.stringify((await onDevice(page)).rows.outbox);
    assert(waiting.length > 2);
    proxy.log.length = 0;
    proxy.up = true;
    const bar = page.locator('.notice-bar p', { hasText: 'Your sign-in has ended' });
    await bar.waitFor({ timeout: 40_000 });
    await bar.getByRole('button', { name: 'Sign in again' }).click();
    await page.locator('.sign-in-again-box .login-card').waitFor();
    await page.waitForTimeout(400);
    assert.equal(await page.locator('[data-join], [data-guest], [data-invitation]').count(), 0, 'on top of open work only its owner is asked for');
    await page.reload();
    await card(page, 'Changes that were not sent are still on this device').waitFor();
    await page.locator('[data-guest]').click();
    await entry(page, RUG).waitFor();
    const guest = await page.locator('body').innerText();
    assert(!/Blue cowl|\bana\b/i.test(guest), 'nothing of the person before');
    assert.equal(JSON.stringify((await onDevice(page)).rows.outbox), waiting, 'it is still there');

    await page.goto(link);   // in the window with the page for guests
    await join(page, person('fay'));
    await inside(page);
    await place(page, 'projects');
    await page.locator('.projects-empty').waitFor();
    assert.equal(JSON.stringify((await onDevice(page)).rows.outbox), waiting, 'a new member leaves it alone too');
    assert.equal(row(), counted, 'and nobody sent it');
    assert.equal(proxy.log.filter(item => /counter-events/.test(item.url) && item.status === 200).length, 0);
    await settings(page, 'My Account');
    await page.locator('.btn-logout').click();
    await fillIn(page, ana);
    await inside(page);
    await poll(() => row() === counted + 1, 'ana comes back and it is sent');
    await page.context().close();
  });

  await step('six languages on 390 and 320 px, light and dark', async () => {
    await restart();
    for (const [locale, words] of Object.entries(LANGUAGES)) {
      const page = await open(browser, null, { size: 'phone', locale });
      await page.locator('[data-guest]', { hasText: words }).waitFor();
      const look = async where => { for (const size of ['phone', 'narrow']) { await page.setViewportSize(SIZES[size]); await measured(page, `${locale} ${size}: ${where}`, true); } await page.setViewportSize(SIZES.phone); };
      await look('signing in');
      if (locale === 'hu') await shot(page, '17-hu-sign-in');
      await page.locator('[data-invitation]').click();
      await look('typing a code');
      await page.locator('#invitation').fill('not-a-real-code');
      await page.locator('.login-btn').click();
      await page.locator('.login-error').waitFor();
      await look('a wrong code');
      await page.locator('.login-back-link').click();
      await page.locator('[data-guest]').click();
      await entry(page, RUG).waitFor();
      await look('guests');
      await entry(page, RUG).click();
      await dialog(page).locator('.community-text').waitFor();
      await look('the preview');
      if (locale === 'de') await shot(page, '18-de-preview');
      await page.context().close();
    }
    const small = await open(browser, owner, { size: 'phone' });
    for (const [language, theme] of [['en', 'dark'], ['no', 'light'], ['de', 'dark'], ['fr', 'light'], ['es', 'dark'], ['hu', 'light']]) {
      await api(small, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' });
      for (const [section, ready] of [['access', '[data-invitations]'], ['users', '.access-requests']]) {
        await small.reload();
        await inside(small);
        await small.locator('.mobile-nav-item-main').last().click();
        await small.locator('.app-menu-item svg.lucide-settings').locator('..').click();
        if (await small.locator('.settings-page--section-open').count()) await small.locator('.settings-back').click();
        await small.locator(`.settings-mobile-row:has(svg.${section === 'access' ? 'lucide-door-open' : 'lucide-users'})`).click();
        await small.locator(ready).first().waitFor({ state: 'attached' });
        for (const size of ['phone', 'narrow']) { await small.setViewportSize(SIZES[size]); await measured(small, `${language} ${size}: ${section}`, true); }
        await small.setViewportSize(SIZES.phone);
        if (language === 'de') await shot(small, `19-de-${section}`);
      }
    }
    await api(small, 'PUT', '/api/auth/settings', { theme: 'light', language: 'en', currency: 'EUR', colour_theme: 'studio' });
    await small.context().close();
  });

  await step('one invitation and one request stay open for after the restart', async () => {
    facts.link = (await invitation(admin, 'gus')).slice(base.length);
    await closeBox(admin);
    facts.policy = await api(admin, 'GET', '/api/admin/access');
  });
  facts.secrets = secrets;
  fs.writeFileSync(factsFile, JSON.stringify(facts));
}

// ── After the container was recreated ──────────────────────────────────────

async function after(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  secrets.push(...facts.secrets);
  const admin = await open(browser, owner);
  await step('the settings, the request and the invitation are as they were', async () => {
    assert.deepEqual(await api(admin, 'GET', '/api/admin/access'), facts.policy);
    await settings(admin, 'User Management');
    await applicant(admin, 'waits').waitFor();
    const page = await open(browser, null, { at: facts.link });
    await page.locator('#join-bound').waitFor();
    await join(page, { password: person('gus').password });
    await inside(page);
    await page.context().close();
    const waits = await open(browser);
    await fillIn(waits, person('waits'));
    await card(waits, 'Your request is waiting').waitFor();
    await button(waits, 'Back to sign in').click();
    await waits.locator('[data-guest]').click();
    await entry(waits, RUG).waitFor();
    assert.equal(await waits.locator('.community-card').count(), 5);
    assert.deepEqual(await answer(waits, 'GET', `/api/public/community/entries/${facts.draft}`), [404, 'community_not_found']);
    await waits.context().close();
  });

  await step('closing everything again changes nothing for members and requests', async () => {
    await allow(admin, { mode: 'invite_only', guests: false, community: false });
    const page = await open(browser, ana);
    await place(page, 'community');   // a collection of My Library
    await entry(page, RUG).waitFor();
    await settings(admin, 'User Management');
    await applicant(admin, 'waits').waitFor();
    assert.deepEqual(database('SELECT username, is_admin, admission FROM users ORDER BY username'),
      [['admission-owner', 1, 'active'], ['ana', 0, 'active'], ['bea', 0, 'active'], ['emil', 0, 'active'], ['fay', 0, 'active'], ['gus', 0, 'active'], ['waits', 0, 'pending']]);
    await page.context().close();
  });
}

(async () => {
  await new Promise(resolve => { proxy.server.listen(0, '127.0.0.1', resolve); });
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  browser = await chromium.launch();
  try {
    await { before, after }[phase](browser);
    for (const item of proxy.log) {
      assert(!secrets.some(code => item.url.includes(code)), `an invitation in an address: ${item.method}`);
      if (secrets.some(code => item.body.includes(code))) assert(/^\/api\/access\/(invitation|register)$/.test(item.url) && item.method === 'POST', `an invitation was sent to ${item.url}`);
    }
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps, requests: proxy.log.length }));
  } finally {
    await browser.close();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
