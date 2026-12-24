// Outgoing mail, accounts that begin with a mailbox, one's own address and forgotten passwords, in real browsers against
// the built container and a mail server next to it (app/backend/tests/smtp_fixture.py), which delivers nothing. Started by
// scripts/smoke_compose.py --suite mail, which owns the disposable servers. "after" runs in a container that was made anew,
// "managed" in one whose environment names the mail server, and "restored" in another library made from a backup of this one.
//   node scripts/test-mail-browser.cjs <before|after|managed|restored> <base url> <fixture.pdf> <output dir> <container>
// MAIL_STEPS=text runs only the steps of "before" whose name has that text, after the first two.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token, code } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { place } = require('./places.cjs');

const [phase, target, fixture, output, container] = process.argv.slice(2);
const proxy = startProxy(target);
let base = '';
let browser;
const owner = { username: 'mail-owner', password: 'disposable-owner-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const person = name => ({ username: name, password: `disposable-${name}-password` });
const address = name => `${name}@example.com`;
/** What the mail server of the tests accepts, see smtp_fixture.py. */
const MAIL = { mail_host: 'mail.test', mail_port: '2525', mail_security: 'starttls', mail_username: 'stitch', mail_password: 'an-invented-mail-password', mail_from: 'Stitch Studio <stitch@example.com>' };
const factsFile = path.join(output, 'facts.json');
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const LANGUAGES = ['en', 'nb', 'de', 'fr', 'es', 'hu'];
const steps = [];
const problems = [];
/** Codes out of messages. They may be in no address, no log, no database and not on the device. */
const secrets = [];
const database = (statement, ...values) => query(container, statement, ...values);

async function step(name, work) {
  if (process.env.MAIL_STEPS && phase === 'before' && steps.length > 1 && !name.includes(process.env.MAIL_STEPS)) return;
  const started = Date.now();
  try { await work(); } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(item => item.pages()).entries()) await page.screenshot({ path: path.join(output, `failed-${index}.png`) }).catch(() => undefined);
    throw new Error(`${name}: ${error.message}`, { cause: error });
  }
  steps.push({ name, ms: Date.now() - started });
}

// ── The mail server ────────────────────────────────────────────────────────

const CONTROL = 'import sys,urllib.request as u\nprint(u.urlopen(u.Request("http://127.0.0.1:8025/",method=sys.argv[1],data=sys.argv[2].encode() if sys.argv[1]=="POST" else None)).read().decode())';
const control = (method, body = {}) => JSON.parse(execFileSync('docker', ['exec', container.replace(/-app-1$/, '-mail-1'), 'python', '-c', CONTROL, method, JSON.stringify(body)], { encoding: 'utf8' }));
const post = () => control('GET');
const behave = (mode = 'accept', certificate = 'right') => control('POST', { mode, certificate });
/** What arrives because of `work`. */
async function mail(work) {
  const before = post().messages.length;
  await work();
  let messages;
  await poll(() => { ({ messages } = post()); return messages.length > before; }, 'a message', 20);
  return messages[before];
}
/** Nothing arrives because of `work`, also not a moment later. */
async function noMail(work) {
  const before = post().messages.length;
  await work();
  await new Promise(resolve => { setTimeout(resolve, 1200); });
  assert.equal(post().messages.length, before, 'a message that should not have been sent');
}
/** The part of the link after the address of the server. */
function linkIn(message) {
  const found = /(\S+?)(\/#mail_link=((?:join|address|reset|welcome)\.([\w-]{43})))(?=\s)/.exec(message.text);
  assert(found, `no link in: ${message.subject}`);
  assert.equal(found[1], base, 'it leads to the address that an administrator entered');
  secrets.push(found[4]);
  return found[2];
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(who, { size = 'desktop', at = '', locale = 'en-GB' } = {}) {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce', locale });
  return tab(context, who, at);
}
async function tab(context, who, at = '') {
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
const refused = (page, text) => page.locator('.login-error', { hasText: text }).waitFor();
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `mail-${name}.png`), animations: 'disabled' }); };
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
async function measured(page, label, phone = page.viewportSize().width < 700) {
  await page.waitForTimeout(200);
  await page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
  const lines = Object.entries(await page.evaluate(measure, { phone })).filter(([kind]) => kind !== 'onPicture').flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
}
/** `icon`: its words depend on the language. */
async function settings(page, icon) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    // ST-173: Settings chosen again closes an open section after it has drawn; look only once it has settled,
    // or Back (by then the page's way to the Library) is pressed.
    await page.locator('.app-menu').waitFor({ state: 'hidden' });
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator(`.settings-mobile-row:has(svg.lucide-${icon})`).click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator(`.settings-nav-btn:has(svg.lucide-${icon})`).click();
  }
}
const section = page => page.locator('.mail-section');
const mailSettings = async page => { await settings(page, 'mail'); await section(page).locator('[data-mail-state]').waitFor(); };
/** The email address is in the Sign-in and security section of My Account. */
const account = async page => {
  await settings(page, 'lock');
  if (!await page.locator('[data-account-panel=security]').count()) await page.locator('[data-account-part=security]').click();
  await page.locator('[data-own-address] .settings-row-sub + *').waitFor();
};
const own = page => page.locator('[data-own-address]');
async function change(page, what) {
  const { revision } = await api(page, 'GET', '/api/admin/mail');
  return api(page, 'PUT', '/api/admin/mail', { revision, ...what });
}
async function mode(page, registration_mode) {
  const { effective: _, ...policy } = await api(page, 'GET', '/api/admin/access');
  await api(page, 'PUT', '/api/admin/access', { ...policy, registration_mode });
}
async function choose(page, password, again = password) {
  await page.getByLabel('New Password', { exact: true }).fill(password);
  await page.getByLabel('Confirm New Password', { exact: true }).fill(again);
}
/** Types an address into the page for a new account, or for a forgotten password. */
async function enter(page, where, to) {
  await (where === 'enroll' ? page.locator('[data-enroll]') : button(page, 'Forgot your password?')).click();
  await page.locator('#mail-address').fill(to);
  await page.locator('.login-btn').click();
  await page.locator('[data-sent]').waitFor();
}
const asked = async (where, to) => { const page = await open(); const link = linkIn(await mail(() => enter(page, where, to))); await page.context().close(); return link; };
/** A new account, all the way from the address. The page is at the sign-in then. */
async function join(page, link, who) {
  await page.goto('about:blank');
  await page.goto(base + link);
  await page.locator('#join-username').fill(who.username);
  await choose(page, who.password);
  await page.locator('.login-btn').click();
  await page.locator('[data-note]').waitFor();
}
/** An address of one's own for somebody who is signed in, without the screens. */
async function prove(page, who, to) {
  const link = linkIn(await mail(() => api(page, 'PUT', '/api/auth/email', { password: who.password, email: to })));
  await api(page, 'POST', '/api/auth/email/confirm', { link: link.split('=')[1] });
}
/** Everybody here comes from one address, which may try ten times in a quarter of an hour, and ask three times in an hour for one mailbox. Only a restart forgets that. */
async function restart() {
  execFileSync('docker', ['restart', container]);
  await poll(() => fetch(`${target}/api/access`).then(got => got.ok, () => false), 'the server is back', 40);
}
const noSession = async page => assert.equal((await page.context().cookies()).filter(item => item.name === 'knitting_session').length, 0, 'no session');
const people = () => database('SELECT username FROM users ORDER BY username').flat();
const onDevice = page => page.evaluate(async () => {
  const keep = { ...localStorage, ...sessionStorage };
  const found = await new Promise((resolve, reject) => { const request = indexedDB.open('stitch-studio'); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); });
  const rows = {};
  for (const name of found.objectStoreNames) rows[name] = await new Promise(done => { const all = found.transaction(name).objectStore(name).getAll(); all.onsuccess = () => done(all.result); });
  found.close();
  return { keep, rows };
});
const DUMP = 'import json,sqlite3,sys\ntext="\\n".join(sqlite3.connect("file:/data/recipes.db?mode=ro",uri=True).iterdump())\nprint(json.dumps([text.count(word) for word in json.load(sys.stdin)]))';
/** How often each word stands in the database. */
const kept = words => JSON.parse(execFileSync('docker', ['exec', '-i', container, 'python', '-c', DUMP], { input: JSON.stringify(words), encoding: 'utf8' }));

