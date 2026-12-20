// Settings, About in a real browser: the app, the server and the image have to name the same build, and after an update the
// window that still runs the older app has to say so. Started by scripts/smoke_compose.py --suite version, which puts the labels
// of the running image into labels.json and, with --next, starts a later image on the same volume for the second phase.
//   node scripts/test-version-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');

const [phase, base, , output] = process.argv.slice(2);
const owner = { username: 'version-owner', password: 'disposable-owner-password' };
const mira = { username: 'mira', password: 'disposable-mira-password' };
const labels = JSON.parse(fs.readFileSync(path.join(output, 'labels.json'), 'utf8'));
const profile = path.join(output, 'profile');   // the same browser in both phases, with the app that it has kept
const wordsFile = path.join(output, 'words.json');
const commit = /^[0-9a-f]{40}$/.test(labels.revision);
const steps = [], problems = [];

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started });
}
const shot = async (page, name) => { await page.waitForTimeout(300); await page.screenshot({ path: path.join(output, `version-${name}.png`), animations: 'disabled' }); };
const part = (page, name) => page.locator(`[data-about="${name}"]`);

async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-page button[type=submit]').click();
  await page.locator('.app-shell').first().waitFor();
}

/** Settings, About, by whatever way this size of window has. The second row of the list for everybody. */
async function about(page) {
  const wide = page.locator('.desktop-nav-item:visible', { has: page.locator('.lucide-settings') }).first();
  if (await wide.count()) await wide.click();
  else {
    await page.locator('.mobile-nav-item-main:visible').last().click();
    await page.locator('button:visible, a:visible', { has: page.locator('.lucide-settings') }).first().click();
  }
  await page.locator('.settings-page').waitFor();
  await page.locator('.settings-nav-btn:visible, .settings-mobile-row:visible', { has: page.locator('.lucide-info') }).first().click();
  await part(page, 'app').waitFor();
}

/** What a part of the page says: [version, source]. */
const facts = (page, name) => part(page, name).locator('dd').allInnerTexts();
async function says(page, name, { version, revision }) {
  const [first, second] = await facts(page, name);
  assert.equal(first, version, `${name}: version`);
  if (/^[0-9a-f]{40}$/.test(revision)) assert.equal(second, revision, `${name}: source`);
  else assert.doesNotMatch(second, /[0-9a-f]{7}/, `${name}: no commit may be named for a build that is ${revision}`);
}
async function state(page, pattern) { await part(page, 'state').getByText(pattern).waitFor(); }

