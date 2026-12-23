// ST-152: a member connects their own Ravelry account. An administrator sets up the OAuth 2.1 app (client ID, a secret
// that is never shown again, this server's https address and the exact redirect URI to copy). A member connects from
// My Account, Connections: on Ravelry's page they allow it or not, and back here they read how it went; the address
// keeps no code, state or outcome. Check asks Ravelry again; a refresh that Ravelry refuses asks the member to connect
// again, and connecting again works. An answer used twice changes nothing. Ravelry being down, slow or garbled is told
// as Ravelry's trouble, keeps the connection, and never makes the app think that this server is unreachable. The page
// that the callback leads to is asked for with no Referer, so its code and state go nowhere. Disconnect forgets it.
// At 412 and 320 on a touch phone and on a desktop, through an HTTPS front, as Ravelry only returns to https.
//   node scripts/test-ravelry-connection-browser.cjs <https front> <app's http address> <output dir>
//   JOURNEY_CONTAINER  the app's container, whose invented Ravelry (a test-only sitecustomize) the flags change
//   JOURNEY_KEY, JOURNEY_CERT  the front's self-signed certificate, made for this run
// The browser never reaches Ravelry: its authorization page is a route here. Every account and word is invented.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium, request: requests } = require('playwright');
const { setUp, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');

const [base, upstream, output] = process.argv.slice(2);
const container = process.env.JOURNEY_CONTAINER || '';
const admin = { username: 'link-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const CLIENT = { id: 'invented-client-id', secret: 'invented-client-secret-zz' };
const CALLBACK = `${base}/api/integrations/ravelry/callback`;
const PRIVATE = ['zz-never-crosses-zz', 'zz-access-', 'zz-refresh-', CLIENT.secret, 'code_verifier'];
const SIZES = { large: { width: 412, height: 915 }, narrow: { width: 320, height: 640 }, desktop: { width: 1280, height: 860 } };
const steps = [], problems = [], answers = [], authorizations = [], callbacks = [], landings = [], referrers = [], probes = [];
let lastAllow = '';

async function step(name, work) {
  const started = Date.now();
  console.error(`step: ${name}`);
  let timer;
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started });
}
const flag = (name, on) => execFileSync('docker', ['exec', container, 'sh', '-c', on ? `mkdir -p /tmp/fake-ravelry && touch /tmp/fake-ravelry/${name}` : `rm -f /tmp/fake-ravelry/${name}`]);

/** The disposable HTTPS front: what a reverse proxy does, telling the app it was asked over https. */
function front() {
  const target = new URL(upstream);
  const server = https.createServer({ key: fs.readFileSync(process.env.JOURNEY_KEY), cert: fs.readFileSync(process.env.JOURNEY_CERT) }, (request, response) => {
    const onward = http.request({ hostname: target.hostname, port: target.port, path: request.url, method: request.method,
      headers: { ...request.headers, 'x-forwarded-proto': 'https', 'x-forwarded-for': '127.0.0.1' } }, answer => {
      response.writeHead(answer.statusCode, answer.headers);
      answer.pipe(response);
    });
    onward.on('error', () => { response.writeHead(502).end(); });
    request.pipe(onward);
  });
  return new Promise(resolve => { server.listen(Number(new URL(base).port), '127.0.0.1', () => resolve(server)); });
}

/** Ravelry's authorization page, invented: it checks what Ravelry would and offers Allow and Deny. */
async function ravelry(route) {
  const asked = new URL(route.request().url());
  const given = Object.fromEntries(asked.searchParams);
  authorizations.push(given);
  const fine = asked.pathname === '/oauth2/auth' && given.response_type === 'code' && given.client_id === CLIENT.id && given.redirect_uri === CALLBACK
    && given.scope === 'offline_access' && given.code_challenge_method === 'S256' && /^[\w-]{43}$/.test(given.code_challenge || '') && (given.state || '').length >= 32
    && !('code_verifier' in given) && !('client_secret' in given);
  if (!fine) problems.push(`authorization asked wrongly: ${JSON.stringify(given)}`);
  const back = extra => `${CALLBACK}?${new URLSearchParams({ ...extra, state: given.state })}`;
  const allow = back({ code: `invented.${given.code_challenge}.${crypto.randomBytes(6).toString('hex')}` });
  lastAllow = allow;
  await route.fulfill({ status: 200, contentType: 'text/html', body: `<!doctype html><meta name=viewport content="width=device-width"><title>Invented Ravelry</title>
    <h1>Invented Ravelry</h1><p>Allow Stitch Studio to use your account?</p>
    <p><a id=allow href="${allow}">Allow</a> <a id=deny href="${back({ error: 'access_denied' })}">Deny</a></p>` });
}

