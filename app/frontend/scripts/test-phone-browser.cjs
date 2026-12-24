// Phone first (ST-135): adding patterns, Home, the Workshop's patterns and Shared with me, and a first post, on a real
// phone-sized, touch browser, then a tablet and a desktop; light and dark; English and German. Every account is its own social
// identity: a new member posts with nothing to set up, an account from before without a profile is not given one by
// reading, a profile that is off stays off until its person turns it on, and an ended share is gone at once, also for an
// answer that arrives after another person signed in.
// Started by scripts/smoke_compose.py --suite phone, which owns the disposable server and recreates its container between the two phases.
//   node scripts/test-phone-browser.cjs <before|after> <base url> <fixture.pdf> <output dir> <container>
// Every account, word and picture here is invented.
// PHONE_STEPS=text runs only the steps of "before" whose name has that text (or one of several, between |), after the first one.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { chooseTools: tools } = require('./workbench.cjs');
const { readingMenu } = require('./reading.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, base, fixture, output, container] = process.argv.slice(2);
const admin = { username: 'phone-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const cara = { username: 'cara', password: 'disposable-cara-password' };
const olda = { username: 'olda', password: 'disposable-olda-password' };   // an account from before schema 38, without a profile
// `large`: about what a Galaxy S26 Ultra gives a page, in CSS pixels. An estimate from the tester's screen, not a measured device.
const SIZES = { phone: { width: 390, height: 844 }, large: { width: 412, height: 915 }, narrow: { width: 320, height: 640 }, tablet: { width: 820, height: 1180 }, desktop: { width: 1280, height: 860 } };
const FIRST_POST = 'My first invented post, with nothing to set up';
const SHARED_TITLE = 'Invented shared shawl';
const ITEM_NAME = 'Invented shared yarn';
const factsFile = path.join(output, 'facts.json');
const steps = [];
const problems = [];
const id = () => crypto.randomUUID();

async function step(name, work) {
  if (process.env.PHONE_STEPS && steps.length > 0 && !process.env.PHONE_STEPS.split('|').some(part => name.includes(part))) return;
  const started = Date.now();
  let result, timer;
  console.error(`step: ${name}`);
  const limit = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('took over 2 minutes')), 120_000); });
  try { result = await Promise.race([work(), limit]); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); } finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, who, size = 'phone') {
  const touch = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: touch, hasTouch: touch, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base);
  if (who) await signIn(page, who);
  return page;
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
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
const looks = (page, language, theme) => api(page, 'PUT', '/api/auth/settings', { theme, language, currency: 'EUR', colour_theme: 'studio' });
const dialog = page => page.locator('.project-dialog[role=dialog]').last();
const shot = async (page, name) => { await page.waitForTimeout(150); await page.screenshot({ path: path.join(output, `phone-${name}.png`), animations: 'disabled' }); };
/** `without`: kinds that do not apply here, such as the page heading in fullscreen, which shows the pattern alone (as the crafting suite's focus view). */
async function measured(page, label, without = []) {
  const lines = Object.entries(await page.evaluate(measure, { phone: page.viewportSize().width < 900 })).filter(([kind]) => kind !== 'onPicture' && !without.includes(kind))
    .flatMap(([kind, list]) => list.map(line => `  ${kind}: ${line}`));
  assert.equal(lines.length, 0, `${label}\n${lines.slice(0, 12).join('\n')}`);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: the page is wider than the screen`);
}
/** Through the app's own navigation, as a person would go there. */
async function go(page, where) {
  const nav = await page.locator('.mobile-nav').isVisible() ? page.locator('.mobile-nav-item-main') : page.locator('.desktop-nav-item');
  const phone = page.viewportSize().width <= 600;
  if (where === 'home') {
    await page.locator('[data-nav=home]:visible').first().click();   // ST-164: Social is the second place
    await page.locator('[data-social-home]').waitFor();
    return;
  }
  await place(page, where);   // ST-159: a collection of My Library
  await page.locator(where === 'sharedPatterns' ? '[data-shared-patterns]' : '.library').first().waitFor();
}
async function poll(check, what, seconds = 15) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 100); })) {
    try { if (await check()) return; } catch { /* not yet */ }
  }
  assert.fail(`waited in vain: ${what}`);
}
/** How much of the screen the pattern itself gets: its scrolling box, as far as it is on the screen. */
const area = page => page.evaluate(() => {
  const box = document.querySelector('.pattern-scroll').getBoundingClientRect();
  const width = Math.max(0, Math.min(innerWidth, box.right) - Math.max(0, box.left)), height = Math.max(0, Math.min(innerHeight, box.bottom) - Math.max(0, box.top));
  return { width: Math.round(width), height: Math.round(height), top: Math.round(box.top), share: Math.round(width * height / (innerWidth * innerHeight) * 1000) / 1000 };
});
/** Through the project's own checklist, as a person chooses: `choice` names the tools to turn on or off. */
const counts = async (page, project) => Object.fromEntries((await api(page, 'GET', `/api/projects/${project}`)).counters.items.map(item => [item.key, item.value]));
/** A project from the person's list, opened to its pattern. */
async function reader(page, name) {
  await place(page, 'projects');   // ST-159: My Studio, by its data-nav, then Projects
  await page.locator('.projects-list .project-card', { hasText: name }).first().click();
  await page.locator('.workbench').waitFor();
  await page.locator('.pattern-page img').first().waitFor();
}
/** One finger, put down and lifted where the pattern is: the tap of a person reading. */
async function tap(touch, where, hold = 60) {
  await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: where.x, y: where.y, id: 0 }] });
  await new Promise(resolve => { setTimeout(resolve, hold); });
  await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
}
const middle = async locator => { const box = await locator.boundingBox(); return { x: box.x + box.width / 2, y: box.y + box.height / 2 }; };
/** Only what is in the first screen counts here: a person should not have to scroll to find their patterns. */
const firstCardTop = page => page.locator('.recipe-grid .recipe-card').first().evaluate(card => card.getBoundingClientRect().top);
async function picture(page, colour) {
  const data = await page.evaluate(value => { const canvas = document.createElement('canvas'); canvas.width = 120; canvas.height = 90;
    const pen = canvas.getContext('2d'); pen.fillStyle = value; pen.fillRect(0, 0, 120, 90); return canvas.toDataURL('image/png').split(',')[1]; }, colour);
  return { name: `${colour}-page.png`, mimeType: 'image/png', buffer: Buffer.from(data, 'base64') };
}
/** What the database of the disposable app says, read and changed inside its own container. */
function inside(code) {
  return execFileSync('docker', ['exec', '-i', container, 'python', '-c', code], { encoding: 'utf8' }).trim();
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const facts = {};
  const pages = {};
  await step('an administrator and four members; one account is from before and has no profile', async () => {
    const first = await open(browser, undefined, 'desktop');
    await setUp(first, admin);
    await first.locator('.login-btn').click();
    await first.locator('.app-shell').waitFor();
    for (const who of [ana, ben, cara, olda]) await addMember(first, base, who);
    await first.context().close();
    inside("import sqlite3\nc=sqlite3.connect('/data/recipes.db')\nc.execute(\"DELETE FROM social_profiles WHERE user_id=(SELECT id FROM users WHERE username='olda')\")\nc.commit()");
    pages.ana = await open(browser, ana, 'phone');
    for (const title of ['Invented cowl', 'Invented mittens', SHARED_TITLE]) {
      const answer = await pages.ana.request.post(`${base}/api/recipes`, { headers: await token(pages.ana.context()),
        multipart: { title, description: 'Invented pattern', files: { name: 'pattern.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
      assert(answer.ok(), await answer.text());
      facts.pattern = (await answer.json()).id;
    }
  });

  await step('ana, a new member, writes her first post from Home on a phone: nothing to set up, one way to post', async () => {
    const page = pages.ana;
    const own = await api(page, 'GET', '/api/social/me');
    assert.deepEqual([own.profile.username, own.profile.name, own.profile.preferred_name, own.profile.state, own.profile.visibility, own.counts.posts], ['ana', 'ana', null, 'on', 'members', 0]);
    await go(page, 'home');
    await page.locator('[data-new-post]:visible').first().waitFor();   // once the feed knows who is writing
    assert.equal(await page.locator('[data-social-home] h1').count(), 1, 'one heading on Home');
    assert.equal(await page.locator('[data-social-home] .projects-head p').count(), 0, 'an introduction above the feed');
    assert.equal(await page.locator('[data-new-post]:visible').count(), 1, 'one New post action');
    assert.equal(await page.locator('[data-no-profile], [data-profile-off]').count(), 0, 'a setup step for a new member');
    assert.equal(await page.locator('[data-home-shopping]').count(), 0, 'an empty shopping panel on Home');
    const filter = page.locator('[data-tab-select]');
    // ST-157: the select keeps its name for anybody who listens, and that name takes no room from the feed.
    assert.equal((await filter.locator('span').textContent()).trim(), 'Show');
    assert(await filter.locator('span').evaluate(item => item.getBoundingClientRect().width <= 1), 'the name of the select is drawn above it');
    // ST-164: the views are the posts of everybody, of the people followed and one's own; people are found from Trending.
    assert.deepEqual(await filter.locator('option').allInnerTexts(), ['Feed', 'Following', 'My posts']);
    assert.deepEqual(await page.locator('[data-sort-select] option').allInnerTexts(), ['Newest first', 'Most liked', 'Oldest first']);
    assert.equal(await page.locator('.social-tabs:visible').count(), 0, 'tabs as well as the select on a phone');
    await measured(page, 'Home of a new member, 390');
    await shot(page, 'home-390-light');
    await page.locator('[data-new-post]').click();
    const box = dialog(page);
    await box.locator('[data-post-body]').fill(FIRST_POST);
    // Who sees it is one compact control, not four stacked rows of explanation: the composer used to spend half its height on it.
    await box.locator('[data-audience-select]').selectOption('followers');
    assert.equal(await box.locator('[data-audience-note]').count(), 1, 'every audience explains itself at once');
    const share = await box.evaluate(form => form.querySelector('[data-audience-choice]').getBoundingClientRect().height
      / form.querySelector('.project-dialog-body').scrollHeight);
    assert(share < 0.3, `who sees it takes ${Math.round(share * 100)}% of the composer`);
    await box.locator('[data-posting-as]', { hasText: 'ana' }).waitFor();
    await box.locator('footer button[type=submit]').click();
    await page.locator('.project-dialog [data-full]').first().waitFor();
    await page.keyboard.press('Escape');
    const card = page.locator('[data-post]', { hasText: FIRST_POST });
    await card.locator('.social-name strong', { hasText: 'ana' }).waitFor();   // her username is who she is
    facts.firstPost = await card.getAttribute('data-post');
    await measured(page, 'Home after a first post, 390');
  });

  // ST-157: the owner on the try-out build: "The Feed/Shared and show options at the top should be a panel that slides
  // up when we scroll down and slides down when we scroll up a bit." Without this, every screen of the feed is read
  // through a band of menus that never moves.
  await step("Home's controls are one bar that goes out of the way while reading and comes back on a small push up", async () => {
    const page = pages.ana;
    // Enough of a feed to read down, and no more: these go again at the end of the step, so nothing counts them later.
    const extra = [];
    for (let at = 1; at <= 12; at += 1) extra.push((await api(page, 'POST', '/api/social/posts', { op_id: id(), audience: 'public', body: `An invented post number ${at}`, pictures: [] })).id);
    await page.reload();
    await page.locator('.mobile-nav').waitFor();   // the shell is drawn again before the menu is asked for
    await go(page, 'home');
    const bar = page.locator('[data-scroll-chrome]');
    await bar.waitFor();
    await page.locator('[data-post]').nth(8).waitFor();
    // Nothing on its way any more (ST-157 loading lines), so that the page keeps one height while the bar moves.
    await page.locator('.loading-line').waitFor({ state: 'detached' });
    assert.equal(await bar.count(), 1, 'Home has one bar of controls, not two');
    // ST-164: Shared is in My Library now, so the bar holds the feed's view and its order.
    for (const control of ['[data-tab-select]', '[data-sort-select]'])
      assert.equal(await bar.locator(control).count(), 1, `${control} belongs to the bar`);
    // ST-158: writing a post is in the header, so the bar keeps only the feed's own choices. ST-165, by the owner's
    // choice: Social is a feed, and adding a pattern belongs to My Library, so Import pattern is not here any more.
    assert.equal(await bar.locator('[data-new-post]').count(), 0, 'New post is not in the bar');
    assert.equal(await page.locator('.home-head-actions [data-new-post]').count(), 1, 'New post sits in the header');
    assert.equal(await page.locator('[data-home-import]').count(), 0, 'Import pattern on Social');
    const seat = () => bar.evaluate(item => ({ top: Math.round(item.getBoundingClientRect().top), bottom: Math.round(item.getBoundingClientRect().bottom) }));
    const state = () => bar.getAttribute('data-scroll-chrome');
    const tall = () => page.evaluate(() => document.documentElement.scrollHeight);
    // A real wheel, the way a finger or a mouse moves the page: not a scrollTop set from the test.
    const cdp = await page.context().newCDPSession(page);
    const wheel = async (step_, times = 1) => {
      for (let at = 0; at < times; at += 1) await cdp.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 180, y: 500, deltaX: 0, deltaY: step_ });
      await page.waitForTimeout(400);
    };
    assert.equal(await state(), 'here', 'the bar is there at the top of the page');
    const resting = await seat();
    assert(resting.top > 0 && resting.bottom < page.viewportSize().height, `the bar sits in the page and covers nothing: ${JSON.stringify(resting)}`);
    const height = await tall();
    await wheel(220, 5);
    assert.equal(await state(), 'away', 'the bar stays over the feed all the way down');
    assert((await seat()).bottom <= 0, `the bar is off the screen: ${JSON.stringify(await seat())}`);
    assert.equal(await tall(), height, 'the page changed height when the bar went');
    const read = await page.evaluate(() => Math.round(scrollY));
    await wheel(-70);
    assert.deepEqual([await state(), (await seat()).top], ['here', 0], 'a small push up brings the bar back to the top');
    await wheel(220, 5);
    assert.equal(await state(), 'away');
    // The keyboard reaches it wherever one is: focus brings it back, and the feed does not jump to the top.
    const far = await page.evaluate(() => Math.round(scrollY));
    await page.locator('[data-sort-select] select').focus();
    await page.waitForTimeout(250);
    assert.deepEqual([await state(), (await seat()).top], ['here', 0], 'the keyboard found a control that is not shown');
    assert(Math.abs(await page.evaluate(() => Math.round(scrollY)) - far) < 60 && far > read, 'the page stayed where it was read');
    await measured(page, 'Home with its bar, 390');
    await shot(page, 'home-390-bar');
    for (const post of extra) await api(page, 'DELETE', `/api/social/posts/${post}`);
    await page.reload();
    await page.locator('.mobile-nav').waitFor();   // the shell is drawn again before the menu is asked for
    await go(page, 'home');
    await page.locator(`[data-post="${facts.firstPost}"]`).waitFor();
    return { posts: extra.length };
  });

  await step('adding patterns on a phone: a labelled choice, drafts kept, one short sentence, the rest when asked', async () => {
    const page = pages.ana;
    // ST-165: patterns are added from My Library, its Add pattern beside the heading.
    await go(page, 'recipes');
    await page.locator('.collection-toolbar-heading .collection-primary-action').click();
    const way = page.locator('[data-import-way-select] select');
    await way.waitFor();
    assert.equal(await page.locator('.import-way-tabs:visible').count(), 0);
    assert.deepEqual((await way.locator('option').allInnerTexts()).slice(0, 3), ['Files', 'Paste text', 'Web address']);
    assert.equal(await way.locator('option').count(), 4);
    assert.equal((await page.locator('[data-import-way-select] span').innerText()).trim(), 'How to add');
    await way.selectOption('text');
    await page.locator('.add-form input').first().fill('Invented pasted pattern');
    await page.locator('.add-form textarea').fill('Row 1: invented stitches');
    await way.selectOption('link');
    await page.locator('.add-form input[type=url]').fill('https://example.invalid/pattern');
    await way.selectOption('text');
    assert.equal(await page.locator('.add-form textarea').inputValue(), 'Row 1: invented stitches', 'pasted words are lost on switching');
    await way.selectOption('link');
    assert.equal(await page.locator('.add-form input[type=url]').inputValue(), 'https://example.invalid/pattern');
    await way.selectOption('files');
    await page.locator('[data-select-files]').waitFor();
    assert(!(await page.locator('[data-select-folder]').isVisible()), 'folder import is a main choice');
    assert.equal(await page.locator('.add-drop > p').first().evaluate(text => getComputedStyle(text).textAlign), 'left');
    await page.locator('[data-import-details] summary').click();
    await page.locator('[data-import-details]', { hasText: 'Pictures that you choose together become the pages of one pattern' }).waitFor();
    await page.locator('[data-import-more] summary').click();
    await page.locator('[data-select-folder]').waitFor();
    await page.locator('input[type=file][multiple][accept]').setInputFiles([await picture(page, 'teal'), await picture(page, 'olive'),
      { name: 'a-very-long-invented-pattern-file-name-that-has-to-wrap-on-a-small-phone-screen.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) }]);
    const found = page.locator('.import-found li');
    await found.nth(1).waitFor();
    assert.equal(await found.count(), 2, 'two pictures chosen together and one PDF make two patterns, shown before the start');
    const start = page.locator('[data-start-import]');
    assert(await start.evaluate(button => { const box = button.getBoundingClientRect(); return box.bottom <= innerHeight && box.top >= 0 && box.height >= 44; }), 'Start import is out of reach');
    await measured(page, 'adding patterns, 390');
    await shot(page, 'import-390');
    await page.setViewportSize(SIZES.narrow);
    await measured(page, 'adding patterns, 320');
    await shot(page, 'import-320');
    await page.setViewportSize(SIZES.phone);
    await page.locator('.iw-close').click();
    const question = page.locator('.project-dialog.question');
    await question.waitFor();   // nothing chosen goes without asking
    await question.locator('.project-button--danger').click();
    await page.locator('.iw-overlay').waitFor({ state: 'detached' });
    await go(page, 'home');   // where the next steps expect ana, as when this began on Social
  });

  await step('patterns on a phone: labelled choices, folders as an action, real cards in the first screen', async () => {
    const page = pages.ana;
    await go(page, 'recipes');
    assert.equal(await page.locator('[data-workshop-select]').count(), 0, 'ST-159: My Library chooses its collection once, with no section select');
    for (const select of ['[data-pattern-select]', '[data-folder-select]']) {
      const box = await page.locator(select).evaluate(element => ({ height: element.getBoundingClientRect().height, font: parseFloat(getComputedStyle(element).fontSize),
        label: element.closest('label').querySelector('span').textContent.trim() }));
      assert(box.height >= 44 && box.font >= 16 && box.label, `${select}: ${JSON.stringify(box)}`);
    }
    // ST-164: Shared holds what one received and what one sent, with its own Share button.
    assert.deepEqual(await page.locator('[data-pattern-select] option').allInnerTexts(), ['My patterns', 'Shared', 'Community patterns']);
    // ST-165, by the owner's choice: that choice is the page's heading, beside Add pattern. The heading says where one
    // is, and the choice is a combobox of its own.
    assert.equal(await page.locator('.collection-toolbar-heading [data-workshop=library] [data-pattern-select]').count(), 1, 'the choice is the heading');
    assert.equal((await page.getByRole('heading', { level: 1 }).textContent()).trim(), 'My patterns');
    assert.equal(await page.getByRole('combobox', { name: 'Collection', exact: true }).count(), 1);
    // ST-164: the card size is one button in the row of actions. It names the size in use and the next one, and each press moves on.
    const size = page.locator('[data-view-cycle]:visible');
    assert.equal(await size.count(), 1, 'one card size button');
    assert.equal(await page.locator('[data-view-select]').count(), 0, 'no View dropdown as well');
    assert.equal(await page.locator('[data-view-switcher]').count(), 0, 'no row of size buttons either');
    const sizeBox = await size.evaluate(one => ({ name: one.getAttribute('aria-label'), tip: one.getAttribute('title'), current: one.getAttribute('data-view-current'),
      width: one.getBoundingClientRect().width, height: one.getBoundingClientRect().height }));
    assert(sizeBox.width >= 44 && sizeBox.height >= 44, JSON.stringify(sizeBox));
    assert.equal(sizeBox.current, 'medium', JSON.stringify(sizeBox));
    assert.equal(sizeBox.name, 'Card size: Medium. Change to Large', JSON.stringify(sizeBox));
    assert.equal(sizeBox.tip, sizeBox.name, 'the tooltip says the same');
    await size.click();   // on to the next size
    await page.locator('.recipe-grid.grid-large').waitFor();
    await page.locator('[data-view-cycle][data-view-current=large]').waitFor();
    await size.click();   // and on to List, the last of them
    await page.locator('.recipe-grid.grid-list').waitFor();
    await page.reload();
    await go(page, 'recipes');
    await page.locator('[data-view-cycle][data-view-current=list]:visible').waitFor();   // kept, as before
    await page.locator('.recipe-grid.grid-list').waitFor();
    await size.focus();
    await page.keyboard.press('Enter');   // the keyboard moves it on as well, back round to the first size
    await page.locator('.recipe-grid.grid-small').waitFor();
    await size.focus();
    await page.keyboard.press('Enter');
    await page.locator('.recipe-grid.grid-medium').waitFor();
    await page.locator('.recipe-grid .recipe-card').first().waitFor();
    assert(await firstCardTop(page) < SIZES.phone.height - 160, `the first pattern starts at ${await firstCardTop(page)}`);
    await page.locator('[data-folder-actions]').click();
    await dialog(page).getByRole('button', { name: 'New folder' }).click();
    await dialog(page).locator('input').fill('Invented winter');
    await dialog(page).locator('footer button[type=submit]').click();
    await page.locator('[data-folder-select] option', { hasText: 'Invented winter' }).waitFor({ state: 'attached' });
    await page.locator('[data-folder-actions]').click();
    await dialog(page).locator('.pattern-folder input[type=checkbox]').first().waitFor();   // whole folders can still be ticked
    await page.keyboard.press('Escape');
    await measured(page, 'patterns, 390');
    await shot(page, 'patterns-390');
    await page.setViewportSize(SIZES.narrow);
    await measured(page, 'patterns, 320');
    assert(await firstCardTop(page) < SIZES.narrow.height, 'no pattern in the first 320 screen');
    await shot(page, 'patterns-320');
    await page.setViewportSize(SIZES.phone);
  });

  // ST-164: My Library > Shared holds everything shared with one, patterns and stash items, with what one shared.
  await step('ana shares a pattern with ben to look at, and some yarn: both are in his Shared, the pattern to look at only', async () => {
    const offer = { kind: 'pattern', id: facts.pattern, recipient: 'ben', basis: 'unknown', statement: '', rights: { copy: false, derive: false, republish: false } };
    const { expect } = await api(pages.ana, 'POST', '/api/sharing/preview', offer);
    facts.share = (await api(pages.ana, 'POST', '/api/shares', { ...offer, operation_id: id(), expect })).share.id;
    const yarn = await api(pages.ana, 'POST', '/api/inventory', { type: 'yarn', unit: 'g', name: ITEM_NAME, quantity: '50', operation_id: id() });
    const item = { kind: 'item', id: yarn.id, recipient: 'ben', fields: ['quantity'] };
    const ready = await api(pages.ana, 'POST', '/api/sharing/preview', item);
    await api(pages.ana, 'POST', '/api/shares', { ...item, operation_id: id(), expect: ready.expect });
    pages.ben = await open(browser, ben, 'phone');
    await looks(pages.ben, 'de', 'dark');
    await pages.ben.reload();
    await pages.ben.locator('.app-shell').waitFor();
    await go(pages.ben, 'sharedPatterns');
    const list = pages.ben.locator('[data-shared-patterns] [data-with-me] [data-share]');
    await list.first().waitFor();
    assert.equal(await list.count(), 2, 'the pattern and the yarn');
    assert.equal(await list.filter({ hasText: ITEM_NAME }).count(), 1, 'the yarn is there too');
    await measured(pages.ben, 'Shared with me, 390, German, dark');
    await shot(pages.ben, 'shared-390-de-dark');
    await pages.ben.locator(`[data-share="${facts.share}"]`).click();
    await dialog(pages.ben).locator('[data-view-only]').waitFor();
    assert.equal(await dialog(pages.ben).locator('footer button[type=submit]').count(), 0, 'a view-only share offers a copy');
    await measured(pages.ben, 'a shared pattern, 390, German, dark');
    await pages.ben.keyboard.press('Escape');
    const mine = await api(pages.ben, 'GET', '/api/recipes');
    assert(!mine.recipes.some(recipe => recipe.title === SHARED_TITLE), 'a copy was made by itself');
  });

  await step('ana ends the share: ben cannot open it any more, and his list lets it go', async () => {
    await api(pages.ana, 'POST', `/api/shares/${facts.share}/end`);
    await refused(pages.ben, 'GET', `/api/shared/${facts.share}`, 404, 'share_not_found');
    const page = pages.ben;
    await page.locator(`[data-share="${facts.share}"]`).click();   // the list he still has from before
    await dialog(page).locator('.project-error, [role=alert]').first().waitFor();
    await page.keyboard.press('Escape');
    await page.locator('[data-shared-patterns] [data-refresh]').click();
    await page.locator(`[data-share="${facts.share}"]`).waitFor({ state: 'detached' });
    await page.locator('[data-shared-patterns] [data-share]', { hasText: ITEM_NAME }).waitFor();   // the yarn is still shared
  });

  await step('an answer that comes after another person signed in is never shown to them', async () => {
    const offer = { kind: 'pattern', id: facts.pattern, recipient: 'ben', basis: 'unknown', statement: '', rights: { copy: false, derive: false, republish: false } };
    const { expect } = await api(pages.ana, 'POST', '/api/sharing/preview', offer);
    facts.share2 = (await api(pages.ana, 'POST', '/api/shares', { ...offer, operation_id: id(), expect })).share.id;
    const page = pages.ben;
    let held = 0;
    await page.route('**/api/shared', async route => { held += 1; const answer = await route.fetch(); await new Promise(resolve => { setTimeout(resolve, 2500); }); await route.fulfill({ response: answer }); });
    await page.locator('[data-shared-patterns] [data-refresh]').click();
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-logout').click();
    await signIn(page, cara);
    await go(page, 'sharedPatterns');
    await page.waitForTimeout(3000);
    assert(held >= 1, 'the answer was held');
    assert.equal(await page.locator(`[data-share="${facts.share2}"]`).count(), 0, "ben's share is shown to cara");
    await page.locator('[data-shared-patterns] [data-empty]').waitFor();
    await page.unroute('**/api/shared');
    await page.context().close();
  });

  await step('cara, whose profile is off, is not posting until she turns it on herself', async () => {
    const page = await open(browser, cara, 'narrow');
    await api(page, 'PUT', '/api/social/me/state', { state: 'off' });   // as if switched off on another device
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await go(page, 'home');
    await page.locator('[data-profile-off] [data-turn-on]').waitFor();
    assert.equal(await page.locator('[data-new-post]').count(), 0);
    await refused(page, 'POST', '/api/social/posts', 409, 'social_profile_needed', { op_id: id(), audience: 'followers', body: 'x', pictures: [] });
    await measured(page, 'Home with the profile off, 320');
    await shot(page, 'home-320-off');
    await page.locator('[data-turn-on]').click();
    await page.locator('[data-new-post]').waitFor();
    const { version } = (await api(page, 'GET', '/api/social/me')).profile;
    await api(page, 'PUT', '/api/social/me', { version, preferred_name: null, bio: '', visibility: 'private' });
    await refused(pages.ana, 'GET', `/api/social/people/${(await api(page, 'GET', '/api/social/me')).profile.id}`, 404, 'social_person_not_found');
    await page.context().close();
  });

  await step('olda, from before, has no profile: reading changes nothing, and turning it on is her choice', async () => {
    const page = await open(browser, olda, 'phone');
    for (let read = 0; read < 2; read += 1) assert.equal((await api(page, 'GET', '/api/social/me')).profile, null);
    assert.equal(inside("import sqlite3\nprint(sqlite3.connect('/data/recipes.db').execute(\"SELECT COUNT(*) FROM social_profiles p JOIN users u ON u.id=p.user_id WHERE u.username='olda'\").fetchone()[0])"), '0');
    await go(page, 'home');
    await page.locator('[data-no-profile] [data-turn-on]').click();
    await page.locator('[data-new-post]').waitFor();
    const own = (await api(page, 'GET', '/api/social/me')).profile;
    assert.deepEqual([own.username, own.name, own.preferred_name, own.state, own.visibility], ['olda', 'olda', null, 'on', 'members']);
    await page.context().close();
  });

  await step('tablet and desktop, light and dark: Home, patterns and Shared with me use the room', async () => {
    for (const [size, theme] of [['tablet', 'light'], ['desktop', 'dark'], ['desktop', 'light']]) {
      const page = await open(browser, ana, size);
      await looks(page, 'en', theme);
      await page.reload();
      await page.locator('.app-shell').waitFor();
      await go(page, 'home');
      await page.locator(`[data-post="${facts.firstPost}"]`).waitFor();
      assert.equal(await page.locator('[data-new-post]:visible').count(), 1);
      await measured(page, `Home, ${size}, ${theme}`);
      await shot(page, `home-${size}-${theme}`);
      await go(page, 'recipes');
      if (size === 'desktop') {
        // ST-165: a desktop chooses the collection from the same heading, with no row of tabs or selects above it.
        assert.equal(await page.locator('[data-workshop-selects]:visible, [data-pattern-tab]').count(), 0, 'a second way to choose the collection');
        assert.equal(await page.locator('.collection-toolbar-heading [data-pattern-select]').count(), 1);
      }
      await measured(page, `patterns, ${size}, ${theme}`);
      await shot(page, `patterns-${size}-${theme}`);
      await go(page, 'sharedPatterns');
      await measured(page, `Shared with me, ${size}, ${theme}`);
      await page.context().close();
    }
  });

  await step('projects on a phone: one New project, one labelled status choice that changes the cards, a calm empty list', async () => {
    const list = page => page.locator('.projects-list');
    const cards = (page, count) => page.waitForFunction(count => document.querySelectorAll('.projects-list .project-card').length === count, count);
    async function projects(page) {
      await place(page, 'projects');   // ST-159: My Studio
      await list(page).waitFor();
    }
    async function oneCreateAction(page) {
      const words = (await list(page).locator('.projects-head .project-button--main').innerText()).trim();
      assert.equal(await list(page).locator('button:visible').filter({ hasText: words }).count(), 1, `one ${words}`);
      assert.equal(await list(page).locator('.projects-empty button').count(), 0, 'no second creation button when empty');
    }
    const select = page => page.locator('[data-projects-filter]');
    const looked = async (page, language, theme) => { await looks(page, language, theme); await page.reload(); await page.locator('.app-shell').waitFor(); await projects(page); };

    // Empty, 320, light.
    const page = await open(browser, ana, 'narrow');
    await looked(page, 'en', 'light');
    await list(page).locator('.projects-empty').waitFor();
    const box = await select(page).evaluate(element => ({ height: element.getBoundingClientRect().height, font: parseFloat(getComputedStyle(element).fontSize),
      label: element.closest('label').querySelector('span').textContent.trim() }));
    assert(box.height >= 44 && box.font >= 16 && box.label === 'Show projects', JSON.stringify(box));
    assert.equal(await select(page).inputValue(), 'open');
    const options = await select(page).locator('option').allInnerTexts();
    assert(options.length === 8 && options.every(text => text.endsWith(' (0)')), options.join('|'));
    assert.equal(await list(page).locator('.projects-intro:visible, .projects-filter:visible').count(), 0, 'no introduction or row of pills on a phone');
    await oneCreateAction(page);
    const suggestions=list(page).locator('[data-project-pattern]');
    await suggestions.first().waitFor();
    const picked=await suggestions.first().innerText();
    assert(picked.trim(),'a saved pattern is offered when no projects exist');
    await suggestions.first().click();
    await dialog(page).locator('.project-dialog-pattern').waitFor();
    assert((await dialog(page).locator('.project-dialog-pattern').innerText()).includes(picked.trim()));
    assert.equal(await dialog(page).locator('input[type=radio]').count(),0,'the suggested pattern is already selected');
    await dialog(page).locator('header button').click();
    await measured(page, 'projects, empty, 320');
    await shot(page, 'projects-empty-320-light');

    // Five invented projects with different statuses.
    for (const status of ['active', 'planned', 'paused', 'completed', 'frogged']) {   // a new project starts active; the rest move there as a person would
      const made = await api(page, 'POST', '/api/projects', { recipe_id: facts.pattern, name: `Invented ${status} hat`, status: 'active' });
      if (status !== 'active') await api(page, 'PUT', `/api/projects/${made.id}`, { version: made.version, status });
    }
    await looked(page, 'en', 'light');
    await cards(page, 3);
    assert.equal(await select(page).locator('option[value=open]').innerText(), 'Open (3)');
    assert.equal(await select(page).locator('option[value=all]').innerText(), 'All (5)');
    await select(page).focus();
    await page.keyboard.press('ArrowDown');   // the keyboard moves the choice too
    assert.equal(await select(page).inputValue(), 'active');
    await cards(page, 1);
    await select(page).selectOption('completed');
    await cards(page, 1);
    await list(page).locator('.project-card', { hasText: 'Invented completed hat' }).waitFor();
    await select(page).selectOption('abandoned');
    await cards(page, 0);
    await list(page).locator('.projects-empty').waitFor();
    await oneCreateAction(page);
    await select(page).selectOption('all');
    await cards(page, 5);
    await list(page).locator('.projects-head .project-button--main').click();
    await dialog(page).waitFor();
    await page.keyboard.press('Escape');
    await dialog(page).waitFor({ state: 'detached' });
    await shot(page, 'projects-all-320-light');

    // The other phone looks: 320 dark in German, 390 light in German, 390 dark in English.
    for (const [size, language, theme] of [['narrow', 'de', 'dark'], ['phone', 'de', 'light'], ['phone', 'en', 'dark']]) {
      await page.setViewportSize(SIZES[size]);
      await looked(page, language, theme);
      await cards(page, 3);
      if (language === 'de') assert.equal(await page.locator('.projects-filter-select span').innerText(), 'Projekte anzeigen');
      await oneCreateAction(page);
      assert(await list(page).locator('.project-card').first().evaluate(card => card.getBoundingClientRect().top) < SIZES[size].height - 120, 'the first project is in the first screen');
      await measured(page, `projects, ${size}, ${language}, ${theme}`);
      await shot(page, `projects-${SIZES[size].width}-${language}-${theme}`);
    }
    await list(page).locator('.project-card').first().click();
    await page.locator('.workbench').waitFor();
    await looks(page, 'en', 'light');
    await page.context().close();

    // A desktop keeps its row of status buttons.
    const desk = await open(browser, ana, 'desktop');
    await looked(desk, 'en', 'light');
    assert.equal(await select(desk).isVisible(), false);
    const buttons = list(desk).locator('.projects-filter button');
    assert.equal(await buttons.count(), 8);
    await buttons.nth(4).click();   // Finished
    assert.equal(await buttons.nth(4).getAttribute('aria-pressed'), 'true');
    await cards(desk, 1);
    await oneCreateAction(desk);
    await measured(desk, 'projects, desktop');
    await shot(desk, 'projects-desktop-light');
    await desk.context().close();
  });

  await step('ST-159: My Studio opens Projects and makes a pattern in the same form as anywhere else (ST-171: from its Pattern Editor); My Account is first in the Menu', async () => {
    const page = pages.ana;
    await place(page, 'projects');
    await page.locator('.projects-list').waitFor();
    assert.equal(await page.locator('.mobile-nav-item-main:visible').count(), 4, 'My Library, Social, My Studio and the Menu');
    assert.deepEqual(await page.locator('.mobile-nav-item-main:visible').evaluateAll(all => all.map(item => item.dataset.nav)), ['library', 'home', 'studio', 'menu']);
    assert.equal(await page.locator('[data-nav=studio].active:visible').count(), 1);
    await page.locator('[data-workshop-select]').selectOption('pattern-editor');
    await page.locator('[data-pattern-editor-way=write]').click();
    const wizard = page.locator('.iw-modal');
    await wizard.waitFor();
    assert.equal(await wizard.locator('[data-import-way-select] select').inputValue(), 'create', 'the create-from-scratch way of the one import form');
    assert.equal(await page.locator('[data-nav=studio].active').count() > 0, true, 'My Studio stays marked under the form');
    await wizard.locator('.iw-close, button[aria-label="Close"]').first().click();
    await wizard.waitFor({ state: 'detached' });
    await page.locator('[data-nav=menu]').click();
    // ST-164: the Menu names the four places in the order of the bar, then the rest.
    const items = await page.locator('.app-menu .app-menu-item').evaluateAll(all => all.map(item => item.dataset.menuItem));
    assert.deepEqual(items.slice(0, 4), ['library', 'home', 'studio', 'account']);
    await page.locator('.app-menu .app-menu-item[data-menu-item=account]').click();
    await page.locator('.settings-page').waitFor();
    await shot(page, 'studio-account-from-menu');
  });

  // Until now New project was only opened and closed here: nothing showed that an import started from it comes back to the form, chosen.
  await step('a pattern imported from New project on a phone is the one chosen there; cancelling keeps the form; a batch chooses nothing by itself', async () => {
    const form = page => page.locator('form.project-dialog');
    const wizard = page => page.locator('.iw-modal');
    const choice = (page, title) => form(page).locator('.project-choices label', { hasText: title }).locator('input');
    const nameField = page => form(page).locator('.project-field input[maxlength="200"]');
    const later = page => form(page).locator('.project-check input');
    const started = async page => (await api(page, 'GET', '/api/projects')).projects;
    async function newProject(page) {
      await place(page, 'projects');   // ST-159: My Studio
      await page.locator('.projects-list .projects-head .project-button--main').click();
      await choice(page, 'Invented mittens').waitFor();
    }
    async function onlyTheImporter(page) {
      await wizard(page).waitFor();
      assert.equal(await form(page).isVisible(), false, 'New project stays visible under the importer');
      assert.equal(await page.evaluate(() => [...document.querySelectorAll('[aria-modal=true]')].filter(box => box.getClientRects().length && !box.closest('[inert]')).length), 1, 'two dialogs at once');
    }
    async function cameBack(page) {
      await wizard(page).waitFor({ state: 'detached' });
      await form(page).waitFor();
      await page.waitForFunction(() => document.activeElement?.matches('[data-project-import]'));
    }

    // Cancelling, 390: the name, the plan and the pattern chosen before are all still there.
    const page = await open(browser, ana, 'phone');
    await looks(page, 'en', 'light');
    await page.reload();
    await page.locator('.app-shell').waitFor();
    const before = (await started(page)).length;
    await newProject(page);
    const importButton = form(page).locator('[data-project-import]');
    assert.equal((await importButton.innerText()).trim(), 'Import a pattern');
    assert(await importButton.evaluate(button => button.getBoundingClientRect().height >= 44), 'Import a pattern is too small to press');
    await choice(page, 'Invented mittens').check();
    await nameField(page).fill('Invented winter set');
    await later(page).check();
    await measured(page, 'new project with an import, 390');
    await shot(page, 'project-import-form-390');
    await importButton.click();
    await onlyTheImporter(page);
    await shot(page, 'project-import-wizard-390');
    await page.keyboard.press('Escape');   // nothing typed in the importer yet, so it goes at once
    await cameBack(page);
    assert.equal(await nameField(page).inputValue(), 'Invented winter set');
    assert.equal(await later(page).isChecked(), true);
    assert.equal(await choice(page, 'Invented mittens').isChecked(), true);

    // Importing pasted words: saving the one pattern chooses it, and only Start project starts.
    await importButton.click();
    await onlyTheImporter(page);
    await page.locator('[data-import-way-select] select').selectOption('text');
    await wizard(page).getByLabel('Pattern name').fill('Invented pasted beanie');
    await wizard(page).getByLabel('Pattern text').fill('Row 1: invented stitches all round.\nRow 2: invented stitches again.');
    await wizard(page).getByRole('button', { name: 'Look at it first', exact: true }).click();
    await page.locator('#iw-title').waitFor();
    const save = wizard(page).getByRole('button', { name: 'Save and use for the project' });
    await save.waitFor();
    const confirmed = page.waitForResponse(response => response.url().includes('/api/import/confirm/') && response.request().method() === 'POST');
    await save.click();
    const recipe = (await (await confirmed).json()).recipe_id;
    await cameBack(page);
    assert.equal(await choice(page, 'Invented pasted beanie').isChecked(), true, 'the imported pattern is not the one chosen');
    assert.equal(await choice(page, 'Invented mittens').isChecked(), false);
    assert.equal(await nameField(page).inputValue(), 'Invented winter set');
    assert.equal(await later(page).isChecked(), true);
    assert.equal((await started(page)).length, before, 'a project was started without Start project');
    await later(page).uncheck();
    await shot(page, 'project-import-chosen-390');
    await form(page).locator('button[type=submit]', { hasText: 'Start project' }).click();
    await page.locator('.workbench').waitFor();
    const made = (await started(page)).filter(project => project.name === 'Invented winter set');
    assert.equal(made.length, 1, 'one project, once');
    assert.equal(made[0].recipe_id, recipe);
    assert.equal(made[0].status, 'active');
    assert.equal(made[0].pattern_title, 'Invented pasted beanie');
    await page.locator('.workbench', { hasText: 'Invented winter set' }).waitFor();

    // 320 in German: the same action, and choosing a saved pattern still starts a project as before.
    await page.setViewportSize(SIZES.narrow);
    await looks(page, 'de', 'dark');
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await newProject(page);
    assert.equal((await importButton.innerText()).trim(), 'Muster importieren');
    await measured(page, 'new project with an import, 320, de');
    await shot(page, 'project-import-form-320-de-dark');
    await choice(page, 'Invented cowl').check();
    await nameField(page).fill('Invented saved cowl');
    await form(page).locator('button[type=submit]').click();
    await page.locator('.workbench', { hasText: 'Invented saved cowl' }).waitFor();
    const saved = (await started(page)).find(project => project.name === 'Invented saved cowl');
    assert.equal(saved.pattern_title, 'Invented cowl');

    // Two waiting imports: each saved one is offered, none is chosen for the person, and Close leaves the choice alone.
    await looks(page, 'en', 'light');
    for (const title of ['Invented queued scarf', 'Invented queued socks']) await api(page, 'POST', '/api/import/text', { title, text: `Row 1: ${title}.`, format: 'plain' });
    await page.setViewportSize(SIZES.phone);
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await newProject(page);
    await choice(page, 'Invented mittens').check();
    await importButton.click();
    await onlyTheImporter(page);
    for (let left = 2; left > 0; left -= 1) {
      await page.locator('#iw-title').waitFor();
      assert.equal(await wizard(page).getByRole('button', { name: 'Save and use for the project' }).count(), 0, 'one of several is chosen without asking');
      const next = page.waitForResponse(response => response.url().includes('/api/import/confirm/') && response.request().method() === 'POST');
      await wizard(page).getByRole('button', { name: 'Save & next' }).click();
      assert.equal((await next).status(), 200);
    }
    await wizard(page).locator('.iw-btn-primary', { hasText: 'Close' }).click();
    await cameBack(page);
    assert.equal(await choice(page, 'Invented mittens').isChecked(), true, 'a batch changed the choice');
    for (const title of ['Invented queued scarf', 'Invented queued socks']) assert.equal(await choice(page, title).isChecked(), false, title);
    await choice(page, 'Invented queued socks').check();
    await shot(page, 'project-import-batch-390');
    await page.keyboard.press('Escape');
    await page.locator('.project-dialog.question .project-button--danger').click();
    await form(page).waitFor({ state: 'detached' });
    assert.equal((await started(page)).length, before + 2, 'closing the form started a project');
    await page.context().close();

    // A desktop: the same action beside the search, inside the dialog.
    const desk = await open(browser, ana, 'desktop');
    await newProject(desk);
    await measured(desk, 'new project with an import, desktop');
    await shot(desk, 'project-import-form-desktop');
    await desk.context().close();
  });
  await step('simple sharing and Community on a narrow phone, including a bulk retry after a lost reply', async()=>{
    const page=await open(browser,ana,'narrow');
    const titles=['Invented pocket flower','Invented pocket leaf','Invented pocket star'];
    const patterns=[];
    for(const title of titles){
      const answer=await page.request.post(`${base}/api/recipes`,{headers:await token(page.context()),multipart:{title,description:'An invented small crochet make.',files:{name:'make.txt',mimeType:'text/plain',buffer:Buffer.from('US crochet terms\nRound 1: 6 sc in a magic ring. (6 sts)')}}});
      assert(answer.ok(),await answer.text());patterns.push((await answer.json()).id);
    }
    // The page opened on My Library before these were made through the API, so it is drawn again with them.
    await page.reload();
    await page.locator('.app-shell').waitFor();
    await go(page,'recipes');
    await page.locator('.recipe-card',{hasText:titles[0]}).click();
    // ST-157: a pattern opens to its reading, so Share waits in the reading menu, not in a bar of its own.
    await readingMenu(page,'[data-share-pattern]');
    assert.equal(await dialog(page).locator('[data-share-options]').getAttribute('open'),null);
    assert.equal(await dialog(page).locator('input:visible').count(),1,'sharing only asks for the recipient');
    await dialog(page).locator('[data-recipient]').fill('cara');
    await measured(page,'simple sharing, 320');await shot(page,'simple-share-320');
    await dialog(page).locator('footer button[type=submit]').click();
    await dialog(page).locator('[data-shared]').waitFor();
    const shared=(await api(page,'GET','/api/shares')).shares.find(item=>item.recipe_id===patterns[0]||item.title===titles[0]);
    assert(shared,'one click makes the share');
    await dialog(page).locator('footer button[type=submit]').click();
    await readingMenu(page,'[data-offer-pattern]');
    await dialog(page).locator('[data-publish-credit]').waitFor();
    assert.equal(await dialog(page).locator('[data-publish-options]').getAttribute('open'),null);
    assert.equal(await dialog(page).locator('[data-publish-credit]').inputValue(),'Shared by ana');
    await measured(page,'simple Community, 320');await shot(page,'simple-community-320');
    await dialog(page).locator('footer button[type=submit]').click();
    await dialog(page).locator('[data-submitted]').waitFor();
    await dialog(page).locator('footer button[type=submit]').click();
    await page.locator('[data-read-back]').click();
    await go(page,'recipes');
    // ST-165 (owner): no Select mode beside cards that have checkboxes; Select all once one is ticked; the count said
    // once; on a phone the four things to do with the selection are one menu, and opening it changes nothing selected.
    assert.equal(await page.locator('.select-mode-btn').count(),0,'a Select mode button');
    for(const title of titles.slice(1))await page.locator('.recipe-card-wrap',{hasText:title}).locator('input[type=checkbox]').check();
    assert.equal((await page.locator('[data-selection-count]').innerText()).trim(),'2 patterns selected');
    assert.equal(await page.evaluate(()=>(document.body.innerText.match(/\bselected\b/gi)||[]).length),1,'the count is said once');
    await page.locator('[data-select-all=all]').waitFor();
    assert.equal(await page.locator('[data-offer-selected]').count(),0,'four stacked buttons on a phone');
    await page.locator('[data-selection-menu]').click();
    await page.locator('[data-selection-menu-list]').waitFor();
    assert.equal(await page.locator('.recipe-card-check input:checked').count(),2,'opening the menu changed the selection');
    await page.keyboard.press('Escape');   // closed again, nothing of the bar or the navigation is covered
    await page.locator('[data-selection-menu-list]').waitFor({state:'detached'});
    const barReach=await page.evaluate(()=>[...document.querySelectorAll('.selection-toolbar button, .mobile-nav-collapse, .mobile-nav-peek')].filter(one=>one.getClientRects().length)
      .map(one=>{const r=one.getBoundingClientRect();const at=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return {one:one.className,reached:Boolean(at&&(at===one||one.contains(at)))};}));
    assert(barReach.length>=4&&barReach.every(item=>item.reached),'the selection bar and the navigation cover each other: '+JSON.stringify(barReach));
    await page.locator('[data-selection-menu]').click();
    await page.locator('[data-offer-selected]').click();
    await dialog(page).locator('[data-community-item]').nth(1).waitFor();
    await measured(page,'bulk Community, 320');await shot(page,'bulk-community-320');
    let lost=0;
    await page.route('**/api/publishing/submissions',async route=>{
      if(route.request().method()!=='POST'||lost++)return route.continue();
      await route.fetch();return route.abort('connectionreset');
    });
    await dialog(page).locator('footer button[type=submit]').click();
    await dialog(page).locator('[data-community-item][data-state=failed]').waitFor();
    await dialog(page).locator('footer button[type=submit]').click();
    await dialog(page).locator('[data-community-item][data-state=sent]').nth(1).waitFor();
    await page.unroute('**/api/publishing/submissions');
    const submissions=(await api(page,'GET','/api/publishing/submissions')).submissions.filter(row=>patterns.includes(row.recipe_id));
    assert.equal(submissions.length,3,'a lost reply never submits a selected pattern twice');
    for(const row of submissions){
      const full=await api(page,'GET',`/api/publishing/submissions/${row.id}`);
      assert.equal(full.shown.attribution,'Shared by ana');
      assert.deepEqual(full.shown.others_may,{remix:false,publish:false},'simple sharing does not grant remix rights');
      assert.equal(full.state,'pending');
    }
    await dialog(page).locator('footer button[type=submit]').click();
    for(const title of titles.slice(1))await page.locator('.recipe-card-wrap',{hasText:title}).locator('input[type=checkbox]').check();
    await page.locator('[data-selection-menu]').click();   // ST-165: the phone's menu of what to do with the selection
    await page.locator('[data-offer-selected]').click();
    await dialog(page).locator('[data-community-item][data-state=sent]').nth(1).waitFor();
    assert.equal((await api(page,'GET','/api/publishing/submissions')).submissions.filter(row=>patterns.includes(row.recipe_id)).length,3,'reopening a batch recognises its pending submissions');
    await dialog(page).locator('footer button[type=submit]').click();
    await page.context().close();
  });

  // ST-156. Until now nothing here showed how much of a phone the pattern of a project gets, that tools stay away until a
  // person chooses them and keep everything while hidden, that fullscreen and two fingers work on the pattern, or that the
  // choice of one person never reaches the next one on the same phone.
  const reading = {};
  await step('a project started on a phone opens to its pattern; tools come when chosen, and hiding them changes nothing in them', async () => {
    const page = await open(browser, ana, 'large');
    reading.context = page.context();
    await looks(page, 'en', 'light');
    await page.reload();
    await page.locator('.app-shell').waitFor();
    // As the tester did: a pattern, then a new project (ST-160: from Add to project).
    await go(page, 'recipes');
    await page.locator('.recipe-card', { hasText: 'Invented mittens' }).first().click();
    const earlier = new Set((await api(page, 'GET', '/api/projects')).projects.map(item => item.id));
    await page.locator('.viewer').waitFor();
    // ST-157: a pattern from the library opens to its own pages, with nothing of writing one on the screen.
    await page.locator('[data-reading-page] img').first().waitFor();
    for (const furniture of ['.set-cover-btn', '.annotation-toggle', '[data-pdf-zoom]', '[data-native-convert]', '.recipe-reading-compact',
      '.viewer-mode-tabs', '.viewer-native-tabs', '.mobile-nav--recipe', '.mobile-nav-recipe-split-btn--tools',
      '.viewer-action-btn[aria-label="Crochet tools"]']) {
      assert.equal(await page.locator(furniture).count(), 0, `${furniture} while reading`);
    }
    assert.equal(await page.locator('[data-read-back]').getAttribute('aria-label'), 'Back to patterns');
    await measured(page, 'reading a pattern, 412');
    await shot(page, 'pattern-read-412');
    // A tap on the pattern gives it the whole screen; the buttons lie over it and go when they are not in use.
    const finger = await page.context().newCDPSession(page);
    const scroll = page.locator('[data-reading-scroll]');
    const bar = page.locator('.reading-bar');
    const spot = await middle(page.locator('[data-reading-page] img').first());
    const zoomed = () => page.locator('.reading-zoom').getAttribute('data-zoom');
    const onPage = () => page.locator('[data-reading-count]').innerText();
    await finger.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: spot.x, y: spot.y + 140, id: 0 }] });
    for (const y of [110, 70, 30, -10, -50]) await finger.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: spot.x, y: spot.y + y, id: 0 }] });
    await finger.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await poll(async () => (await scroll.evaluate(element => element.scrollTop)) > 80, 'one finger moved the pattern');
    assert.equal(await page.locator('.reader--immersive').count(), 0, 'a drag over the pattern took the whole screen');
    const place = [await onPage(), await zoomed()];
    await tap(finger, spot);
    await page.locator('.reader--immersive').waitFor();
    assert.equal(await bar.getAttribute('data-reading-controls'), 'shown', 'the buttons on entry');
    await shot(page, 'pattern-read-412-immersive');
    await measured(page, 'the whole screen for a pattern, 412', ['headings']);
    await poll(async () => (await bar.getAttribute('data-reading-controls')) === 'hidden', 'the buttons went by themselves');
    assert.equal(await bar.evaluate(element => getComputedStyle(element).pointerEvents), 'none', 'the hidden buttons still catch the pattern');
    await tap(finger, spot);
    await poll(async () => (await bar.getAttribute('data-reading-controls')) === 'shown', 'a tap brought the buttons back');
    // Kept visible is a choice of this phone, and the reading menu over the pattern is the same one as below it.
    await readingMenu(page, '[data-keep-controls]');
    await page.waitForTimeout(3600);
    assert.equal(await bar.getAttribute('data-reading-controls'), 'shown', 'kept visible went away anyway');
    assert.equal(await page.evaluate(() => localStorage.getItem('stitch_reading_controls_v1')), 'keep');
    await readingMenu(page, '[data-keep-controls]');
    await page.locator('[data-reading-exit]').click();
    await page.locator('.reader--immersive').waitFor({ state: 'detached' });
    assert.deepEqual([await onPage(), await zoomed()], place, 'the whole screen moved the reading');
    await finger.detach();
    // ST-157 review (R3): the whole screen holds the pages and their own bar only. Notes, a dialog or the text open after
    // leaving it, in the browser's own full screen and in the page's own, and the header is back for whatever comes next.
    // Who owns the full screen is asked of the browser itself, since a box outside it still has a size.
    const owner = () => page.evaluate(() => (document.fullscreenElement ? (document.fullscreenElement.matches('[data-reading-surface]') ? 'reader' : 'other') : 'none'));
    const whole = async () => {
      // A menu that was just used closes on the next frame: wait for that, or the helper takes it for one already open.
      await page.locator('[data-viewer-action-menu][open]').waitFor({ state: 'detached' });
      await readingMenu(page, '[data-read-full]');   // the reader's own button is for wider screens; a phone has the menu or a tap
      await page.locator('.reader--immersive').waitFor();
      // The page hands its menu to the bar over the pattern one render later: until then the header's is still there.
      await page.locator('.reading-bar [data-viewer-action-menu]').waitFor();
      await page.locator('[data-read-bar]').waitFor({ state: 'detached' });
      return [await page.locator('[data-reading-surface]').getAttribute('data-focus'), await owner()];
    };
    const left = async (what) => {
      await page.locator('.reader--immersive').waitFor({ state: 'detached' });
      await poll(async () => (await owner()) === 'none', `${what}: still in full screen`, 3);   // the browser leaves a moment later
      await page.locator('[data-read-bar] [data-read-back]').waitFor();
    };
    const onTop = locator => locator.evaluate(element => { const box = element.getBoundingClientRect();
      return element.contains(document.elementFromPoint(box.left + box.width / 2, box.top + Math.min(box.height / 2, 20))); });
    assert.deepEqual(await whole(), ['full', 'reader'], 'the browser\'s own full screen');
    await readingMenu(page, '[data-read-notes]');
    await left('notes');
    const noteBox = page.locator('[data-pattern-notes-box]:visible').first();
    await noteBox.fill('Invented reading note in passing');
    assert(await onTop(noteBox), 'the notes are covered');
    await page.locator('[data-reading-notes] .reading-aside-head button').click();
    assert.deepEqual(await whole(), ['full', 'reader'], 'the browser\'s own full screen, again');
    await readingMenu(page, '[data-read-source=text]');
    await left('the text');
    await page.locator('.text-version-panel').filter({ hasText: 'Round 1' }).waitFor();
    await readingMenu(page, '[data-read-source=pdf]');
    await page.locator('[data-reading-page] img').first().waitFor();
    // The page's own full screen, where the browser has none: the same, with one dialog that can be reached.
    const enabled = await page.evaluate(() => { window.__fullscreenEnabled = Object.getOwnPropertyDescriptor(Document.prototype, 'fullscreenEnabled');
      Object.defineProperty(Document.prototype, 'fullscreenEnabled', { configurable: true, get: () => false }); return document.fullscreenEnabled; });
    assert.equal(enabled, false);
    assert.deepEqual(await whole(), ['view', 'none'], 'the page\'s own full screen');
    await readingMenu(page, '[data-read-project]');
    await left('Add to project');
    // ST-160: Add to project opens the chooser of one's projects, and a new project starts from there with the same form.
    assert(await onTop(page.locator('[data-chooser-new]')), 'the chooser is covered');
    await page.locator('[data-chooser-new]').click();
    await dialog(page).locator('footer button[type=submit]').waitFor();
    assert.equal(await page.locator('.project-dialog[role=dialog]').count(), 1, 'New project opened more than one dialog');
    assert(await onTop(dialog(page).locator('footer button[type=submit]')), 'the dialog is covered');
    await page.keyboard.press('Escape');
    await page.locator('.project-dialog[role=dialog]').waitFor({ state: 'detached' });
    assert.deepEqual(await whole(), ['view', 'none'], 'the page\'s own full screen, again');
    await readingMenu(page, '[data-read-notes]');
    await left('notes over the page\'s own full screen');
    await poll(async () => (await noteBox.inputValue()) === 'Invented reading note in passing', 'the note in passing comes back');   // from the server, a moment after the box opens
    assert(await onTop(noteBox), 'the notes are under the page\'s own full screen');
    await page.locator('[data-reading-notes] .reading-aside-head button').click();
    await page.evaluate(() => Object.defineProperty(Document.prototype, 'fullscreenEnabled', window.__fullscreenEnabled));
    // Nothing of writing a pattern was taken away: Edit has the cover, the pencil and the tools, and leads back to reading.
    await readingMenu(page, '[data-edit-mode]');
    await page.locator('.mobile-nav--recipe').waitFor();
    for (const tool of ['.set-cover-btn', '.annotation-toggle', '[data-pdf-zoom]', '.mobile-nav-recipe-split-btn--tools']) {
      assert.equal(await page.locator(tool).count() > 0, true, `${tool} in Edit`);
    }
    await shot(page, 'pattern-edit-412');
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.mobile-panel--actions [data-read-mode-row]').click();
    await page.locator('[data-reading-page] img').first().waitFor();
    // The pattern answers New project once it has loaded: tapped again until it does, as a person would. It waits in the
    // chooser of Add to project (ST-160).
    await poll(async () => {
      await readingMenu(page, '[data-read-project]');
      await page.locator('[data-chooser-new]').click();
      return dialog(page).locator('footer button[type=submit]').waitFor({ timeout: 1500 }).then(() => true, () => false);
    }, 'the new project form');
    await dialog(page).locator('footer button[type=submit]').click();
    await page.locator('.workbench').waitFor();
    await page.locator('.pattern-page img').first().waitFor();
    reading.id = (await api(page, 'GET', '/api/projects')).projects.find(item => !earlier.has(item.id))?.id;
    assert(reading.id, 'the new project');
    // Only the pattern and its reading controls: no tabs, step bar, helpers, timer or counter.
    for (const extra of ['.workbench-tabs', '.current-step', '.workbench-dock', '[data-keys]', '[data-wake]', '.timer-chip', '.dock-show']) {
      assert.equal(await page.locator(extra).count(), 0, `${extra} in a fresh reading view`);
    }
    const back = page.locator('[data-project-back]');
    assert.deepEqual([await back.getAttribute('aria-label'), (await back.innerText()).trim()], ['Back to projects', 'Projects']);
    for (const control of ['[data-focus-enter]', '[data-notes-toggle]', '.pattern-zoom']) assert(await page.locator(control).isVisible(), control);
    reading.fresh = await area(page);
    assert(reading.fresh.share >= 0.6, `the pattern gets ${JSON.stringify(reading.fresh)}`);
    await measured(page, 'reading, 412');
    await shot(page, 'reading-412-fresh');

    // Counters, steps and progress, chosen in the checklist; the dialog says what hiding does and where the choice is kept.
    await tools(page, { counters: true, steps: true, progress: true });
    await page.locator('.workbench-tabs [data-panel="counters"]').waitFor();
    assert.deepEqual(await page.locator('.workbench-tabs button').allInnerTexts(), ['Pattern', 'Working steps', 'Counters', 'Progress']);
    for (let i = 0; i < 3; i += 1) await page.locator('.workbench-dock .counter-step--add').click();
    await poll(async () => (await counts(page, reading.id)).round === 3, 'three on the server');
    await page.locator('.timer-chip button[aria-label="Start"]').click();
    await page.locator('.timer-chip[data-timer="running"]').waitFor();
    // Asked for from another tab, the notes bring the pattern forward with them, and there is only the one notes panel.
    await page.locator('.workbench-tabs [data-panel="counters"]').click();
    await page.locator('[data-notes-toggle]').click();
    assert.equal(await page.locator('.workbench-tabs [data-panel="pattern"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('[data-notes-toggle]').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('.notes-panel').count(), 1);
    await page.locator('[data-reading-notes] textarea').fill('Invented project note');
    await poll(async () => (await api(page, 'GET', `/api/projects/${reading.id}`)).notes.body === 'Invented project note', 'the note on the server');
    const kept = async () => {
      const project = await api(page, 'GET', `/api/projects/${reading.id}`), records = await api(page, 'GET', `/api/projects/${reading.id}/records`);
      return JSON.stringify([project.counters.items.map(item => [item.key, item.value]), project.notes.body, records.work.length, records.worked_seconds > -1]);
    };
    const before = await kept();
    await page.locator('[data-notes-toggle]').click();
    await shot(page, 'reading-412-tools');

    // The dock goes away with one labelled button, and comes back: nothing counts, stops or resets.
    await page.locator('[data-dock-hide]').click();
    await page.locator('.workbench-dock').waitFor({ state: 'detached' });
    await page.locator('[data-dock-show]').waitFor();
    assert.equal(await page.locator('[data-dock-hide]').count(), 0);
    reading.hidden = await area(page);
    await shot(page, 'reading-412-dock-hidden');
    await page.reload();
    await page.locator('[data-dock-show]').waitFor();   // kept on this phone
    await page.locator('[data-dock-show]').click();
    assert.equal(await page.locator('.workbench-dock .counter-value').innerText(), '3');
    // Every tool off: the tabs and the furniture go, the time goes on, and everything is there again when turned back on.
    await tools(page, { counters: false, steps: false, progress: false, notes: false });
    for (const extra of ['.workbench-dock', '.current-step', '[data-notes-toggle]', '.dock-show']) assert.equal(await page.locator(extra).count(), 0, `${extra} after hiding`);
    // A running timer stays in sight, and so does the way to it.
    await page.locator('.timer-chip[data-timer="running"]').waitFor();
    assert.deepEqual(await page.locator('.workbench-tabs button').allInnerTexts(), ['Pattern', 'Progress']);
    assert.equal(await kept(), before, 'hiding changed what is in the tools');
    await tools(page, { counters: true, notes: true });
    assert.equal(await page.locator('.workbench-dock .counter-value').innerText(), '3');
    await page.locator('[data-notes-toggle]').click();
    assert.equal(await page.locator('[data-reading-notes] textarea').inputValue(), 'Invented project note');
    await page.locator('[data-notes-toggle]').click();
    assert.equal(await kept(), before);
  });

  await step('fullscreen, two fingers and the notes keep the place, the zoom, the counts and what was typed', async () => {
    const page = reading.context.pages()[0];
    const place = async () => (await api(page, 'GET', `/api/projects/${reading.id}`)).position;
    const zoom = async () => Number(await page.locator('.pattern-zoom').getAttribute('data-zoom'));
    // Two fingers on the pattern, through the browser's own touch input: the zoom follows them and is kept once.
    const writes = [];
    page.on('request', request => { if (request.method() === 'PUT' && request.url().endsWith(`/api/projects/${reading.id}/position`)) writes.push(request.url()); });
    const touch = await page.context().newCDPSession(page);
    const box = await page.locator('.pattern-scroll').boundingBox();
    const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    const fingers = gap => [{ x: cx - gap, y: cy, id: 0 }, { x: cx + gap, y: cy, id: 1 }];
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: fingers(40) });
    for (const gap of [52, 64, 76, 88, 100]) {
      await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: fingers(gap) });
      await page.waitForTimeout(30);
    }
    const during = await zoom();
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    assert(during > 2.2 && during < 2.8, `the zoom between the fingers: ${during}`);
    await poll(async () => Math.abs((await place()).zoom - 2.5) < 0.01, 'the zoom kept on the server');
    assert(writes.length <= 2, `the place was sent ${writes.length} times for one gesture`);
    // One finger scrolls as always, and zooms nothing.
    const top = await page.locator('.pattern-scroll').evaluate(element => element.scrollTop);
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: cx, y: cy + 150, id: 0 }] });
    for (const y of [120, 80, 40, 0, -40]) await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: cx, y: cy + y, id: 0 }] });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await poll(async () => (await page.locator('.pattern-scroll').evaluate(element => element.scrollTop)) > top + 100, 'one finger scrolled');
    assert.equal(await zoom(), 2.5);
    await poll(async () => { const now = await place(); return now.page > 0 || now.page_offset > 0; }, 'the place after scrolling');
    // A gesture that the browser cancels changes nothing: the zoom, the page and the place on it are as before, and nothing is sent.
    // Once the scrolling has come to rest and its place is sent: a flick of one finger goes on for a while, and a place waits 800 ms.
    const resting = async () => JSON.stringify([await place(), await page.locator('.pattern-scroll').evaluate(element => element.scrollTop), writes.length]);
    await poll(async () => { const first = await resting(); await page.waitForTimeout(1500); return first === await resting(); }, 'the scrolling at rest');
    const kept = [await place(), await page.locator('.pattern-count').innerText(), writes.length];
    const scrolledTo = await page.locator('.pattern-scroll').evaluate(element => element.scrollTop);
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: fingers(60) });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: fingers(20) });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] });
    await poll(async () => (await zoom()) === 2.5, 'the cancelled gesture undone');
    await page.waitForTimeout(600);
    const back = await place();
    assert.deepEqual([back.zoom, back.page, back.page_offset], [kept[0].zoom, kept[0].page, kept[0].page_offset], 'the cancelled gesture moved the place');
    assert.equal(await page.locator('.pattern-count').innerText(), kept[1]);
    assert.equal(writes.length, kept[2], 'a cancelled gesture sent a place');
    assert(Math.abs(await page.locator('.pattern-scroll').evaluate(element => element.scrollTop) - scrolledTo) <= 2, 'the cancelled gesture moved the pattern');
    // The browser's own zoom stays for everything else on the page.
    assert.deepEqual(await page.evaluate(() => [document.querySelector('meta[name=viewport]').content, getComputedStyle(document.body).touchAction,
      getComputedStyle(document.querySelector('.workbench-head')).touchAction, getComputedStyle(document.querySelector('.pattern-scroll')).touchAction]),
    ['width=device-width, initial-scale=1, viewport-fit=cover', 'auto', 'auto', 'pan-x pan-y']);
    await poll(async () => { const now = await place(); return now.page > 0 || now.page_offset > 0; }, 'the place after scrolling');
    const read = await place();
    const where = await page.locator('.pattern-count').innerText();

    // A draft in the notes, then fullscreen: only the pattern, its bar and the way out.
    await page.locator('[data-notes-toggle]').click();
    await page.locator('[data-reading-notes] textarea').fill('Invented project note, and a draft');
    await page.locator('[data-focus-enter]').click();
    const kind = await page.locator('[data-focus]').getAttribute('data-focus');
    await page.locator('[data-focus-exit]').waitFor();
    for (const part of ['.workbench-head', '.workbench-tabs', '.workbench-dock', '[data-reading-notes]', '.crafting-bar']) {
      assert.equal(await page.locator(part).isVisible().catch(() => false), false, `${part} in fullscreen`);
    }
    reading.full = await area(page);
    assert(reading.full.share >= 0.85, `fullscreen: ${JSON.stringify(reading.full)}`);
    await measured(page, `fullscreen ${kind}`, ['headings']);
    await shot(page, 'reading-412-fullscreen');
    // ST-157: the buttons lie over the pattern and go when they are not in use; a tap brings them back. The counters are
    // not gone with them, they are in the menu, and they come only when they are asked for.
    const over = page.locator('.pattern-bar');
    await poll(async () => (await over.getAttribute('data-reading-controls')) === 'hidden', 'the buttons over the pattern went by themselves');
    assert.equal(await over.evaluate(element => getComputedStyle(element).pointerEvents), 'none', 'the hidden buttons still catch the pattern');
    await tap(touch, await middle(page.locator('.pattern-scroll')));
    await poll(async () => (await over.getAttribute('data-reading-controls')) === 'shown', 'a tap brought the buttons back');
    await page.locator('[data-reading-more] > summary').click();
    await page.locator('[data-reading-counters]').click();
    await page.locator('.workbench-dock .counter-value').waitFor();
    assert.equal(await page.locator('.workbench-dock .counter-value').innerText(), '3', 'the counters asked for in fullscreen');
    await shot(page, 'reading-412-fullscreen-counters');
    await page.locator('[data-focus-exit]').focus();
    await page.locator('[data-focus-exit]').click();
    await page.locator('[data-focus]').waitFor({ state: 'detached' });
    await page.locator('.workbench-dock').waitFor();
    assert.equal(await page.locator('[data-reading-notes] textarea').inputValue(), 'Invented project note, and a draft');
    assert.deepEqual([await zoom(), await page.locator('.pattern-count').innerText()], [2.5, where]);
    // Without the browser's full screen: the page covers the app's navigation itself, and turns with the phone.
    await page.evaluate(() => Object.defineProperty(Document.prototype, 'fullscreenEnabled', { configurable: true, get: () => false }));
    await page.locator('[data-focus-enter]').click();
    await page.locator('[data-focus="view"] [data-focus-kind="view"]').waitFor();
    const covered = () => page.evaluate(() => { const nav = document.querySelector('.mobile-nav').getBoundingClientRect();
      return document.elementFromPoint(innerWidth / 2, Math.min(innerHeight - 2, nav.top + nav.height / 2))?.closest('.workbench') !== null; });
    assert(await covered(), 'the navigation shows through fullscreen');
    await page.setViewportSize({ width: 915, height: 412 });
    assert((await area(page)).share >= 0.8, 'fullscreen on its side');
    assert(await covered());
    await shot(page, 'reading-915-fullscreen-side');
    await page.keyboard.press('Escape');
    await page.locator('[data-focus]').waitFor({ state: 'detached' });
    await page.setViewportSize(SIZES.large);
    assert.equal(await zoom(), 2.5);
    await page.locator('[data-notes-toggle]').click();   // closed; the draft is still there to come back to
    await poll(async () => (await api(page, 'GET', `/api/projects/${reading.id}`)).notes.body === 'Invented project note, and a draft', 'the draft saved');
    assert.equal((await counts(page, reading.id)).round, 3, 'reading counted');
    const after = await place();
    assert.deepEqual([after.zoom, after.page], [read.zoom, read.page], 'fullscreen moved the place');

    // A counter the project already uses stays when its count comes back to 0: nothing chosen on this phone, only the counts.
    await page.evaluate(() => Object.keys(localStorage).filter(key => key.includes(':tools:')).forEach(key => localStorage.removeItem(key)));
    await page.reload();
    await page.locator('.workbench-dock').waitFor();
    const lower = page.locator('.workbench-dock .counter-body .counter-step').first();
    for (let i = 0; i < 3; i += 1) await lower.click();
    await poll(async () => (await counts(page, reading.id)).round === 0, 'down to 0 on the server');
    await page.waitForTimeout(300);
    assert(await page.locator('.workbench-dock').isVisible(), 'the counter went away at 0');
    const undo = page.locator('.workbench-dock .counter-head button').first();
    for (let i = 0; i < 3; i += 1) await undo.click();
    await poll(async () => (await counts(page, reading.id)).round === 3, 'undone back to 3');

    // Keys count only with a counter on the screen: not over Progress, a hidden counter or fullscreen; then they do.
    const sent = [];
    page.on('request', request => { if (request.method() === 'POST' && request.url().endsWith(`/api/projects/${reading.id}/counter-events`)) sent.push(request.url()); });
    await tools(page, { helpers: true });
    await page.locator('.workbench-dock select').selectOption('round');
    await page.locator('[data-keys="off"]').click();
    await page.locator('[data-keys="on"]').waitFor();
    const key = async name => { await page.evaluate(() => document.activeElement?.blur()); await page.keyboard.press(name); await page.waitForTimeout(250); };
    await page.locator('.workbench-tabs [data-panel="progress"]').click();
    for (const name of [' ', 'ArrowUp', 'Control+z']) await key(name);
    await page.locator('.workbench-tabs [data-panel="pattern"]').click();
    await page.locator('[data-dock-hide]').click();
    for (const name of [' ', 'ArrowUp']) await key(name);
    await page.locator('[data-dock-show]').click();
    await page.locator('[data-focus-enter]').click();
    await page.locator('[data-focus-exit]').waitFor();
    for (const name of [' ', 'ArrowUp']) await key(name);
    await page.locator('[data-focus-exit]').focus();   // the buttons over the pattern fade; focus brings them back (ST-157)
    await page.locator('[data-focus-exit]').click();
    await page.locator('[data-focus]').waitFor({ state: 'detached' });
    assert.deepEqual([sent.length, (await counts(page, reading.id)).round], [0, 3], 'a key counted with no counter on the screen');
    await key(' ');
    await poll(async () => (await counts(page, reading.id)).round === 4, 'counted by a key with the counter in sight');
    await key('Control+z');
    await poll(async () => (await counts(page, reading.id)).round === 3, 'undone by a key');
    await page.locator('[data-keys="on"]').click();
    await tools(page, { helpers: false });

    // A pattern with its PDF and a reading text: a trackpad pinch that is not kept yet ends with the PDF, and the text opens as it was.
    const made = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()),
      multipart: { title: 'Invented two-way mittens', description: 'Invented pattern', files: { name: 'pattern.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    assert(made.ok(), await made.text());
    const twoWay = (await made.json()).id;
    const rounds = Array.from({ length: 80 }, (_, index) => `Round ${index + 1}: invented stitches, worked evenly all around.`).join('\n\n');
    await api(page, 'PUT', `/api/recipes/${twoWay}/text-version`, { content_markdown: `# Invented two-way mittens\n\n${rounds}\n`, format_version: 'gfm-v1' });
    const both = (await api(page, 'POST', '/api/projects', { recipe_id: twoWay, name: 'Invented two-way mittens', status: 'active', creation_key: id() })).id;
    const bothPlace = async () => (await api(page, 'GET', `/api/projects/${both}`)).position;
    await reader(page, 'Invented two-way mittens');
    await page.locator('.pattern-source button', { hasText: 'Text' }).waitFor();
    const opened = await bothPlace();
    const pdfBox = await page.locator('.pattern-scroll').boundingBox();
    for (let i = 0; i < 3; i += 1) {
      await touch.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: pdfBox.x + pdfBox.width / 2, y: pdfBox.y + pdfBox.height / 2, deltaX: 0, deltaY: -120, modifiers: 2 });
    }
    assert((await zoom()) > 1.5, `the trackpad pinch shows: ${await zoom()}`);
    await page.locator('.pattern-source button', { hasText: 'Text' }).evaluate(button => button.click());   // well within the 300 ms
    await page.locator('.recipe-markdown p').first().waitFor();
    await poll(async () => (await bothPlace()).source === 'text', 'the text source kept');
    await page.waitForTimeout(1500);   // past the 300 ms of a trackpad pinch and the 800 ms a place waits to be sent
    const switched = await bothPlace();
    assert.deepEqual([switched.source, switched.page, switched.page_offset, switched.zoom], ['text', 0, 0, opened.zoom], 'the PDF pinch reached the text');
    assert.equal(await zoom(), opened.zoom);

    // Two fingers on the reading text: the words grow and flow again within the width, and one finger still moves through them.
    const textBox = await page.locator('.pattern-scroll').boundingBox();
    const tx = textBox.x + textBox.width / 2, ty = textBox.y + textBox.height / 2;
    const onText = gap => [{ x: tx - gap, y: ty, id: 0 }, { x: tx + gap, y: ty, id: 1 }];
    const letters = () => page.locator('.recipe-markdown p').first().evaluate(element => parseFloat(getComputedStyle(element).fontSize));
    const small = await letters();
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: onText(40) });
    for (const gap of [50, 60, 70, 80]) { await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: onText(gap) }); await page.waitForTimeout(30); }
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await poll(async () => Math.abs((await bothPlace()).zoom - opened.zoom * 2) < 0.02, 'the text zoom kept');
    assert((await letters()) > small * 1.8, 'the words did not grow');
    assert.equal((await bothPlace()).source, 'text');
    assert(await page.locator('.pattern-scroll').evaluate(element => element.scrollWidth <= element.clientWidth + 1), 'the text runs off the side');
    const textTop = await page.locator('.pattern-scroll').evaluate(element => element.scrollTop);
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: tx, y: ty + 150, id: 0 }] });
    for (const y of [120, 80, 40, 0, -40]) await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: tx, y: ty + y, id: 0 }] });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await poll(async () => (await page.locator('.pattern-scroll').evaluate(element => element.scrollTop)) > textTop + 100, 'one finger moved through the text');
    await shot(page, 'reading-412-text-zoomed');
    await reader(page, 'Invented mittens');
    await touch.detach();
  });

  await step('the way back says where it goes; the next person on this phone gets their own tools; 320, tablet and desktop', async () => {
    const page = reading.context.pages()[0];
    await page.locator('.timer-chip button[aria-label="Pause"]').click();
    await page.locator('.timer-chip[data-timer="paused"]').waitFor();
    await page.locator('[data-project-back]').click();
    await page.locator('.projects-list').waitFor();
    // From a pattern, back to the patterns.
    await go(page, 'recipes');
    await page.locator('.recipe-card', { hasText: 'Invented mittens' }).first().click();
    const backToPatterns = page.locator('[data-read-back]');   // ST-157: the way back is in the reading header now
    assert.equal(await backToPatterns.getAttribute('aria-label'), 'Back to patterns');
    // Opened again at its remembered place: putting the place back is not reading down, so the header stays in sight.
    await page.locator('[data-reading-page] img').first().waitFor();
    await page.waitForTimeout(800);
    assert.equal(await page.locator('.viewer-topbar--away').count(), 0, 'the header went away as the pattern opened');
    await backToPatterns.click();
    await page.locator('.library').first().waitFor();

    // Ana signs out on this phone and Ben signs in: her choice of tools is gone with her, and he starts with the pattern alone.
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-logout').click();
    await signIn(page, ben);
    assert.deepEqual(await page.evaluate(() => Object.keys(localStorage).filter(key => key.includes(':tools:') || key.includes('dock-hidden'))), []);
    const upload = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()),
      multipart: { title: 'Invented beret', description: 'Invented pattern', files: { name: 'pattern.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    assert(upload.ok(), await upload.text());
    await api(page, 'POST', '/api/projects', { recipe_id: (await upload.json()).id, name: 'Invented beret', status: 'active' });
    await reader(page, 'Invented beret');
    for (const extra of ['.workbench-tabs', '.workbench-dock', '.current-step', '.timer-chip']) assert.equal(await page.locator(extra).count(), 0, `${extra} for ben`);
    await tools(page, { counters: true });
    assert.equal(await page.locator('.workbench-dock .counter-value').innerText(), '0');
    await page.context().close();

    // The same project for Ana on 320 in German and dark, a tablet and a desktop: the pattern keeps most of the screen.
    reading.sizes = {};
    for (const [size, language, theme] of [['narrow', 'de', 'dark'], ['tablet', 'en', 'light'], ['desktop', 'en', 'light']]) {
      const other = await open(browser, ana, size);
      await looks(other, language, theme);
      await other.reload();
      await other.locator('.app-shell').waitFor();
      await reader(other, 'mittens');
      reading.sizes[size] = await area(other);
      const least = { narrow: 0.3, tablet: 0.6, desktop: 0.33 }[size];   // with the counter and the time this project already has; 0.1.1 gave a new project 0.346 on this desktop
      assert(reading.sizes[size].share >= least, `${size}: ${JSON.stringify(reading.sizes[size])}`);
      // A new device knows no choice yet: it shows what this project already uses, the counts and the time.
      if (size !== 'desktop') assert.deepEqual(await other.locator('.workbench-tabs button').allInnerTexts(), language === 'de' ? ['Anleitung', 'Zähler', 'Verlauf'] : ['Pattern', 'Counters', 'Progress']);
      else assert.equal(await other.locator('.workbench-side').isVisible(), true, 'a desktop keeps the tools beside the pattern');
      assert.equal(await other.locator('[data-project-back]').getAttribute('aria-label'), language === 'de' ? 'Zurück zu den Projekten' : 'Back to projects');
      await measured(other, `reading, ${size}, ${language}, ${theme}`);
      await shot(other, `reading-${size}-${language}-${theme}`);
      if (size === 'narrow') {
        await other.locator('[data-focus-enter]').click();
        await other.locator('[data-focus-exit]').waitFor();
        reading.sizes.narrowFull = await area(other);
        await measured(other, 'fullscreen, 320, de', ['headings']);
        await shot(other, 'reading-narrow-de-dark-fullscreen');
        await other.locator('[data-focus-exit]').focus();   // the buttons over the pattern fade; focus brings them back (ST-157)
        await other.locator('[data-focus-exit]').click();
        await other.locator('.workbench-more').click();
        await other.locator('[data-tools-open]').click();
        await measured(other, 'tools, 320, de');
        await shot(other, 'reading-narrow-de-dark-tools');
        await other.keyboard.press('Escape');
      }
      if (size === 'desktop') {
        await go(other, 'recipes');
        await other.locator('.recipe-card', { hasText: 'Invented mittens' }).first().click();
        assert.equal((await other.locator('.viewer-back').innerText()).trim(), 'Back to patterns');
        await other.locator('[data-reading-page] img').first().waitFor();   // ST-157: the pages, on a desktop too
        await shot(other, 'pattern-read-desktop');
      }
      await looks(other, 'en', 'light');
      await other.context().close();
    }
    await reading.context.close().catch(() => undefined);
    return { area: { fresh: reading.fresh, dockHidden: reading.hidden, fullscreen: reading.full, ...reading.sizes } };
  });
  fs.writeFileSync(factsFile, JSON.stringify(facts));
  for (const page of Object.values(pages)) await page.context().close().catch(() => undefined);
}

// ── After the container was recreated from the image ───────────────────────

async function after(browser, facts) {
  await step('the first post, the identities and the ended share are as they were in the new container', async () => {
    const page = await open(browser, ben, 'phone');
    const post = await api(page, 'GET', `/api/social/posts/${facts.firstPost}`).catch(() => null);
    assert.equal(post, null, 'a post for followers reached somebody who does not follow');
    await refused(page, 'GET', `/api/shared/${facts.share}`, 404, 'share_not_found');
    const author = await open(browser, ana, 'phone');
    assert.equal((await api(author, 'GET', `/api/social/posts/${facts.firstPost}`)).author.username, 'ana');
    const kept = (await api(author, 'GET', '/api/social/me')).profile;
    assert.deepEqual([kept.name, kept.preferred_name], ['ana', null]);
    for (const one of [page, author]) await one.context().close();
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