(async () => {
  const context = await chromium.launchPersistentContext(profile, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = context.pages()[0] ?? await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });

  if (phase === 'before') {
    await step('before signing in the server says what it is, and nothing about the installation', async () => {
      const answer = await context.request.get(`${base}/api/version`);
      assert.equal(answer.headers()['cache-control'], 'no-store');
      assert.deepEqual(await answer.json(), { product: 'stitch-studio', version: labels.version, revision: commit ? labels.revision : null, source: commit ? 'commit' : labels.revision, api: 1 });
      await page.goto(base);
      await setUp(page, owner);
      await page.locator('.login-page button[type=submit]').click();
      await page.locator('.app-shell').first().waitFor();
      await addMember(page, base, mira);
    });

    await step('the app, the server and the image name the same build', async () => {
      await about(page);
      await part(page, 'server').waitFor();
      await says(page, 'app', labels);
      await says(page, 'server', labels);
      await state(page, commit ? /same build\.$/ : /no commit reference/);
      assert.equal(await page.getByText('trying an early version').count(), labels.version.includes('-') ? 1 : 0);
      await shot(page, 'phone');
    });

    await step('without a connection it still says what is here, and does not guess the server', async () => {
      await context.setOffline(true);
      await state(page, "We can't reach the server");
      await says(page, 'app', labels);
      assert.equal(await part(page, 'server').count(), 0);
      await shot(page, 'offline');
      await context.setOffline(false);
      await part(page, 'server').waitFor();
    });

    await step('a server from before there were versions, and a stranger in its place', async () => {
      const answers = [
        [{ status: 404, contentType: 'application/json', body: '{"detail":"Not Found"}' }, 'does not say which version'],
        [{ status: 200, contentType: 'text/html', body: '<p>Welcome to the hotel</p>' }, 'does not say which version'],
        [{ status: 200, contentType: 'application/json', body: '{"product":"something-else","version":"9.9.9","revision":null,"source":"unknown"}' }, 'does not say which version'],
        [{ status: 502, body: 'bad gateway' }, "We can't reach the server"],
      ];
      for (const [answer, words] of answers) {
        await page.route('**/api/version', route => route.fulfill(answer));
        await page.evaluate(() => window.dispatchEvent(new Event('online')));
        await state(page, words);
        assert.equal(await part(page, 'server').count(), 0);
        await page.unroute('**/api/version');
      }
    });

    await step('for a member in six languages, on a narrow phone and a desktop', async () => {
      const browser = await chromium.launch();
      const words = {};
      try {
        for (const language of ['en', 'no', 'hu', 'fr', 'de', 'es']) {
          const other = await browser.newContext({ viewport: { width: 320, height: 720 }, isMobile: true, hasTouch: true, baseURL: base });
          const own = await other.newPage();
          own.setDefaultTimeout(12_000);
          await own.goto(base);
          await signIn(own, mira);
          const saved = await own.request.put(`${base}/api/auth/settings`, { headers: await token(other), data: { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' } });
          assert.equal(saved.status(), 200, await saved.text());
          await own.reload();
          await about(own);
          await part(own, 'server').waitFor();
          await says(own, 'app', labels);
          await says(own, 'server', labels);
          words[language] = [await own.locator('.about-section').innerText(), await own.evaluate(() => document.documentElement.lang)];
          const text = words[language][0];
          assert.doesNotMatch(text, /about[A-Z]|settingsAbout|undefined/, `${language}: a text is missing`);
          const wide = await own.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
          assert(wide <= 1, `${language}: ${wide} pixels wider than the screen`);
          await shot(own, `narrow-${language}`);
          if (language === 'de') { await own.setViewportSize({ width: 1280, height: 800 }); await shot(own, 'desktop-de'); }
          await other.close();
        }
      } finally { await browser.close(); }
      const texts = Object.values(words).map(([text]) => text);
      assert.equal(new Set(texts).size, 6, 'six languages');
      fs.writeFileSync(wordsFile, JSON.stringify(words, null, 1));
    });

    await step('the app is kept on this device', async () => {
      await page.evaluate(async () => { await navigator.serviceWorker.ready; });
      const kept = await page.evaluate(async () => (await caches.keys()).filter(name => name.startsWith('stitch-shell-')));
      assert.equal(kept.length, 1, kept.join());
      const api = await page.evaluate(async name => (await (await caches.open(name)).keys()).map(request => new URL(request.url).pathname).filter(address => address.startsWith('/api/')), kept[0]);
      assert.deepEqual(api, [], 'the answer of the server is never kept');
      fs.writeFileSync(path.join(output, 'earlier.json'), JSON.stringify(labels));
    });
  } else {
    const earlier = JSON.parse(fs.readFileSync(path.join(output, 'earlier.json'), 'utf8'));
    assert.notEqual(earlier.version, labels.version, 'the second image needs another version');
    await step('the window still runs the earlier app and says that the server is another build', async () => {
      await page.goto(base);
      await page.locator('.app-shell').first().waitFor();
      if (!await part(page, 'app').count()) await about(page);
      await part(page, 'server').waitFor();
      await says(page, 'app', earlier);
      await says(page, 'server', labels);
      await state(page, 'This window and the server have different builds');
      await shot(page, 'after-the-update');
    });
    await step('after "Update now" both are the new one', async () => {
      await Promise.all([page.waitForEvent('load'), page.locator('.notice-bar').getByRole('button', { name: 'Update now' }).click()]);
      await page.locator('.app-shell').first().waitFor();
      await about(page);
      await part(page, 'server').waitFor();
      await says(page, 'app', labels);
      await says(page, 'server', labels);
      await state(page, commit ? /same build\.$/ : /does not prove/);
      await shot(page, 'updated');
    });
  }
  await context.close();
  assert.deepEqual(problems, []);
  console.log(JSON.stringify({ phase, labels, steps }));
})().catch(error => { console.error(error); process.exit(1); });
