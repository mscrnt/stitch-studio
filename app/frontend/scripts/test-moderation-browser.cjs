// Blocking, reports and their review: a member blocks and reports what they see; an administrator decides with the evidence in front of them.
// Started by scripts/smoke_compose.py --suite moderation, which owns the disposable server and recreates its container between the two phases.
//   node scripts/test-moderation-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
// Every account, word and picture here is invented.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');

const [phase, base, , output] = process.argv.slice(2);
const admin = { username: 'moderation-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password', name: 'Ana Knits' };
const ben = { username: 'ben', password: 'disposable-ben-password', name: 'Ben B' };
const cara = { username: 'cara', password: 'disposable-cara-password', name: 'Cara C' };
const WORDS = { public: 'Quokka cowl in Public', followers: 'Quokka socks for followers', comment: 'Quokka comment by Cara', changed: 'Quokka comment, changed' };
// Reasons are evidence for administrators only: never in a log.
const REASONS = { post: 'Invented reason about the cowl', comment: 'Invented reason about a comment', share: 'Invented reason about a share' };
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [];
const problems = [];
const heard = new Map();
const id = () => crypto.randomUUID();

async function step(name, work) {
  const started = Date.now();
  let result, timer;
  console.error(`step: ${name}`);
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { result = await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers (as in test-social-browser.cjs) ────────────────────────────────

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
const shot = async (page, name) => { await page.waitForTimeout(200); await page.screenshot({ path: path.join(output, `moderation-${name}.png`), animations: 'disabled' }); };
async function send(page, method, url, data) {
  return page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
}
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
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
async function measured(page, label) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture').flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
async function nothingOf(page, words, label) {
  const shown = (await text(page)).toLowerCase();
  const answers = await Promise.all(heard.get(page).splice(0));
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text: body } of answers) assert(!body.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
async function looks(page, value, theme = 'light') { await api(page, 'PUT', '/api/auth/settings', { theme, language: value, currency: 'EUR', colour_theme: 'studio' }); }
async function settings(page, icon, ready) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator(`.settings-mobile-row:has(svg.lucide-${icon})`).click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator(`.settings-nav-btn:has(svg.lucide-${icon})`).click();
  }
  await page.locator(ready).waitFor();
}
// My Account is in sections (6c2d717); one's own reports and blocks are in Privacy and safety.
async function account(page) {
  await settings(page, 'lock', '[data-account-part=privacy]');
  await page.locator('[data-account-part=privacy]').click();
  await page.locator('[data-my-safety]').waitFor();
}
const reports = page => settings(page, 'flag', '[data-reports-section]');
async function picture(page, colour) {
  const data = await page.evaluate(value => { const canvas = document.createElement('canvas'); canvas.width = 160; canvas.height = 120;
    const pen = canvas.getContext('2d'); pen.fillStyle = value; pen.fillRect(0, 0, 160, 120); return canvas.toDataURL('image/png').split(',')[1]; }, colour);
  return { name: `${colour}.png`, mimeType: 'image/png', buffer: Buffer.from(data, 'base64') };
}
async function guests(page, allow) {
  const now = await api(page, 'GET', '/api/admin/access');
  await api(page, 'PUT', '/api/admin/access', { revision: now.revision, registration_mode: now.registration_mode, allow_guest_browsing: allow, community_visible_to_guests: false });
}
async function follow(reader, author, authorPublic) {
  await api(reader, 'PUT', `/api/social/people/${authorPublic}/follow`, { following: true });
  const request = (await api(author, 'GET', '/api/social/follows')).requests[0].request;
  await api(author, 'POST', `/api/social/follows/${request}`, { decision: 'approve' });
}
/** Which of these posts somebody finds now, one by one. */
async function finds(page, posts) {
  const found = [];
  for (const [name, post] of Object.entries(posts)) if ((await send(page, 'GET', `/api/social/posts/${post}`)).ok()) found.push(name);
  return found.sort();
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = { secrets: Object.values(REASONS) };
  const pages = {};
  await step('an administrator and three members; ana posts, ben follows, cara comments, ana shares with ben and cara', async () => {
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
    for (const [who, visibility] of [[ana, 'public'], [ben, 'members'], [cara, 'members']]) {
      const { version } = (await api(pages[who.username], 'GET', '/api/social/me')).profile;   // every account has its own from the start
      facts[`${who.username}Public`] = (await api(pages[who.username], 'PUT', '/api/social/me', { version, name: who.name, bio: `${who.name} bio`, visibility })).profile.id;
    }
    const upload = await pages.ana.request.post(`${base}/api/social/uploads`, { headers: await token(pages.ana.context()), multipart: { op_id: id(), file: await picture(pages.ana, 'orange') } });
    assert(upload.ok(), await upload.text());
    facts.public = (await api(pages.ana, 'POST', '/api/social/posts', { op_id: id(), audience: 'public', body: WORDS.public, pictures: [{ upload: (await upload.json()).id, alt: 'An orange swatch' }] })).id;
    facts.followers = (await api(pages.ana, 'POST', '/api/social/posts', { op_id: id(), audience: 'followers', body: WORDS.followers, pictures: [] })).id;
    await follow(pages.ben, pages.ana, facts.anaPublic);
    facts.comment = (await api(pages.cara, 'POST', `/api/social/posts/${facts.public}/comments`, { op_id: id(), body: WORDS.comment })).thread.at(-1).id;
    for (const [page, name] of [[pages.ana, 'ana'], [pages.ben, 'ben'], [pages.cara, 'cara']]) await api(page, 'PUT', '/api/sharing/name', { name });
    const lot = await api(pages.ana, 'POST', '/api/inventory', { type: 'yarn', unit: 'g', name: 'Quokka wool', quantity: '50', operation_id: id(), brand: 'Fjord' });
    for (const to of ['ben', 'cara']) {
      const body = { kind: 'item', id: lot.id, recipient: to, fields: ['brand'] };
      const seen = await api(pages.ana, 'POST', '/api/sharing/preview', body);
      facts[`share_${to.split('.')[0]}`] = (await api(pages.ana, 'POST', '/api/shares', { ...body, operation_id: id(), expect: seen.expect })).share.id;
    }
  });

  await step('ben reports the public post from his phone, after being told what is kept and who sees it', async () => {
    const page = pages.ben;
    await show(page, facts.ben, 'timeline');
    await page.locator(`[data-open="${facts.public}"]`).click();
    await dialog(page).locator('[data-post-safety] [data-report]').click();
    const box = dialog(page);
    await box.locator('[data-report-dialog=post]').waitFor();
    assert(await box.locator('footer button[type=submit]').isDisabled(), 'a report goes without a reason');
    await box.locator('[data-report-reason]').fill(REASONS.post);
    await measured(page, 'report dialog on a phone');
    await shot(page, 'report-phone');
    await submit(page);
    await dialog(page).locator('[data-report-sent]').waitFor();
    await page.keyboard.press('Escape');
    // Reporting hides nothing: the post is there as before.
    await dialog(page).locator(`[data-full="${facts.public}"]`).waitFor();
    assert.equal(await dialog(page).locator('[data-comment-safety] [data-report]').count(), 1, 'cara\'s comment can be reported');
    await page.keyboard.press('Escape');
    facts.reportPost = (await api(page, 'GET', '/api/reports')).reports[0].id;
    await refused(page, 'GET', '/api/admin/reports', 403, 'admin_required');
  });

  await step('ana reports cara\'s comment with the keyboard; cara changes it before anybody decides', async () => {
    const page = pages.ana;
    await show(page, facts.ana, 'timeline');
    await page.locator(`[data-open="${facts.public}"]`).click();
    const report = dialog(page).locator(`[data-comment="${facts.comment}"] [data-report]`);
    await report.focus();
    await page.keyboard.press('Enter');
    await dialog(page).locator('[data-report-dialog=comment]').waitFor();
    assert(await page.evaluate(() => document.activeElement?.closest('[data-report-dialog]') !== null || document.activeElement?.closest('.project-dialog') !== null), 'the keyboard is not in the dialog');
    await dialog(page).locator('[data-report-reason]').fill(REASONS.comment);
    await submit(page);
    await dialog(page).locator('[data-report-sent]').waitFor();
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    facts.reportComment = (await api(page, 'GET', '/api/reports')).reports[0].id;
    await api(pages.cara, 'PUT', `/api/social/comments/${facts.comment}`, { version: 1, body: WORDS.changed });
  });

  await step('the administrator reviews without seeing who reported, and hides the post after seeing what that does', async () => {
    const page = pages.admin;
    await looks(page, 'en', 'dark');
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await reports(page);
    await page.locator(`[data-report-row="${facts.reportPost}"]`).click();
    const box = dialog(page);
    await box.locator(`[data-review="${facts.reportPost}"][data-source-now=same]`).waitFor();
    await box.locator('[data-review-reason]', { hasText: REASONS.post }).waitFor();
    await poll(() => box.locator('[data-review-file]').first().evaluate(image => image.complete && image.naturalWidth > 0), 'the kept picture shows');
    const said = await text(page);
    for (const secret of [ben.name, facts.ben, facts.benPublic]) assert(!said.includes(secret), `the review tells the reporter: ${secret}`);
    await box.locator('[data-review-actions] input[value=hide]').check();
    await box.locator('[data-effect=hide]').waitFor();
    assert(await box.locator('footer button[type=submit]').isDisabled(), 'a decision goes without a reason');
    await box.locator('[data-review-note]').fill('Invented decision note');
    await measured(page, 'review in dark');
    await shot(page, 'review-dark');
    await submit(page);
    await box.locator('[data-outcome=hidden]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('[data-hold-list] [data-hold=post]').waitFor();
    assert.deepEqual(await finds(pages.ben, { public: facts.public }), [], 'ben still sees the hidden post');
    assert.deepEqual(await finds(pages.cara, { public: facts.public }), []);
    // Ana is told, on her own post.
    await show(pages.ana, facts.ana, 'timeline');
    await pages.ana.locator(`[data-open="${facts.public}"]`).click();
    await dialog(pages.ana).locator('[data-held]').waitFor();
    await pages.ana.keyboard.press('Escape');
    await refused(pages.ana, 'POST', '/api/social/posts', 409, 'social_post_held', { op_id: id(), audience: 'public', body: 'again', pictures: [], broadened_from: facts.public });
    await refused(pages.ben, 'GET', `/api/admin/reports/${facts.reportPost}/files/0`, 403, 'admin_required');
  });

  await step('a changed comment can only be dismissed; ben and ana see only their own reports', async () => {
    const page = pages.admin;
    await page.locator(`[data-report-row="${facts.reportComment}"]`).click();
    const box = dialog(page);
    await box.locator('[data-source-now=changed] [data-only-dismiss]').waitFor();
    assert(await box.locator('[data-review-actions] input[value=hide]').isDisabled(), 'a changed comment can be hidden');
    await box.locator('[data-review-actions] input[value=dismiss]').check();
    await box.locator('[data-review-note]').fill('Invented: changed since');
    await submit(page);
    await box.locator('[data-outcome=dismissed]').waitFor();
    await page.keyboard.press('Escape');
    await account(pages.ben);
    await pages.ben.locator('[data-my-reports] [data-my-report=actioned]').waitFor();
    await measured(pages.ben, 'my reports on a phone');
    const mine = await text(pages.ben);
    assert(mine.includes(REASONS.post) && !mine.includes(REASONS.comment) && !mine.includes('Invented decision note'), 'ben sees more than his own reason');
    await account(pages.ana);
    await pages.ana.locator('[data-my-reports] [data-my-report=dismissed]').waitFor();
  });

  await step('ben blocks ana from her page: both ways, follows and the share end, and he is told before', async () => {
    const page = pages.ben;
    await show(page, facts.ben, 'timeline');
    await page.locator(`[data-post="${facts.followers}"] [data-person]`).click();
    await dialog(page).locator(`[data-person-page="${facts.anaPublic}"]`).waitFor();
    await dialog(page).locator('[data-person-safety] [data-block]').click();
    await dialog(page).locator('[data-block-dialog]').waitFor();
    await measured(page, 'block dialog on a phone');
    await shot(page, 'block-phone');
    await submit(page);
    await dialog(page).locator('[data-blocked]').waitFor();
    await page.keyboard.press('Escape');
    assert.deepEqual(await finds(page, { followers: facts.followers }), []);
    await refused(page, 'GET', `/api/shared/${facts.share_ben}`, 404, 'share_not_found');
    await refused(pages.ana, 'GET', `/api/social/people/${facts.benPublic}`, 404, 'social_person_not_found');
    assert.equal((await api(pages.ana, 'GET', '/api/social/follows')).followers.length, 0);
    await Promise.all(heard.get(page).splice(0));   // what came before the block
    await show(page, facts.ben, 'timeline');
    await nothingOf(page, [WORDS.followers, WORDS.public, ana.name], 'ben after blocking ana');
    await account(page);
    await page.locator('[data-block-list] [data-blocked-row]', { hasText: ana.name }).waitFor();
    // The old alias endpoint cannot change a username; blocked history still hides the account identity.
    await refused(page, 'PUT', '/api/sharing/name', 409, 'share_account_username', { name: 'ben.later' });
    await show(pages.ana, facts.ana, 'shared');
    await pages.ana.locator('[data-tab="by"]').click();
    await pages.ana.locator('details:has([data-to-hidden]) summary').click();
    const hidden = pages.ana.locator('[data-to-hidden]').first();
    await hidden.waitFor();
    assert((await hidden.innerText()).trim().length > 0, 'the hidden name is said in words');
    const history = await pages.ana.locator('details:has([data-to-hidden])').innerText();
    assert(!history.includes('ben'), 'the share history must not reveal the blocked username');
    await measured(pages.ana, 'share history without a blocked name');
    await api(page, 'PUT', '/api/sharing/name', { name: 'ben' });
  });

  await step('cara blocks ana from what ana shared with her, and a guest is offered to sign in to report', async () => {
    const page = pages.cara;
    await show(page, facts.cara, 'shared');
    await page.locator(`[data-share="${facts.share_cara}"]`).click();
    // ST-188: an opened pattern keeps the rarer actions in its More menu
    if (await dialog(page).locator('[data-share-more-button]').count()) await dialog(page).locator('[data-share-more-button]').click();
    await dialog(page).locator('[data-block]').click();
    await dialog(page).locator('[data-block-dialog]').waitFor();
    await submit(page);
    await dialog(page).locator('[data-blocked]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator(`[data-share="${facts.share_cara}"]`).waitFor({ state: 'detached' });
    const ended = (await api(pages.ana, 'GET', '/api/shares')).shares.find(share => share.id === facts.share_cara);
    assert.equal(ended.ended_by, 'recipient');
    // The administrators show the post again; a guest may read it and is offered to sign in, never to report.
    await api(pages.admin, 'POST', `/api/admin/holds/${(await api(pages.admin, 'GET', '/api/admin/holds')).holds[0].id}/lift`, { reason: 'Invented: shown again' });
    await guests(pages.admin, true);
    const guest = await open(browser, null, 'narrow', `#post/${facts.public}`);
    await dialog(guest).locator(`[data-full="${facts.public}"] `).waitFor();
    await dialog(guest).locator('[data-report-sign-in]').waitFor();
    assert.equal(await dialog(guest).locator('[data-report]').count(), 0);
    await measured(guest, 'guest post with sign-in to report');
    await refused(guest, 'POST', '/api/reports', 401, null, { op_id: id(), kind: 'post', subject: facts.public, reason: 'x' });
    await guest.context().close();
    await guests(pages.admin, false);
  });

  await step('six languages, light and dark, at 320 pixels: report, block, my lists and the review', async () => {
    const page = pages.cara;
    const reviewer = pages.admin;
    await page.setViewportSize(SIZES.narrow);
    for (const [index, value] of LANGUAGES.entries()) {
      const theme = index % 2 ? 'dark' : 'light';
      await looks(page, value, theme);
      await looks(reviewer, value, theme);
      await show(page, facts.cara, 'timeline');
      await account(page);
      await measured(page, `${value} ${theme} my blocks and reports`);
      await show(page, facts.cara, 'timeline');
      await page.locator(`[data-open="${facts.public}"]`).waitFor({ state: 'detached' });   // she blocked its author
      await reviewer.setViewportSize(SIZES.narrow);
      await reviewer.reload();
      await reviewer.locator('.app-shell').waitFor();
      let releaseOpen, openStarted, openFinished;
      if (index === 0) {
        const held = new Promise(resolve => { releaseOpen = resolve; });
        openStarted = new Promise(resolve => {
          reviewer.route('**/api/admin/reports?state=open', async route => {
            const response = await route.fetch(); resolve(); await held;
            await route.fulfill({ response });
          });
        });
        openFinished = reviewer.waitForResponse(response => response.url().endsWith('/api/admin/reports?state=open'));
      }
      await reports(reviewer);
      if (openStarted) await openStarted;
      await reviewer.locator('[data-review-tab=closed]').click();
      if (releaseOpen) {
        await reviewer.locator(`[data-report-row="${facts.reportPost}"]`).waitFor();
        releaseOpen(); await (await openFinished).finished();
        await reviewer.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        await reviewer.unroute('**/api/admin/reports?state=open');
      }
      await reviewer.locator(`[data-report-row="${facts.reportPost}"]`).click();
      await dialog(reviewer).locator('[data-outcome]').waitFor();
      await measured(reviewer, `${value} ${theme} review at 320`);
      if (value === 'hu' || value === 'de') await shot(reviewer, `${value}-review-narrow`);
      await reviewer.keyboard.press('Escape');
    }
    // Ben's report and block dialogs in the longest languages.
    const reader = pages.ben;
    await reader.setViewportSize(SIZES.narrow);
    for (const value of ['hu', 'de', 'fr']) {
      await looks(reader, value, 'light');
      await show(reader, facts.ben, 'timeline');
      await reader.locator(`[data-open="${facts.public}"]`).waitFor({ state: 'detached' });
      const post = await api(pages.cara, 'POST', '/api/social/posts', { op_id: id(), audience: 'public', body: `Cara ${value}`, pictures: [] });
      await reader.reload();
      await reader.locator('.app-shell').waitFor();
      await reader.locator(`[data-open="${post.id}"]`).click();
      await dialog(reader).locator('[data-post-safety] [data-report]').click();
      await dialog(reader).locator('[data-report-dialog]').waitFor();
      await measured(reader, `${value} report dialog at 320`);
      await reader.keyboard.press('Escape');
      await reader.keyboard.press('Escape');
      await reader.locator(`[data-post="${post.id}"] [data-person]`).click();
      await dialog(reader).locator('[data-person-safety] [data-block]').click();
      await dialog(reader).locator('[data-block-dialog]').waitFor();
      await measured(reader, `${value} block dialog at 320`);
      if (value === 'hu') await shot(reader, 'hu-block-narrow');
      await reader.keyboard.press('Escape');
      await reader.keyboard.press('Escape');
    }
    for (const who of [page, reviewer, reader]) await looks(who, 'en');
  });

  await step('a second hold for the restart, and no reason reaches what others are sent', async () => {
    const report = (await api(pages.cara, 'POST', '/api/reports', { op_id: id(), kind: 'profile', subject: facts.benPublic, reason: REASONS.share })).report.id;
    const seen = await api(pages.admin, 'GET', `/api/admin/reports/${report}`);
    await api(pages.admin, 'POST', `/api/admin/reports/${report}/decision`, { report_version: seen.version, subject_version: seen.subject_version, action: 'hide', reason: 'Invented profile decision' });
    facts.reportProfile = report;
    await refused(pages.ana, 'GET', `/api/social/people/${facts.benPublic}`, 404, 'social_person_not_found');
    await nothingOf(pages.ana, [REASONS.post, REASONS.share], 'reasons of others for ana');
    await nothingOf(pages.ben, [REASONS.comment, REASONS.share], 'reasons of others for ben');
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  for (const page of Object.values(pages)) await page.context().close();
}

async function poll(check, what, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}

// ── After the container was recreated from the image ───────────────────────

async function after(browser, facts) {
  await step('blocks, reports, decisions and what is hidden are the same in the new container', async () => {
    const [reviewer, reader] = [await open(browser, admin), await open(browser, ben, 'narrow')];
    assert.deepEqual((await api(reader, 'GET', '/api/social/blocks')).blocks.map(item => item.label), [ana.name]);
    assert.deepEqual((await api(reader, 'GET', '/api/reports')).reports.map(item => item.disposition), ['actioned']);
    assert.deepEqual(await finds(reader, { public: facts.public, followers: facts.followers }), []);
    assert.deepEqual((await api(reviewer, 'GET', '/api/admin/holds')).holds.map(item => item.kind), ['profile']);
    const closed = (await api(reviewer, 'GET', '/api/admin/reports?state=closed')).reports.map(item => [item.id, item.outcome]).sort();
    assert.deepEqual(closed, [[facts.reportPost, 'hidden'], [facts.reportComment, 'dismissed'], [facts.reportProfile, 'hidden']].sort());
    await account(reader);
    await reader.locator('[data-block-list] [data-blocked-row]', { hasText: ana.name }).waitFor();
    await measured(reader, 'narrow blocks after the restart');
    for (const page of [reviewer, reader]) await page.context().close();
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
