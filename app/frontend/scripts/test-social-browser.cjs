// Account profiles and the crafting timeline: every account is its own identity from the start, and each post reaches exactly the people it is for.
// Started by scripts/smoke_compose.py --suite social, which owns the disposable server and recreates its container between the two phases.
//   node scripts/test-social-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
// Every account, word and picture here is invented.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const admin = { username: 'social-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password', name: 'Ana Knits' };
const ben = { username: 'ben', password: 'disposable-ben-password', name: 'Ben B' };
const cara = { username: 'cara', password: 'disposable-cara-password', name: 'Cara C' };
// Words that only some audiences may read.
const WORDS = { public: 'Okapi cowl, finished', followers: 'Okapi socks for followers', selected: 'Okapi hat only for Ben', private: 'Okapi notes to myself' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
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
async function open(browser, who, size = 'desktop', hash = '') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  const page = await context.newPage();
  watch(page);
  await page.goto(base + hash);
  if (who) await signIn(page, who);
  return page;
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `social-${name}.png`), animations: 'disabled' }); };
async function send(page, method, url, data, more = {}) {
  const { headers = {}, ...rest } = more;
  return page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: { ...await token(page.context()), ...headers }, ...rest });
}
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
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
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
}
async function looks(page, value, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language: value, currency: 'EUR', colour_theme: 'studio' }); }
async function settingsProfile(page) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator('.settings-mobile-row:has(svg.lucide-lock)').click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator('.settings-nav-btn:has(svg.lucide-lock)').click();
  }
  // My Account is in sections: a wide screen opens on Profile, a smaller one shows the list first.
  await page.locator('[data-account-part=profile]').waitFor();
  if (!await page.locator('[data-account-panel=profile]').count()) await page.locator('[data-account-part=profile]').click();
  await page.locator('[data-social-profile]').waitFor();
  assert.equal(await page.locator('[data-account-panel] #current-password, [data-account-panel] [data-import-ai-settings]').count(), 0, 'only Profile is on the page');
}
/** An invented picture, drawn in the page. */
async function picture(page, colour) {
  const data = await page.evaluate(value => { const canvas = document.createElement('canvas'); canvas.width = 160; canvas.height = 120;
    const pen = canvas.getContext('2d'); pen.fillStyle = value; pen.fillRect(0, 0, 160, 120); pen.fillStyle = '#fff'; pen.fillRect(40, 30, 80, 60);
    return canvas.toDataURL('image/png').split(',')[1]; }, colour);
  return { name: `${colour}.png`, mimeType: 'image/png', buffer: Buffer.from(data, 'base64') };
}
/** The ids of the posts in what this person may read, all pages of it. */
async function seen(page) {
  const ids = [];
  for (let before = null, first = true; first || before; first = false) {
    const found = await api(page, 'GET', `/api/social/timeline?view=all&limit=2${before ? `&before=${encodeURIComponent(before)}` : ''}`);
    ids.push(...found.posts.map(item => item.id));
    before = found.next;
  }
  return ids.sort();
}
const guestSeen = async page => {
  const answer = await page.request.get(`${base}/api/public/social/timeline`);
  return answer.ok() ? (await answer.json()).posts.map(item => item.id).sort() : answer.status();
};
async function guests(page, allow, community) {
  const now = await api(page, 'GET', '/api/admin/access');
  await api(page, 'PUT', '/api/admin/access', { revision: now.revision, registration_mode: now.registration_mode, allow_guest_browsing: allow, community_visible_to_guests: community });
}
async function post(page, audience, more = {}) {
  return api(page, 'POST', '/api/social/posts', { op_id: id(), audience, body: WORDS[audience], pictures: [], ...more });
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = {};
  const pages = {};
  await step('four accounts, each its own social identity from the start: on, seen by members, nothing posted', async () => {
    const first = await open(browser);
    await setUp(first, admin);
    await first.locator('.login-btn').click();
    await first.locator('.app-shell').waitFor();
    for (const who of [ana, ben, cara]) await addMember(first, base, who);
    pages.admin = first;
    pages.ana = await open(browser, ana);
    pages.ben = await open(browser, ben, 'phone');
    pages.cara = await open(browser, cara);
    for (const who of ['admin', 'ana', 'ben', 'cara']) {
      facts[who] = await myId(pages[who]);
      const own = await api(pages[who], 'GET', '/api/social/me');
      const username = who === 'admin' ? admin.username : who;   // the name is the username until a preferred one is chosen
      assert.deepEqual([own.profile.username, own.profile.name, own.profile.preferred_name, own.profile.state, own.profile.visibility, own.counts.posts], [username, username, null, 'on', 'members', 0], `${who}'s own profile`);
    }
    await show(pages.ana, facts.ana, 'timeline');
    await pages.ana.locator('[data-new-post]').waitFor();   // nothing to set up first
    assert.equal(await pages.ana.locator('.social-page [data-no-profile], .social-page [data-profile-off]').count(), 0);
    assert.deepEqual((await api(pages.ben, 'GET', '/api/social/timeline?view=all')).posts, [], 'something was posted by itself');
    await refused(pages.ana, 'GET', '/api/public/social/timeline', 403, 'social_not_public');
    await measured(pages.ana, 'timeline of a new member');
  });

  // ST-158: writing a post moved from the feed's bar to Home's header, beside Import pattern, under a shorter name.
  await step('Home: a short Post beside Import pattern opens the one composer, and closing it asks before anything is lost', async () => {
    const page = pages.ana;
    await show(page, facts.ana, 'timeline');
    const post = page.locator('.home-head-actions [data-new-post]');
    await post.waitFor();
    assert.equal(await page.locator('[data-new-post]').count(), 1, 'one way to write a post');
    assert.equal(await page.locator('[data-scroll-chrome] [data-new-post]').count(), 0, 'not in the bar as well');
    assert.equal((await post.innerText()).trim(), 'Post', 'the short name');
    assert.equal(await post.getAttribute('aria-label'), 'New post', 'what it does, for a screen reader');
    assert((await post.boundingBox()).height >= 44, 'a target of 44 px');
    await post.click();
    const box = dialog(page);
    await box.locator('[data-post-body]').fill('Invented words that must not be lost');
    await box.locator('[data-audience-select]').selectOption('followers');
    await page.keyboard.press('Escape');
    const ask = page.locator('.project-dialog[role=alertdialog]');
    await ask.waitFor();
    await ask.locator('footer button').first().click();   // keep writing
    await ask.waitFor({ state: 'detached' });
    assert.equal(await box.locator('[data-post-body]').inputValue(), 'Invented words that must not be lost', 'the words are kept');
    assert.equal(await box.locator('[data-audience-select]').inputValue(), 'followers', 'and the audience');
    await page.keyboard.press('Escape');
    await ask.waitFor();
    await ask.locator('footer button').last().click();   // let them go
    await page.locator('.project-dialog[role=dialog]').waitFor({ state: 'detached' });
    assert.deepEqual((await api(page, 'GET', '/api/social/timeline?view=all')).posts, [], 'closing posted nothing');
    for (const size of ['phone', 'narrow']) {
      await page.setViewportSize(SIZES[size]);
      const [head, write] = [await page.locator('.home-head').boundingBox(), await post.boundingBox()];
      assert(write.x >= head.x - 1 && write.x + write.width <= head.x + head.width + 1, `${size}: Post fits the header`);
      await shot(page, `${size}-home-post`);
    }
    await page.setViewportSize(SIZES.desktop);
  });

  await step('ana edits her profile in My Account: her username stays, a preferred name is her choice', async () => {
    const page = pages.ana;
    await settingsProfile(page);
    await page.locator('[data-social-profile] [data-profile-name]', { hasText: /^ana$/ }).waitFor();
    assert.equal(await page.locator('[data-social-profile] [data-profile-username]').count(), 0, 'the username is shown twice');
    await page.locator('[data-profile-edit]').click();
    const box = dialog(page);
    assert.equal(await box.locator('[data-profile-name-input]').inputValue(), '', 'a preferred name is filled in from the account');
    assert(!(await box.locator('footer button[type=submit]').isDisabled()), 'a preferred name is needed');
    await box.locator('[data-profile-name-input]').fill(ana.name);
    await box.locator('[data-profile-bio]').fill('I knit by the harbour');
    await box.locator('[data-visibility-choice] input[value=public]').check();
    await shot(page, 'profile-make');
    await submit(page);
    await page.locator('[data-social-profile] [data-profile-name]', { hasText: ana.name }).waitFor();
    await page.locator('[data-social-profile] [data-profile-username]', { hasText: '@ana' }).waitFor();
    await page.locator('[data-social-profile] [data-visibility=public]').waitFor();
    await measured(page, 'profile edited');
    for (const [who, visibility] of [[ben, 'members'], [cara, 'private']]) {
      const { version } = (await api(pages[who.username], 'GET', '/api/social/me')).profile;
      await api(pages[who.username], 'PUT', '/api/social/me', { version, preferred_name: who.name, bio: '', visibility });
    }
    const mine = await api(page, 'GET', '/api/social/me');
    facts.anaPublic = mine.profile.id;
    assert(!JSON.stringify(mine).includes(facts.ana), 'the profile tells the account id');
    assert.equal(mine.profile.username, 'ana');
  });

  await step('ana posts an uploaded picture and a project photo, choosing the audience herself', async () => {
    const page = pages.ana;
    facts.pattern = (await (await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: {
      title: 'Okapi cowl', description: 'Invented pattern', files: { name: 'cowl.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } })).json()).id;
    facts.project = (await api(page, 'POST', '/api/projects', { recipe_id: facts.pattern, name: 'Okapi cowl project', status: 'active', creation_key: id() })).id;
    const photo = await page.request.post(`${base}/api/projects/${facts.project}/photos`, { headers: await token(page.context()),
      multipart: { photo_id: 'photo-0001', caption: 'A private caption', file: await picture(page, 'teal') } });
    assert(photo.ok(), await photo.text());
    await show(page, facts.ana, 'timeline');
    await page.locator('[data-new-post]').click();
    const box = dialog(page);
    assert(await box.locator('footer button[type=submit]').isDisabled(), 'a post can go without choosing who it is for');
    // The words are asked for in words, with a prompt: "Words" over an empty box said nothing to the person writing.
    assert.equal((await box.locator('label:has([data-post-body]) > span').first().innerText()).trim(), 'Your post');
    assert.equal(await box.locator('[data-post-body]').getAttribute('placeholder'), 'What are you making?');
    await box.locator('[data-post-body]').fill(WORDS.public);
    await box.locator('[data-file]').setInputFiles(await picture(page, 'orange'));
    await box.locator('[data-picked] figure').first().waitFor();
    await box.locator('[data-from-projects]').click();
    await box.locator('[data-project-photo="photo-0001"]').click();
    await poll(async () => (await box.locator('[data-picked] figure').count()) === 2, 'two pictures chosen');
    await box.locator('[data-picked] figure input').first().fill('An orange swatch');
    // One compact control for who sees it, and only the chosen audience explains itself.
    assert.equal(await box.locator('[data-audience-choice] input').count(), 0, 'four audience rows again');
    await box.locator('[data-audience-select]').selectOption('public');
    assert.deepEqual(await box.locator('[data-audience-note]').allInnerTexts(), ['Every member, and guests too if this server lets them browse.']);
    await box.locator('[data-posting-as]', { hasText: ana.name }).waitFor();
    await shot(page, 'composer');
    await measured(page, 'composer');
    await submit(page);
    const full = dialog(page).locator('[data-full]');
    await full.waitFor();
    facts.public = await full.getAttribute('data-full');
    await poll(async () => (await full.locator('[data-media]').count()) === 2, 'the post shows both pictures');
    // The post itself, as its dialog shows it. Her own Home under it may show her own project: that is hers to see.
    const said = await dialog(page).evaluate(post => `${post.innerText}\n${[...post.querySelectorAll('input,textarea,[aria-label],[title],img')].map(item => [item.value, item.getAttribute('aria-label'), item.title, item.alt, item.src].join(' ')).join('\n')}`);
    for (const secret of ['A private caption', facts.project]) {
      const at = said.indexOf(secret);
      assert(at < 0, `the post tells the project: …${said.slice(Math.max(0, at - 120), at + 80)}…`);
    }
    await shot(page, 'post');
    await page.keyboard.press('Escape');
    await page.locator(`[data-post="${facts.public}"]`).waitFor();
    // ST-183: in the feed, as on Instagram, a post's pictures fill one square whatever their own shape (these are 4:3),
    // here two side by side, each as tall as the square; opened, above, each is whole.
    const square = page.locator(`[data-post="${facts.public}"] .social-pictures--feed`);
    await square.scrollIntoViewIfNeeded();
    const sizes = await square.evaluate(box => ({ box: box.getBoundingClientRect().toJSON(), pictures: [...box.querySelectorAll('img')].map(image => image.getBoundingClientRect().toJSON()) }));
    assert(Math.abs(sizes.box.width - sizes.box.height) < 2, `not square: ${JSON.stringify(sizes.box)}`);
    assert.equal(sizes.pictures.length, 2);
    for (const picture of sizes.pictures) assert(Math.abs(picture.height - sizes.box.height) < 2, `a picture is not as tall as the square: ${JSON.stringify(picture)}`);
    assert(sizes.box.width <= 560 - 28 + 2, `the feed is wider than one column: ${sizes.box.width}`);
    await shot(page, 'feed-square');
  });

  // ST-157: a pattern or a project can be added where the post is written, without leaving for the library first.
  await step('ana adds one of her own patterns from inside the composer, looks at the files, and posts them to her followers', async () => {
    const page = pages.ana;
    await show(page, facts.ana, 'timeline');
    await page.locator('[data-new-post]').click();
    const box = dialog(page);
    await box.locator('[data-post-body]').fill('Okapi cowl, the files as well');
    await box.locator('[data-add-pattern]').click();
    await box.locator(`[data-pattern-choice="${facts.pattern}"]`).check();
    await box.locator('[data-post-pattern-preview] li', { hasText: 'Okapi cowl' }).waitFor();
    await box.locator('[data-pattern-picker] button', { hasText: 'Close' }).click();
    // The button said the untranslated key "preview" to everybody, in every language.
    assert.equal((await box.locator('footer button[type=submit]').innerText()).trim(), 'Check the files');
    // A pattern whose permission nobody has stated cannot go to everybody, and the composer says what to do about it.
    await box.locator('[data-audience-select]').selectOption('public');
    await submit(page);
    await box.locator('[role=alert]', { hasText: 'Choose a smaller audience' }).waitFor();
    await box.locator('[data-audience-select]').selectOption('followers');
    await submit(page);
    await box.locator('[data-post-pattern-preview]', { hasText: /\.pdf/ }).waitFor();
    await measured(page, 'composer with a pattern');
    await shot(page, 'composer-pattern');
    await submit(page);
    const full = dialog(page).locator('[data-full]');
    await full.waitFor();
    const made = await api(page, 'GET', `/api/social/posts/${await full.getAttribute('data-full')}`);
    assert.deepEqual([made.audience, made.patterns.length, made.patterns[0].title], ['followers', 1, 'Okapi cowl']);
    assert(made.patterns[0].files.some(one => one.media_type === 'application/pdf'), 'the pattern goes without its source file');
    await page.keyboard.press('Escape');
    await api(page, 'DELETE', `/api/social/posts/${made.id}`);   // the later audience checks count every post of hers
  });

  await step('a project brings its own pictures and its pattern into the post, and a new pattern can be imported from here', async () => {
    const page = pages.ana;
    const second = await page.request.post(`${base}/api/projects/${facts.project}/photos`, { headers: await token(page.context()),
      multipart: { photo_id: 'photo-0002', caption: 'Another private caption', file: await picture(page, 'violet') } });
    assert(second.ok(), await second.text());
    await show(page, facts.ana, 'timeline');
    await page.locator('[data-new-post]').click();
    const box = dialog(page);
    await box.locator('[data-add-project]').click();
    await box.locator('[data-all-photos]').click();
    await poll(async () => (await box.locator('[data-picked] figure').count()) === 2, 'both project pictures chosen');
    await box.locator('[data-add-project]').click();
    await box.locator('[data-project-pattern]').click();
    await box.locator('[data-post-pattern-preview] li', { hasText: 'Okapi cowl' }).waitFor();
    // The importer opens over the composer, and what is written here waits for it.
    await box.locator('[data-add-pattern]').click();
    await box.locator('[data-upload-pattern]').click();
    await page.locator('.iw-modal').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('.iw-modal').waitFor({ state: 'hidden' });
    await box.locator('[data-audience-select]').selectOption('followers');
    await submit(page);
    await box.locator('[data-post-pattern-preview]', { hasText: /\.pdf/ }).waitFor();
    await submit(page);
    const full = dialog(page).locator('[data-full]');
    await full.waitFor();
    const made = await api(page, 'GET', `/api/social/posts/${await full.getAttribute('data-full')}`);
    assert.deepEqual([made.media.length, made.patterns.length], [2, 1]);
    const said = await dialog(page).evaluate(post => post.innerText);
    for (const secret of ['Another private caption', facts.project]) assert(!said.includes(secret), `the post tells the project: ${secret}`);
    await page.keyboard.press('Escape');
    await api(page, 'DELETE', `/api/social/posts/${made.id}`);
  });

  await step('ben asks to follow ana: pending grants nothing, and her approval does', async () => {
    const page = pages.ben;
    facts.followers = (await post(pages.ana, 'followers')).id;
    await show(page, facts.ben, 'timeline');
    await page.locator(`[data-post="${facts.public}"] [data-person]`).click();
    await dialog(page).locator(`[data-person-page="${facts.anaPublic}"] [data-follow]`).click();
    await dialog(page).locator('[data-follow-state=pending]').waitFor();
    await refused(page, 'GET', `/api/social/posts/${facts.followers}`, 404);
    await nothingOf(page, [WORDS.followers], 'ben while pending');
    // A request that was taken back cannot be approved later, even with its old id.
    const stale = (await api(pages.ana, 'GET', '/api/social/follows')).requests[0].request;
    await api(page, 'PUT', `/api/social/people/${facts.anaPublic}/follow`, { following: false });
    await api(page, 'PUT', `/api/social/people/${facts.anaPublic}/follow`, { following: true });
    await refused(pages.ana, 'POST', `/api/social/follows/${stale}`, 404, 'social_follow_not_found', { decision: 'approve' });
    await show(pages.ana, facts.ana, 'timeline');
    // ST-164: people are found from Trending; on a narrow screen Trending is folded into one line first.
    if (!(await pages.ana.locator('[data-find-people]:visible').count())) await pages.ana.locator('[data-trending-disclosure] > summary').click();
    await pages.ana.locator('[data-find-people]:visible').first().click();
    await pages.ana.locator('[data-people]').waitFor();
    await pages.ana.locator('[data-follows] [data-approve]').click();
    await pages.ana.locator('[data-follows] [data-remove-follower]').waitFor();
    await measured(pages.ana, 'follows');
    await shot(pages.ana, 'follows');
    await show(page, facts.ben, 'timeline');
    await page.locator(`[data-post="${facts.followers}"]`).waitFor();
    await measured(page, 'phone timeline');
  });

  await step('each audience reaches exactly its people, also for guests and with every guest setting', async () => {
    facts.selected = (await post(pages.ana, 'selected', { people: [(await api(pages.ana, 'GET', '/api/social/follows')).followers[0].person.id] })).id;
    facts.private = (await post(pages.ana, 'private')).id;
    const all = [facts.public, facts.followers, facts.selected, facts.private].sort();
    assert.deepEqual(await seen(pages.ana), all);
    assert.deepEqual(await seen(pages.ben), [facts.public, facts.followers, facts.selected].sort());
    assert.deepEqual(await seen(pages.cara), [facts.public]);
    assert.deepEqual(await seen(pages.admin), [facts.public], 'an administrator sees more');
    const guest = await open(browser);
    for (const [allow, community] of [[false, false], [false, true], [true, false], [true, true]]) {
      await guests(pages.admin, allow, community);
      assert.deepEqual(await guestSeen(guest), allow ? [facts.public] : 403, `guests ${allow} community ${community}`);
    }
    for (const [page, hidden] of [[pages.cara, ['followers', 'selected', 'private']], [pages.ben, ['private']]]) {
      for (const audience of hidden) await refused(page, 'GET', `/api/social/posts/${facts[audience]}`, 404);
      await show(page, await myId(page), 'timeline');
      await page.locator(`[data-post="${facts.public}"]`).waitFor();
      await nothingOf(page, hidden.map(audience => WORDS[audience]), 'the timeline');
    }
    await guest.context().close();
  });

  await step('a guest reads the public timeline from a link, and finds it closed once guests may not browse', async () => {
    const guest = await open(browser, null, 'narrow', `#post/${facts.public}`);
    await dialog(guest).locator(`[data-full="${facts.public}"]`).waitFor();
    assert.equal(await guest.locator('.app-shell').count(), 0);
    assert.equal(await dialog(guest).locator('[data-like], [data-comment-box]').count(), 0, 'a guest can like or comment');
    await measured(guest, 'guest post');
    await shot(guest, 'guest-post');
    await guest.keyboard.press('Escape');
    await guest.locator(`[data-guest-timeline] [data-post="${facts.public}"]`).waitFor();
    await nothingOf(guest, [WORDS.followers, WORDS.selected, WORDS.private, facts.ana, facts.project], 'the guest');
    await guest.goto(`${base}/#people/${facts.anaPublic}`);
    await guest.reload();
    await dialog(guest).locator('[data-bio]', { hasText: 'harbour' }).waitFor();
    await guest.goto(base);
    await guest.reload();
    await guest.locator('[data-guest-social]').click();
    await guest.locator('[data-guest-timeline]').waitFor();
    await guests(pages.admin, false, false);
    await Promise.all(heard.get(guest).splice(0));   // what it heard while guests could browse
    await guest.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));   // coming back to the window looks again
    await guest.locator('[data-guest-timeline] [data-closed]').waitFor();
    await measured(guest, 'closed timeline');
    await nothingOf(guest, [WORDS.public], 'the closed timeline');
    await guest.goto(base);
    await guest.reload();
    await guest.locator('.login-page #username').waitFor();
    assert.equal(await guest.locator('[data-guest-social]').count(), 0);
    await guests(pages.admin, true, false);
    await guest.context().close();
  });

  await step('likes and comments: a retry or a lost answer makes one of each', async () => {
    const page = pages.ben;
    await show(page, facts.ben, 'timeline');
    await page.locator(`[data-open="${facts.public}"]`).click();
    const box = dialog(page);
    await box.locator('[data-like][aria-pressed=false]').click();
    await box.locator('[data-like][aria-pressed=true]').waitFor();
    for (let again = 0; again < 2; again += 1) await api(page, 'PUT', `/api/social/posts/${facts.public}/like`, { liked: true });
    assert.equal((await api(pages.ana, 'GET', `/api/social/posts/${facts.public}`)).likes, 1);
    let lost = 0;
    await page.route('**/comments', async route => {
      if (lost++ === 0) { await route.fetch(); await route.abort('connectionreset'); } else await route.continue();
    });
    await box.locator('[data-comment-box]').fill('Lovely colour');
    await box.locator('[data-send-comment]').click();
    await box.locator('.project-error').first().waitFor();
    await box.locator('[data-send-comment]:not([disabled])').click();
    await box.locator('[data-comment]').first().waitFor();
    await page.unroute('**/comments');
    assert.equal(lost, 2);
    const thread = (await api(pages.ana, 'GET', `/api/social/posts/${facts.public}`)).thread;
    assert.deepEqual(thread.map(item => item.body), ['Lovely colour']);
    facts.comment = thread[0].id;
    await box.locator('[data-edit-comment]').click();
    await box.locator('[data-edit-box]').fill('Lovely colour, and the stitches');
    await box.locator('[data-save-comment]').click();
    await box.locator('[data-comment]', { hasText: 'the stitches' }).waitFor();
    await refused(page, 'PUT', `/api/social/comments/${facts.comment}`, 409, undefined, { version: 1, body: 'An old edit' });
    await api(pages.cara, 'POST', `/api/social/posts/${facts.public}/comments`, { op_id: id(), body: 'Cara was here' });
    await measured(page, 'phone post with comments');
    await shot(page, 'comments');
    await page.keyboard.press('Escape');
  });

  await step('cara turns her profile off: her comment goes from sight, and comes back when it is on', async () => {
    const page = pages.cara;
    await settingsProfile(page);
    await page.locator('[data-profile-off]').click();
    await dialog(page).locator('[data-preview=off]').waitFor();
    assert((await dialog(page).innerText()).includes('1'), 'the preview counts her comment');
    await measured(page, 'profile off preview');
    await submit(page);
    await page.locator('[data-profile-state=off]').waitFor();
    assert.deepEqual((await api(pages.ben, 'GET', `/api/social/posts/${facts.public}`)).thread.map(item => item.body), ['Lovely colour, and the stitches']);
    await refused(page, 'POST', `/api/social/posts/${facts.public}/comments`, 409, 'social_profile_needed', { op_id: id(), body: 'Off' });
    await page.locator('[data-profile-on]').click();
    await page.locator('[data-profile-state=on]').waitFor();
    assert.equal((await api(pages.ben, 'GET', `/api/social/posts/${facts.public}`)).thread.length, 2);
  });

  await step('ana changes the words of her post: its audience, pictures, likes and comments stay; an older window is told', async () => {
    const page = pages.ana;
    const before_ = await api(page, 'GET', `/api/social/posts/${facts.public}`);
    await show(page, facts.ana, 'timeline');
    await page.setViewportSize(SIZES.narrow);
    await page.locator(`[data-open="${facts.public}"]`).click();
    await measured(page, 'narrow post with its author actions');
    await dialog(page).locator('[data-edit-post]').click();
    const box = dialog(page);
    assert.equal(await box.locator('[data-words-box]').inputValue(), WORDS.public);
    await box.locator('[data-words-box]').fill('Okapi cowl, finished and blocked');
    // Meanwhile another window of hers saves other words.
    await api(page, 'PUT', `/api/social/posts/${facts.public}/body`, { version: before_.version, body: 'Okapi cowl, from the other window' });
    await submit(page);
    await box.locator('[data-words-now]', { hasText: 'from the other window' }).waitFor();
    assert.equal(await box.locator('[data-words-box]').inputValue(), 'Okapi cowl, finished and blocked', 'her words are kept to save again');
    await measured(page, 'narrow stale words');
    await shot(page, 'words-stale');
    await submit(page);
    const full = dialog(page).locator(`[data-full="${facts.public}"]`);
    await full.locator('.social-body', { hasText: 'finished and blocked' }).waitFor();
    await full.locator('[data-edited]').waitFor();
    const after_ = await api(page, 'GET', `/api/social/posts/${facts.public}`);
    for (const key of ['audience', 'media', 'likes', 'thread', 'created_at']) assert.deepEqual(after_[key], before_[key], key);
    assert.equal(after_.version, before_.version + 2);
    await page.keyboard.press('Escape');
    await page.setViewportSize(SIZES.desktop);
    await show(pages.ben, facts.ben, 'timeline');
    await pages.ben.locator(`[data-post="${facts.public}"] [data-edited]`).waitFor();
    await pages.ben.locator(`[data-open="${facts.public}"]`).click();
    await dialog(pages.ben).locator('[data-full] .social-body', { hasText: 'finished and blocked' }).waitFor();
    assert.equal(await dialog(pages.ben).locator('[data-edit-post]').count(), 0, 'a reader may change the words');
    await pages.ben.keyboard.press('Escape');
    await refused(pages.ben, 'PUT', `/api/social/posts/${facts.public}/body`, 404, 'social_post_not_found', { version: after_.version, body: 'Not hers' });
  });

  await step('ana narrows a post in place; a wider audience is a new post without the old comments and likes', async () => {
    const page = pages.ana;
    await show(page, facts.ana, 'timeline');
    await page.locator(`[data-open="${facts.public}"]`).click();
    await dialog(page).locator('[data-narrow-open]').click();
    await dialog(page).locator('[data-narrow] input[value=followers]').check();
    await submit(page);
    await dialog(page).locator('[data-full] [data-audience=followers]').waitFor();
    await refused(pages.cara, 'GET', `/api/social/posts/${facts.public}`, 404);
    assert.deepEqual(await guestSeen(pages.cara), []);
    assert((await seen(pages.ben)).includes(facts.public));
    await dialog(page).locator('[data-widen]').click();
    const box = dialog(page);
    await box.locator('[data-widen-note]').waitFor();
    assert.deepEqual(await box.locator('[data-audience-select] option:not([value=""])').allInnerTexts(), ['Public'], 'a followers post can be widened only to everybody');
    await box.locator('[data-audience-select]').selectOption('public');
    await measured(page, 'widen');
    await submit(page);
    const full = dialog(page).locator('[data-full]');
    await full.waitFor();
    facts.wider = await full.getAttribute('data-full');
    assert.notEqual(facts.wider, facts.public);
    const wider = await api(page, 'GET', `/api/social/posts/${facts.wider}`);
    assert.deepEqual([wider.audience, wider.likes, wider.thread.length, wider.media.length], ['public', 0, 0, 2]);
    assert.deepEqual(await guestSeen(pages.cara), [facts.wider]);
    await page.keyboard.press('Escape');
  });

  await step('a post for ben is made anew for ben and cara; the old one keeps its people and its like', async () => {
    const page = pages.ana;
    // Cara has to be somebody ana knows: she follows her for this step only.
    await api(pages.cara, 'PUT', `/api/social/people/${facts.anaPublic}/follow`, { following: true });
    const asked = (await api(page, 'GET', '/api/social/follows')).requests[0];
    await api(page, 'POST', `/api/social/follows/${asked.request}`, { decision: 'approve' });
    await api(pages.ben, 'PUT', `/api/social/posts/${facts.selected}/like`, { liked: true });
    await show(page, facts.ana, 'timeline');
    await page.locator(`[data-open="${facts.selected}"]`).click();
    await dialog(page).locator('[data-widen]').click();
    const box = dialog(page);
    await box.locator('[data-audience-select]').selectOption('selected');
    await box.locator('[data-add-people]').waitFor();
    await box.locator('[data-people] label', { hasText: ben.name }).locator('input:checked').waitFor();
    assert(await box.locator('footer button[type=submit]').isDisabled(), 'the same people again would be a copy for nobody new');
    await box.locator('[data-people] label', { hasText: cara.name }).locator('input').check();
    await box.locator('[data-post-body]').fill('Okapi hat for Ben and Cara');
    await measured(page, 'more chosen people');
    await shot(page, 'more-people');
    await submit(page);
    const full = dialog(page).locator('[data-full]');
    await full.waitFor();
    facts.more = await full.getAttribute('data-full');
    const made = await api(page, 'GET', `/api/social/posts/${facts.more}`);
    assert.deepEqual([made.audience, made.people.map(item => item.name).sort(), made.likes, made.thread.length, made.broadened_from], ['selected', [ben.name, cara.name], 0, 0, facts.selected]);
    const old = await api(page, 'GET', `/api/social/posts/${facts.selected}`);
    assert.deepEqual([old.people.map(item => item.name), old.likes, old.body], [[ben.name], 1, WORDS.selected]);
    await page.keyboard.press('Escape');
    await api(pages.cara, 'GET', `/api/social/posts/${facts.more}`);
    await refused(pages.cara, 'GET', `/api/social/posts/${facts.selected}`, 404);
    await refused(pages.admin, 'GET', `/api/social/posts/${facts.more}`, 404);
    assert(!(await guestSeen(pages.admin)).includes(facts.more), "guests see a post for chosen people");
    await api(page, 'POST', `/api/social/follows/${asked.request}`, { decision: 'remove' });   // as before this step
  });

  await step('a withdrawn post is gone at once, also for a reader that asks whether a picture changed', async () => {
    const reader = pages.cara;
    const media = (await api(reader, 'GET', `/api/social/posts/${facts.wider}`)).media[0].id;
    const picture_ = await send(reader, 'GET', `/api/social/media/${media}/small`);
    assert.equal(picture_.status(), 200);
    const tag = picture_.headers().etag;
    assert.equal((await send(reader, 'GET', `/api/social/media/${media}/small`, undefined, { headers: { 'If-None-Match': tag } })).status(), 304);
    const page = pages.ana;
    await show(page, facts.ana, 'timeline');
    await page.locator(`[data-open="${facts.wider}"]`).click();
    await dialog(page).locator('[data-withdraw]').click();
    await dialog(page).locator('[data-confirm=withdraw]').waitFor();
    await submit(page);
    await dialog(page).locator('[data-full] [data-withdrawn]').waitFor();
    await shot(page, 'withdrawn');
    await page.keyboard.press('Escape');
    for (const [url, headers] of [[`/api/social/media/${media}/small`, { 'If-None-Match': tag }], [`/api/social/posts/${facts.wider}`, {}]]) {
      assert.equal((await send(reader, 'GET', url, undefined, { headers })).status(), 404, url);
    }
    assert.equal((await pages.cara.request.get(`${base}/api/public/social/media/${media}/small`, { headers: { 'If-None-Match': tag } })).status(), 404);
    await refused(reader, 'POST', `/api/social/posts/${facts.wider}/comments`, 404, undefined, { op_id: id(), body: 'Too late' });
  });

  await step('somebody else signs in at the same browser while the timeline is on its way: nothing of ben reaches cara', async () => {
    const context = await browser.newContext({ viewport: SIZES.desktop, reducedMotion: 'reduce' });
    const page = await context.newPage();
    watch(page);
    await page.goto(base);
    await signIn(page, ben);
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/social/timeline*', async route => { const answer = await route.fetch(); await held; await route.fulfill({ response: answer }).catch(() => undefined); });
    await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${facts.ben}`, JSON.stringify({ activeView: 'timeline', unsent: true, updatedAt: Date.now() })]);
    await page.reload();
    await page.locator('.social-page').waitFor();
    const tab = await context.newPage();
    watch(tab);
    await tab.goto(base);
    await tab.locator('.app-shell').waitFor();
    await tab.evaluate(async () => {
      const csrf = document.cookie.split('; ').find(item => item.startsWith('knitting_csrf='))?.slice(14);
      await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': decodeURIComponent(csrf ?? ''), 'Content-Type': 'application/json' }, body: '{}' });
    });
    assert.equal((await context.request.post(`${base}/api/auth/login`, { data: { username: cara.username, password: cara.password } })).status(), 200);
    heard.get(tab).length = 0;
    release();
    await tab.reload();
    await tab.locator('.app-shell').waitFor();
    await show(tab, facts.cara, 'timeline');
    await poll(async () => !(await text(page)).includes(WORDS.selected), 'the first window lets go of what ben may read');
    await nothingOf(tab, [WORDS.followers, WORDS.selected, WORDS.private], 'cara after ben');
    await context.close();
  });

  await step('ana takes her own data home; a keyboard alone can open and close a post', async () => {
    const page = pages.ana;
    await settingsProfile(page);
    const [file] = await Promise.all([page.waitForEvent('download'), page.locator('[data-social-export]').click()]);
    assert.equal(file.suggestedFilename(), 'stitch-social.zip');
    assert.equal(fs.readFileSync(await file.path()).subarray(0, 2).toString(), 'PK');   // what is in it: test_social
    await show(page, facts.ana, 'timeline');
    const opener = page.locator(`[data-open="${facts.followers}"]`);
    await opener.focus();
    await page.keyboard.press('Enter');
    await dialog(page).locator(`[data-full="${facts.followers}"]`).waitFor();
    await page.keyboard.press('Escape');
    await poll(async () => (await page.locator('.project-dialog[role=dialog]').count()) === 0, 'the post closes');
    await poll(() => opener.evaluate(item => item === document.activeElement), 'the focus goes back to the post');
  });

  await step('six languages, light and dark, fit on a desktop, a phone and a narrow phone', async () => {
    const page = pages.ben;
    facts.benOwn = (await api(page, 'POST', '/api/social/posts', { op_id: id(), audience: 'private', body: 'Ben practice row', pictures: [] })).id;
    for (const [index, value] of LANGUAGES.entries()) {
      await looks(page, value, index % 2 ? 'dark' : 'light');
      await show(page, facts.ben, 'timeline');
      for (const size of ['desktop', 'phone', 'narrow']) {
        await page.setViewportSize(SIZES[size]);
        await page.locator(`[data-post="${facts.public}"]`).waitFor();
        await measured(page, `${value} ${size} timeline`);
        await page.locator(`[data-open="${facts.public}"]`).click();
        await dialog(page).locator('[data-full]').waitFor();
        await measured(page, `${value} ${size} post`);
        await page.keyboard.press('Escape');
      }
      await page.setViewportSize(SIZES.narrow);
      // Read down the feed, the bar has slid away; the keyboard on one of its controls brings it back (ST-157). Writing a
      // post is in Home's header since ST-158, so the feed's own choice stands in for it here.
      await page.locator('[data-scroll-chrome] [data-tab-select] select').focus();
      await page.locator('[data-scroll-chrome=here] [data-tab-select]').waitFor();
      await page.locator('.home-head [data-new-post]').click();
      await dialog(page).locator('[data-audience-select]').selectOption('selected');
      await measured(page, `${value} narrow composer`);
      if (value === 'hu' || value === 'de') await shot(page, `${value}-composer`);
      await page.keyboard.press('Escape');
      await page.locator(`[data-open="${facts.benOwn}"]`).click();
      await dialog(page).locator('[data-edit-post]').click();
      await dialog(page).locator('[data-words-box]').waitFor();
      await measured(page, `${value} narrow edit words`);
      for (let close = 0; close < 2; close += 1) await page.keyboard.press('Escape');
      await settingsProfile(page);
      await measured(page, `${value} narrow profile`);
    }
    await page.setViewportSize(SIZES.phone);
    await looks(page, 'en');
  });

  await step('after the screen changes size, the feed bar is back in its seat at the top, with and without motion', async () => {
    // ST-173: a wide screen scrolls the app shell, a phone the page itself; the bar must follow whichever scrolls, or it
    // stays held over Home's own header once one is back at the top. The same real click as above, never forced.
    const page = pages.ben;
    const top = () => page.evaluate(() => window.scrollY + (document.querySelector('.app-shell')?.scrollTop || 0));
    for (const motion of ['reduce', 'no-preference']) {
      await page.emulateMedia({ reducedMotion: motion });
      await page.setViewportSize(SIZES.desktop);
      await show(page, facts.ben, 'timeline');
      await page.locator(`[data-post="${facts.public}"]`).waitFor();
      for (const size of [{ width: 412, height: 915 }, SIZES.narrow]) {
        await page.setViewportSize(size);
        await page.mouse.move(Math.round(size.width / 2), Math.round(size.height / 2));
        await page.mouse.wheel(0, 900);   // reading down the feed
        await page.waitForTimeout(300);
        await page.locator('[data-scroll-chrome] [data-tab-select] select').focus();   // the keyboard brings the bar back
        await page.locator('[data-scroll-chrome=here] [data-tab-select]').waitFor();
        for (let push = 0; push < 30 && await top() > 0; push += 1) { await page.mouse.wheel(0, -400); await page.waitForTimeout(100); }
        assert.equal(await top(), 0, `${motion} ${size.width}: back at the top`);
        await page.locator('.home-head [data-new-post]').click({ timeout: 5000 });
        await dialog(page).locator('[data-audience-select]').waitFor();
        await page.keyboard.press('Escape');
      }
    }
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize(SIZES.phone);
  });

  // ST-183: in the feed a long post stops after six lines, with a button that shows the rest in place and hides it again;
  // a short one has no button, and one that fits a desktop is cut on a narrow phone. Closing a long post read to its end
  // brings its button back into view. Private to ana, so nobody else's feed changes.
  await step('a long post stops after six lines in the feed, and Read more opens it where it is', async () => {
    const page = pages.ana;
    const rows = Array.from({ length: 20 }, (_, row) => `Row ${row + 1}: two double crochet in each stitch around`).join('\n');
    facts.long = (await post(page, 'private', { body: rows })).id;
    facts.four = (await post(page, 'private', { body: rows.split('\n').slice(0, 4).join('\n') })).id;
    await page.setViewportSize(SIZES.desktop);
    await show(page, facts.ana, 'timeline');
    const card = page.locator(`[data-post="${facts.long}"]`);
    await card.waitFor();
    for (const size of [SIZES.desktop, SIZES.narrow]) {
      await page.setViewportSize(size);
      await card.scrollIntoViewIfNeeded();
      const words = card.locator('[data-words]'), more = card.locator('[data-more-words]');
      await poll(async () => await words.getAttribute('data-words') === 'cut', `${size.width}: the long words are cut`);
      const cut = await words.evaluate(element => ({ height: element.clientHeight, whole: element.scrollHeight, line: parseFloat(getComputedStyle(element).lineHeight) }));
      assert(Math.abs(cut.height - 6 * cut.line) < 3 && cut.whole > cut.height + cut.line, `${size.width}: not six lines of more: ${JSON.stringify(cut)}`);
      assert.deepEqual([(await more.innerText()).trim(), await more.getAttribute('aria-expanded'), await more.getAttribute('aria-controls') === await words.getAttribute('id')], ['Read more', 'false', true]);
      if (size === SIZES.narrow) { await shot(page, 'long-post-cut'); await measured(page, 'narrow long post, cut'); }
      await more.click();
      await poll(async () => await words.getAttribute('data-words') === 'open', `${size.width}: opened`);
      const open = await words.evaluate(element => ({ height: element.clientHeight, whole: element.scrollHeight }));
      assert(open.height >= open.whole - 1 && open.height > cut.height, `${size.width}: not all shown: ${JSON.stringify(open)}`);
      assert.deepEqual([(await more.innerText()).trim(), await more.getAttribute('aria-expanded')], ['Read less', 'true']);
      if (size === SIZES.narrow) {
        await shot(page, 'long-post-open'); await measured(page, 'narrow long post, open');
        await more.scrollIntoViewIfNeeded();   // read to its end: the top of the post is far above
        assert(await words.evaluate(element => element.getBoundingClientRect().top < -200), 'the open post fits the screen');
      }
      await more.click();
      await poll(async () => await words.getAttribute('data-words') === 'cut', `${size.width}: closed again`);
      await poll(async () => await more.evaluate(button => { const box = button.getBoundingClientRect(); return box.top >= 0 && box.bottom <= innerHeight; }), `${size.width}: the button is in view after closing`);
    }
    // Four rows fit a desktop column whole, and a narrow phone cuts them: the button follows the width.
    const four = page.locator(`[data-post="${facts.four}"]`);
    for (const [size, state, buttons] of [[SIZES.desktop, 'whole', 0], [SIZES.narrow, 'cut', 1], [SIZES.desktop, 'whole', 0]]) {
      await page.setViewportSize(size);
      await four.scrollIntoViewIfNeeded();
      await poll(async () => await four.locator('[data-words]').getAttribute('data-words') === state, `${size.width}: four rows ${state}`);
      assert.equal(await four.locator('[data-more-words]').count(), buttons, `${size.width}: four rows, buttons`);
    }
    const short = page.locator(`[data-post="${facts.public}"]`);
    await short.scrollIntoViewIfNeeded();
    assert.equal(await short.locator('[data-words]').getAttribute('data-words'), 'whole');
    assert.equal(await short.locator('[data-more-words]').count(), 0, 'a short post has a Show more');
    await page.setViewportSize(SIZES.desktop);
  });

  await step('cara deletes her profile, after a preview of what goes', async () => {
    const page = pages.cara;
    await settingsProfile(page);
    await page.locator('[data-profile-delete]').click();
    await dialog(page).locator('[data-preview=delete]').waitFor();
    await submit(page);
    await page.locator('[data-social-profile] [data-profile-state=off] [data-profile-name]', { hasText: /^cara$/ }).waitFor();   // left: off, under her username, and only she turns it on
    await page.locator('[data-social-profile] [data-profile-on]').waitFor();
    await refused(page, 'POST', `/api/social/posts/${facts.public}/comments`, 409, 'social_profile_needed', { op_id: id(), body: 'Back by itself?' });
    assert.deepEqual((await api(pages.ben, 'GET', `/api/social/posts/${facts.public}`)).thread.map(item => item.body), ['Lovely colour, and the stitches']);
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  for (const page of Object.values(pages)) await page.context().close();
}

// ── After the container was recreated from the image ───────────────────────

async function after(browser, facts) {
  await step('profiles, posts, follows and comments are the same in the new container', async () => {
    const [author, reader] = [await open(browser, ana), await open(browser, ben, 'narrow')];
    assert.deepEqual(await seen(author), [facts.public, facts.followers, facts.selected, facts.private, facts.wider, facts.more, facts.long, facts.four].sort());
    assert.deepEqual(await seen(reader), [facts.public, facts.followers, facts.selected, facts.more, facts.benOwn].sort());
    assert.equal((await api(author, 'GET', `/api/social/posts/${facts.public}`)).body, 'Okapi cowl, finished and blocked');
    assert.equal((await api(author, 'GET', `/api/social/posts/${facts.wider}`)).state, 'withdrawn');
    assert.deepEqual(await guestSeen(reader), []);
    await show(reader, facts.ben, 'timeline');
    await reader.locator(`[data-open="${facts.public}"]`).click();
    await dialog(reader).locator('[data-comment]', { hasText: 'the stitches' }).waitFor();
    await measured(reader, 'narrow post after the restart');
    await nothingOf(reader, [WORDS.private], 'ben after the restart');
    for (const page of [author, reader]) await page.context().close();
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