// ── Before the container is recreated ──────────────────────────────────────

async function before() {
  const facts = {};
  const admin = await open();

  await step('without a mail server nobody can make an account by themselves, and everything else works', async () => {
    await setUp(admin, owner);
    await admin.locator('.login-btn').click();
    await inside(admin);
    await addMember(admin, base, ana);
    await mode(admin, 'open');
    await settings(admin, 'door-open');
    await admin.locator('[data-no-mail]').waitFor();
    await measured(admin, 'open without mail');
    await shot(admin, '01-open-without-mail');
    const visitor = await open();
    await visitor.locator('[data-no-signup]').waitFor();
    assert.equal(await visitor.locator('[data-enroll], [data-join]').count(), 0);
    await measured(visitor, 'signing in without mail');
    await shot(visitor, '02-no-signup');
    assert.deepEqual(await api(visitor, 'GET', '/api/access'), { registration_mode: 'open', community: false, social: false, open_signup: false, recovery: false });
    assert.deepEqual(await answer(visitor, 'POST', '/api/access/enroll', { email: address('early'), language: 'en' }), [409, 'mail_unavailable']);
    assert.deepEqual(await answer(visitor, 'POST', '/api/access/register', person('early')), [409, 'email_proof_needed']);
    await button(visitor, 'Forgot your password?').click();
    await visitor.getByText('Ask your server administrator for a temporary password.', { exact: false }).waitFor();
    assert.equal(await visitor.locator('#mail-address').count(), 0);
    // An invitation and an approval need no mail server.
    const { invitation } = await api(admin, 'POST', '/api/admin/invitations', { days: 7 });
    assert.deepEqual(await answer(visitor, 'POST', '/api/access/register', { ...person('ida'), invitation }), [200, null]);
    await visitor.context().clearCookies();
    await mode(admin, 'approval_required');
    assert.equal((await send(visitor, 'POST', '/api/access/register', person('waits'))).ok(), true);
    await mode(admin, 'open');
    await visitor.context().close();
    const member = await open(ana);
    await account(member);
    await own(member).getByText("Email isn't available right now").waitFor();
    assert.equal(await own(member).locator('[data-email=change]').count(), 0);
    await member.context().close();
    assert.deepEqual([post().connections, people().includes('early')], [0, false]);
  });

  await step('an administrator sets it up; the password goes in and never comes out', async () => {
    await mailSettings(admin);
    assert.equal(await section(admin).locator('[data-mail-state]').getAttribute('data-mail-state'), 'off');
    const field = name => section(admin).locator(`[name="${name}"]`);
    const save = () => section(admin).locator('form').first().locator('button[type=submit]').click();
    const alert = text => section(admin).getByRole('alert').filter({ hasText: text }).waitFor();
    await field('mail_enabled').check();
    await save();
    await alert('Enter the mail server.');
    await field('mail_host').fill(MAIL.mail_host);
    await field('mail_port').fill(MAIL.mail_port);
    await field('mail_security').selectOption('none');
    await section(admin).locator('[data-mail-open]').waitFor();   // says what it means before it is saved
    await field('mail_security').selectOption('starttls');
    await field('mail_username').fill(MAIL.mail_username);
    await field('mail_from').fill(MAIL.mail_from);
    await save();
    await alert('belong together');
    await field('mail_password').fill(MAIL.mail_password);
    await field('mail_origin').fill('http://stitch.example.com');
    await save();
    await alert('Use https:// for this one.');
    await section(admin).locator('.mail-here').click();
    assert.equal(await field('mail_origin').inputValue(), base);
    await save();
    await section(admin).locator('.access-saved').waitFor();
    assert.equal(await section(admin).locator('[data-mail-state]').getAttribute('data-mail-state'), 'ready');
    assert.equal(await field('mail_password').inputValue(), '');
    await measured(admin, 'the mail settings');
    await shot(admin, '03-set-up');
    await admin.reload();
    await inside(admin);
    await mailSettings(admin);
    assert.equal(await field('mail_password').inputValue(), '');
    const shown = JSON.stringify(await api(admin, 'GET', '/api/admin/mail'));
    assert(shown.includes('"mail_password_set":true') && !shown.includes(MAIL.mail_password));
    assert(!JSON.stringify(await onDevice(admin)).includes(MAIL.mail_password));
    assert.equal(post().connections, 0, 'nothing is sent because somebody opens or saves this page');
    // A saved password is not handed to another server.
    await field('mail_host').fill('elsewhere.test');
    await save();
    await alert('Enter the password again.');
    assert.equal(database("SELECT value FROM app_settings WHERE key='mail_host'")[0][0], MAIL.mail_host);
    const member = await open(ana);
    for (const [method, url, body] of [['GET', '/api/admin/mail'], ['PUT', '/api/admin/mail', { revision: 1, mail_enabled: 'false' }], ['POST', '/api/admin/mail/test', { to: address('x') }]]) assert.equal((await send(member, method, url, body)).status(), 403);
    await member.context().close();
  });

  await step('a test message says in words what is wrong, and nothing is sent less safely instead', async () => {
    assert.equal(await section(admin).getByRole('button', { name: 'Send Test', exact: true }).isDisabled(), true, 'only what is saved can be tried out');
    await admin.reload();
    await inside(admin);
    await mailSettings(admin);
    const to = section(admin).locator('[name=mail_test]'), go = section(admin).getByRole('button', { name: 'Send Test', exact: true });
    const attempt = async text => {
      await to.fill(address('owner'));
      await go.click();
      await section(admin).locator('.project-error', { hasText: text }).waitFor({ timeout: 40_000 });
      assert(!(await admin.locator('body').innerText()).includes('secret detail'), 'what the mail server said');
    };
    const failures = [
      ['bad_login', 'right', 'refused the username or the password'], ['bad_sender', 'right', 'does not let this sender'], ['bad_recipient', 'right', 'refused the address'],
      ['accept', 'other_name', 'certificate of the mail server is not valid'], ['accept', 'expired', 'certificate of the mail server is not valid'], ['accept', 'unknown', 'certificate of the mail server is not valid'],
      ['no_tls', 'right', 'does not offer STARTTLS'], ['stall', 'right', 'The mail server does not answer'], ['drip', 'right', 'took too long'], ['drip_hello', 'right', 'took too long'],
    ];
    await noMail(async () => {
      for (const [mode_, certificate, text] of failures) {
        behave(mode_, certificate);
        const logins = post().logins;
        await attempt(text);
        assert.equal(post().logins - logins, ['bad_login', 'bad_sender', 'bad_recipient'].includes(mode_) ? 1 : 0, `${mode_} ${certificate}: the password is only told to the right server, encrypted`);
      }
    });
    await section(admin).locator('[data-mail-last=timeout]').waitFor();
    await measured(admin, 'a failed test');
    await shot(admin, '04-failed-test');
    behave();
    await restart();   // ten tests in an hour
    const got = await mail(async () => { await to.fill(address('owner')); await go.click(); await section(admin).locator('[data-mail-tested]').waitFor(); });
    assert.deepEqual([got.to, got.encrypted, got.user, got.from], [[address('owner')], true, MAIL.mail_username, 'stitch@example.com']);
    await section(admin).locator('[data-mail-last=sent]').waitFor();
    // Encrypted from the start, as well.
    await change(admin, { mail_security: 'ssl', mail_port: '4650' });
    assert.equal((await mail(() => api(admin, 'POST', '/api/admin/mail/test', { to: address('owner') }))).encrypted, true);
    await change(admin, { mail_security: 'starttls', mail_port: MAIL.mail_port });
  });

  await step('it can be turned off whatever is wrong with the rest, and two administrators do not overrule each other', async () => {
    const second = await open(owner);
    await mailSettings(second);
    database("UPDATE app_settings SET value='not a port' WHERE key='mail_port'");
    await admin.reload();
    await inside(admin);
    await mailSettings(admin);
    assert.equal(await section(admin).locator('[data-mail-state]').getAttribute('data-mail-state'), 'port_invalid');
    const visitor = await open();
    await visitor.locator('[data-no-signup]').waitFor();
    await section(admin).locator('[data-mail-off]').click();
    await poll(async () => await section(admin).locator('[data-mail-state]').getAttribute('data-mail-state') === 'off', 'it is off');
    await shot(admin, '05-turned-off');
    // The other window still shows it as it was.
    await section(second).locator('[name=mail_from]').fill('Somebody else <else@example.com>');
    await section(second).locator('form').first().locator('button[type=submit]').click();
    await section(second).getByRole('alert').filter({ hasText: 'These settings changed while you were editing' }).waitFor();
    assert.equal(await section(second).locator('[name=mail_from]').inputValue(), MAIL.mail_from);
    assert.equal(await section(second).locator('[name=mail_enabled]').isChecked(), false);
    await second.context().close();
    await change(admin, { mail_enabled: 'true', mail_port: MAIL.mail_port });
    await visitor.reload();
    await visitor.locator('[data-enroll]').waitFor();
    await visitor.context().close();
  });

  await step('an account begins with a mailbox, and there is none before', async () => {
    const dora = person('dora'), page = await open(null, { size: 'phone' }), before_ = people();
    const message = await mail(async () => {
      await page.locator('[data-enroll]').focus();
      await page.keyboard.press('Enter');   // with the keyboard alone
      await page.keyboard.type('not an address');
      await page.keyboard.press('Enter');
      await poll(() => page.locator('#mail-address').evaluate(item => !item.checkValidity()), 'the browser says that it is none');
      await page.keyboard.press('Control+a');
      await page.keyboard.type(address('dora'));
      await measured(page, 'asking for the link');
      await page.keyboard.press('Enter');
      await page.locator('[data-sent]', { hasText: address('dora') }).waitFor();
    });
    await measured(page, 'the link is on its way');
    await shot(page, '06-sent-phone');
    assert.deepEqual([message.to, message.encrypted], [[address('dora')], true]);
    assert.deepEqual(people(), before_, 'nobody is there before the link was used');
    const link = linkIn(message);
    await page.goto('about:blank');
    await page.goto(base + link);
    await card(page, address('dora')).waitFor();
    assert.equal(new URL(page.url()).hash, '', 'the code is out of the address');
    assert.deepEqual(people(), before_, 'opening it makes nobody');
    await page.locator('#join-username').fill('ana');
    await choose(page, dora.password);
    await page.locator('.login-btn').click();
    await refused(page, 'Somebody already has this username.');
    await page.locator('#join-username').fill(dora.username);
    await choose(page, dora.password, 'something-else-entirely');
    await page.locator('.login-btn').click();
    await page.locator('.login-error').waitFor();
    await choose(page, dora.password);
    await measured(page, 'choosing a name');
    await shot(page, '07-choose-phone');
    await page.locator('.login-btn').click();
    await page.locator('[data-note]', { hasText: 'Your account is ready.' }).waitFor();
    await noSession(page);
    assert.equal(await page.locator('#username').inputValue(), dora.username);
    await page.locator('#password').fill(dora.password);
    await page.locator('.login-btn').click();
    await inside(page);
    const me = await api(page, 'GET', '/api/auth/me');
    assert.deepEqual([me.username, me.is_admin], ['dora', false]);
    assert.equal((await api(page, 'GET', '/api/auth/email')).verified, address('dora'));
    assert(!JSON.stringify(await onDevice(page)).includes(secrets.at(-1)), 'the code is not kept on the device');

    const again = await open(null, { at: link });
    await refused(again, 'This link is no longer available.');
    await measured(again, 'a used link');
    await shot(again, '08-used-link');
    assert.deepEqual(await answer(again, 'POST', '/api/access/enroll/complete', { link: link.split('=')[1], ...person('twice') }), [403, 'link_invalid']);
    await button(again, 'Ask for a new link').click();
    await again.locator('#mail-address').waitFor();
    await again.context().close();
    await page.context().close();
  });

  await step('an address that belongs to a member gets the same answer, and only its owner is told', async () => {
    await restart();
    const before_ = people(), page = await open();
    const other = await mail(() => enter(page, 'enroll', address('nobody-yet')));
    const said = (await page.locator('[data-sent]').innerText()).replace(address('nobody-yet'), '…');
    linkIn(other);
    const message = await mail(async () => { await page.reload(); await enter(page, 'enroll', 'DORA@Example.COM'); });
    assert.equal((await page.locator('[data-sent]').innerText()).replace('DORA@Example.COM', '…'), said);
    assert(!message.text.includes('mail_link') && message.text.includes('dora') && message.to[0] === address('dora'), message.text);
    assert.deepEqual(people(), before_);
    await page.context().close();
  });

  await step('a newer link ends the older one, but only after it has arrived', async () => {
    const page = await open(), to = address('emil');
    const first = linkIn(await mail(() => enter(page, 'enroll', to)));
    behave('bad_recipient');
    await page.locator('.login-btn').click();   // Send again
    await refused(page, "We couldn't send the message, so nothing changed.");
    await measured(page, 'a message that was not sent');
    behave();
    const look = link => answer(page, 'POST', '/api/access/enroll/check', { link: link.split('=')[1] });
    assert.deepEqual(await look(first), [200, null], 'the one that arrived still works');
    // The letter is in the mailbox before the server has noted that it arrived (mail/join.py ask(): send, then
    // grants.delivered, then the answer). Only the completed answer says the older link is gone, so wait for that too.
    let resent;
    const second = linkIn(await mail(async () => {
      [resent] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname === '/api/access/enroll' && r.request().method() === 'POST'),
        page.locator('.login-btn').click()]);
    }));
    assert.equal(resent.status(), 202, 'the second letter was sent');
    assert.deepEqual([await look(first), await look(second)], [[403, 'link_invalid'], [200, null]]);

    // The answer gets lost after the account was made.
    const emil = person('emil');
    await page.goto('about:blank');
    await page.goto(base + second);
    await page.locator('#join-username').fill(emil.username);
    await choose(page, emil.password);
    const completing = item => item.url === '/api/access/enroll/complete';
    const sentBefore = proxy.log.filter(completing).length;
    const lost = proxy.lose(completing);
    let releaseBody;
    lost.loseAfterHeaders = new Promise(resolve => { releaseBody = resolve; });
    const headers = page.waitForResponse(response => new URL(response.url()).pathname === '/api/access/enroll/complete');
    try {
      await page.locator('.login-btn').click();
      await headers;
      releaseBody();
      await refused(page, 'No answer came back, so it may have worked.');
    } finally { releaseBody(); }
    assert.equal(proxy.log.filter(completing).length, sentBefore + 1, 'one completed request with a lost body, without automatic retries exhausting the rate limit');
    lost.times = 0;
    await page.locator('.login-btn').click();
    await page.locator('[data-maybe-done]', { hasText: 'your account may be there already' }).waitFor();
    await measured(page, 'a lost answer');
    await shot(page, '09-maybe-done');
    await button(page, 'Back to sign in').click();
    await fillIn(page, emil);
    await inside(page);
    assert.equal(database("SELECT COUNT(*) FROM users WHERE username='emil'")[0][0], 1);
    await page.context().close();
  });

  await step('a link does not open what an administrator has closed, nor after its time', async () => {
    await restart();
    const link = await asked('enroll', address('finn'));
    const page = await open(null, { at: link });
    await page.locator('#join-username').fill('finn');
    await choose(page, person('finn').password);
    await mode(admin, 'invite_only');
    await page.locator('.login-btn').click();
    await page.locator('.login-error').waitFor();
    assert.equal(await page.locator('#join-username').count(), 0);
    await mode(admin, 'open');
    assert.deepEqual(await answer(page, 'POST', '/api/access/enroll/check', { link: link.split('=')[1] }), [403, 'link_invalid'], 'opening again does not bring it back');
    const late = await asked('enroll', address('finn'));
    database("UPDATE mail_grants SET expires_at='2020-01-01T00:00:00' WHERE address_key=?", address('finn'));
    await page.goto('about:blank');
    await page.goto(base + late);
    await refused(page, 'This link is no longer available.');
    assert.equal(people().includes('finn'), false);
    await page.context().close();
  });

  await step('an address of one\'s own needs the account and the mailbox', async () => {
    await restart();
    const page = await open(ana);
    await account(page);
    await own(page).getByText('No email address').waitFor();
    const begin = async (to, password = ana.password) => {
      await own(page).locator('[data-email=change]').click();
      await dialog(page).locator('input[type=email]').fill(to);
      await dialog(page).locator('input[type=password]').fill(password);
      await submit(page).click();
    };
    await noMail(async () => {
      await begin(address('ana'), 'disposable-wrong-password');
      await dialog(page).getByRole('alert').waitFor();
    });
    const message = await mail(async () => { await dialog(page).locator('input[type=password]').fill(ana.password); await submit(page).click(); await gone(page); });
    await own(page).locator('[data-waiting]', { hasText: address('ana') }).waitFor();
    await measured(page, 'an address that waits');
    await shot(page, '10-waiting');
    assert.equal((await api(page, 'GET', '/api/auth/email')).verified, '', 'it does not count yet');
    const link = linkIn(message);

    // Somebody else has the link: it is nothing without the account.
    const dora = await open(null, { at: link });
    await dora.locator('[data-confirms]').waitFor();
    await measured(dora, 'signing in to confirm');
    await fillIn(dora, person('dora'));
    await inside(dora);
    await dialog(dora).getByRole('alert').filter({ hasText: 'This link belongs to another account.' }).waitFor();
    await measured(dora, 'a link of somebody else');
    assert(!(await dora.locator('body').innerText()).includes(address('ana')), 'whose it is, is not told');
    await shot(dora, '11-other-account');
    await dora.context().close();

    await page.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
    await dialog(page).getByText(address('ana')).waitFor();
    assert.equal(new URL(page.url()).hash, '');
    await measured(page, 'confirming');
    await shot(page, '12-confirm');
    await submit(page).click();
    await dialog(page).getByText(`${address('ana')} is confirmed.`).waitFor();
    await page.keyboard.press('Escape');
    await gone(page);
    await own(page).locator('.email-address', { hasText: address('ana') }).waitFor();   // the page behind it knows

    // Another address: the one before counts until the new one is confirmed, and is told.
    const next = linkIn(await mail(() => begin(address('ana.new'))));
    await gone(page);
    assert.equal((await api(page, 'GET', '/api/auth/email')).verified, address('ana'));
    const told = await mail(() => api(page, 'POST', '/api/auth/email/confirm', { link: next.split('=')[1] }));
    assert.deepEqual([told.to, /mail_link/.test(told.text)], [[address('ana')], false]);
    assert.equal((await api(page, 'GET', '/api/auth/email')).verified, address('ana.new'));
    // One that has an owner already: the same words, and only the owner gets a message.
    const warned = await mail(() => api(page, 'PUT', '/api/auth/email', { password: ana.password, email: address('dora') }));
    assert.deepEqual([warned.to, /mail_link/.test(warned.text)], [[address('dora')], false]);
    await page.context().close();
  });

  await step('a link says itself which address it confirms, also to nobody else and not too late', async () => {
    await restart();
    const ida = person('ida'), page = await open(ida), first = address('ida.first'), second = address('ida.second'), third = address('ida.third');
    const CHECK = '/api/auth/email/check';
    const follow = link => page.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
    const shown = () => page.locator('body').innerText();
    /** The first lines of the answer arrive, and its body only later. */
    const late = async link => {
      let release;
      const from = proxy.log.length;
      proxy.rules.push({ match: item => item.url === CHECK, times: 1, content: new Promise(resolve => { release = resolve; }) });
      await follow(link);
      await poll(() => proxy.log.slice(from).some(item => item.url === CHECK && item.begun), 'the answer that is held back');
      return release;
    };
    const older = linkIn(await mail(() => api(page, 'PUT', '/api/auth/email', { password: ida.password, email: first })));
    behave('bad_recipient');
    assert.deepEqual(await answer(page, 'PUT', '/api/auth/email', { password: ida.password, email: second }), [424, 'mail_failed']);
    behave();
    await account(page);
    await own(page).locator('[data-waiting]', { hasText: first }).waitFor();
    assert(!(await shown()).includes(second), 'no message went there');

    const release = await late(older);
    await dialog(page).getByRole('status').waitFor();
    assert.equal(await submit(page).count(), 0, 'nothing can be confirmed before the address is on the screen');
    release();
    await dialog(page).locator('.email-address', { hasText: first }).waitFor();
    assert(!(await shown()).includes(second));
    await measured(page, 'confirming the older link');
    await shot(page, '19-older-link');
    await submit(page).click();
    await dialog(page).getByText(`${first} is confirmed.`).waitFor();
    assert.equal((await api(page, 'GET', '/api/auth/email')).verified, first);
    await page.keyboard.press('Escape');
    await gone(page);
    await follow(older);
    await dialog(page).getByRole('alert').filter({ hasText: 'This link is no longer available.' }).waitFor();
    assert.equal(await submit(page).count(), 0);
    await measured(page, 'a used link while signed in');
    await page.keyboard.press('Escape');
    await gone(page);

    // No connection at first.
    const link = linkIn(await mail(() => api(page, 'PUT', '/api/auth/email', { password: ida.password, email: third })));
    const lost = proxy.lose(item => item.url === CHECK, 9);
    await follow(link);
    await dialog(page).getByRole('alert').waitFor();
    lost.times = 0;
    await button(dialog(page), 'Try now').click();
    await dialog(page).locator('.email-address', { hasText: third }).waitFor();
    await page.keyboard.press('Escape');
    await gone(page);

    // While the answer is on its way somebody else signs in, in another window of the same browser.
    await page.reload();
    await inside(page);
    const tooLate = await late(link), other = await tab(page.context());
    await inside(other);
    await api(other, 'POST', '/api/auth/logout', {});
    await other.reload();
    await fillIn(other, ana);
    await inside(other);
    tooLate();
    for (let look = 0; look < 12; look += 1) { assert(!(await shown()).includes(third), 'the address of somebody else'); await page.waitForTimeout(150); }
    const { verified } = await api(other, 'GET', '/api/auth/email');
    assert.equal(verified, address('ana.new'));
    await other.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
    await dialog(other).getByRole('alert').filter({ hasText: 'This link belongs to another account.' }).waitFor();
    assert.equal(await submit(other).count(), 0);
    assert(!(await other.locator('body').innerText()).includes(third));
    assert.equal(database('SELECT COUNT(*) FROM mail_grants WHERE address=?', third)[0][0], 1, 'nobody used it');
    await page.context().close();
  });

  await step('what an administrator types in gets a welcome message, and proves nothing until its link is used', async () => {
    await admin.reload();
    await inside(admin);
    await settings(admin, 'users');
    await button(admin, 'Add User').click();
    await dialog(admin).getByLabel('Username', { exact: true }).fill('gus');
    await dialog(admin).locator('input[type=email]').fill(address('gus'));
    await submit(admin).click();
    const temporary = await dialog(admin).locator('.temporary-password code').innerText();
    const message = await mail(() => dialog(admin).getByRole('button', { name: /welcome/i }).click());
    assert(message.text.includes('gus') && message.text.includes(base) && !message.text.includes(temporary), 'never a password');
    await dialog(admin).getByRole('status').filter({ hasText: /./ }).first().waitFor();
    await admin.keyboard.press('Escape');
    await gone(admin);
    await admin.locator('[data-members] > li', { hasText: 'gus' }).getByText(`${address('gus')} · Not confirmed`).waitFor();
    const page = await open();
    await noMail(() => enter(page, 'forgot', address('gus')));
    await page.context().close();

    // Its link goes along through the sign-in with the temporary password and the new one, which confirms the address:
    // no button, and no second message. The tests of the server cannot see the link get lost on the way.
    const link = linkIn(message), gus = person('gus');
    assert.match(link, /#mail_link=welcome\./);
    const phone = await open(null, { size: 'phone', at: link });
    await card(phone, 'Sign in to finish. Your email address is confirmed when you do.').waitFor();
    assert(!phone.url().includes('mail_link'), 'the code is out of the address at once');
    await fillIn(phone, { username: 'gus', password: temporary });
    await card(phone, 'Choose a new password').waitFor();
    await choose(phone, gus.password);
    const welcomed = dialog(phone).locator('[data-welcomed]');
    await noMail(async () => {
      await phone.locator('.login-btn').click();
      await inside(phone);
      await welcomed.filter({ hasText: `${address('gus')} is confirmed as your email address.` }).waitFor();
    });
    assert.equal((await api(phone, 'GET', '/api/auth/email')).verified, address('gus'));
    assert.deepEqual(database('SELECT COUNT(*) FROM mail_grants WHERE user_id=(SELECT id FROM users WHERE username=?)', 'gus')[0], [0], 'used, and gone');
    await measured(phone, 'a welcome that confirmed the address');
    await shot(phone, '24-welcomed');

    // Left open, it goes with gus: somebody else who signs in on this browser never sees his address.
    const other = await tab(phone.context());
    await inside(other);
    await api(other, 'POST', '/api/auth/logout', {});
    await other.reload();
    await fillIn(other, ana);
    await inside(other);
    await poll(async () => !(await phone.locator('body').innerText()).includes(address('gus')), 'the welcome leaves with gus');
    await inside(phone);
    for (let look = 0; look < 12; look += 1) { assert(!(await phone.locator('body').innerText()).includes(address('gus')), 'the address of somebody else'); await phone.waitForTimeout(150); }
    assert.equal(await phone.locator('[data-welcomed]').count(), 0);
    await phone.context().close();
  });

  await step('a forgotten password: the same words for everybody, and a link for whoever has the mailbox', async () => {
    await restart();
    const page = await open(null, { size: 'phone' });
    await noMail(() => enter(page, 'forgot', address('nobody')));
    const said = (await page.locator('[data-sent]').innerText()).replace(address('nobody'), '…');
    await measured(page, 'asked for a new password');
    await page.reload();
    const message = await mail(() => enter(page, 'forgot', address('ana.new')));
    assert.equal((await page.locator('[data-sent]').innerText()).replace(address('ana.new'), '…'), said);
    await shot(page, '13-forgot-phone');
    const link = linkIn(message);
    await (await open(ana)).context().close();   // until it is used the old password still works

    // Meanwhile her tablet has a second factor, and work that was not sent.
    const tablet = await open(ana);
    await account(tablet);
    await tablet.locator('.totp-actions button').click();
    const secret = (await tablet.locator('.totp-secret').innerText()).trim();
    await tablet.locator('.totp-verify-input').fill(code(secret));
    await tablet.locator('.totp-setup-card .btn-primary').click();
    await tablet.locator('.totp-setup-card').waitFor({ state: 'detached' });
    const added = await tablet.request.post(`${base}/api/recipes`, { headers: await token(tablet.context()), multipart: { title: 'Cowl of Ana', files: { name: 'cowl.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    assert(added.ok(), await added.text());
    const project = await api(tablet, 'POST', '/api/projects', { recipe_id: (await added.json()).id, name: 'Blue cowl of Ana', status: 'active', creation_key: crypto.randomUUID() });
    const row = () => database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', project.id)[0][0];
    await tablet.reload();
    await inside(tablet);
    await place(tablet, 'projects');   // ST-159/171: Projects is in My Studio
    await tablet.locator('.project-card', { hasText: 'Blue cowl of Ana' }).click();
    const plus = tablet.locator('.workbench-counters [data-counter="row"]').getByRole('button', { name: /add one/ });
    await plus.waitFor();
    await tablet.locator('.save-state[data-save="saved"]').waitFor();
    const counted = row(), cookies = (await tablet.context().cookies()).map(item => `${item.name}=${item.value}`).join('; ');
    await tablet.context().setOffline(true);
    await plus.click();
    await tablet.locator('.save-state[data-save="device"]').waitFor();

    await page.goto('about:blank');
    await page.goto(base + link);
    await card(page, 'For the account ana.').waitFor();
    assert.equal(new URL(page.url()).hash, '');
    const fresh = { username: 'ana', password: 'disposable-ana-password-2' };
    await choose(page, fresh.password);
    await measured(page, 'choosing a new password');
    await shot(page, '14-reset-phone');
    const told = await mail(() => page.locator('.login-btn').click());
    assert.deepEqual([told.to, /mail_link/.test(told.text)], [[address('ana.new')], false]);
    await page.locator('[data-note]', { hasText: 'Your new password is set.' }).waitFor();
    await noSession(page);
    assert.equal((await fetch(`${target}/api/auth/me`, { headers: { cookie: cookies } })).status, 401, 'the old cookie is worth nothing');
    assert.deepEqual(await answer(page, 'POST', '/api/auth/recovery/complete', { link: link.split('=')[1], password: 'disposable-third-password' }), [403, 'link_invalid']);
    await fillIn(page, ana);
    await refused(page, 'The username or password is not right.');
    await fillIn(page, fresh);
    await page.locator('#totp').waitFor();   // the second factor is still asked for
    await noSession(page);
    await page.context().close();

    // The tablet comes back: its work waits for its owner, and is sent then.
    await tablet.context().setOffline(false);
    const bar = tablet.locator('.notice-bar p', { hasText: 'Your sign-in has ended' });
    await bar.waitFor({ timeout: 40_000 });
    await bar.getByRole('button', { name: 'Sign in again' }).click();
    const again = tablet.locator('.sign-in-again-box');
    assert.equal(await again.locator('[data-enroll], [data-invitation]').count(), 0);
    await fillIn(tablet, fresh);
    await again.locator('#totp').fill(code(secret, 1));   // the one for setting it up was used
    await again.locator('.login-btn').click();
    await again.waitFor({ state: 'detached' });
    await poll(() => row() === counted + 1, 'the work is sent', 40);
    assert.equal(await tablet.locator('.workbench-counters').count(), 1, 'and still open');

    // A link for before the sign-in never replaces whoever is signed in.
    await tablet.evaluate(() => { window.location.hash = 'mail_link=join.nothing'; });
    await dialog(tablet).getByText('you are signed in as ana').waitFor();
    await measured(tablet, 'a link while signed in');
    await tablet.keyboard.press('Escape');
    await gone(tablet);
    assert.equal((await api(tablet, 'GET', '/api/auth/me')).username, 'ana');
    await tablet.context().close();
    ana.password = fresh.password;
    facts.secret = secret;
  });

  await step('nothing sent before helps into an account that was turned off', async () => {
    const link = await asked('forgot', address('dora'));
    const { accounts = [], users = accounts } = await api(admin, 'GET', '/api/admin/users').then(found => (Array.isArray(found) ? { users: found } : found));
    const id = users.find(item => item.username === 'dora').id;
    assert(id);
    database("UPDATE users SET disabled_at='2026-01-01T00:00:00' WHERE id=?", id);
    const page = await open(null, { at: link });
    await refused(page, 'This link is no longer available.');
    await button(page, 'Ask for a new link').click();
    await noMail(async () => { await page.locator('#mail-address').fill(address('dora')); await page.locator('.login-btn').click(); await page.locator('[data-sent]').waitFor(); });
    database('UPDATE users SET disabled_at=NULL WHERE id=?', id);
    await page.goto('about:blank');
    await page.goto(base + link);
    await refused(page, 'This link is no longer available.');
    await page.context().close();
  });

  await step('six languages on 390 and 320 px, light and dark', async () => {
    await restart();
    const joining = await asked('enroll', address('languages')), resetting = await asked('forgot', address('emil')), subjects = new Set();
    for (const locale of LANGUAGES) {
      const page = await open(null, { size: 'phone', locale });
      const look = async where => { for (const size of ['phone', 'narrow']) { await page.setViewportSize(SIZES[size]); await measured(page, `${locale} ${size}: ${where}`); } await page.setViewportSize(SIZES.phone); };
      await page.locator('[data-enroll]').waitFor();
      await look('signing in');
      subjects.add((await mail(async () => {
        await page.locator('[data-enroll]').click();
        await page.locator('#mail-address').fill(address(`language-${locale}`));
        await page.locator('.login-btn').click();
        await page.locator('[data-sent]').waitFor();
      })).subject);
      await look('a link is on its way');
      for (const [where, link] of [['choosing a name', joining], ['choosing a password', resetting], ['a link that does not work', '/#mail_link=reset.nothing']]) {
        await page.goto('about:blank');
        await page.goto(base + link);
        await page.locator(where.startsWith('choosing') ? '.login-form input[type=password]' : '.login-error').first().waitFor();
        await look(where);
        if (locale === 'hu') await shot(page, `15-hu-${where.replaceAll(' ', '-')}`);
      }
      await page.locator('.login-btn').click();
      await page.locator('#mail-address').waitFor();
      await look('a forgotten password');
      await page.context().close();
    }
    assert.equal(subjects.size, LANGUAGES.length, 'each in its own language');

    const small = await open(owner, { size: 'phone' });
    await prove(small, owner, address('owner'));
    const link = linkIn(await mail(() => api(small, 'PUT', '/api/auth/email', { password: owner.password, email: address('owner.new') })));
    for (const [language, theme] of [['en', 'dark'], ['no', 'light'], ['de', 'dark'], ['fr', 'light'], ['es', 'dark'], ['hu', 'light']]) {
      await api(small, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' });
      await small.reload();
      await inside(small);
      const look = async where => { for (const size of ['phone', 'narrow']) { await small.setViewportSize(SIZES[size]); await measured(small, `${language} ${size}: ${where}`); } await small.setViewportSize(SIZES.phone); };
      await mailSettings(small);
      await section(small).locator('[name=mail_security]').selectOption('none');
      await look('the mail settings');
      if (language === 'de') await shot(small, '16-de-settings-dark');
      await section(small).locator('[data-mail-welcome]').click();
      await dialog(small).locator('textarea').waitFor();
      await look('the welcome message');
      await small.keyboard.press('Escape');
      await gone(small);
      await section(small).locator('[name=mail_security]').selectOption('starttls');
      await account(small);
      await look('one\'s own address');
      await own(small).locator('[data-email=change]').click();
      await dialog(small).locator('input[type=email]').waitFor();
      await look('another address');
      await small.keyboard.press('Escape');
      await gone(small);
      await small.evaluate(hash => { window.location.hash = hash; }, link.split('#')[1]);
      await dialog(small).locator('.email-address').waitFor();
      await look('confirming');
      if (language === 'hu') await shot(small, '17-hu-confirm');
      await small.keyboard.press('Escape');
      await gone(small);
    }
    await api(small, 'PUT', '/api/auth/settings', { theme: 'light', language: 'en', currency: 'EUR', colour_theme: 'studio' });
    await small.context().close();
  });

  await step('no code and no password stands in the database', async () => {
    facts.joining = await asked('enroll', address('hugo'));
    facts.resetting = await asked('forgot', address('emil'));
    const words = [...secrets, ...secrets.map(item => item.slice(0, 20)), ana.password, person('dora').password];
    assert(secrets.length > 12);
    assert.deepEqual(kept(words).filter(Boolean), []);
    facts.mail = await api(admin, 'GET', '/api/admin/mail');
  });
  fs.writeFileSync(factsFile, JSON.stringify({ ...facts, ana, secrets }));
}

// ── After the container was recreated ──────────────────────────────────────

const facts = () => { const found = JSON.parse(fs.readFileSync(factsFile, 'utf8')); secrets.push(...found.secrets); Object.assign(ana, found.ana); return found; };

async function after() {
  const before_ = facts(), admin = await open(owner);
  await step('the settings and the links that are on their way outlast a new container', async () => {
    const { last, ...now } = await api(admin, 'GET', '/api/admin/mail'), { last: _, ...then } = before_.mail;
    assert.deepEqual([now, last], [then, null]);
    const page = await open();
    await join(page, before_.joining, person('hugo'));
    await fillIn(page, person('hugo'));
    await inside(page);
    await page.context().close();
    const other = await open(null, { at: before_.resetting });
    await card(other, 'For the account emil.').waitFor();
    await choose(other, 'disposable-emil-password-2');
    await other.locator('.login-btn').click();
    await other.locator('[data-note]').waitFor();
    await fillIn(other, { username: 'emil', password: 'disposable-emil-password-2' });
    await inside(other);
    await other.context().close();
  });
  await step('a backup to take away, with links still on their way', async () => {
    await change(admin, { mail_origin: base });   // this proxy has another port than the one before
    before_.open = await asked('enroll', address('ines'));
    before_.recovering = await asked('forgot', address('emil'));
    const known = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    let newest;
    await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); newest = runs[0]; return runs.length > known && newest.status === 'succeeded'; }, 'the backup', 60);
    const file = await admin.request.get(`${base}/api/admin/backups/${newest.id}/download`);
    assert.equal(file.status(), 200);
    fs.writeFileSync(path.join(output, 'mail-backup.zip'), await file.body());
  });
  fs.writeFileSync(factsFile, JSON.stringify({ ...before_, secrets }));
}

// ── With settings from the environment ─────────────────────────────────────

async function managed() {
  facts();
  const admin = await open(owner);
  await step('deployment defaults leave mail editable, saved choices survive a reload, and the switch still works', async () => {
    await mailSettings(admin);
    const field = name => section(admin).locator(`[name="${name}"]`);
    assert.deepEqual([await field('mail_host').inputValue(), await field('mail_host').isDisabled(), await field('mail_password').inputValue(), await field('mail_password').isDisabled()], [MAIL.mail_host, false, '', false]);
    await measured(admin, 'settings from the environment');
    await shot(admin, '18-managed');
    assert.deepEqual((await api(admin, 'GET', '/api/admin/mail')).environment_managed, []);
    await field('mail_host').fill('operator-choice.test');
    await field('mail_password').fill(MAIL.mail_password);
    await section(admin).locator('form').first().locator('button[type=submit]').click();
    await section(admin).locator('.access-saved').waitFor();
    await admin.reload(); await inside(admin); await mailSettings(admin);
    assert.equal(await field('mail_host').inputValue(), 'operator-choice.test', 'the saved choice takes precedence over the deployment default');
    await field('mail_host').fill(MAIL.mail_host);
    await field('mail_password').fill(MAIL.mail_password);
    await section(admin).locator('form').first().locator('button[type=submit]').click();
    await section(admin).locator('.access-saved').waitFor();
    await change(admin, { mail_origin: base });
    await mail(() => api(admin, 'POST', '/api/admin/mail/test', { to: address('owner') }));
    await mailSettings(admin);
    await admin.reload();
    await inside(admin);
    await mailSettings(admin);
    await section(admin).locator('[data-mail-off]').click();
    await poll(async () => await section(admin).locator('[data-mail-state]').getAttribute('data-mail-state') === 'off', 'it is off');
    assert.deepEqual(await answer(admin, 'POST', '/api/admin/mail/test', { to: address('owner') }), [409, 'mail_off']);
  });
}

// ── In a library made from the backup ──────────────────────────────────────

async function restored() {
  const before_ = facts(), admin = await open(owner);
  await step('a restored library sends nothing and knows no link, until an administrator sets mail up again', async () => {
    const visitor = await open();
    await visitor.locator('[data-no-signup]').waitFor();
    const shown = await api(admin, 'GET', '/api/admin/mail');
    assert.deepEqual([shown.mail_enabled, shown.mail_password_set, shown.mail_host], ['false', false, MAIL.mail_host]);
    assert.deepEqual(database('SELECT COUNT(*) FROM mail_grants'), [[0]]);
    await mailSettings(admin);
    await section(admin).locator('[name=mail_enabled]').check();
    await section(admin).locator('[name=mail_password]').fill(MAIL.mail_password);
    await section(admin).locator('.mail-here').click();
    await section(admin).locator('form').first().locator('button[type=submit]').click();
    await section(admin).locator('.access-saved').waitFor();
    for (const [link, url] of [[before_.open, '/api/access/enroll/check'], [before_.recovering, '/api/auth/recovery/check']]) assert.deepEqual(await answer(visitor, 'POST', url, { link: link.split('=')[1] }), [403, 'link_invalid']);
    // The address that ana confirmed still counts.
    const link = linkIn(await mail(async () => { await visitor.reload(); await enter(visitor, 'forgot', address('ana.new')); }));
    await visitor.goto('about:blank');
    await visitor.goto(base + link);
    await choose(visitor, 'disposable-ana-password-3');
    await visitor.locator('.login-btn').click();
    await visitor.locator('[data-note]').waitFor();
    await fillIn(visitor, { username: 'ana', password: 'disposable-ana-password-3' });
    await visitor.locator('#totp').fill(code(before_.secret));
    await visitor.locator('.login-btn').click();
    await inside(visitor);
    await visitor.context().close();
  });
}

(async () => {
  await new Promise(resolve => { proxy.server.listen(0, '127.0.0.1', resolve); });
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  browser = await chromium.launch();
  try {
    await { before, after, managed, restored }[phase]();
    const WITH_LINK = /^\/api\/(access\/enroll\/(check|complete)|auth\/recovery\/(check|complete)|auth\/email\/(check|confirm))$/;
    for (const item of proxy.log) {
      assert(!secrets.some(secret => item.url.includes(secret)), `a code in an address: ${item.method}`);
      // A welcome also goes along with the first password.
      if (secrets.some(secret => item.body.includes(secret))) assert((WITH_LINK.test(item.url) && item.method === 'POST') || (item.url === '/api/auth/change-password' && item.method === 'PUT'), `a code was sent to ${item.url}`);
    }
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps, requests: proxy.log.length, messages: post().messages.length }));
  } finally {
    await browser.close();
    proxy.server.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
