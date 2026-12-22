// Accounts, temporary passwords, two-factor sign-in and backups in a real browser against the built container.
// Started by scripts/smoke_compose.py --suite household, which owns the disposable servers, restores the backup that this
// browser downloaded into a second, empty volume with the documented command, compares both, and starts the app on it.
// At the end the restored one takes the place of the first, and a browser that had kept newer counts offline has to notice.
// Then the same backup is restored once more, as somebody does who was not happy with the first attempt.
//   node scripts/test-household-browser.cjs <before|after|recovered|later|moved|again> <base url> <fixture.pdf> <output dir>
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, token, code } = require('./accounts.cjs');
const { chooseTools, openNotes } = require('./workbench.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const owner = { username: 'household-owner', password: 'disposable-owner-password' };
const nora = { username: 'nora', password: 'disposable-nora-password' };
const stateFile = path.join(output, 'session.json');
const factsFile = path.join(output, 'facts.json');
const steps = [];
const problems = [];
const sha = data => createHash('sha256').update(data).digest('hex');
const exactly = text => new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`);

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, { mobile = false, storageState } = {}) {
  const context = await browser.newContext({ viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 860 }, isMobile: mobile, hasTouch: mobile, storageState });
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base);
  return page;
}
const shot = async (page, name) => { await page.waitForTimeout(350); await page.screenshot({ path: path.join(output, `household-${name}.png`), animations: 'disabled' }); };
async function fits(page, label) {
  const wide = await page.evaluate(() => [document.documentElement, ...document.querySelectorAll('.project-dialog, .project-dialog-body, .settings-page, .settings-section, .login-card')]
    .filter(box => box.clientWidth && box.scrollWidth > box.clientWidth + 1).map(box => `${box.className || box.tagName} ${box.scrollWidth} > ${box.clientWidth}`));
  assert.deepEqual(wide, [], `${label}: wider than the screen`);
}
const send = async (page, method, url, data, more = {}) => page.request.fetch(base + url, { method, data, headers: await token(page.context()), ...more });
async function api(page, method, url, data, more) {
  const answer = await send(page, method, url, data, more);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function poll(check, what, seconds = 12) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 150); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
const status = async (page, url) => (await page.request.get(base + url)).status();
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const dialog = (page, title) => page.getByRole('dialog', { name: title });
const menu = (page, label) => page.locator('.desktop-nav-item:visible', { hasText: label }).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
const said = (page, text) => page.locator('.login-card', { hasText: text }).waitFor();
const submit = page => page.locator('.login-btn').click();
const refused = (page, text) => page.locator('.login-error', { hasText: text }).waitFor();
const inside = page => page.locator('.app-shell').waitFor();

async function enter(page, name, password) {
  await page.locator('#username').fill(name);
  await page.locator('#password').fill(password);
  await submit(page);
}
async function enterAgain(page, name, password) {
  await page.goto(base);
  await enter(page, name, password);
}
async function choose(page, password, again = password) {
  await page.getByLabel('New Password', { exact: true }).fill(password);
  await page.getByLabel('Confirm New Password', { exact: true }).fill(again);
  await submit(page);
}
async function settings(page, section) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main[aria-expanded]').click();
    await page.locator('.app-menu-item', { hasText: 'Settings' }).click();   // Settings always opens on its list
    await page.locator('.settings-mobile-row', { hasText: section }).click();
  } else {
    await menu(page, 'Settings').click();
    await page.locator('.settings-nav-btn', { hasText: section }).click();
  }
}
/** My Account is in sections; a phone shows its list first. */
async function accountPart(page, part) {
  const panel = page.locator(`[data-account-panel="${part}"]`);
  if (!await panel.count()) await page.locator(`[data-account-part="${part}"]`).click();
  await panel.waitFor();
}
/** Back to the list of My Account on a phone, then into a section again. */
async function throughList(page, part) {
  await page.locator('[data-account-back]').click();
  await page.locator('[data-account-part]').first().waitFor();
  assert.equal(await page.locator('[data-account-panel]').count(), 0, 'a section stays under the list');
  assert.equal(await page.evaluate(() => document.activeElement?.dataset.accountPart), part, 'focus is back on the section it came from');
  await page.locator('.btn-logout').waitFor();   // signing out is on the list itself
  await accountPart(page, 'privacy');
  await page.locator('[data-account-back]').click();
  await accountPart(page, part);
}
const account = (page, name) => page.locator('.household-list > li', { has: page.locator('strong', { hasText: exactly(name) }) });
/** Opens the dialog of one action on one account. */
async function manage(page, name, action) {
  const row = account(page, name);
  if (!await row.locator('details').evaluate(item => item.open)) await row.locator('summary').click();
  await button(row, action).click();
  return dialog(page, `${action}: ${name}`);
}
async function confirm(page, name, action) {
  const box = await manage(page, name, action);
  await button(box, action).click();
  await box.waitFor({ state: 'detached' });
}
/** The password in the dialog, which is then closed. */
async function given(page, picture) {
  const code = page.locator('.temporary-password code');
  await code.waitFor();
  const password = await code.innerText();
  assert(password.length >= 12);
  await fits(page, 'temporary password');
  if (picture) {
    // The evidence shows the place, not a password that works.
    await code.evaluate(item => { item.style.filter = 'blur(6px)'; });
    await shot(page, picture);
  }
  await page.getByRole('dialog').locator('footer button').last().click();
  await page.getByRole('dialog').waitFor({ state: 'detached' });
  return password;
}
async function reset(page, name, picture) {
  const box = await manage(page, name, 'Reset password');
  await box.getByText('The server cannot erase those copies').waitFor();
  await button(box, 'Reset password').click();
  return given(page, picture);
}
async function add(page, name, picture) {
  await button(page, 'Add User').click();
  const box = dialog(page, 'Add User');
  await box.getByLabel('Username').fill(name);
  await box.locator('footer button').last().click();
  return given(page, picture);
}

const counter = (page, key) => page.locator(`.workbench-counters [data-counter="${key}"]`);
const shows = (page, key, value) => counter(page, key).locator('.counter-value').filter({ hasText: exactly(String(value)) }).waitFor();
const press = async (page, key, times) => { for (let i = 0; i < times; i += 1) await counter(page, key).getByRole('button', { name: /add one/ }).click(); };
const saved = page => page.locator('.save-state[data-save="saved"]').waitFor();
const heading = (page, name) => page.locator('.workbench-title h1', { hasText: name });
async function openProject(page, name) {
  // Projects are in My Workshop now, as in the phone suite.
  await page.locator('.desktop-nav-item:visible, .mobile-nav-item-main:visible').nth(1).click();   // by its place: any language
  await page.locator('[data-workshop]').waitFor();
  if (page.viewportSize().width <= 600) await page.locator('[data-workshop-select]').selectOption('projects');
  else await page.locator('[data-workshop-section=projects]').click();
  await page.locator('.project-card', { hasText: name }).first().click();
  await heading(page, name).waitFor();
  // A new project opens to its pattern on a phone; its counters come when chosen (ST-156).
  if (!await page.locator('.workbench-tabs button', { hasText: 'Counters' }).isVisible()) await chooseTools(page, { counters: true });
  await page.locator('.workbench-tabs button', { hasText: 'Counters' }).click();
}

const runs = page => page.locator('.backup-section .household-list > li');
const backups = page => api(page, 'GET', '/api/admin/backups');
async function backUp(page) {
  const before = (await backups(page)).runs.length;
  await button(page, 'Back up now').click();
  await poll(async () => { const now = await backups(page); return !now.running && now.runs.length > before; }, 'the backup is finished', 60);
  await page.locator('.backup-now', { hasText: 'Last good backup' }).waitFor();
  await button(page, 'Back up now').waitFor();
}

// ── The first installation ─────────────────────────────────────────────────

async function before(browser) {
  const admin = await open(browser);
  const ids = {};
  const facts = { ids };

  await step('setup says what a password needs, and takes a good one', async () => {
    const fields = admin.locator('.login-page input[type=password]');
    await setUp(admin, { ...owner, password: 'elevenchars' });
    await submit(admin);
    await refused(admin, 'at least 12 characters');
    await setUp(admin, { ...owner, password: '🧶'.repeat(19) });   // 19 characters, but 76 bytes
    await submit(admin);
    await refused(admin, 'at most 72');
    await fields.nth(0).fill(owner.password);
    await submit(admin);
    await refused(admin, /match/);
    await fits(admin, 'setup');
    await shot(admin, 'desktop-01-setup');
    await setUp(admin, owner);
    await submit(admin);
    await inside(admin);
  });

  await step('the administrator adds a pattern and a lot with a photo, and gives the place its own name', async () => {
    ids.pattern = (await api(admin, 'POST', '/api/recipes', undefined, { multipart: {
      title: 'Household square', files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } })).id;
    const picture = async (width, height) => ({ name: 'photo.png', mimeType: 'image/png', buffer: await admin.screenshot({ type: 'png', clip: { x: 0, y: 0, width, height } }) });
    const kept = await api(admin, 'POST', '/api/inventory/pictures', undefined, { multipart: { file: await picture(400, 300) } });
    facts.lot = { operation_id: 'household-lot-0001', type: 'yarn', unit: 'skein', name: 'Sea Cotton', brand: 'Harbour', colour: 'Blue', dye_lot: 'A17', quantity: '7', picture: kept.picture };
    ids.lot = (await api(admin, 'POST', '/api/inventory', facts.lot)).id;
    await api(admin, 'POST', '/api/admin/branding/icon', undefined, { multipart: { icon: await picture(256, 256) } });
    await api(admin, 'PUT', '/api/admin/branding', { title: 'Our wool room' });
  });

  let password;
  await step('add a person: the temporary password is shown once', async () => {
    await settings(admin, 'User Management');
    await account(admin, owner.username).getByText('You', { exact: true }).waitFor();
    password = await add(admin, 'nora', 'desktop-02-temporary-password');
    await account(admin, 'nora').getByText('Temporary password').waitFor();
    assert(!(await admin.locator('body').innerText()).includes(password), 'it cannot be looked up again');
    assert(!JSON.stringify(await api(admin, 'GET', '/api/admin/users')).includes(password));
  });

  const phone = await open(browser, { mobile: true });
  await step('the sign-in page is honest about a forgotten password', async () => {
    await button(phone, 'Forgot your password?').click();
    await said(phone, 'Ask your server administrator');
    assert.equal(await phone.locator('.login-card input').count(), 0, 'nothing here promises a mail');
    await fits(phone, 'forgotten password');
    await shot(phone, 'phone-01-forgotten');
    await button(phone, 'Back to sign in').click();
    await enter(phone, 'nora', 'not-the-password');
    await refused(phone, 'username or password is not right');
  });

  await step('a temporary password opens only the page to choose another', async () => {
    await enter(phone, 'nora', password);
    await said(phone, 'Choose a new password');
    assert.equal(await phone.locator('#temporary-password').count(), 0, 'it was just typed');
    for (const url of ['/api/projects', '/api/recipes', `/api/recipes/${ids.pattern}/pdf`, '/api/inventory', '/api/admin/users']) {
      const answer = await phone.request.get(base + url);
      assert.deepEqual([answer.status(), (await answer.json()).detail.code], [403, 'password_change_required'], url);
    }
    await phone.reload();
    await said(phone, 'Choose a new password');   // the server session remembers, not the page
    await phone.locator('#temporary-password').fill(password);
    await choose(phone, password);
    await refused(phone, 'different from the one you have now');
    await choose(phone, nora.password, 'something-else-entirely');
    await refused(phone, /match/);
    await fits(phone, 'new password');
    await shot(phone, 'phone-02-choose-password');
    await choose(phone, nora.password);
    await inside(phone);
    await settings(phone, 'My Account');
    for (const section of ['Backups', 'User Management']) assert.equal(await phone.locator('.settings-mobile-row, .settings-nav-btn', { hasText: section }).count(), 0, section);
  });

  await step('her project counts and holds stock, and stays hers', async () => {
    // The same file, the same photo and even the same request as the administrator's. They are hers all the same.
    const theirs = { ...ids };
    ids.pattern = (await api(phone, 'POST', '/api/recipes', undefined, { multipart: {
      title: 'Household square', files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } })).id;
    const photo = await admin.request.get(`${base}/api/inventory/pictures/${facts.lot.picture}`);
    assert.equal(await status(phone, `/api/inventory/pictures/${facts.lot.picture}`), 404, 'until she sends it, too');
    const kept = await api(phone, 'POST', '/api/inventory/pictures', undefined, { multipart: { file: { name: 'photo.png', mimeType: photo.headers()['content-type'], buffer: await photo.body() } } });
    facts.lot = { ...facts.lot, picture: kept.picture };
    ids.lot = (await api(phone, 'POST', '/api/inventory', facts.lot)).id;
    assert(ids.pattern !== theirs.pattern && ids.lot !== theirs.lot);
    for (const url of [`/api/recipes/${theirs.pattern}`, `/api/inventory/${theirs.lot}`]) assert.equal(await status(phone, url), 404, url);
    ids.project = (await api(phone, 'POST', '/api/projects', { recipe_id: ids.pattern, name: 'Nora shawl', status: 'active', creation_key: 'household-creation' })).id;
    await api(phone, 'PUT', `/api/projects/${ids.project}/materials/${ids.lot}`, { operation_id: 'household-hold-0001', quantity: '3', expected: '0' });
    await phone.goto(base);
    await openProject(phone, 'Nora shawl');
    await press(phone, 'row', 4);
    await saved(phone);
    await (await openNotes(phone)).locator('textarea').fill('Only for Nora: size up the hook');
    await phone.locator('.workbench-tabs button', { hasText: 'Counters' }).click();   // where the place is written
    await phone.locator('.workbench-section input').fill('Shawl edge');
    await phone.waitForTimeout(1_200);
    await saved(phone);
    await phone.locator('.workbench-tabs button', { hasText: 'Counters' }).click();
    for (const url of [`/api/projects/${ids.project}`, `/api/projects/${ids.project}/materials`, `/api/recipes/${ids.pattern}`, `/api/inventory/${ids.lot}`]) assert.equal(await status(admin, url), 404, `an administrator cannot read ${url}`);
  });

  const tablet = await open(browser);
  await step('a reset ends every sign-in, and work that was not sent waits for its owner', async () => {
    await enter(tablet, 'nora', nora.password);
    await inside(tablet);
    password = await reset(admin, 'nora', 'desktop-03-reset');
    assert.equal(await status(tablet, '/api/auth/me'), 401, 'the other device');
    await press(phone, 'row', 2);
    await phone.locator('.save-state[data-save="problem"]').waitFor();
    await phone.locator('.notice-bar p', { hasText: 'Your sign-in has ended' }).getByRole('button', { name: 'Sign in again' }).click();
    await enter(phone, 'nora', nora.password);
    await refused(phone, 'username or password is not right');   // the old one is gone for good
    await enter(phone, 'nora', password);
    await said(phone, 'Choose a new password');
    await fits(phone, 'new password over open work');
    await shot(phone, 'phone-03-choose-over-open-work');
    await phone.waitForTimeout(1_500);
    assert.equal(await status(phone, `/api/projects/${ids.project}`), 403, 'nothing can be sent before the password is replaced');
    nora.password = 'disposable-nora-password-2';
    await choose(phone, nora.password);
    await heading(phone, 'Nora shawl').waitFor();   // the same project, still open
    await shows(phone, 'row', 6);
    await saved(phone);
    const row = async () => (await api(phone, 'GET', `/api/projects/${ids.project}`)).counters.items.find(item => item.key === 'row').value;
    await poll(async () => await row() === 6, 'both clicks arrive once');
  });

  await step('a person changes their own password and stays signed in here only', async () => {
    await enterAgain(tablet, 'nora', nora.password);
    await inside(tablet);
    await settings(phone, 'My Account');
    assert.deepEqual(await phone.locator('[data-account-part]').evaluateAll(rows => rows.map(row => row.dataset.accountPart)), ['profile', 'security', 'privacy', 'import', 'usage']);
    await fits(phone, 'account list');
    await shot(phone, 'phone-04-account-list');
    await accountPart(phone, 'security');
    assert.equal(await phone.locator('[data-social-profile], [data-import-ai-settings], [data-ai-usage]').count(), 0, 'only the chosen section is on the page');
    await phone.locator('#current-password').fill(nora.password);
    nora.password = 'disposable-nora-password-3';
    await phone.getByLabel('New Password', { exact: true }).fill(nora.password);
    await phone.getByLabel('Confirm New Password', { exact: true }).fill(nora.password);
    await throughList(phone, 'security');   // what was typed is still there
    assert.equal(await phone.getByLabel('Confirm New Password', { exact: true }).inputValue(), nora.password);
    await fits(phone, 'account');
    await shot(phone, 'phone-04-account');
    await phone.locator('.settings-section .btn-primary').first().click();
    await phone.locator('.status-success').waitFor();
    assert.equal(await status(phone, '/api/auth/me'), 200);
    assert.equal(await status(tablet, '/api/auth/me'), 401);
  });

  // Until now My Account was one long page in every test; this is its only check on a wide screen and a tablet.
  await step('My Account on a desktop and a tablet: a short list of sections, and only the chosen one on the page', async () => {
    await settings(admin, 'My Account');
    // Wide: the sections are listed under My Account in the list of settings, and the first one is open.
    await admin.locator('[data-account-sections=wide] [data-account-panel=profile] [data-social-profile]').waitFor();
    assert.deepEqual(await admin.locator('.settings-nav [data-account-part]').evaluateAll(rows => rows.map(row => row.dataset.accountPart)), ['profile', 'security', 'privacy', 'import', 'usage']);
    assert.equal(await admin.locator('[data-account-sections=wide] .account-top .btn-logout').isVisible(), true, 'signing out stays in sight');
    await accountPart(admin, 'import');
    assert.equal(await admin.locator('.settings-nav [data-account-part=import]').getAttribute('aria-current'), 'true');
    await admin.locator('[data-ai-settings-scope=personal]').waitFor();
    assert.equal(await admin.locator('[data-account-panel] [data-social-profile], [data-account-panel] [data-ai-usage], [data-account-panel] [data-allow-personal-ai]').count(), 0, 'one section at a time, and no operator control in My Account');
    assert.equal(await admin.locator('[data-account-panel]').getByRole('button', { name: 'Add shared connection', exact: true }).count(), 0);
    await accountPart(admin, 'usage');
    await admin.locator('[data-account-panel=usage] [data-ai-usage]').waitFor();
    await fits(admin, 'account, desktop');
    await shot(admin, 'desktop-account-usage');
    await admin.setViewportSize({ width: 820, height: 1180 });   // a tablet: the same list, and the same section stays open
    await admin.locator('[data-account-sections=wide] [data-account-panel=usage]').waitFor();
    await fits(admin, 'account, tablet');
    await shot(admin, 'tablet-account-usage');
    await admin.setViewportSize({ width: 1280, height: 860 });
  });

  await step('a second factor, and an administrator who helps after the phone is lost', async () => {
    await phone.locator('.totp-actions button').click();
    const secret = (await phone.locator('.totp-secret').innerText()).trim();
    await throughList(phone, 'security');   // a setup half done is not lost
    assert.equal((await phone.locator('.totp-secret').innerText()).trim(), secret);
    await phone.locator('.totp-verify-input').fill(code(secret));
    await phone.locator('.totp-setup-card .btn-primary').click();
    await phone.locator('.totp-setup-card').waitFor({ state: 'detached' });
    await enterAgain(tablet, 'nora', nora.password);
    await tablet.locator('#totp').fill('000000');
    await submit(tablet);
    await refused(tablet, 'code is not right');
    await shot(tablet, 'desktop-04-second-factor');
    await tablet.locator('#totp').fill(code(secret, 1));   // the one for setting it up was used
    await submit(tablet);
    await inside(tablet);
    await admin.reload();
    await settings(admin, 'User Management');
    await account(admin, 'nora').getByText('Two-factor', { exact: true }).waitFor();
    await confirm(admin, 'nora', 'Reset two-factor sign-in');
    assert.equal(await status(tablet, '/api/auth/me'), 401);
    await enterAgain(tablet, 'nora', nora.password);
    await inside(tablet);
  });

  await step('turn an account off and on; delete only one without history', async () => {
    await confirm(admin, 'nora', 'Turn off account');
    await account(admin, 'nora').getByText('Turned off', { exact: true }).waitFor();
    assert.equal(await status(tablet, '/api/auth/me'), 401);
    await enterAgain(tablet, 'nora', nora.password);
    await refused(tablet, 'account is turned off');
    const box = await manage(admin, 'nora', 'Delete account');
    await button(box, 'Delete account').click();
    await box.getByText('has patterns of its own, projects, notes or stock history').waitFor();
    await fits(admin, 'delete');
    await shot(admin, 'desktop-05-delete-refused');
    await button(box, 'Cancel').click();
    await confirm(admin, 'nora', 'Turn on account');
    await add(admin, 'finn');
    await confirm(admin, 'finn', 'Turn off account');
    await confirm(admin, 'finn', 'Delete account');
    await account(admin, 'finn').waitFor({ state: 'detached' });
  });

  await step('roles: an administrator cannot lock themselves out', async () => {
    const own = account(admin, owner.username);
    await own.locator('summary').click();
    assert.deepEqual(await own.locator('.household-actions button').allInnerTexts(), ['View as user', 'Email address']);   // View as user came with the read-only preview
    const { id } = await api(admin, 'GET', '/api/auth/me');
    for (const change of [{ is_admin: false }, { active: false }]) assert.equal((await send(admin, 'PUT', `/api/admin/users/${id}`, change)).status(), 409);
    await confirm(admin, 'nora', 'Make administrator');
    await confirm(admin, 'nora', 'Make member');
    await fits(admin, 'users');
    await shot(admin, 'desktop-06-users');
  });

  await step('a first backup by hand, and its preview', async () => {
    await settings(admin, 'Backups');
    await admin.getByText('Your first complete backup will appear here.').waitFor();
    await backUp(admin);
    const row = runs(admin).first();
    await row.getByText('Good', { exact: true }).waitFor();
    await button(row, 'Check').click();
    await row.getByText('This backup is complete and can be restored.').waitFor();
    const seen = Object.fromEntries(await row.locator('dl > div').evaluateAll(items => items.map(item => [item.children[0].textContent, item.children[1].textContent])));
    assert.deepEqual([seen.Accounts, seen.Administrators, seen.Patterns, seen.Projects, seen['Stock items']], ['2', '1', '2', '1', '2'], JSON.stringify(seen));
    facts.preview = seen;
    await fits(admin, 'backups');
    await shot(admin, 'desktop-07-backups');
    await admin.locator('.backup-section summary', { hasText: 'What is in a backup' }).click();
    const last = admin.getByText('Offline copies and unsent changes in browsers');
    await last.scrollIntoViewIfNeeded();
    await shot(admin, 'desktop-08-contents');
  });

  await step('a schedule starts right away, on its own', async () => {
    const form = admin.locator('.backup-settings form');
    await form.locator('input').fill('0');
    assert(await button(form, 'Save changes').isDisabled());
    await form.locator('input').fill('14');
    await button(form, 'Save changes').click();
    await admin.locator('.backup-section .status-success').waitFor();
    await admin.getByLabel('Make a backup').selectOption('daily');
    await poll(async () => (await backups(admin)).runs.some(run => run.kind === 'scheduled' && run.status === 'succeeded'), 'the scheduled backup', 75);
    await poll(async () => new Date((await backups(admin)).next_at) > Date.now() + 23 * 3_600_000, 'the next one is tomorrow');
    const now = await backups(admin);
    assert.deepEqual([now.schedule, now.keep_days, now.runs.length], ['daily', 14, 2]);
  });

  await step('one more count, then the backup that is taken away', async () => {
    await enterAgain(phone, 'nora', nora.password);   // the second factor, then the switched-off account ended this one too
    await inside(phone);
    await openProject(phone, 'Nora shawl');
    await shows(phone, 'row', 6);
    await press(phone, 'row', 1);
    await saved(phone);
    await phone.context().storageState({ path: stateFile });
    await admin.reload();
    await settings(admin, 'Backups');
    await backUp(admin);
    const [file] = await Promise.all([admin.waitForEvent('download'), runs(admin).first().getByRole('link', { name: 'Download' }).click()]);
    assert.match(file.suggestedFilename(), /^stitch-studio-\d{8}T\d{6}Z-[0-9a-f]{8}\.zip$/);
    const target = path.join(output, 'household-backup.zip');
    await file.saveAs(target);
    const data = fs.readFileSync(target);
    facts.backup = { size: data.length, sha256: sha(data) };
    assert.equal(facts.backup.sha256, (await backups(admin)).runs[0].sha256);
    const broken = Buffer.from(data);
    broken[Math.floor(broken.length / 2)] ^= 1;
    fs.writeFileSync(path.join(output, 'damaged-backup.zip'), broken);
  });

  await step('check files from outside on a phone: a good one, a damaged one, something else', async () => {
    const small = await open(browser, { mobile: true, storageState: await admin.context().storageState() });
    await settings(small, 'Backups');
    await runs(small).first().waitFor();
    await fits(small, 'backups on a phone');
    await shot(small, 'phone-05-backups');
    const upload = (name, buffer) => small.locator('.backup-section input[type=file]').setInputFiles({ name, mimeType: 'application/zip', buffer });
    await upload('good.zip', fs.readFileSync(path.join(output, 'household-backup.zip')));
    await small.getByText('This backup is complete and can be restored.').waitFor();
    await small.locator('.backup-preview').scrollIntoViewIfNeeded();
    await fits(small, 'preview on a phone');
    await shot(small, 'phone-06-preview');
    const alert = small.locator('.backup-section .project-error');
    await upload('damaged.zip', fs.readFileSync(path.join(output, 'damaged-backup.zip')));
    await alert.filter({ hasText: 'This backup is damaged' }).waitFor();
    await alert.scrollIntoViewIfNeeded();
    await shot(small, 'phone-07-damaged');
    await upload('holiday.zip', Buffer.from('not a zip'));
    await alert.filter({ hasText: 'not a complete Stitch Studio backup' }).waitFor();
    await settings(small, 'User Management');
    await account(small, 'nora').waitFor();
    await fits(small, 'users on a phone');
    await shot(small, 'phone-08-users');
    assert.equal((await backups(admin)).runs.length, 3, 'a file that was only checked is not kept');
  });

  await step('the new screens fit a phone in every language, and no text is missing', async () => {
    const small = await open(browser, { mobile: true, storageState: await admin.context().storageState() });
    for (const language of ['no', 'de', 'fr', 'es', 'hu', 'en']) {
      await api(small, 'PUT', '/api/auth/settings', { language });
      for (const [name, icon] of [['account', 'lock'], ['about', 'info'], ['users', 'users'], ['backups', 'hard-drive-download']]) {
        await small.goto(base);
        await small.locator('.mobile-nav-item-main[aria-expanded]').click();
        await small.locator('.app-menu-item').last().click();
        if (await small.locator('.settings-page--section-open').count()) await small.locator('.settings-back').click();
        await small.locator('.settings-mobile-row', { has: small.locator(`.lucide-${icon}`) }).click();
        if (name === 'account') { await fits(small, `account list in ${language}`); await accountPart(small, 'security'); }
        await small.locator({ account: '#current-password', about: '[data-about=server]', users: '.household-list > li', backups: '.backup-now' }[name]).first().waitFor();
        await small.evaluate(() => document.querySelectorAll('.settings-section details').forEach(item => { item.open = true; }));
        await fits(small, `${name} in ${language}`);
        const raw = (await small.locator('.settings-section').innerText()).match(/\b(?:household|backup|about|user|temporary|password)[A-Z_]\w+/g);
        assert.equal(raw, null, `${name} in ${language}`);
        if (language === 'de') await shot(small, `phone-10-german-${name}`);
      }
    }
    await small.context().close();
  });

  facts.original = sha(await (await phone.request.get(`${base}/api/recipes/${ids.pattern}/pdf`)).body());
  assert.equal(facts.original, sha(fs.readFileSync(fixture)));
  facts.password = nora.password;
  facts.ownerState = await admin.context().storageState();
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  return { preview: facts.preview, backup: facts.backup };
}

// ── The restored installation, on a new volume ─────────────────────────────

async function after(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const { ids } = facts;
  // The same address as before except for the port, so cookies from the old installation really arrive.
  const onlyCookies = state => ({ cookies: state.cookies, origins: [] });
  let page;
  await step('nobody is signed in any more', async () => {
    for (const state of [JSON.parse(fs.readFileSync(stateFile, 'utf8')), facts.ownerState]) {
      assert(state.cookies.some(item => item.name === 'knitting_session'));
      const old = await open(browser, { storageState: onlyCookies(state) });
      assert.equal(await status(old, '/api/projects'), 401, 'a session from before the backup');
      await old.context().close();
    }
    page = await open(browser, { mobile: true });
    await said(page, 'Sign in to your library');
  });
  await step('she signs in and goes on where she was', async () => {
    await enter(page, 'nora', facts.password);
    await inside(page);
    await openProject(page, 'Nora shawl');
    await shows(page, 'row', 7);
    await shot(page, 'phone-09-restored-project');
    const project = await api(page, 'GET', `/api/projects/${ids.project}`);
    assert(JSON.stringify(project).includes('Only for Nora: size up the hook'));
    const asset = project.revision.sources.find(item => item.source === 'pdf').original.id;
    for (const url of [`/api/projects/${ids.project}/assets/${asset}`, `/api/recipes/${ids.pattern}/pdf`]) {
      assert.equal(sha(await (await page.request.get(base + url)).body()), facts.original, url);
    }
    await press(page, 'row', 1);
    await saved(page);
    await shows(page, 'row', 8);
  });
  await step('stock has its balance, its photo and its memory of what was already done', async () => {
    const lot = async () => { const item = await api(page, 'GET', `/api/inventory/${ids.lot}`); return [item.on_hand, item.reserved, item.available]; };
    assert.deepEqual(await lot(), ['7', '3', '4']);
    assert.equal(await status(page, `/api/inventory/pictures/${facts.lot.picture}`), 200);
    const admin = await open(browser);
    await enter(admin, owner.username, owner.password);
    await inside(admin);
    assert.equal((await api(page, 'POST', '/api/inventory', facts.lot)).id, ids.lot, 'the same addition again');
    assert.deepEqual(await lot(), ['7', '3', '4'], 'is not counted twice');
    assert.equal(await status(admin, `/api/projects/${ids.project}`), 404, 'and her project is still private');
    await settings(admin, 'Backups');
    await admin.getByText('Your first complete backup will appear here.').waitFor();   // the other ones are in the old installation
    const now = await backups(admin);
    assert.deepEqual([now.schedule, now.keep_days], ['daily', 14]);
    await shot(admin, 'desktop-09-restored-backups');
    await admin.context().storageState({ path: stateFile });
  });
  return { project: 'row 7 as in the backup, then 8', lot: 'on hand 7, reserved 3, available 4' };
}

/** After `reset-password` on the server: the way back for the only administrator. */
async function recovered(browser) {
  await step('the recovery command ended the old sign-in, and the new password works', async () => {
    const old = await open(browser, { storageState: stateFile });
    assert.equal(await status(old, '/api/auth/me'), 401);
    await enter(old, owner.username, owner.password);
    await refused(old, 'username or password is not right');
    await enter(old, owner.username, 'recovered-owner-password');
    await inside(old);   // chosen on the server, so it is not a temporary one
  });
  return {};
}

// ── The old address, before and after the restored installation moves there ─

const row = async page => (await api(page, 'GET', `/api/projects/${JSON.parse(fs.readFileSync(factsFile, 'utf8')).ids.project}`)).counters.items.find(item => item.key === 'row').value;

const notes = page => page.locator('.notes-panel textarea');
const place = page => page.locator('.workbench-section input');
// On a phone the notes open over the pattern from their own button; the place is written beside the counters (ST-156).
const tab = async (page, name) => { if (name === 'Notes') await openNotes(page); else await page.locator('.workbench-tabs button', { hasText: name }).click(); };
const theirs = 'Only for Nora: size up the hook';
async function keepHere(page) {
  await page.locator('.workbench-more').click();
  await page.locator('.offline-control').click();
  await dialog(page, 'Keep offline').getByRole('button', { name: 'Keep offline', exact: true }).click();
  await page.locator('.offline-control[data-keep="ready"]').waitFor({ state: 'attached' });   // the menu has closed again
  await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).last().click();
}
const keptCopies = page => page.evaluate(() => new Promise((resolve, reject) => {
  const request = indexedDB.open('stitch-studio');
  request.onerror = () => reject(request.error);
  request.onsuccess = () => {
    const all = request.result.transaction('kept').objectStore('kept').getAll();
    all.onsuccess = () => { request.result.close(); resolve(all.result.map(({ project, state, detail }) => ({
      project, state, row: detail?.counters.items.find(item => item.key === 'row').value, notes: detail?.notes.body, revision: detail?.counters.revision }))); };
  };
}));

/** Saves more than the backup has, so that this browser knows higher numbers, and then works on without a connection. */
async function goOn(page, context, row) {
  await tab(page, 'Counters');
  await press(page, 'row', 5);
  await press(page, 'repeat', 1);
  await shows(page, 'row', row + 5);
  await tab(page, 'Notes');
  for (const text of ['after the backup 1', 'after the backup 2', 'after the backup 3']) { await notes(page).fill(text); await notes(page).blur(); await saved(page); }
  await tab(page, 'Counters');
  for (const text of ['Cuff 1', 'Cuff 2']) { await place(page).fill(text); await place(page).blur(); await saved(page); }
  const { ids } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const ahead = await api(page, 'GET', `/api/projects/${ids.project}`);
  assert.deepEqual([ahead.notes.body, ahead.position.section], ['after the backup 3', 'Cuff 2']);
  await poll(async () => (await keptCopies(page)).some(copy => copy.project === ids.project && copy.row === row + 5 && copy.notes === 'after the backup 3'), 'the kept copy follows');
  await context.setOffline(true);
  await tab(page, 'Counters');
  await press(page, 'row', 1);
  await counter(page, 'repeat').getByRole('button', { name: /undo/i }).click();   // of a click that the backup does not have
  await shows(page, 'row', row + 6);
  await tab(page, 'Notes');
  await notes(page).fill('written on the train');
  await tab(page, 'Counters');
  await place(page).fill('Train sleeve');
  await page.locator('.save-state[data-save="device"]').waitFor();
  return { row: ahead.counters.revision, notes: ahead.notes.revision, place: ahead.position.revision, version: ahead.version };
}

async function later(context) {
  const { password } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  let numbers;
  await step('after the backup she goes on at the old address, with the project kept offline', async () => {
    const page = context.pages()[0];
    await page.goto(base);
    await enter(page, 'nora', password);
    await inside(page);
    await openProject(page, 'Nora shawl');
    await keepHere(page);
    numbers = await goOn(page, context, 7);
  });
  return { row: '12 saved, 1 waiting on the device', numbers };
}

/** The address has a restored library now. `row`: what that one says. */
async function arrive(context, row, picture) {
  const { password, ids } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const page = context.pages()[0];
  await page.goto(base);
  await said(page, 'Changes that were not sent are still on this device');
  await enter(page, 'nora', password);
  await inside(page);
  const before = await api(page, 'GET', `/api/projects/${ids.project}`);
  await openProject(page, 'Nora shawl');
  await tab(page, 'Counters');
  await shows(page, 'row', row + 1);   // what the restored library has, and the one that waited
  await page.locator('.refused-counts li').first().waitFor();
  assert.equal(await page.locator('.refused-counts li').count(), 1, 'the undo of a click that is gone');
  await page.locator('.workbench-messages .project-question', { hasText: 'Shawl edge' }).waitFor();
  await tab(page, 'Notes');
  await page.locator('.notes-panel .project-question', { hasText: theirs }).waitFor();
  assert.equal(await notes(page).inputValue(), 'written on the train');
  await fits(page, 'questions after a restore');
  await shot(page, picture);
  const asked = await api(page, 'GET', `/api/projects/${ids.project}`);
  assert.deepEqual([asked.notes, asked.position, asked.counters.items.find(item => item.key === 'row').value], [before.notes, before.position, row + 1], 'nothing is saved before she decides');
  await page.getByRole('button', { name: 'Keep both' }).click();
  await page.getByRole('button', { name: 'Stay here' }).click();
  await page.locator('.refused-counts button').last().click();
  await saved(page);
  const now = await api(page, 'GET', `/api/projects/${ids.project}`);
  assert.deepEqual([now.notes.body, now.position.section], [`${theirs}\n\nwritten on the train`, 'Train sleeve']);
  await poll(async () => (await keptCopies(page)).some(copy => copy.project === ids.project && copy.state === 'ready' && copy.row === row + 1 && copy.notes === now.notes.body), 'the kept copy is the restored project');
  await context.setOffline(true);
  await page.reload();
  await heading(page, 'Nora shawl').waitFor();
  await tab(page, 'Counters');
  await shows(page, 'row', row + 1);   // not what this browser had kept from after the backup
  await tab(page, 'Notes');
  assert.equal(await notes(page).inputValue(), now.notes.body);
  await context.setOffline(false);
  await page.reload();
  await heading(page, 'Nora shawl').waitFor();
  await saved(page);
  return { page, numbers: { row: before.counters.revision, notes: before.notes.revision, place: before.position.revision, version: before.version } };
}

async function moved(context) {
  const result = {};
  await step('the restored records are shown, and only what was never sent is added or asked about', async () => {
    const { page, numbers } = await arrive(context, 8, 'phone-11-after-moving');
    result.restored = numbers;
    const { ids } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
    const extra = await api(page, 'POST', '/api/projects', { recipe_id: ids.pattern, name: 'After the backup', creation_key: 'after-the-backup-1' });
    await openProject(page, 'After the backup');
    await keepHere(page);
    assert.deepEqual((await keptCopies(page)).map(copy => copy.project).sort(), [ids.project, extra.id].sort());
    await openProject(page, 'Nora shawl');
    result.numbers = await goOn(page, context, 9);
  });
  return result;
}

async function again(context) {
  const result = {};
  await step('the same backup once more: the same again, and a project that it does not have is no longer kept', async () => {
    const { page, numbers } = await arrive(context, 7, 'phone-12-after-a-second-restore');
    result.restored = numbers;
    const { ids } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
    await poll(async () => (await keptCopies(page)).map(copy => copy.project).join() === ids.project, 'only the project that exists is kept');
  });
  return result;
}

(async () => {
  // The same browser on the same device in these phases, with everything it keeps.
  const browser = ['later', 'moved', 'again'].includes(phase)
    ? await chromium.launchPersistentContext(path.join(output, 'profile'), { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }) : await chromium.launch();
  if (browser.pages) for (const page of browser.pages()) { page.setDefaultTimeout(12_000); page.on('pageerror', error => problems.push(error.message)); }
  try {
    const result = await { before, after, recovered, later, moved, again }[phase](browser);
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ ...result, steps }));
  } catch (error) {
    for (const [index, page] of (browser.pages ? [browser] : browser.contexts()).flatMap(context => context.pages()).entries()) {
      await page.screenshot({ path: path.join(output, `FAILED-${phase}-${index}.png`) }).catch(() => undefined);
    }
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
