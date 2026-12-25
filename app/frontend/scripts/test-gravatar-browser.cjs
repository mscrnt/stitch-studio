// ST-172: a member may show the Gravatar picture of their confirmed address until they add their own. Off until they turn
// it on; their own picture always wins; turning it off or losing the address ends it at once; the browser never asks
// Gravatar. Invented accounts and addresses on a disposable server whose Gravatar is invented as well (the harness gives
// the server one, and no name server); the harness also says how to confirm an address and how to read the server log.
//   STITCH_VERIFY='["docker","exec",...,"verify.py"]' STITCH_LOGS='["docker","logs","..."]' node scripts/test-gravatar-browser.cjs <base url> <output dir>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');

const [base, output] = process.argv.slice(2);
const VERIFY = JSON.parse(process.env.STITCH_VERIFY || 'null');
const LOGS = JSON.parse(process.env.STITCH_LOGS || 'null');
assert(base && output && VERIFY && LOGS, 'usage: STITCH_VERIFY=... STITCH_LOGS=... node scripts/test-gravatar-browser.cjs <base url> <output dir>');
const owner = { username: 'gravatar-owner', password: 'disposable-gravatar-owner' };
const ana = { username: 'ana', password: 'disposable-gravatar-ana' };
const ben = { username: 'ben', password: 'disposable-gravatar-ben' };
const ADDRESS = 'ana.journey@example.invalid';
const SIZES = { desktop: { width: 1280, height: 800 }, 'phone-412': { width: 412, height: 915 }, 'phone-320': { width: 320, height: 640 } };
const steps = [];
const problems = [];
const heard = new Map();

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ok: true, ms: Date.now() - started });
  console.log(`ok   ${name}`);
}
function run(command, ...more) {
  const done = spawnSync(command[0], [...command.slice(1), ...more], { encoding: 'utf8', timeout: 30_000 });
  assert.equal(done.status, 0, `${command[0]}: ${done.stderr}`);
  return `${done.stdout}${done.stderr}`;
}
/** What the invented Gravatar was asked so far about an address, in order; ST-183: drawnAsked, the random pictures (f=y). */
const everything = () => run(LOGS).split(/\r?\n/).filter(line => line.startsWith('FAKE-GRAVATAR asked ')).map(line => line.slice('FAKE-GRAVATAR asked '.length));
const asked = () => everything().filter(line => !/[?&=]f=y\b|&f=y /.test(line));
const drawnAsked = () => everything().filter(line => /&f=y /.test(line));
const dialog = page => page.locator('.project-dialog[role=dialog]').last();
async function open(browser, who, size = 'desktop') {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  const page = await context.newPage();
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
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
async function api(page, method, url, data) {
  const answer = await page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function show(page, view) {
  const me = (await api(page, 'GET', '/api/auth/me')).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
}
async function profile(page) {
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
  if (page.viewportSize().width < 700) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator('.settings-mobile-row:has(svg.lucide-lock)').click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator('.settings-nav-btn:has(svg.lucide-lock)').click();
  }
  await page.locator('[data-account-part=profile]').waitFor();
  if (!await page.locator('[data-account-panel=profile]').count()) await page.locator('[data-account-part=profile]').click();
  await page.locator('[data-social-profile] [data-gravatar]').waitFor();
}
const state = page => page.locator('[data-social-profile] [data-gravatar]').getAttribute('data-gravatar');
const choice = page => page.locator('[data-social-profile] [data-gravatar-choice]');
async function becomes(page, wanted) {
  await page.locator(`[data-social-profile] [data-gravatar=${wanted}]`).waitFor();
  assert.notEqual((await page.locator('[data-social-profile] [data-gravatar-status]').innerText()).trim(), '', `the status ${wanted} has words`);
}
/** The width of the picture the page drew, once it loaded: 256 for Gravatar's copy, 512 for one's own. */
async function drawn(image) {
  await image.waitFor();
  await image.evaluate(item => item.complete || new Promise(done => { item.onload = item.onerror = done; }));
  return image.evaluate(item => item.naturalWidth);
}
async function nothingOf(page, words, label) {
  const answers = await Promise.all(heard.get(page).splice(0));
  const shown = (await page.evaluate(() => document.body.innerText)).toLowerCase();
  for (const word of words) {
    assert(!shown.includes(word.toLowerCase()), `${label}: the page shows "${word}"`);
    for (const { url, text } of answers) assert(!text.toLowerCase().includes(word.toLowerCase()), `${label}: ${url} tells "${word}"`);
  }
}
const identifier = crypto.createHash('sha256').update(ADDRESS).digest('hex');
const shot = async (page, name) => { await page.waitForTimeout(150); await page.screenshot({ path: path.join(output, `gravatar-${name}.png`), animations: 'disabled' }); };

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  const pages = {};
  try {
    await step('an owner and two invented members, Ana and Ben', async () => {
      const first = await open(browser);
      await setUp(first, owner);
      await first.locator('.login-btn').click();
      await first.locator('.app-shell').waitFor();
      for (const who of [ana, ben]) await addMember(first, base, who);
      pages.owner = first;
      pages.ana = await open(browser, ana);
      pages.ben = await open(browser, ben, 'phone-412');
    });

    await step('ST-183: every member starts with a random pattern that Gravatar draws; Ana sees each kind and keeps her letter', async () => {
      await profile(pages.ana);
      const head = pages.ana.locator('[data-social-profile] .social-who img.social-avatar');
      assert.equal(await drawn(head), 256, 'the pattern is drawn anew at 256 pixels');
      assert(drawnAsked().some(line => line.startsWith('query=s=256&r=g&d=identicon&f=y ')), `the pattern was not asked for: ${drawnAsked()}`);
      assert.deepEqual(asked(), [], 'the picture of an address was asked for');
      await pages.ana.locator('[data-profile-edit]').click();
      const box = dialog(pages.ana);
      assert.equal(await box.locator('[data-avatar-style-choice] [data-avatar-style]').count(), 6);
      assert.equal(await box.locator('[data-avatar-style=identicon] input').isChecked(), true);
      for (const kind of ['identicon', 'retro', 'monsterid', 'robohash', 'wavatar']) assert.equal(await drawn(box.locator(`[data-avatar-style=${kind}] img`)), 256, kind);
      assert.equal(await box.locator('[data-avatar-style=letter] .social-avatar--letter').innerText(), 'A');
      await shot(pages.ana, 'kinds-desktop');
      const before = await head.getAttribute('src');
      await box.locator('[data-avatar-style=retro]').click();
      assert.equal(await box.locator('[data-avatar-style=retro] input').isChecked(), true);
      await box.locator('footer button[type=submit]').click();
      await box.waitFor({ state: 'detached' });
      await pages.ana.waitForFunction(([was]) => document.querySelector('[data-social-profile] .social-who img.social-avatar')?.getAttribute('src') !== was, [before]);
      assert.equal(await drawn(head), 256);
      assert.equal((await api(pages.ana, 'GET', '/api/social/me')).profile.avatar_style, 'retro');
      assert(drawnAsked().some(line => line.startsWith('query=s=256&r=g&d=retro&f=y ')), 'the chosen kind was asked for');
      await pages.ana.locator('[data-profile-edit]').click();
      await dialog(pages.ana).locator('[data-avatar-style=letter]').click();
      await dialog(pages.ana).locator('footer button[type=submit]').click();
      await dialog(pages.ana).waitFor({ state: 'detached' });
      await pages.ana.locator('[data-social-profile] .social-who .social-avatar--letter').waitFor();
      // On a phone the six kinds fit the dialog, without anything wider than the screen.
      await profile(pages.ben);
      await pages.ben.locator('[data-profile-edit]').click();
      for (const kind of ['identicon', 'retro', 'monsterid', 'robohash', 'wavatar']) assert.equal(await drawn(dialog(pages.ben).locator(`[data-avatar-style=${kind}] img`)), 256, kind);
      assert(await dialog(pages.ben).evaluate(box => box.scrollWidth <= box.clientWidth + 1), 'the choice is wider than the dialog');
      assert(await pages.ben.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'the page is wider than the screen');
      await dialog(pages.ben).locator('[data-avatar-style=identicon] img').scrollIntoViewIfNeeded();
      await shot(pages.ben, 'kinds-phone-412');
      await pages.ben.keyboard.press('Escape');
      await dialog(pages.ben).waitFor({ state: 'detached' });
      await nothingOf(pages.ana, [ADDRESS, identifier, 'gravatar.com/avatar'], 'the kinds');
    });

    await step('off for Ana, and not available without an address this server confirmed', async () => {
      await profile(pages.ana);
      await becomes(pages.ana, 'needs_address');
      assert.equal(await choice(pages.ana).isChecked(), false);
      assert.equal(await choice(pages.ana).isDisabled(), true, 'the choice can be made without a confirmed address');
      assert.equal(await pages.ana.locator('[data-social-profile] .social-who .social-avatar--letter').count(), 1);
      assert.deepEqual(asked(), [], 'Gravatar was asked before anybody chose it');
    });

    await step('with her address confirmed she turns it on: asked once, by the server, and her picture is drawn anew', async () => {
      run(VERIFY, ana.username, ADDRESS);
      await profile(pages.ana);
      await becomes(pages.ana, 'off');
      assert.deepEqual(asked(), []);
      await choice(pages.ana).click();   // the server decides; the box follows its answer
      await becomes(pages.ana, 'shown');
      assert.equal(await drawn(pages.ana.locator('[data-social-profile] .social-who img.social-avatar')), 256);
      assert.deepEqual(asked(), ['query=s=256&r=g&d=404 found=True']);
      await shot(pages.ana, 'on-desktop');
      await nothingOf(pages.ana, [identifier, 'gravatar.com', 'Invented journey secret'], 'her own page');
    });

    await step('Ben sees her picture on her post, and nothing says where it came from; nobody asked again', async () => {
      await api(pages.ana, 'POST', '/api/social/posts', { op_id: crypto.randomUUID(), audience: 'public', body: 'Invented swatch, all done', pictures: [] });
      await show(pages.ben, 'timeline');
      const post = pages.ben.locator('article[data-post]').first();
      await post.waitFor();
      assert.equal(await drawn(post.locator('img.social-avatar').first()), 256);
      await nothingOf(pages.ben, [ADDRESS, identifier, 'gravatar.com', 'Invented journey secret'], 'what Ben gets');
      const author = (await api(pages.ben, 'GET', '/api/social/timeline?view=all')).posts[0].author;
      assert.deepEqual(Object.keys(author).sort(), ['avatar', 'id', 'name', 'username'], 'Ana is shown with more than her name and picture');
      assert.equal(asked().length, 1, 'looking at her asked Gravatar again');
      await shot(pages.ben, 'seen-412');
    });

    await step('a picture that cannot be had when it is asked for shows her letter, not a broken image', async () => {
      const named = (await api(pages.ben, 'GET', '/api/social/timeline?view=all')).posts[0].author;
      assert.notEqual(named.avatar, null, 'the answer names a picture');
      let refused = 0;
      const gone = url => url.pathname.endsWith('/avatar');
      await pages.ben.route(gone, route => { refused += 1; return route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":{"code":"social_person_not_found"}}' }); });
      await show(pages.ben, 'timeline');
      const post = pages.ben.locator('article[data-post]').first();
      await post.locator('.social-avatar--letter').first().waitFor();
      assert.equal(await post.locator('img.social-avatar').count(), 0, 'a broken image is shown');
      assert.equal((await post.locator('.social-avatar--letter').first().innerText()).trim(), 'A');
      await pages.ben.waitForTimeout(500);
      assert(refused >= 1 && refused <= 2, `asked ${refused} times for the picture`);   // once per place it is shown, never again by itself
      await pages.ben.unroute(gone);
      await show(pages.ben, 'timeline');
      assert.equal(await drawn(pages.ben.locator('article[data-post]').first().locator('img.social-avatar').first()), 256);
    });

    await step('her own picture wins; removing it brings the Gravatar picture back', async () => {
      await profile(pages.ana);
      const canvas = await pages.ana.evaluate(() => { const c = document.createElement('canvas'); c.width = 600; c.height = 600; const pen = c.getContext('2d'); pen.fillStyle = '#2b6'; pen.fillRect(0, 0, 600, 600); return c.toDataURL('image/png').split(',')[1]; });
      await pages.ana.locator('[data-social-profile] input[type=file]').setInputFiles({ name: 'own.png', mimeType: 'image/png', buffer: Buffer.from(canvas, 'base64') });
      await becomes(pages.ana, 'own_picture');
      assert.equal(await drawn(pages.ana.locator('[data-social-profile] .social-who img.social-avatar')), 512);
      await pages.ana.locator('[data-social-profile] [data-avatar-remove]').click();
      await pages.ana.locator('[data-social-profile] [data-avatar-remove]').waitFor({ state: 'detached' });
      await profile(pages.ana);
      await becomes(pages.ana, 'shown');
      assert.equal(await drawn(pages.ana.locator('[data-social-profile] .social-who img.social-avatar')), 256);
      assert.equal(await pages.ana.locator('[data-social-profile] [data-avatar-remove]').count(), 0, 'Gravatar\'s copy offered as hers to remove');
      assert.equal(asked().length, 2);
    });

    await step('Help says what is copied, kept and seen, and where Automattic\'s privacy policy is', async () => {
      await show(pages.ana, 'help');
      const words = await pages.ana.evaluate(() => document.body.innerText);
      assert(['Gravatar picture', 'automattic.com/privacy', 'up to a day', 'not added to your profile', 'Backups keep your choice'].every(part => words.includes(part)), 'the help entry is missing');
    });

    await step('turning it off shows her letter again at once, to her and to Ben', async () => {
      await profile(pages.ana);
      await choice(pages.ana).click();
      await becomes(pages.ana, 'off');
      await pages.ana.locator('[data-social-profile] .social-who .social-avatar--letter').waitFor();
      await show(pages.ben, 'timeline');
      await pages.ben.locator('article[data-post] .social-avatar--letter').first().waitFor();
      assert.equal(await pages.ben.locator('article[data-post] img.social-avatar').count(), 0);
    });

    await step('losing her address ends the choice, and it does not come back by itself', async () => {
      await choice(pages.ana).click();   // the server decides; the box follows its answer
      await becomes(pages.ana, 'shown');
      assert.equal(asked().length, 3);
      run(VERIFY, ana.username, '-');
      await profile(pages.ana);
      await becomes(pages.ana, 'needs_address');
      assert.equal(await choice(pages.ana).isChecked(), false);
      run(VERIFY, ana.username, ADDRESS);
      await profile(pages.ana);
      await becomes(pages.ana, 'off');
      assert.equal(asked().length, 3);
    });

    for (const language of ['en', 'de']) {
      for (const size of ['phone-320', 'phone-412', 'desktop']) {
        await step(`the choice reads and fits at ${size} in ${language}`, async () => {
          const page = await open(browser, ana, size);
          await api(page, 'PUT', '/api/auth/settings', { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' });
          await profile(page);
          const facts = await page.evaluate(() => {
            const part = document.querySelector('[data-social-profile] .social-gravatar');
            const row = part.querySelector('.social-gravatar-choice').getBoundingClientRect();
            const box = part.querySelector('[data-gravatar-choice]').getBoundingClientRect();
            const over = [...part.querySelectorAll('*')].filter(item => item.scrollWidth > item.clientWidth + 1 && getComputedStyle(item).overflowX !== 'visible').length;
            return { row: row.height, box: [box.width, box.height], right: part.getBoundingClientRect().right, wide: document.documentElement.scrollWidth, view: innerWidth, over };
          });
          assert(facts.row >= 44, `the row is ${facts.row}px tall`);
          assert(facts.box[0] >= 20 && facts.box[1] >= 20, `the box is ${facts.box}`);
          assert(facts.wide <= facts.view && facts.right <= facts.view, `wider than the screen: ${JSON.stringify(facts)}`);
          assert.equal(facts.over, 0);
          await page.locator('[data-social-profile] .social-gravatar').scrollIntoViewIfNeeded();
          await shot(page, `${language}-${size}`);
          await page.context().close();
        });
      }
    }
    await api(pages.ana, 'PUT', '/api/auth/settings', { theme: 'light', language: 'en', currency: 'EUR', colour_theme: 'studio' });
    assert.deepEqual(problems, [], problems.join('\n'));
    assert.equal(asked().length, 3, 'something else asked Gravatar');
  } finally {
    fs.writeFileSync(path.join(output, 'steps.json'), JSON.stringify({ steps, problems, asked: (() => { try { return asked(); } catch { return null; } })() }, null, 2));
    await browser.close();
  }
}

main().then(() => console.log(`all ${steps.length} steps passed`), error => { console.error(error); process.exitCode = 1; });