/** As accounts.cjs addMember does, through the front with its certificate made for this run. */
async function addMember(page, who) {
  const made = await page.request.post(`${base}/api/admin/users`, { headers: await token(page.context()), data: { username: who.username } });
  assert.equal(made.status(), 200, await made.text());
  const { temporary_password } = await made.json();
  const own = await requests.newContext({ baseURL: base, ignoreHTTPSErrors: true });
  try {
    const entered = await own.post('/api/auth/login', { data: { username: who.username, password: temporary_password } });
    assert.equal(entered.status(), 200, await entered.text());
    const changed = await own.put('/api/auth/change-password', { headers: await token(own), data: { old_password: temporary_password, new_password: who.password } });
    assert.equal(changed.status(), 200, await changed.text());
    await own.post('/api/auth/logout', { headers: await token(own), data: {} });
  } finally { await own.dispose(); }
}

async function open(browser, size, who = ana) {
  const touch = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: touch, hasTouch: touch, reducedMotion: 'reduce', ignoreHTTPSErrors: true });
  await context.route('**/*', route => {
    const url = route.request().url();
    if (url.startsWith(base) || url.startsWith('data:') || url.startsWith('blob:')) return route.continue();
    if (url.startsWith('https://auth.ravelry.com/')) return ravelry(route);
    problems.push(`external request: ${url}`);
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => {
    const url = request.url(), from = request.redirectedFrom();
    const referer = request.headers().referer || '';
    if (from && from.url().startsWith(CALLBACK)) landings.push({ url, referer });
    if (url.startsWith(base) && referer) referrers.push({ url, referer });
    if (url === `${base}/api/auth/me`) probes.push(Date.now());   // what the app asks when it checks its own connection
  });
  page.on('response', response => {
    const url = response.url();
    if (url.startsWith(CALLBACK)) callbacks.push({ status: response.status(), location: response.headers().location || '' });
    if (url.startsWith(`${base}/api/`) && /ravelry/.test(url)) answers.push(response.text().then(text => ({ url, status: response.status(), text, headers: response.headers() }), () => null));
  });
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
const shot = (page, name) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled', fullPage: true });
async function measured(page, label) {
  await page.waitForTimeout(200);
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 700 })).filter(([kind]) => kind !== 'onPicture')
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert.ok(wide <= 0, `${label}: the page is ${wide}px wider than the screen`);
}
async function settings(page, section) {
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator(`.settings-mobile-row[data-settings-section="${section}"]`).click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator(`.settings-nav-btn[data-settings-section="${section}"]`).click();
  }
}
async function connections(page) {
  await settings(page, 'account');
  const panel = page.locator('[data-account-panel="connections"]');
  if (!await panel.count()) await page.locator('[data-account-part="connections"]:visible').click();
  await panel.waitFor();
  return page.locator('[data-ravelry-connection]');
}
const state = async section => section.locator('[data-ravelry-state]').getAttribute('data-ravelry-state');
/** Ravelry's page, then back: the outcome is shown, and the address has none of it. */
async function throughRavelry(page, choice, outcome) {
  await page.locator('[data-ravelry-connection] .project-button--main').click();
  await page.waitForURL(/^https:\/\/auth\.ravelry\.com\/oauth2\/auth\?/);
  await page.locator(`#${choice}`).click();
  const shown = page.locator(`[data-ravelry-outcome="${outcome}"]`);
  await shown.waitFor();
  assert.equal(new URL(page.url()).hash, '', 'the outcome is taken out of the address');
  assert.ok(!/code=|state=/.test(page.url()), 'no code or state stays in the address');
  assert.equal(await page.evaluate(() => document.referrer), '', 'the page does not know the callback address');
  return page.locator('[data-ravelry-connection]');
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const server = await front();
  const browser = await chromium.launch();
  try {
    let operator;
    await step('the first administrator, and a member', async () => {
      operator = await open(browser, 'desktop', null);
      await setUp(operator, admin);
      await operator.locator('.login-btn').click();
      await operator.locator('.app-shell').waitFor();
      await addMember(operator, ana);
    });

    await step('a member sees that Ravelry accounts are not set up, with nothing to press', async () => {
      const page = await open(browser, 'large');
      const section = await connections(page);
      assert.equal(await state(section), 'unavailable');
      assert.equal(await section.locator('button').count(), 0);
      await measured(page, 'not set up, 412');
      await page.context().close();
    });

    await step('the administrator sets up the OAuth app: the exact redirect URI to copy, and the secret never again', async () => {
      await settings(operator, 'server');
      const setup = operator.locator('[data-ravelry-accounts]');
      await setup.waitFor();
      assert.equal(await setup.locator('[data-ravelry-ready]').getAttribute('data-ravelry-ready'), 'no');
      await setup.locator('input[name=ravelry_client_id]').fill(CLIENT.id);
      await setup.locator('input[name=ravelry_client_secret]').fill(CLIENT.secret);
      await setup.locator('input[name=ravelry_origin]').fill('http://stitch.example.com');
      await setup.locator('button[type=submit]').click();
      await setup.locator('[role=alert]', { hasText: 'https://' }).waitFor();   // Ravelry only returns to https
      await setup.locator('input[name=ravelry_origin]').fill(base);
      await setup.locator('button[type=submit]').click();
      await setup.locator('[data-ravelry-ready="yes"]').waitFor();
      assert.equal(await setup.locator('[data-ravelry-callback]').textContent(), CALLBACK);
      assert.equal(await setup.locator('input[name=ravelry_client_secret]').inputValue(), '', 'the secret is not shown again');
      const seen = await (await operator.request.get(`${base}/api/admin/integrations/ravelry/accounts`)).text();
      assert.ok(!seen.includes(CLIENT.secret) && JSON.parse(seen).secret_set === true);
      await shot(operator, 'operator-setup-desktop');
      await measured(operator, 'operator setup, desktop');
    });

    await step('412: connecting, allowing on Ravelry, back connected, then checking', async () => {
      const page = await open(browser, 'large');
      let section = await connections(page);
      assert.equal(await state(section), 'none');
      assert.equal(await page.locator('[data-ravelry-connection] input[type=password]').count(), 0, 'no Ravelry password is asked for here');
      await shot(page, 'member-not-connected-412');
      await measured(page, 'not connected, 412');
      section = await throughRavelry(page, 'allow', 'connected');
      await section.locator('[data-ravelry-state="connected"]', { hasText: 'invented_knitter' }).waitFor();
      await shot(page, 'member-connected-412');
      await measured(page, 'connected, 412');
      await section.locator('button', { hasText: 'Check' }).click();
      await section.locator('[role=status]', { hasText: 'confirmed' }).waitFor();
      await page.context().close();
    });

    await step('320: an answer used twice changes nothing; not allowing changes nothing either', async () => {
      const page = await open(browser, 'narrow');
      await page.goto(lastAllow);   // the same answer from Ravelry again
      let section = page.locator('[data-ravelry-outcome="expired"]');
      await section.waitFor();
      section = page.locator('[data-ravelry-connection]');
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await shot(page, 'member-replayed-320');
      await section.locator('button', { hasText: 'Disconnect' }).click();
      await section.locator('[role=group] button', { hasText: 'Disconnect' }).click();
      await section.locator('[data-ravelry-state="none"]').waitFor();
      section = await throughRavelry(page, 'deny', 'cancelled');
      assert.equal(await state(section), 'none');
      await shot(page, 'member-cancelled-320');
      await measured(page, 'cancelled, 320');
      await page.context().close();
    });

    await step('320: Ravelry refuses a refresh, the member is asked to connect again, and connecting again works', async () => {
      const page = await open(browser, 'narrow');
      flag('short-tokens', true);
      let section = await connections(page);
      section = await throughRavelry(page, 'allow', 'connected');
      flag('refuse-refresh', true);
      await section.locator('button', { hasText: 'Check' }).click();
      await section.locator('[data-ravelry-state="reconnect"]').waitFor();
      await shot(page, 'member-reconnect-320');
      await measured(page, 'reconnect, 320');
      flag('refuse-refresh', false);
      flag('short-tokens', false);
      section = await throughRavelry(page, 'allow', 'connected');
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await page.context().close();
    });

    await step('412: Ravelry down, slow or garbled is Ravelry\'s trouble, not this server\'s, and the connection stays', async () => {
      const page = await open(browser, 'large');
      const section = await connections(page);
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      for (const [trouble, words] of [['identity-down', "couldn't reach Ravelry"], ['identity-timeout', "couldn't reach Ravelry"], ['identity-garbage', "couldn't read"]]) {
        flag(trouble, true);
        const asked = probes.length;
        const answered = page.waitForResponse(response => response.url() === `${base}/api/integrations/ravelry/connection/check`);
        await section.locator('button', { hasText: 'Check' }).click();
        const answer = await answered;
        const said = await answer.json();
        assert.equal(answer.status(), 409, `${trouble}: ${answer.status()}`);
        assert.equal(said.detail?.code, trouble === 'identity-garbage' ? 'ravelry_response_invalid' : 'ravelry_unavailable', trouble);
        await section.locator('[role=alert]', { hasText: words }).waitFor();
        await page.waitForTimeout(600);   // a probe would follow at once
        assert.equal(probes.length, asked, `${trouble}: the app checked its own connection`);
        assert.equal(await state(section), 'connected', `${trouble}: the connection stays`);
        flag(trouble, false);
      }
      await shot(page, 'member-ravelry-trouble-412');
      await measured(page, 'Ravelry trouble, 412');
      await section.locator('button', { hasText: 'Check' }).click();
      await section.locator('[role=status]', { hasText: 'confirmed' }).waitFor();
      await page.context().close();
    });

    await step('desktop: Connections beside the list, and disconnecting', async () => {
      const page = await open(browser, 'desktop');
      const section = await connections(page);
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await shot(page, 'member-connected-desktop');
      await measured(page, 'connected, desktop');
      await section.locator('button', { hasText: 'Disconnect' }).click();
      await section.locator('[role=group] button', { hasText: 'Disconnect' }).click();
      await section.locator('[data-ravelry-state="none"]').waitFor();
      await section.locator('[role=status]', { hasText: 'disconnected' }).waitFor();
      await shot(page, 'member-disconnected-desktop');
      await page.context().close();
    });

    await step('the administrator sees the count, and removing the setup leaves members nothing to press', async () => {
      await operator.reload();
      await settings(operator, 'server');
      const setup = operator.locator('[data-ravelry-accounts]');
      await setup.locator('[data-ravelry-ready="yes"]', { hasText: '0' }).waitFor();
      await setup.locator('button', { hasText: 'Remove this setup' }).click();
      await setup.locator('[role=group] button', { hasText: 'Remove this setup' }).click();
      await setup.locator('[data-ravelry-ready="no"]').waitFor();
      const page = await open(browser, 'large');
      assert.equal(await state(await connections(page)), 'unavailable');
      await page.context().close();
    });

    const seen = (await Promise.all(answers)).filter(Boolean);
    for (const answer of seen) {
      for (const word of PRIVATE) assert.ok(!answer.text.includes(word), `${answer.url} carries ${word}`);
      if (/\/api\/integrations\/ravelry\/(connect|connection)/.test(answer.url)) assert.match(answer.headers['cache-control'] || '', /no-store/, `${answer.url} may be kept`);
    }
    assert.ok(callbacks.length >= 5 && callbacks.every(answer => answer.status === 303 && /^\/#ravelry=[a-z_]+$/.test(answer.location)),
      `the callback only ever sends the browser on with one word: ${JSON.stringify(callbacks)}`);
    assert.ok(landings.length >= 5, `the pages the callback led to: ${landings.length}`);
    for (const landing of landings) assert.equal(landing.referer, '', `the page after the callback was asked with a Referer: ${landing.referer}`);
    for (const sent of referrers) assert.ok(!/\/callback|code=|state=/.test(sent.referer), `a Referer carried the callback: ${sent.url} ${sent.referer}`);
    assert.equal(new Set(authorizations.map(given => given.state)).size, authorizations.length, 'every authorization has its own state');
    assert.equal(new Set(authorizations.map(given => given.code_challenge)).size, authorizations.length, 'and its own PKCE challenge');
    assert.deepEqual(problems, []);
    fs.writeFileSync(path.join(output, 'steps.json'), JSON.stringify({ steps, authorizations: authorizations.length, callbacks, landings, answers: seen.length }, null, 1));
    console.log(`ravelry connection journey: ${steps.length} steps, ${authorizations.length} authorizations, ${seen.length} Ravelry answers read`);
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
