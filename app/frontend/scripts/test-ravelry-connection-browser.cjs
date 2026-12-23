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
