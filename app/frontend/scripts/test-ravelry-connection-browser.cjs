// ST-152: a member connects their own Ravelry account. An administrator sets up the OAuth 2.1 app (client ID, a secret
// that is never shown again, this server's https address and the exact redirect URI to copy). A member connects from
// My Account, Connections: on Ravelry's page they allow it or not, and back here they read how it went; the address
// keeps no code, state or outcome. Check asks Ravelry again; a refresh that Ravelry refuses asks the member to connect
// again, and connecting again works. An answer used twice changes nothing. Ravelry being down, slow or garbled is told
// as Ravelry's trouble, keeps the connection, and never makes the app think that this server is unreachable. The page
// that the callback leads to is asked for with no Referer, so its code and state go nowhere. Disconnect forgets it.
// ST-153: with no read-only key at all, Social and Community show Ravelry through the member's own connection; Social
// keeps them in one column at every width, Community side by side. When Ravelry turns the member's token down, Social
// says Connect again, which opens Connections once; moving on is respected, and another account signing in on the same
// page gets its own start page, never the first one's request.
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
const { place } = require('./places.cjs');   // ST-167 R2: Community in the read-only preview

const [base, upstream, output] = process.argv.slice(2);
const container = process.env.JOURNEY_CONTAINER || '';
const admin = { username: 'link-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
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
/** ST-165: what the invented Ravelry and its image hosts were asked, by request, never a token. */
const ravelryLog = () => execFileSync('docker', ['exec', container, 'sh', '-c', 'cat /tmp/fake-ravelry/log 2>/dev/null || true']).toString();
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
/** How many columns a grid lays out. */
const tracks = locator => locator.evaluate(grid => getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length);
/** Straight to a place of the app, as a saved place is opened (test-community-browser.cjs openView). */
async function openView(page, view, shown) {
  const me = (await (await page.request.get(`${base}/api/auth/me`)).json()).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.locator(shown).waitFor();
}
const wider = page => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
/** Social, through the menu as a person goes there: the app reopens where somebody last was, here Connections. */
async function home(page) {
  const item = page.viewportSize().width < 700 ? page.locator('.mobile-nav-item-main[data-nav=home]') : page.locator('.desktop-nav-item:visible', { hasText: 'Social' }).first();
  await item.click();
  await page.locator('[data-social-home]').waitFor();
}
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
      // ST-153: Social behind Connections asks Ravelry with the new connection too, refreshing the short token; that
      // answer comes first, so that the refusal below meets Check alone.
      const settled = page.waitForResponse(answer => answer.url() === `${base}/api/integrations/ravelry/discover`, { timeout: 10_000 }).catch(() => null);
      section = await throughRavelry(page, 'allow', 'connected');
      await settled;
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

    await step('ST-153: Social and Community show Ravelry through the member\'s own connection, with no read-only key', async () => {
      const operatorSees = await (await operator.request.get(`${base}/api/integrations/ravelry`)).json();
      assert.deepEqual(operatorSees, { enabled: false, source: '', reconnect: false }, 'no read-only key was ever set up in this run');
      for (const size of ['desktop', 'narrow']) {
        const page = await open(browser, size);
        assert.deepEqual(await (await page.request.get(`${base}/api/integrations/ravelry`)).json(), { enabled: true, source: 'account', reconnect: false });
        const listed = await (await page.request.get(`${base}/api/integrations/ravelry/discover`)).json();
        assert.deepEqual([listed.enabled, listed.items.length, listed.unavailable], [true, 6, ''], JSON.stringify(listed).slice(0, 600));
        await home(page);
        const suggestions = page.locator('[data-ravelry-suggestions]');
        await suggestions.locator('[data-ravelry-item]').first().waitFor().catch(async error => {
          await shot(page, `social-ravelry-missing-${size}`);
          const seen = await page.evaluate(() => ({ quiet: document.querySelector('[data-ravelry-quiet]')?.outerHTML || '', loading: Boolean(document.querySelector('[data-ravelry-loading]')),
            tab: document.querySelector('[role=tab][aria-selected=true]')?.getAttribute('data-tab') || '', offline: document.body.innerText.slice(0, 400) }));
          throw new Error(`${error.message}\n${JSON.stringify(seen)}`);
        });
        assert.equal(await suggestions.locator('[data-ravelry-item]').count(), 6, 'the two seeded searches, three each');
        assert.equal(await tracks(suggestions.locator('.ravelry-items')), 1, `${size}: Social keeps Ravelry in one column`);
        assert.equal(await page.locator('[data-ravelry-item] img').count(), 0, 'no picture from Ravelry');
        assert.ok(await wider(page) <= 0, `${size}: wider than the screen`);
        await shot(page, `social-ravelry-${size}`);
        if (size === 'desktop') {
          await openView(page, 'community', '.community-page');
          const from = page.locator('[data-ravelry-from]');
          await from.locator('[data-ravelry-item]').first().waitFor();
          assert.ok(await tracks(from.locator('.ravelry-items')) >= 2, 'Community keeps its grid');
          await shot(page, 'community-ravelry-desktop');
          // ST-181: in Community too, a Ravelry pattern opens its details here, as on Social, not only on Ravelry.
          const card = from.locator('[data-ravelry-item]').first();
          const id = await card.getAttribute('data-ravelry-item');
          await card.locator('[data-ravelry-details-of]').click();
          const details = page.locator(`[data-ravelry-details="${id}"][data-state=shown]`);
          await details.waitFor();
          await shot(page, 'community-ravelry-details-desktop');
          await page.keyboard.press('Escape');
          await details.waitFor({ state: 'detached' });
        }
        await page.context().close();
      }
    });

    await step('ST-164: Following shows what the member\'s own Ravelry friends did; Trending ranks Ravelry patterns by their favourites', async () => {
      for (const size of ['desktop', 'narrow']) {
        const page = await open(browser, size);
        // R2: Ravelry's first page holds only a kind this app leaves out, its second the two it shows. Asked here on the
        // narrow pass, after the wide one, so that the wide one's page 2 is not kept already (ST-165 trouble below).
        if (size !== 'desktop') {
          const first = await (await page.request.get(`${base}/api/integrations/ravelry/friends`)).json();
          assert.deepEqual([first.enabled, first.activities, first.page, first.pages], [true, [], 1, 2], 'a kind this app does not know is left out');
          const friends = await (await page.request.get(`${base}/api/integrations/ravelry/friends?page=2`)).json();
          assert.deepEqual([friends.enabled, friends.activities.map(item => [item.kind, item.title, item.friend.username, item.friend.url]), friends.unavailable],
            [true, [['queued_pattern', 'Invented queued shawl', 'invented_friend', 'https://www.ravelry.com/people/invented_friend'],
              ['added_favorite', 'Invented favourite hat', 'invented_friend', 'https://www.ravelry.com/people/invented_friend']], '']);
          assert.deepEqual(Object.keys(friends.activities[0]).sort(), ['at', 'friend', 'id', 'kind', 'title'], 'no photos, notes or other addresses');
        }
        // ST-165: the next pages come by themselves as the end of the feed is reached: each page is asked once. On the
        // wide screen Ravelry has trouble with page 2 once: the server says so in a plain answer, the cards and the
        // cursor stay, and the same page is asked once more by itself, and comes.
        if (size === 'desktop') flag('friends-trouble', true);
        const pages = [];
        page.on('request', request => { const found = /\/api\/integrations\/ravelry\/friends\?page=(\d+)/.exec(request.url()); if (found) pages.push(Number(found[1])); });
        await home(page);
        // Trending stands beside the feed on a wide screen; on a narrow one it opens from the feed's bar (ST-165).
        if (size !== 'desktop') {
          assert.equal(await page.locator('[data-trending-disclosure]').count(), 0, 'ST-165: no Trending row above the posts');
          await page.locator('[data-trending-open]').click();
        }
        const trending = size === 'desktop' ? page.locator('[data-trending-side]') : page.locator('[data-trending-sheet]');
        const favourites = trending.locator('[data-ravelry-favourite]');
        await favourites.first().waitFor();
        assert.equal(await favourites.count(), 5, 'the five most favourited');
        assert.match(await favourites.first().innerText(), /Favourites: 121/);
        if (size !== 'desktop') { await page.keyboard.press('Escape'); await trending.waitFor({ state: 'detached' }); }
        const show = async (value) => {
          const tab = page.locator(`[data-tab=${value}]:visible`);
          if (await tab.count()) await tab.click(); else await page.locator('[data-tab-select] select').selectOption(value);
        };
        await show('following');
        if (size === 'desktop') await page.locator('[data-feed-end=waiting]').waitFor();
        const activity = page.locator('[data-friend-activity]');
        // Newest first: no posts of followed people and nothing to show on Ravelry's first page, yet the feed goes on:
        // ST-165, the next page comes by itself, since the end of the feed is in view.
        await activity.nth(1).waitFor();
        assert.equal(await activity.count(), 2, 'the second page');
        await page.locator('[data-feed-end=end]').waitFor();
        assert.equal(await page.locator('[data-more]').count(), 0, 'nothing after the last page');
        await page.waitForTimeout(800);   // a loop would ask again meanwhile
        assert.deepEqual(pages, size === 'desktop' ? [1, 2, 2] : [1, 2], 'each page asked once, page 2 again after trouble: ' + JSON.stringify(pages));
        if (size === 'desktop') assert.match(ravelryLog(), /friends activity page 2 answered 503 once/);
        // Most liked first: Ravelry's friends keep their own group, which leads on in the same way.
        await page.locator('[data-sort-select] select').selectOption('liked');
        await show('all');
        await show('following');
        const group = page.locator('[data-ravelry-friends]');
        await group.locator('[data-friend-activity]').nth(1).waitFor();
        assert.equal(await group.locator('[data-friend-activity]').count(), 2);
        await group.locator('[data-feed-end=end]').waitFor();
        assert.equal(await page.locator('[data-more]').count(), 0);
        await page.locator('[data-sort-select] select').selectOption('newest');
        await activity.first().waitFor();
        assert.equal(await activity.count(), 2);
        assert.match(await activity.first().innerText(), /invented_friend queued a pattern/);
        assert.equal(await page.locator('[data-friend-activity] img').count(), 0, 'no picture from Ravelry');
        assert.ok(await wider(page) <= 0, `${size}: wider than the screen`);
        await shot(page, `social-friends-${size}`);
        await page.context().close();
      }
    });

    await step('ST-165: a Ravelry pattern opens its details here, asked only on opening, with the member\'s own connection', async () => {
      for (const size of ['desktop', 'narrow']) {
        const page = await open(browser, size);
        const asked = [], photosAsked = [];
        page.on('request', request => {
          const url = request.url();
          if (url.includes('/api/integrations/ravelry/patterns/')) (url.includes('/photos/') ? photosAsked : asked).push(url);
        });
        await home(page);
        const suggestions = page.locator('[data-ravelry-suggestions]');
        await suggestions.locator('[data-ravelry-item]').first().waitFor();
        await page.waitForTimeout(400);
        assert.equal(asked.length, 0, 'no details are asked for cards nobody opened');
        const card = suggestions.locator('[data-ravelry-item]').nth(1);
        const id = await card.getAttribute('data-ravelry-item');
        const opener = card.locator('[data-ravelry-details-of]');
        await opener.focus();
        await page.keyboard.press('Enter');
        const dialog = page.locator(`[data-ravelry-details="${id}"][data-state=shown]`);
        await dialog.waitFor();
        assert.equal(asked.length, 1, 'one request on opening');
        const fact = name => dialog.locator(`[data-fact=${name}] dd`).innerText();
        assert.equal(await fact('designer'), 'Invented designer');
        assert.equal(await fact('gauge'), '22 stitches and 30 rows to 4 inches (10 cm), stockinette');
        assert.equal(await fact('yardage'), '250 to 300 yards');
        assert.equal(await fact('weight'), 'DK');
        assert.deepEqual(await dialog.locator('[data-ravelry-description] p').allInnerTexts(),
          ['Invented notes for the details dialog.', '\u2022 Invented first step', '\u2022 Invented second step']);
        // ST-165: the photos on the reviewed hosts, asked of this server by number, written anew, with their own credit.
        // The one on another host and the one over plain http are left out.
        const photos = dialog.locator('[data-ravelry-photo]');
        await dialog.locator('[data-ravelry-photo][data-state=shown]').nth(1).waitFor();
        assert.deepEqual(await photos.evaluateAll(items => items.map(item => item.getAttribute('data-ravelry-photo'))), ['6', '7']);
        const pictures = dialog.locator('[data-ravelry-photo] img');
        const title = await page.locator('form.ravelry-details h2').first().innerText();
        assert.deepEqual(await pictures.evaluateAll(items => items.map(item => [item.src.startsWith('blob:'), item.alt, item.naturalWidth])),
          [[true, `Photo 1 of ${title}`, 64], [true, `Photo 2 of ${title}`, 64]]);
        assert.deepEqual(await dialog.locator('[data-ravelry-photo] figcaption').allInnerTexts(), ['Photo: Invented photographer']);
        assert.deepEqual(photosAsked.map(url => new URL(url).pathname).sort(),
          [`/api/integrations/ravelry/patterns/${id}/photos/6`, `/api/integrations/ravelry/patterns/${id}/photos/7`]);
        const served = await page.request.get(photosAsked[0]);
        assert.deepEqual([served.status(), served.headers()['content-type'], served.headers()['cache-control'], served.headers()['x-content-type-options']],
          [200, 'image/jpeg', 'private, no-store', 'nosniff']);
        const hosts = ravelryLog().split('\n').filter(line => line.startsWith('image host:'));
        assert.ok(hosts.length >= 2 && hosts.every(line => /^image host: images4-[af]\.ravelrycache\.com \/uploads\/invented\/\d+\/[67]\.jpg$/.test(line)), hosts.join('; '));
        const whole = await page.locator('form.ravelry-details').evaluate(box => box.outerHTML);
        assert.ok(!whole.includes('zz-never-crosses-zz'), 'no script, link, photo address, caption, PDF or personal attribute crossed');
        assert.ok(!whole.includes('ravelrycache'), 'no image host address reaches the browser');
        const link = page.locator('[data-ravelry-details-open]');
        assert.equal(await link.getAttribute('href'), `https://www.ravelry.com/patterns/library/invented-${id}`);
        assert.equal(await link.getAttribute('target'), '_blank');
        assert.ok(await wider(page) <= 0, `${size}: the details are wider than the screen`);
        await shot(page, `ravelry-details-${size}`);
        await measured(page, `Ravelry details, ${size}`);
        await page.keyboard.press('Escape');
        await dialog.waitFor({ state: 'detached' });
        assert.equal(await page.evaluate(() => document.activeElement?.getAttribute('data-ravelry-details-of')), id, 'the focus returns to the card');
        // The card's own link still goes to Ravelry, and opening the card again asks again (Ravelry says max-age=0).
        assert.equal(await card.locator('.ravelry-item-link').getAttribute('target'), '_blank');
        // From Trending too.
        if (size !== 'desktop') await page.locator('[data-trending-open]').click();
        const favourite = page.locator(size === 'desktop' ? '[data-trending-side] [data-ravelry-details-of]' : '[data-trending-sheet] [data-ravelry-details-of]').first();
        const favouriteId = await favourite.getAttribute('data-ravelry-details-of');
        await favourite.click();
        await page.locator(`[data-ravelry-details="${favouriteId}"][data-state=shown]`).waitFor();
        assert.equal(asked.length, 2);
        await page.keyboard.press('Escape');
        if (size === 'narrow') {
          // Details that come after their dialog closed are dropped: nothing opens again and no photo is asked for.
          let release;
          await page.route(`**/api/integrations/ravelry/patterns/${id}`, route => { release = () => route.continue(); });
          const photosBefore = photosAsked.length;
          if (await page.locator('[data-trending-sheet]').count()) { await page.keyboard.press('Escape'); await page.locator('[data-trending-sheet]').waitFor({ state: 'detached' }); }
          await opener.click();
          await page.waitForFunction(() => document.querySelector('[data-ravelry-details][data-state=loading]'));
          await page.keyboard.press('Escape');
          await page.locator('[data-ravelry-details]').waitFor({ state: 'detached' });
          release();
          await page.waitForTimeout(800);
          assert.equal(await page.locator('[data-ravelry-details]').count(), 0, 'a late answer opened nothing');
          assert.equal(photosAsked.length, photosBefore, 'nor asked for its photos');
          await page.unroute(`**/api/integrations/ravelry/patterns/${id}`);
          // A photo whose answer comes after the member disconnected is not shown: the server checks the connection
          // when the photo is asked for and again once it came.
          let releasePhoto;
          await page.route(`**/api/integrations/ravelry/patterns/${id}/photos/6`, route => { releasePhoto = () => route.continue(); });
          await opener.click();
          await page.locator(`[data-ravelry-details="${id}"][data-state=shown]`).waitFor();
          await page.waitForFunction(() => document.querySelector('[data-ravelry-photo="6"][data-state=loading]'));
          const gone = await page.request.delete(`${base}/api/integrations/ravelry/connection`, { headers: await token(page.context()) });
          assert.equal(gone.status(), 200, await gone.text());
          releasePhoto();
          await page.locator('[data-ravelry-photo="6"][data-state=failed]').waitFor();
          assert.equal(await page.locator('[data-ravelry-photo="6"] img').count(), 0);
          await shot(page, 'ravelry-details-photo-after-disconnect-narrow');
          await page.keyboard.press('Escape');
          await page.unroute(`**/api/integrations/ravelry/patterns/${id}/photos/6`);
          await page.context().close();
          const again = await open(browser, 'narrow');   // Ana connects again; the journey goes on connected
          await connections(again);
          await throughRavelry(again, 'allow', 'connected');
          await again.context().close();
          continue;
        }
        await page.context().close();
      }
    });

    await step('ST-153: Ravelry turns the token down; Social says Connect again, which opens Connections once', async () => {
      flag('api-refuse', true);
      const cleared = await operator.request.delete(`${base}/api/admin/integrations/ravelry/cache`, { headers: await token(operator.context()) });
      assert.equal(cleared.status(), 200, await cleared.text());   // so that Ravelry is asked again, and not a kept answer read
      const page = await open(browser, 'desktop');
      await home(page);
      const quiet = page.locator('[data-ravelry-quiet="reconnect"]');
      await quiet.waitFor();
      assert.equal(await page.locator('[data-ravelry-item]').count(), 0, 'nothing of what was found before');
      await shot(page, 'social-connect-again-desktop');
      await quiet.locator('button').click();
      await page.locator('[data-account-panel="connections"] [data-ravelry-state="reconnect"]').waitFor();
      // Moving on is respected: back on Social, Connections does not come back by itself.
      await home(page);
      await quiet.waitFor();
      await page.waitForTimeout(800);
      assert.equal(await page.locator('[data-account-panel="connections"]').count(), 0, 'Connections opened again by itself');
      flag('api-refuse', false);
      await page.context().close();
    });

    await step('ST-153 320: another account signing in on the same page gets its own start page, not the first one\'s request', async () => {
      await addMember(operator, ben);
      const page = await open(browser, 'narrow');
      await home(page);
      const quiet = page.locator('[data-ravelry-quiet="reconnect"]');
      await quiet.waitFor();
      await quiet.locator('button').click();
      await page.locator('[data-ravelry-connection] [data-ravelry-state="reconnect"]').waitFor();
      await page.locator('.mobile-nav-item-main').last().click();
      await page.locator('.app-menu-logout').click();
      await page.locator('.login-page #username').fill(ben.username);
      await page.locator('.login-page #password').fill(ben.password);
      await page.locator('.login-btn').click();
      await page.locator('.app-shell').waitFor();
      // ST-164: Ben's own start page, My Library: nobody chose another one for him.
      await page.locator('[data-workshop=library]').waitFor();
      await page.waitForTimeout(800);
      assert.equal(await page.locator('.settings-page').count(), 0, "Ben was sent to Ana's Connections");
      assert.equal(await page.locator('[data-ravelry-quiet], [data-ravelry-item]').count(), 0, 'Ben has no connection and there is no read-only key');
      assert.ok(await wider(page) <= 0, '320: wider than the screen');
      await shot(page, 'second-account-start-320');
      await page.context().close();
      const again = await open(browser, 'narrow');   // Ana connects again; the journey goes on connected
      await connections(again);
      await throughRavelry(again, 'allow', 'connected');
      await again.context().close();
    });

    await step('Favourites: My Library offers the member\'s own Ravelry favourites, a page at a time, with their details', async () => {
      for (const size of ['desktop', 'narrow']) {
        const page = await open(browser, size);
        const pages = [];
        page.on('request', request => { const found = /\/api\/integrations\/ravelry\/favorites\?page=(\d+)/.exec(request.url()); if (found) pages.push(Number(found[1])); });
        // On the wide screen Ravelry has trouble with page 2 once: the cards stay and the same page is asked again.
        if (size === 'desktop') flag('favorites-trouble', true);
        await openView(page, 'recipes', '[data-pattern-select]');
        const choice = page.locator('[data-pattern-select]');
        await choice.locator('option[value=ravelryFavorites]').waitFor({ state: 'attached' });
        await choice.selectOption('ravelryFavorites');
        const list = page.locator('[data-ravelry-favorites]');
        await list.waitFor();
        assert.equal(await page.locator('[data-library-heading]').innerText(), 'Ravelry favourites');
        const cards = list.locator('[data-ravelry-item]');
        await cards.nth(3).waitFor();
        await list.locator('[data-feed-end=end]').waitFor();
        await page.waitForTimeout(800);   // a loop would ask again meanwhile
        // ST-166: three pages; the second holds only a yarn, shows nothing, and the list still goes on to the third.
        assert.equal(await cards.count(), 4, 'two patterns on the first and third pages, and no yarn');
        assert.deepEqual(pages, size === 'desktop' ? [1, 2, 2, 3] : [1, 2, 3], 'each page once, page 2 again after trouble: ' + JSON.stringify(pages));
        if (size === 'desktop') assert.match(ravelryLog(), /favorites page 2 answered 503 once/);
        assert.match(ravelryLog(), /favorites page 1 size 24 types pattern/);
        const first = cards.first();
        assert.equal(await first.getAttribute('data-ravelry-item'), '501');
        assert.match(await first.innerText(), /Invented favourite 501/);
        assert.match(await first.innerText(), /Designed by Invented favourite designer/);
        assert.match(await first.innerText(), /Saved Dec 1, 2026/);
        assert.equal(await list.locator('img').count(), 0, 'no picture on the cards');
        assert.match(await list.locator('[data-favorites-total]').innerText(), /Saved on Ravelry: 5/);
        // The details open in this page's own dialog, asked only on opening.
        await first.locator('[data-ravelry-details-of]').click();
        await page.locator('[data-ravelry-details="501"][data-state=shown]').waitFor();
        await page.keyboard.press('Escape');
        await page.locator('[data-ravelry-details]').waitFor({ state: 'detached' });
        assert.ok(await wider(page) <= 0, `${size}: wider than the screen`);
        await shot(page, `favorites-${size}`);
        // A reload opens the favourites again.
        await page.reload();
        await page.locator('[data-ravelry-favorites] [data-ravelry-item]').nth(3).waitFor();
        assert.equal(await page.locator('[data-pattern-select]').inputValue(), 'ravelryFavorites');
        await page.context().close();
      }
      // ST-166 R1: the connection goes (in another tab, say) while page 2 waits for its retry. The retry's real answer,
      // "not connected", clears the cards and the cursor and shows the way to connect; then connecting again works.
      {
        const cleared = await operator.request.delete(`${base}/api/admin/integrations/ravelry/cache`, { headers: await token(operator.context()) });
        assert.equal(cleared.status(), 200, await cleared.text());   // so that page 2 is asked of Ravelry again
        flag('favorites-trouble', true);
        const page = await open(browser, 'desktop');
        await openView(page, 'ravelryFavorites', '[data-ravelry-favorites] [data-ravelry-item] >> nth=0');
        await page.locator('[data-ravelry-favorites] [data-feed-end=waiting]').waitFor();
        const gone = await page.request.delete(`${base}/api/integrations/ravelry/connection`, { headers: await token(page.context()) });
        assert.equal(gone.status(), 200, await gone.text());
        const connect = page.locator('[data-ravelry-favorites] [data-favorites-quiet="none"]', { hasText: 'Connect your own Ravelry account' });
        await connect.waitFor({ timeout: 30_000 });
        assert.equal(await page.locator('[data-ravelry-favorites] [data-ravelry-item]').count(), 0, 'no card of the old connection stays');
        assert.equal(await page.locator('[data-ravelry-favorites] [data-more], [data-ravelry-favorites] [data-feed-end]').count(), 0, 'no More');
        assert.match(ravelryLog(), /favorites page 2 answered 503 once/);
        await shot(page, 'favorites-connection-gone-desktop');
        await connect.locator('button').click();
        const section = page.locator('[data-ravelry-connection]');
        await section.waitFor();
        await throughRavelry(page, 'allow', 'connected');
        await section.locator('[data-ravelry-state="connected"]').waitFor();
        await page.context().close();
      }
      // A member without a Ravelry connection is not offered it, and opening it anyway says how to connect.
      const page = await open(browser, 'narrow', ben);
      await openView(page, 'recipes', '[data-pattern-select]');
      await page.waitForTimeout(600);
      assert.equal(await page.locator('[data-pattern-select] option[value=ravelryFavorites]').count(), 0, 'not offered without a connection');
      await openView(page, 'ravelryFavorites', '[data-favorites-quiet="none"], [data-favorites-quiet]');
      assert.equal(await page.locator('[data-ravelry-favorites] [data-ravelry-item]').count(), 0);
      assert.match(await page.locator('[data-ravelry-favorites]').innerText(), /Connect your own Ravelry account to see the patterns you favorited there/);
      await shot(page, 'favorites-not-connected-narrow');
      await page.context().close();
    });

    // ST-167: large covers for the member's own connection, endless Ravelry and Community, and a disconnect while more
    // is on its way. The invented Ravelry gives three pages per seed, documented photos and publication days (st167).
    const coverAsks = page => {
      const asked = [];
      page.on('request', request => { const found = /\/api\/integrations\/ravelry\/covers\/(\w+)\/(\d+)\/(\d+)\/(\d+)$/.exec(request.url()); if (found) asked.push({ from: found[1], page: Number(found[2]), item: Number(found[3]), photo: Number(found[4]) }); });
      return asked;
    };
    const covers = page => page.evaluate(() => [...document.querySelectorAll('[data-cover]')].map(box => {
      const card = box.closest('[data-ravelry-item], [data-friend-activity]');
      const { top, height } = box.getBoundingClientRect();
      return { photo: Number(box.getAttribute('data-cover')), item: Number(card?.getAttribute('data-ravelry-item') || card?.getAttribute('data-friend-activity')),
        state: box.getAttribute('data-cover-state'), top, height };
    }));
    const wheelTo = async (page, target) => {   // the reader's own scrolling, as a wheel does it
      for (let n = 0; n < 40; n += 1) {
        await page.mouse.wheel(0, 500);
        await page.waitForTimeout(60);
        if (await target()) return;
      }
    };
    const fresh = async () => {
      const cleared = await operator.request.delete(`${base}/api/admin/integrations/ravelry/cache`, { headers: await token(operator.context()) });
      assert.equal(cleared.status(), 200, await cleared.text());
    };
    flag('st167', true);
    await fresh();

    await step('ST-167: covers come only near the screen, in the card\'s own picture box (ST-192), and only with the member\'s own connection', async () => {
      {   // Without a connection: no picture, and nothing asked for one.
        const page = await open(browser, 'narrow', ben);
        const asked = coverAsks(page);
        await home(page);
        await page.waitForTimeout(800);
        assert.equal(await page.locator('[data-cover]').count(), 0);
        assert.deepEqual(asked, []);
        await page.context().close();
      }
      for (const size of ['narrow', 'large', 'desktop']) {
        const page = await open(browser, size);
        const asked = coverAsks(page);
        // At 320 the crochet search has trouble with page 2 once, which endless loading asks for by itself.
        if (size === 'narrow') flag('seed-trouble', true);
        await home(page);
        await page.locator('[data-cover-state=shown]').first().waitFor();
        await page.waitForTimeout(500);
        const height = page.viewportSize().height;
        const now = await covers(page);
        assert.ok(now.length >= 4, `covers on the cards: ${JSON.stringify(now)}`);
        assert.equal(await page.locator('[data-ravelry-item="303"] [data-cover], [data-ravelry-item="403"] [data-cover]').count(), 0, 'a photo on another host is no cover');
        // Once the page has settled: every cover near the screen was asked for, and (at 320) one far below was not yet.
        // A card is judged where it stands now; one asked while posts above it were still coming may stand lower now.
        const near = () => covers(page).then(boxes => boxes.filter(box => box.top < height + 300 && box.top + box.height > -300));
        for (const box of await near()) assert.ok(asked.some(one => one.photo === box.photo), `${size}: cover ${box.photo} near the screen was not asked: ${JSON.stringify(box)}`);
        if (size === 'narrow') {
          const far = now.filter(box => box.top > height + 400 + 300 && !asked.some(one => one.photo === box.photo));
          assert.ok(far.length > 0, `320: a cover far below waits until it comes near (${asked.length} asked of ${now.length}): ${JSON.stringify(now)}`);
        }
        // Its box is there before the picture comes, so the card does not move when it does. ST-192: the picture box of a
        // pattern in My patterns' list (3:4, or taller with the card), whatever the photo's own shape (these are 4:5 and
        // 3:2), and filled by it.
        const first = now.find(entry => entry.state === 'shown');
        const card = page.locator(`[data-cover="${first.photo}"]`);
        const [shape, fills] = await card.evaluate(box => { const own = box.getBoundingClientRect(), thumb = box.closest('.recipe-card-thumb')?.getBoundingClientRect();
          return [own.width / own.height, Boolean(thumb) && Math.abs(own.width - thumb.width) < 1 && Math.abs(own.height - thumb.height) < 1]; });
        assert.ok(shape <= 0.78 && shape > 0.3, `not the card's picture box: ${shape}`);
        assert.ok(fills, 'the cover fills the card\'s picture box');
        assert.match(await card.locator('img').getAttribute('src'), /^blob:/, 'shown from this browser\'s memory, never a Ravelry address');
        assert.equal(await card.locator('img').getAttribute('alt'), `Photo of ${await page.locator(`[data-ravelry-item]:has([data-cover="${first.photo}"]) .recipe-card-title`).innerText()}`);
        // ST-192: the photographer's credit stands under the facts, as the picture of a list card is too small to carry it.
        if (first.photo === 3010) assert.match(await page.locator(`[data-ravelry-item]:has([data-cover="${first.photo}"]) .ravelry-photo-credit`).innerText(), /Photo: Invented photographer 301/);
        assert.equal(await page.locator('.social-list [data-cover] figcaption').count(), 0, 'no credit over a list card\'s picture');
        for (const link of await page.locator('[data-ravelry-item] .ravelry-item-link').all()) {
          const box = await link.boundingBox();
          if (box) assert.ok(box.height >= 44, `Open on Ravelry is ${box.height}px tall`);
        }
        assert.ok(await wider(page) <= 0, `${size}: wider than the screen`);
        await shot(page, `st167-social-covers-${size}`);
        if (size === 'narrow') {
          // Endless: the crochet page 2 met trouble; the knitting page came, crochet keeps its page and is asked once
          // more by itself a little later. The reader scrolls down meanwhile: that later page's newer day stands above
          // them, and the card at the top of their screen stays where it was.
          const anchorAt = async () => page.evaluate(() => {
            const card = [...document.querySelectorAll('[data-ravelry-item]')].find(one => one.getBoundingClientRect().top > 0);
            return card ? { id: card.getAttribute('data-ravelry-item'), top: card.getBoundingClientRect().top } : null;
          });
          await page.waitForFunction(() => document.querySelector('[data-ravelry-item="411"]'), null, { timeout: 20_000 });
          assert.match(ravelryLog(), /crochet search page 2 answered 503 once/);
          // The page is asked again as the reader comes to the end of the feed, under the Suggestions. ST-192: with list
          // cards the whole first page is short enough that the end may be near at once, and the page already asked again.
          const early = await page.locator('[data-ravelry-item="311"]').count() > 0;
          await wheelTo(page, async () => page.evaluate(() => { const end = document.querySelector('[data-feed-end]'); return Boolean(end) && end.getBoundingClientRect().top < innerHeight; }));
          await page.waitForTimeout(150);
          const before = await anchorAt();
          await page.locator('[data-ravelry-item="311"]').waitFor({ state: 'attached', timeout: 20_000 });
          await page.waitForTimeout(300);
          const log = ravelryLog();
          assert.match(log, /crochet search page 2 answered 503 once/);
          assert.equal((log.match(/api: crochet search page 2\n/g) || []).length, 2, 'crochet page 2 asked again, once');
          assert.equal((log.match(/api: knitting search page 2\n/g) || []).length, 1, 'knitting page 2 not asked twice');
          const sorted = await page.evaluate(() => [...document.querySelectorAll('.social-list [data-ravelry-item]')].map(card => card.getAttribute('data-ravelry-item')));
          assert.ok(sorted.indexOf('311') > -1 && sorted.indexOf('311') < sorted.indexOf('301'), `a later page's newer day stands above: ${sorted}`);
          const after = await page.evaluate(id => document.querySelector(`[data-ravelry-item="${id}"]`)?.getBoundingClientRect().top ?? null, before.id);
          await page.waitForTimeout(600);
          for (const box of await near()) assert.ok(asked.some(one => one.photo === box.photo), `320, scrolled: cover ${box.photo} near the screen was not asked`);
          if (!early) assert.ok(after !== null && Math.abs(after - before.top) <= 4, `the card at the top of the screen stays where it was: ${before.top} -> ${after}`);
          console.log(`320 later page came ${early ? 'before scrolling: the anchor check did not apply' : 'while scrolling: the card at the top stayed'}`);
          await shot(page, 'st167-social-later-pages-narrow');
        }
        if (size === 'desktop') {
          // The keyboard alone: the name opens the details, and More loads the next page.
          const name = page.locator('[data-ravelry-details-of]').first();
          await name.focus();
          await page.keyboard.press('Enter');
          await page.locator('[data-ravelry-details][data-state=shown]').waitFor();
          await page.keyboard.press('Escape');
          await page.locator('[data-ravelry-details]').waitFor({ state: 'detached' });
          const more = page.locator('[data-more]');
          if (await more.count()) {
            const nextPages = [];
            page.on('request', request => { if (/\/api\/integrations\/ravelry\/discover\?after=|\/api\/social\/timeline\?.*before=/.test(request.url())) nextPages.push(request.url()); });
            await more.focus();
            await page.keyboard.press('Enter');
            await page.waitForTimeout(1500);
            assert.ok(nextPages.length >= 1, 'More, by keyboard, asks the next page');
          }
        }
        await page.context().close();
      }
      for (const seen of (await Promise.all(answers)).filter(Boolean)) assert.ok(!/ravelrycache|caption_html/.test(seen.text), `${seen.url} names a picture's address`);
    });

    await step('ST-167: in date order the end of the Feed stands after the patterns without a day, and four pages come by scrolling to the last card', async () => {
      await fresh();
      flag('seed-undated', true);
      const since = ravelryLog().length;
      const page = await open(browser, 'narrow');
      await home(page);
      const cards = page.locator('[data-ravelry-suggestions] [data-ravelry-item]');
      await cards.first().waitFor();
      const ends = [];
      for (let n = 0; n < 60 && !(await page.locator('[data-feed-end=end]').count()); n += 1) {
        // As a reader does: on to the last card shown, and a little further.
        await cards.last().scrollIntoViewIfNeeded();
        await page.mouse.wheel(0, 500);
        await page.waitForTimeout(250);
        ends.push(await page.evaluate(() => {
          const end = document.querySelector('[data-feed-end]');
          const all = document.querySelectorAll('[data-ravelry-item]');
          const last = all[all.length - 1];
          return { count: document.querySelectorAll('[data-feed-end]').length,
            after: Boolean(end && last && last.compareDocumentPosition(end) & Node.DOCUMENT_POSITION_FOLLOWING) };
        }));
      }
      await page.locator('[data-feed-end=end]').waitFor();
      assert.ok(ends.length && ends.every(one => one.count === 1 && one.after), `one end, always after the last card: ${JSON.stringify(ends)}`);
      const log = ravelryLog().slice(since);
      for (const craft of ['crochet', 'knitting']) {
        for (const n of [1, 2, 3, 4]) assert.equal((log.match(new RegExp(`api: ${craft} search page ${n}\\n`, 'g')) || []).length, 1, `${craft} page ${n} once`);
        assert.doesNotMatch(log, new RegExp(`api: ${craft} search page 5`));
      }
      assert.equal(await cards.count(), 24, 'four pages of three, of each seed, all without a day');
      assert.equal(await page.locator('.social-list [data-ravelry-item]').count(), 0, 'none of them gets a day it does not have');
      const last = await cards.last().boundingBox();
      const end = await page.locator('[data-feed-end=end]').boundingBox();
      assert.ok(end.y >= last.y + last.height - 1, `the end is under the last card: ${JSON.stringify({ last, end })}`);
      assert.match(await page.locator('[data-feed-end=end]').innerText(), /everything for now/);
      await shot(page, 'st167-feed-end-undated-narrow');
      await page.context().close();
      flag('seed-undated', false);
      await fresh();
    });

    await step('ST-167: a connection made anew before a later page starts the list again, and nothing of the old one is added', async () => {
      await fresh();
      const page = await open(browser, 'large');
      const asks = [];
      const named = [];
      const held = [];
      let release;
      const gate = new Promise(resolve => { release = resolve; });
      // Page 2 is held in this browser until the connection was made anew elsewhere: the server meets it only after.
      await page.route(/\/api\/integrations\/ravelry\/discover\?after=/, async route => { held.push(route.request().url()); await gate; await route.continue(); });
      page.on('request', request => { const found = /\/api\/integrations\/ravelry\/discover(?:\?after=([0-9.]+))?$/.exec(request.url()); if (found) asks.push(found[1] ?? 'first'); });
      page.on('response', response => { if (/\/api\/integrations\/ravelry\/discover/.test(response.url())) named.push(response.json().then(body => body.connection ?? null, () => null)); });
      await home(page);
      await page.locator('[data-cover-state=shown]').first().waitFor();
      await wheelTo(page, async () => held.length > 0);
      assert.deepEqual(asks, ['first', '2.2']);
      const before = await page.locator('[data-cover-state=shown] img').evaluateAll(images => images.map(image => image.getAttribute('src')));
      const other = await open(browser, 'desktop');
      const section = await connections(other);
      await section.locator('button', { hasText: 'Disconnect' }).click();
      await section.locator('[role=group] button', { hasText: 'Disconnect' }).click();
      await section.locator('[data-ravelry-state="none"]').waitFor();
      await throughRavelry(other, 'allow', 'connected');
      await other.context().close();
      const again = page.waitForResponse(response => /\/api\/integrations\/ravelry\/discover$/.test(response.url()), { timeout: 20_000 });
      release();
      await again;
      await page.locator('[data-cover-state=shown]').first().waitFor();
      assert.deepEqual(asks.slice(0, 3), ['first', '2.2', 'first'], 'the later page of the new connection: the list from its first page');
      const said = await Promise.all(named.slice(0, 3));
      assert.ok(said.every(one => /^account:[0-9a-f]{20}$/.test(one)) && said[0] !== said[1] && said[1] === said[2], JSON.stringify(said));
      const ids = await page.evaluate(() => [...document.querySelectorAll('[data-ravelry-item]')].map(card => card.getAttribute('data-ravelry-item')));
      assert.equal(new Set(ids).size, ids.length, `no card twice: ${ids}`);
      assert.ok(ids.includes('301'), 'the first page of the new connection');
      const after = await page.locator('[data-cover-state=shown] img').evaluateAll(images => images.map(image => image.getAttribute('src')));
      assert.ok(before.length && after.length && after.every(src => !before.includes(src)), `no picture of the old connection is shown again: ${JSON.stringify({ before, after })}`);
      assert.equal(await page.locator('.project-error[role=alert]').count(), 0);
      await page.unroute(/\/api\/integrations\/ravelry\/discover\?after=/);
      await page.context().close();
    });

    await step('ST-167: Community comes a page at a time, filters and words apply without a Search, then Ravelry goes on', async () => {
      const headers = await token(operator.context());
      for (let n = 0; n < 30; n += 1) {
        const made = await operator.request.post(`${base}/api/admin/community`, { headers, data: { key: `st167-invented-${n}`, title: `Invented cowl ${String(n).padStart(2, '0')}`,
          summary: 'An invented pattern for paging.', content: 'Row 1: invented.\n', format: 'plain', craft: n % 3 ? 'crochet' : 'knitting', language: 'en', tested: false,
          details: { difficulty: n % 2 ? 'easy' : 'intermediate', terminology: 'us' }, attribution: 'Invented designer', permission: 'Invented for this test.',
          terms_name: 'Invented terms', terms: 'Invented terms for this test.' } });
        assert.equal(made.status(), 200, await made.text());
        const entry = await made.json();
        const shown = await operator.request.put(`${base}/api/admin/community/state/${entry.id}`, { headers, data: { action: 'publish', revision: entry.revision, version: 1 } });
        assert.equal(shown.status(), 200, await shown.text());
      }
      const page = await open(browser, 'narrow');
      const bodies = [];
      page.on('request', request => {
        if (request.url() === `${base}/api/community/page`) bodies.push(JSON.parse(request.postData() || '{}'));
        if (/\/api\/integrations\/ravelry\/search/.test(request.url())) problems.push('typed words went to Ravelry');
      });
      await openView(page, 'community', '.community-page [data-entry] >> nth=0');
      const cards = page.locator('.community-list [data-entry]');
      assert.equal(await cards.count(), 24, 'the first page');
      await wheelTo(page, async () => (await cards.count()) > 24);
      await page.waitForFunction(() => document.querySelectorAll('.community-list [data-entry]').length === 36);
      assert.ok(bodies.some(body => typeof body.after === 'string'), 'the next page by its cursor');
      // A filter applies at once, and asks for its own first page.
      bodies.length = 0;
      for (let n = 0; n < 30 && await page.evaluate(() => scrollY > 0); n += 1) await page.mouse.wheel(0, -800);   // the bar comes back on the way up
      await page.locator('[data-filters]').click();
      await page.locator('select[data-filter=craft]').selectOption('knitting');
      await page.waitForFunction(() => [...document.querySelectorAll('.community-list [data-entry]')].every(card => card.getAttribute('data-craft') === 'knitting'));
      await page.waitForTimeout(600);
      assert.ok(bodies.length >= 1 && bodies.every(body => body.craft === 'knitting' && !body.after), JSON.stringify(bodies));
      // Words too, with no Search to press, and never to Ravelry.
      bodies.length = 0;
      await page.locator('.community-search input[type=search]').fill('cowl 0');
      await page.waitForTimeout(900);
      assert.ok(bodies.length >= 1 && bodies.at(-1).words === 'cowl 0' && bodies.at(-1).craft === 'knitting', JSON.stringify(bodies));
      assert.ok(!/query/.test(ravelryLog()), 'no words were sent to Ravelry');
      await shot(page, 'st167-community-filtered-narrow');
      await page.context().close();
      // Desktop: the whole catalog, then Ravelry's pages under it, with their covers.
      const wide = await open(browser, 'desktop');
      await openView(wide, 'community', '.community-page [data-entry] >> nth=0');
      await wheelTo(wide, async () => (await wide.locator('.community-list [data-entry]').count()) === 36);
      assert.equal(await wide.locator('.community-list [data-entry]').count(), 36, 'the catalog\'s pages first');
      await wheelTo(wide, async () => (await wide.locator('[data-ravelry-from] [data-cover-state=shown]').count()) > 0);
      await wide.locator('[data-ravelry-from] [data-cover-state=shown]').first().waitFor();
      await shot(wide, 'st167-community-covers-desktop');
      await wide.context().close();
    });

    await step('ST-167 R3: an answer for an earlier choice, come during the pause for the new one, changes nothing, nor is its cursor used', async () => {
      const headers = await token(operator.context());
      for (let n = 0; n < 10; n += 1) {   // crochet holds more than a page, so its own next page comes after the race
        const made = await operator.request.post(`${base}/api/admin/community`, { headers, data: { key: `st167-r3-crochet-${n}`, title: `Invented shawl ${n}`,
          summary: 'An invented pattern for paging.', content: 'Row 1: invented.\n', format: 'plain', craft: 'crochet', language: 'en', tested: false,
          details: { difficulty: 'easy', terminology: 'us' }, attribution: 'Invented designer', permission: 'Invented for this test.',
          terms_name: 'Invented terms', terms: 'Invented terms for this test.' } });
        assert.equal(made.status(), 200, await made.text());
        const entry = await made.json();
        const shown = await operator.request.put(`${base}/api/admin/community/state/${entry.id}`, { headers, data: { action: 'publish', revision: entry.revision, version: 1 } });
        assert.equal(shown.status(), 200, await shown.text());
      }
      const page = await open(browser, 'desktop');
      const asked = [];   // every page asked: its body, and when
      page.on('request', request => { if (request.url() === `${base}/api/community/page`) asked.push({ body: JSON.parse(request.postData() || '{}'), at: Date.now() }); });
      let release, held = null;
      const gate = new Promise(resolve => { release = resolve; });
      await page.route(`${base}/api/community/page`, async route => {
        const body = JSON.parse(route.request().postData() || '{}');
        if (body.craft !== 'knitting' || held) return route.continue();
        const response = await route.fetch();   // the server's answer for the earlier choice, held in this browser
        held = { next: (await response.json()).next };
        await gate;
        held.at = Date.now();
        return route.fulfill({ response });
      });
      await openView(page, 'community', '.community-page [data-entry] >> nth=0');
      const cards = page.locator('.community-list [data-entry]');
      const before = await cards.evaluateAll(all => all.map(card => card.getAttribute('data-entry')));
      await page.locator('[data-filters]').click();
      await page.locator('select[data-filter=craft]').selectOption('knitting');
      for (let n = 0; n < 50 && !held; n += 1) await page.waitForTimeout(100);
      assert.ok(held, 'the knitting page was asked and is held');
      // Crochet is chosen; the knitting answer comes during the pause before the crochet page is asked.
      await page.locator('select[data-filter=craft]').selectOption('crochet');
      const chosen = Date.now();
      release();
      await page.waitForTimeout(120);
      const during = await cards.evaluateAll(all => all.map(card => [card.getAttribute('data-entry'), card.getAttribute('data-craft')]));
      assert.ok(held.at && held.at - chosen < 250, `the earlier answer came within the pause: ${held.at - chosen} ms`);
      assert.ok(during.length > 0 && during.every(([id, craft]) => craft === 'crochet' && before.includes(id)),
        `meanwhile the earlier list, narrowed here; nothing of the knitting answer: ${JSON.stringify(during)}`);
      await page.waitForFunction(() => [...document.querySelectorAll('.community-list [data-entry]')].every(card => card.getAttribute('data-craft') === 'crochet'));
      await page.waitForTimeout(700);
      const crochet = asked.filter(one => one.body.craft === 'crochet');
      assert.ok(crochet.length >= 1 && !crochet[0].body.after && crochet[0].at > held.at, `then the crochet page, after it: ${JSON.stringify(asked)}`);
      assert.ok(asked.every(one => !held.next || one.body.after !== held.next), 'the knitting cursor is never used');
      assert.equal(await page.locator('select[data-filter=craft]').inputValue(), 'crochet');
      // Its own next page comes normally, as the reader goes on.
      assert.equal(await cards.count(), 24, 'the first crochet page');
      await wheelTo(page, async () => asked.some(one => one.body.craft === 'crochet' && one.body.after));
      const later = asked.find(one => one.body.craft === 'crochet' && one.body.after);
      assert.ok(later && later.body.after !== held.next, `the crochet list goes on by its own cursor: ${JSON.stringify(asked)}`);
      await page.waitForFunction(() => document.querySelectorAll('.community-list [data-entry]').length > 24);
      const ids = await cards.evaluateAll(all => all.map(card => [card.getAttribute('data-entry'), card.getAttribute('data-craft')]));
      assert.ok(new Set(ids.map(([id]) => id)).size === ids.length && ids.every(([, craft]) => craft === 'crochet'), 'its next page, no card twice');
      fs.writeFileSync(path.join(output, 'st167-r3-race.json'), JSON.stringify({ heldNext: held.next, msAfterChoice: held.at - chosen, during: during.length, shownAfter: ids.length, asked }));
      await page.unroute(`${base}/api/community/page`);
      await page.context().close();
    });

    await step('ST-167 R2: guests browse a page at a time, choose without addresses, and are shut out when guests are', async () => {
      const headers = await token(operator.context());
      const policy = async on => {
        const { effective: _, ...now } = await (await operator.request.get(`${base}/api/admin/access`, { headers })).json();
        const changed = await operator.request.put(`${base}/api/admin/access`, { headers, data: { ...now, allow_guest_browsing: on, community_visible_to_guests: on } });
        assert.equal(changed.status(), 200, await changed.text());
      };
      await policy(true);
      try {
        const guest = await open(browser, 'narrow', null);
        const bodies = [];
        guest.on('request', request => {
          const url = request.url();
          if (url === `${base}/api/public/community/page`) bodies.push(JSON.parse(request.postData() || '{}'));
          if (url.startsWith(`${base}/api/`) && /cowl|knitting/i.test(url)) problems.push(`a guest's choice in an address: ${url}`);
          if (/\/api\/integrations\/ravelry/.test(url)) problems.push(`a guest asked Ravelry: ${url}`);
          if (url === `${base}/api/public/community`) problems.push('the whole guest list was asked');
        });
        await guest.locator('[data-guest]').click();
        const cards = guest.locator('.guest-page [data-entry]');
        await cards.first().waitFor();
        assert.equal(await cards.count(), 24, 'the first page');
        // The keyboard alone: More, focused and pressed. Its page meets trouble twice (asked once more by itself): the
        // cards and the cursor stay, Try now is offered, and pressing it brings the page.
        let troubled = 0;
        await guest.route(`${base}/api/public/community/page`, route => {
          const body = JSON.parse(route.request().postData() || '{}');
          if (body.after && troubled < 2) { troubled += 1; return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: { code: 'invented_trouble', message: 'Invented trouble' } }) }); }
          return route.continue();
        });
        const more = guest.locator('.guest-page [data-more]');
        await more.focus();
        await guest.keyboard.press('Enter');
        await guest.locator('.guest-page [data-feed-end=failed]').waitFor({ timeout: 20_000 });
        assert.equal(troubled, 2, 'asked once more by itself, then it waits for the reader');
        assert.equal(await cards.count(), 24, 'the cards stay');
        assert.equal(await guest.getByText('Sign in to explore the Community patterns on this server.').count(), 0);
        await more.focus();
        await guest.keyboard.press('Enter');   // Try now
        await guest.waitForFunction(() => document.querySelectorAll('.guest-page [data-entry]').length > 24);
        await guest.unroute(`${base}/api/public/community/page`);
        await guest.waitForTimeout(600);
        const cursors = bodies.filter(body => body.after).map(body => body.after);
        const times = cursors.reduce((all, one) => ({ ...all, [one]: (all[one] ?? 0) + 1 }), {});
        assert.ok(times[cursors[0]] === 3 && Object.entries(times).every(([one, count]) => one === cursors[0] || count === 1),
          `page 2 by the same cursor: twice in trouble, then Try now; any later page once: ${JSON.stringify(bodies)}`);
        const ids = await cards.evaluateAll(all => all.map(card => card.getAttribute('data-entry')));
        assert.equal(new Set(ids).size, ids.length, 'no card twice');
        // A filter and words: shown narrowed at once, then their own first page, in the body only.
        bodies.length = 0;
        for (let n = 0; n < 30 && await guest.evaluate(() => scrollY > 0); n += 1) await guest.mouse.wheel(0, -800);
        await guest.locator('[data-filters]').click();
        await guest.locator('select[data-filter=craft]').selectOption('knitting');
        await guest.locator('.community-search input[type=search]').fill('cowl 0');
        await guest.waitForTimeout(900);
        assert.ok(bodies.length >= 1 && bodies.every(body => !body.after) && bodies.at(-1).craft === 'knitting' && bodies.at(-1).words === 'cowl 0', JSON.stringify(bodies));
        await guest.waitForFunction(() => [...document.querySelectorAll('.guest-page [data-entry]')].every(card => card.getAttribute('data-craft') === 'knitting'));
        assert.ok(await cards.count() > 0);
        await shot(guest, 'st167-guest-filtered-narrow');
        // Guests are shut out: the next look says so, and nothing of the list stays.
        await policy(false);
        await guest.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
        await guest.getByText('Sign in to explore the Community patterns on this server.').waitFor();
        assert.equal(await cards.count(), 0);
        const refused = await guest.request.post(`${base}/api/public/community/page`, { data: { limit: 3 } });
        assert.equal(refused.status(), 403);
        assert.equal((await refused.json()).detail.code, 'community_not_public');
        await guest.context().close();
        // Shut out while the next page is on its way, with a pattern open: the refusal of that page ends everything at once.
        await policy(true);
        const late = await open(browser, 'narrow', null);
        let release;
        const gate = new Promise(resolve => { release = resolve; });
        let heldAfter = false;
        await late.route(`${base}/api/public/community/page`, async route => {
          if (!JSON.parse(route.request().postData() || '{}').after) return route.continue();
          heldAfter = true;
          await gate;
          return route.continue();
        });
        await late.locator('[data-guest]').click();
        const shown = late.locator('.guest-page [data-entry]');
        await shown.first().waitFor();
        await late.locator('.guest-page [data-more]').click();
        for (let n = 0; n < 50 && !heldAfter; n += 1) await late.waitForTimeout(100);
        assert.ok(heldAfter, 'the next page is on its way');
        await shown.first().click();
        await late.locator('.project-dialog').waitFor();
        await policy(false);
        release();
        await late.getByText('Sign in to explore the Community patterns on this server.').waitFor();
        assert.equal(await shown.count(), 0, 'no card of the list stays');
        assert.equal(await late.locator('.project-dialog, .guest-page [data-more], .guest-page [data-feed-end]').count(), 0, 'no open pattern, no More and no Try now');
        await late.waitForTimeout(800);
        assert.equal(await late.locator('.guest-page [data-entry], .project-dialog').count(), 0, 'and nothing comes back');
        await shot(late, 'st167-guest-shut-out-during-more-narrow');
        await late.context().close();
      } finally { await policy(false); }
    });

    await step('ST-167 R2: an administrator\'s read-only preview keeps the whole catalog, narrowed in the page, with no unsafe request', async () => {
      await operator.locator('.desktop-nav-item:visible', { hasText: 'My Account' }).click();
      await operator.locator('[data-settings-section=users]:visible').click();
      const account = operator.locator('[data-members]>li', { has: operator.getByText(ana.username, { exact: true }) });
      await account.locator('summary').click();
      const created = operator.waitForEvent('popup');
      await account.getByRole('button', { name: 'View as user', exact: true }).click();
      const tab = await created;
      tab.setDefaultTimeout(15_000);
      const unsafe = [], lists = [];
      tab.on('request', request => {
        const url = request.url();
        if (request.method() !== 'GET' && request.method() !== 'HEAD' && url.startsWith(`${base}/api/`)) unsafe.push(`${request.method()} ${url}`);
        if (url === `${base}/api/community`) lists.push(url);
        if (/\/api\/integrations\/ravelry\/covers\//.test(url)) unsafe.push(`a cover in the preview: ${url}`);
      });
      await tab.locator('[data-admin-preview] .app-shell').waitFor();
      await place(tab, 'community');   // a collection of My Library (places.cjs)
      const cards = tab.locator('.community-list [data-entry]');
      await cards.first().waitFor();
      assert.ok(await cards.count() >= 30, 'the whole catalog, by GET');
      assert.ok(lists.length >= 1, 'the GET catalog was asked');
      await tab.locator('[data-filters]').click();
      await tab.locator('select[data-filter=craft]').selectOption('knitting');
      await tab.waitForFunction(() => { const all = [...document.querySelectorAll('.community-list [data-entry]')]; return all.length > 0 && all.every(card => card.getAttribute('data-craft') === 'knitting'); });
      await tab.waitForTimeout(600);
      assert.deepEqual(unsafe, [], 'no POST, no cover');
      assert.equal(await tab.locator('[data-cover]').count(), 0);
      const guard = await tab.evaluate(async () => {
        const saved = JSON.parse(sessionStorage.getItem('stitch_admin_preview'));
        return (await fetch('/api/community/page', { method: 'POST', headers: { 'X-Session-Token': saved.token, 'Content-Type': 'application/json' }, body: JSON.stringify({ limit: 3 }) })).status;
      });
      assert.equal(guard, 403, 'the read-only guard still refuses a POST, also one that would only read');
      await shot(tab, 'st167-preview-catalog-desktop');
      await tab.getByRole('button', { name: 'Return to my account', exact: true }).click();
      await tab.locator('[data-admin-preview]').waitFor({ state: 'detached' });
      await tab.close();
    });

    await step('ST-167: favourites and friends carry covers; a disconnect while covers and a page are on their way leaves nothing of them', async () => {
      await fresh();
      const page = await open(browser, 'large');
      await openView(page, 'ravelryFavorites', '[data-ravelry-favorites] [data-ravelry-item] >> nth=0');
      await page.locator('[data-ravelry-favorites] [data-cover-state=shown]').first().waitFor();
      await shot(page, 'st167-favorites-covers-large');
      await home(page);
      if (await page.locator('[data-tab=following]:visible').count()) await page.locator('[data-tab=following]:visible').click(); else await page.locator('[data-tab-select] select').selectOption('following');
      await page.locator('[data-friend-activity="9001"] [data-cover-state=shown]').waitFor({ timeout: 30_000 });
      await shot(page, 'st167-following-covers-large');
      await page.context().close();
      // Page 3 of the friends' activity and the covers are slow; the connection goes meanwhile (another tab, say).
      await fresh();
      flag('friends-slow', true);
      flag('slow-pictures', true);
      const slow = await open(browser, 'large');
      const coverAnswers = [];
      slow.on('response', response => { if (/\/api\/integrations\/ravelry\/covers\//.test(response.url())) coverAnswers.push(response.status()); });
      await home(slow);
      if (await slow.locator('[data-tab=following]:visible').count()) await slow.locator('[data-tab=following]:visible').click(); else await slow.locator('[data-tab-select] select').selectOption('following');
      await slow.locator('[data-friend-activity="9001"] [data-cover-state=waiting]').waitFor({ timeout: 30_000 });
      await wheelTo(slow, async () => /friends activity page 3/.test(ravelryLog()));
      assert.match(ravelryLog(), /friends activity page 3/);
      const pending = await slow.locator('[data-friend-activity="9001"] [data-cover-state=waiting]').count();
      const gone = await slow.request.delete(`${base}/api/integrations/ravelry/connection`, { headers: await token(slow.context()) });
      assert.equal(gone.status(), 200, await gone.text());
      const shownLater = [];
      const watch = setInterval(() => { slow.locator('[data-friend-activity] img').count().then(count => { if (count) shownLater.push(count); }, () => undefined); }, 100);
      await slow.locator('[data-friend-activity]').first().waitFor({ state: 'detached', timeout: 20_000 });
      await slow.waitForTimeout(3500);   // the slow cover and page 3 have answered by now
      clearInterval(watch);
      assert.equal(pending, 1, 'the cover was still on its way when the connection went');
      assert.deepEqual(shownLater, [], 'no picture of the old connection was shown after it went');
      assert.equal(await slow.locator('[data-friend-activity]').count(), 0, 'no activity of the old connection stays');
      assert.equal(await slow.locator('.project-error[role=alert]').count(), 0, 'the native feed carries on without an error');
      assert.ok(coverAnswers.every(status => status === 200 || status === 409), JSON.stringify(coverAnswers));
      await shot(slow, 'st167-disconnected-while-loading-large');
      flag('friends-slow', false);
      flag('slow-pictures', false);
      fs.writeFileSync(path.join(output, 'st167-disconnect.json'), JSON.stringify({ pendingCovers: pending, coverAnswers }));
      // Connecting again, for the steps after this one.
      const section = await connections(slow);
      await throughRavelry(slow, 'allow', 'connected');
      await section.locator('[data-ravelry-state="connected"]').waitFor();
      await slow.context().close();
    });
    flag('st167', false);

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
