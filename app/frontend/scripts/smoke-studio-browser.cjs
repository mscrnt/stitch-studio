// Drives a running Stitch Studio through the everyday flow in a real browser:
// one pattern, two projects, each with its own counters, notes and place.
// Normally started by scripts/smoke_compose.py, which owns the disposable server.
//   node scripts/smoke-studio-browser.cjs <before|after> <base url> <pdf fixture> <output dir>
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember } = require('./accounts.cjs');
const { editPattern } = require('./reading.cjs');
const { openNotes } = require('./workbench.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio

const [phase, base, fixture, output] = process.argv.slice(2);
const account = { name: 'smoke-owner', password: 'disposable-smoke-password' };
const member = { name: 'smoke-member', password: 'another-disposable-smoke-password' };
const title = 'Smoke granny square';
const stateFile = path.join(output, 'session.json');
const factsFile = path.join(output, 'facts.json');
const sha256 = data => createHash('sha256').update(data).digest('hex');
const shot = (page, name) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' });

// What each project must look like, everywhere, until the end of the run.
const blue = { name: 'Blue blanket', counters: { row: 0, round: 3, stitch: 1, repeat: 0 }, notes: 'Blue: 4 mm hook', section: 'Border', page: 2 };
const green = { name: 'Green blanket', counters: { row: 2, round: 12, stitch: 0, repeat: 0 }, notes: 'Green: leave out the border', section: 'Centre', page: 3 };

async function openPage(browser, { mobile = false, signedIn = false } = {}) {
  const context = await browser.newContext({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 },
    isMobile: mobile, hasTouch: mobile,
    storageState: signedIn ? stateFile : undefined,
  });
  const page = await context.newPage();
  page.problems = [];
  page.on('pageerror', error => page.problems.push(error.message));
  page.on('request', request => {
    const url = request.url();
    if (/^https?:/.test(url) && !url.startsWith(base)) page.problems.push(`external request: ${url}`);
  });
  return page;
}

async function rendered(page) {
  // The page canvas must contain real ink, not just exist.
  await page.waitForFunction(() => {
    const canvas = document.querySelector('.pdf-page-block .iac-canvas');
    if (!canvas?.width) return false;
    const { data } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 200 && data[i] + data[i + 1] + data[i + 2] < 240) dark += 1;
    return dark > 300;
  });
}

async function noOverflow(page, label) {
  const { width, content } = await page.evaluate(() => ({ width: innerWidth, content: document.documentElement.scrollWidth }));
  assert(content <= width, `${label}: horizontal overflow ${content} > ${width}`);
}

async function originalHash(page, url) {
  const response = await page.request.get(base + url);
  assert.equal(response.status(), 200);
  return sha256(await response.body());
}

const getJson = async (page, url) => (await page.request.get(base + url)).json();
const csrf = async page => ({ 'X-CSRF-Token': decodeURIComponent((await page.context().cookies()).find(c => c.name === 'knitting_csrf').value) });

// ── Projects ──
const workbench = page => page.locator('.workbench');
const heading = (page, name) => page.locator('.workbench-title h1', { hasText: name });
const saved = page => page.locator('.save-state', { hasText: 'All saved' }).waitFor();
const counterBox = (page, key) => page.locator(`.workbench-counters [data-counter="${key}"]`);
const pageNumber = async page => parseInt((await page.locator('.pattern-count').innerText()).match(/\d+/)[0], 10);

async function press(page, key, button, times = 1) {
  const target = counterBox(page, key).getByRole('button', { name: new RegExp(button) });
  for (let i = 0; i < times; i += 1) await target.click({ noWaitAfter: true });
}

async function scrollToPage(page, number) {
  await page.locator('.pattern-scroll').hover();
  for (let i = 0; i < 60 && await pageNumber(page) < number; i += 1) {
    await page.mouse.wheel(0, 120);
    await page.waitForTimeout(40);
  }
  assert.equal(await pageNumber(page), number);
}

async function describe(page, details) {
  await page.locator('.notes-panel textarea').fill(details.notes);
  await page.locator('.workbench-section input').fill(details.section);
  await saved(page);
}

/** The open workbench shows exactly this project and nothing of the other one. */
async function expectProject(page, details, label, { mobile = false } = {}) {
  await heading(page, details.name).waitFor();
  await page.locator('.pattern-page img').first().waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('.pattern-page img')].every(img => img.complete && img.naturalWidth));
  await page.waitForFunction(number => document.querySelector('.pattern-count').textContent.includes(`Page ${number} /`), details.page);
  // The page really shown, not only the number above it.
  await page.waitForFunction(number => {
    const box = document.querySelector('.pattern-scroll').getBoundingClientRect();
    return [...document.querySelectorAll('.pattern-page')].findIndex(item => item.getBoundingClientRect().bottom > box.top + 2) + 1 === number;
  }, details.page).catch(error => { throw new Error(`${label}: page ${details.page} is not on screen`, { cause: error }); });
  if (mobile) await page.locator('.workbench-tabs button', { hasText: 'Counters' }).click();
  for (const [key, value] of Object.entries(details.counters)) {
    await counterBox(page, key).locator('.counter-value').filter({ hasText: new RegExp(`^${value}$`) }).waitFor();
  }
  assert.equal(await page.locator('.workbench-section input').inputValue(), details.section, label);
  // On a phone the notes open over the pattern from their own button (ST-156).
  assert.equal(await (await openNotes(page)).locator('textarea').inputValue(), details.notes, label);
  if (mobile) await page.locator('[data-notes-toggle]').click();
  if (mobile) await page.locator('.workbench-tabs button', { hasText: 'Pattern' }).click();
}

/** The general counter, opened from a pattern page. It belongs to no project. */
async function openGeneralCounter(page, mobile = false) {
  await editPattern(page);   // ST-157: the crochet tools belong to Edit
  await page.locator(mobile ? '.mobile-nav-recipe-split-btn--tools' : '.viewer-action-btn[aria-label="Crochet tools"]').first().click();
  await page.locator('.kt-panel--open .kt-counter-center').waitFor();
}

const generalCounterShows = (page, value) =>
  page.waitForFunction(number => parseInt(document.querySelector('.kt-panel--open .kt-counter-center')?.innerText, 10) === number, value);

const menu = (page, label, mobile) => ({click:async()=>{
  await page.locator('.desktop-nav-item:visible,.mobile-nav-item-main:visible').first().waitFor();
  const direct=page.locator(mobile ? '.mobile-nav-item-main:visible' : '.desktop-nav-item:visible',{hasText:label});
  if(await direct.count()){await direct.click();return;}
  const section={Patterns:'recipes',Projects:'projects'}[label];assert(section,`Unknown workshop section: ${label}`);
  await place(page,section);   // ST-159: the patterns in My Library, the projects in My Studio
}});

async function openProject(page, name, mobile = false) {
  await menu(page, 'Projects', mobile).click();
  await page.locator('.projects-page .project-card', { hasText: name }).click();
  await heading(page, name).waitFor();
}

/** "All saved" may appear only when counters, notes and place really are. Starts and ends with `blue` saved. */
async function honestSaveStatus(page, elsewhere) {
  const status = page.locator('.save-state');
  const section = page.locator('.workbench-section input');
  const notes = page.locator('.notes-panel textarea');
  const onServer = async () => {
    const { projects } = await getJson(page, '/api/projects');
    return getJson(page, `/api/projects/${projects.find(item => item.name === blue.name).id}`);
  };
  const stays = async text => {
    await status.filter({ hasText: text }).waitFor();
    for (let i = 0; i < 12; i += 1) {
      assert((await status.innerText()).includes(text), `status stays "${text}"`);
      await page.waitForTimeout(100);
    }
  };

  // A place that is still on its way.
  let release;
  const held = new Promise(resolve => { release = resolve; });
  await page.route('**/position', async route => { await held; await route.continue(); });
  await section.fill('Slow connection');
  await page.waitForTimeout(1000);
  await stays('Saving');
  await shot(page, 'desktop-10-place-still-saving');
  release();
  await saved(page);
  await page.unroute('**/position');
  assert.equal((await onServer()).position.section, 'Slow connection');

  // A place that changed on another device.
  await elsewhere.reload();
  await heading(elsewhere, blue.name).waitFor();
  await elsewhere.locator('.workbench-section input').fill('Place on the tablet');
  await saved(elsewhere);
  await section.fill('Place on the computer');
  await page.locator('.workbench-messages .project-question').waitFor();
  await stays('Not everything is saved');
  await shot(page, 'desktop-11-place-conflict');
  assert.equal((await onServer()).position.section, 'Place on the tablet', 'nothing was overwritten');
  await page.reload();
  await page.locator('.workbench-messages .project-question', { hasText: 'Place on the tablet' }).waitFor();
  assert.equal(await section.inputValue(), 'Place on the computer', 'own place kept through a reload');
  await stays('Not everything is saved');
  await page.getByRole('button', { name: 'Stay here' }).click();
  await saved(page);
  assert.equal((await onServer()).position.section, 'Place on the computer');

  // A place the server refuses. The real server accepts everything this page can send, so this answer is made up.
  await page.route('**/position', route => route.fulfill({ status: 400, json: { detail: { code: 'invalid_request', message: 'refused' } } }));
  await section.fill(blue.section);
  const refusedPlace = page.locator('.workbench-messages .project-error', { hasText: 'could not be saved' });
  await refusedPlace.waitFor();
  await stays('Not everything is saved');
  assert.equal(await section.inputValue(), blue.section);
  await page.unroute('**/position');
  await refusedPlace.getByRole('button').click();
  await saved(page);
  await refusedPlace.waitFor({ state: 'detached' });
  assert.equal((await onServer()).position.section, blue.section);

  // Notes the real server refuses, while a counter click is saved.
  const tooLong = 'x'.repeat(100_001);
  await notes.fill(tooLong);
  await page.locator('.notes-panel .project-error').waitFor();
  await press(page, 'repeat', 'add one');
  await stays('Not everything is saved');
  await status.getByRole('button', { name: 'Notes' }).click();
  await page.waitForTimeout(300);
  await shot(page, 'desktop-12-notes-refused');
  assert.equal((await onServer()).notes.body, blue.notes);
  await page.reload();
  await page.locator('.notes-panel .project-error').waitFor();
  assert.equal((await notes.inputValue()).length, tooLong.length, 'refused notes kept through a reload');
  await stays('Not everything is saved');
  await notes.fill(blue.notes);
  await press(page, 'repeat', 'undo');
  await saved(page);
  assert.equal((await onServer()).notes.body, blue.notes);
}

async function before(browser) {
  const page = await openPage(browser);
  await page.goto(base);
  await setUp(page, { username: account.name, password: account.password });
  await page.waitForTimeout(600); // entrance animation
  await shot(page, 'desktop-1-first-owner-setup');
  assert.equal(await page.title(), 'Stitch Studio');
  await page.locator('.login-btn').click();

  await menu(page, 'Patterns').click();
  await page.locator('button:visible', { hasText: 'Add Pattern' }).first().click();
  await page.locator('input[type=file][accept]').first().setInputFiles({
    name: `${title}.pdf`, mimeType: 'application/pdf', buffer: fs.readFileSync(fixture),
  });
  await page.getByRole('button', { name: 'Start import' }).click();
  await page.locator('.iw-btn-primary', { hasText: 'Save' }).click();
  await page.locator('.viewer').waitFor();
  // ST-157: a saved pattern opens to read, its pages on the screen; this smoke goes on in Edit, where its tools are.
  await page.locator('[data-reading-page] img').first().waitFor();
  await editPattern(page);
  await page.getByRole('button', { name: 'Read the original', exact: true }).click();
  await rendered(page);

  // First project, started from the pattern.
  await page.locator('.ps-btn--start:visible').click();
  await page.locator('.project-dialog input').first().fill(blue.name);
  await page.waitForTimeout(400);
  await shot(page, 'desktop-2-new-project');
  await page.locator('.project-dialog button[type=submit]').click();
  await heading(page, blue.name).waitFor();
  await press(page, 'round', 'add one', 3);
  await press(page, 'stitch', 'add one', 2);
  await press(page, 'stitch', 'undo');
  await press(page, 'stitch', 'redo');
  await press(page, 'stitch', 'take one off');
  await describe(page, blue);
  await scrollToPage(page, blue.page);
  await saved(page);
  await expectProject(page, blue, 'first project');
  await shot(page, 'desktop-3-first-project');

  // Second project from the same pattern while the first one is still active.
  await page.getByRole('button', { name: 'Open pattern page' }).click();
  await openGeneralCounter(page);
  await generalCounterShows(page, 0);
  const kept = page.waitForResponse(answer => answer.url().endsWith('/api/auth/knitting-tools') && answer.request().method() === 'PUT' && answer.ok());
  await page.locator('.kt-panel--open button[aria-label="Increase"]').click();
  await generalCounterShows(page, 1);
  await kept;
  await page.locator('.kt-panel--open .kt-close').click();
  await page.locator('.ps-btn--start:visible', { hasText: 'Start another project' }).click();
  await page.locator('.project-dialog input').first().fill(green.name);
  await page.locator('.project-dialog button[type=submit]').click();
  await heading(page, green.name).waitFor();
  await press(page, 'row', 'add one', 2);
  await describe(page, green);
  await scrollToPage(page, green.page);
  // Leave in the middle of a burst of clicks: none may be lost or land in the other project.
  await press(page, 'round', 'add one', 12);
  await openProject(page, blue.name);
  await expectProject(page, blue, 'first project after switching');
  await openProject(page, green.name);
  await expectProject(page, green, 'second project after switching');
  await saved(page);
  await shot(page, 'desktop-4-second-project');

  // Both survive a reload, and the app comes back to the project that was open.
  await page.reload();
  await expectProject(page, green, 'second project after reload');
  await openProject(page, blue.name);
  await expectProject(page, blue, 'first project after reload');
  await noOverflow(page, 'desktop workbench');

  // Without a connection the clicks wait on this device, and arrive exactly once.
  await page.context().setOffline(true);
  await press(page, 'repeat', 'add one', 2);
  await page.locator('.save-state', { hasText: 'Saved on this device, not sent yet' }).waitFor();
  await shot(page, 'desktop-5-not-sent-yet');
  await page.context().setOffline(false);
  await saved(page);
  await press(page, 'repeat', 'undo', 2);
  await saved(page);

  // The same notes edited in two places: the second writer is asked, nothing is overwritten.
  await page.context().storageState({ path: stateFile });
  const elsewhere = await openPage(browser, { signedIn: true });
  await elsewhere.goto(base);
  await openProject(elsewhere, blue.name);
  await elsewhere.locator('.notes-panel textarea').fill('Written on the other device');
  await saved(elsewhere);
  await page.locator('.notes-panel textarea').fill(blue.notes + ' (edited)');
  await page.locator('.notes-panel .project-question').waitFor();
  await shot(page, 'desktop-6-notes-conflict');
  assert.equal((await page.locator('.notes-panel pre').innerText()).trim(), 'Written on the other device');
  await page.getByRole('button', { name: 'Keep mine' }).click();
  await page.locator('.notes-panel .project-question').waitFor({ state: 'detached' });
  await page.locator('.notes-panel textarea').fill(blue.notes);
  await saved(page);
  await honestSaveStatus(page, elsewhere);
  await elsewhere.context().close();

  await menu(page, 'Projects').click();
  await page.locator('.project-card').nth(1).waitFor();
  await page.waitForTimeout(500);
  await shot(page, 'desktop-7-projects');
  await noOverflow(page, 'desktop projects');

  const { recipes } = await getJson(page, '/api/recipes');
  const { projects: list } = await getJson(page, '/api/projects');
  const projects = Object.fromEntries(list.map(item => [item.name, item.id]));
  assert.deepEqual(Object.keys(projects).sort(), [blue.name, green.name]);
  const details = await getJson(page, `/api/projects/${projects[blue.name]}`);
  const asset = details.revision.sources.find(item => item.source === 'pdf').original.id;
  assert.equal(await originalHash(page, `/api/recipes/${recipes[0].id}/pdf`), sha256(fs.readFileSync(fixture)), 'original PDF bytes');
  assert.equal(await originalHash(page, `/api/projects/${projects[blue.name]}/assets/${asset}`), sha256(fs.readFileSync(fixture)), 'pinned PDF bytes');
  await addMember(page, base, { username: member.name, password: member.password });

  // The last project worked on is the one that Home offers.
  await openProject(page, green.name);
  await press(page, 'stitch', 'add one');
  await press(page, 'stitch', 'undo');
  await saved(page);
  await page.context().storageState({ path: stateFile });
  fs.writeFileSync(factsFile, JSON.stringify({ pattern: recipes[0].id, projects, asset }));
  assert.deepEqual(page.problems, []);
  return { blue: blue.counters, green: green.counters, sha256: sha256(fs.readFileSync(fixture)) };
}

/** Every project address, as someone else: reading and writing both fail the same way. */
async function refused(page, facts, headers = {}) {
  const id = facts.projects[blue.name];
  const answers = {};
  for (const url of [`/api/projects/${id}`, `/api/projects/${id}/assets/${facts.asset}`]) {
    answers[`GET ${url}`] = (await page.request.get(base + url)).status();
  }
  const event = { event_id: 'intruder-event-1', kind: 'delta', counter: 'round', delta: 1 };
  for (const [method, url, data] of [
    ['PUT', `/api/projects/${id}`, { version: 1, name: 'Taken' }],
    ['POST', `/api/projects/${id}/counter-events`, event],
    ['PUT', `/api/projects/${id}/notes`, { base_revision: 0, body: 'Taken' }],
    ['PUT', `/api/projects/${id}/position`, { base_revision: 0, page: 0 }],
  ]) answers[`${method} ${url}`] = (await page.request.fetch(base + url, { method, data, headers })).status();
  return Object.fromEntries(Object.entries(answers).map(([key, value]) => [key.replace(id, ':id').replace(facts.asset, ':asset'), value]));
}

async function after(browser) {
  const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const anonymous = await openPage(browser);
  const denied = await refused(anonymous, facts);
  for (const url of ['/api/projects', '/api/recipes', `/api/recipes/${facts.pattern}`, `/api/recipes/${facts.pattern}/pdf`,
    `/api/recipes/${facts.pattern}/thumbnail`, `/api/recipes/${facts.pattern}/pdf-pages/page-0001.jpg`, `/api/recipes/${facts.pattern}/revisions`, '/api/admin/backups']) {
    denied[`GET ${url.replace(facts.pattern, ':id')}`] = (await anonymous.request.get(base + url)).status();
  }
  // Writes without a session may also be stopped by the cross-site check.
  assert(Object.entries(denied).every(([key, status]) => status === 401 || (!key.startsWith('GET') && status === 403)), JSON.stringify(denied));

  const other = await openPage(browser);
  await other.goto(base);
  await other.locator('.login-page #username').fill(member.name);
  await other.locator('.login-page #password').fill(member.password);
  await other.locator('.login-btn').click();
  // ST-164/171: a fresh sign-in lands on the start page, My Library unless the member chose another.
  await other.locator('[data-workshop=library]').waitFor();
  await other.locator('.library .library-meta, .library .library-empty').first().waitFor();
  assert.deepEqual((await getJson(other, '/api/projects')).projects, []);
  const deniedToMember = await refused(other, facts, await csrf(other));
  assert(Object.values(deniedToMember).every(status => status === 404), JSON.stringify(deniedToMember));
  assert(!(await other.locator('.library').innerText()).includes('blanket'));
  // Home, through its own button, shows nothing of the other member's either.
  await other.locator('[data-nav=home]:visible').first().click();
  await other.locator('.home-page').waitFor();
  assert(!(await other.locator('.home-page').innerText()).includes('blanket'));

  // The session itself survived the restart. ST-164: a new tab opens the start page (My Library), signed in, and the
  // project opened from My Studio is back at its own place.
  const page = await openPage(browser, { mobile: true, signedIn: true });
  await page.goto(base);
  await page.locator('[data-workshop=library]').waitFor();
  await openProject(page, green.name, true);
  await expectProject(page, green, 'second project after recreation', { mobile: true });
  await page.waitForTimeout(500);
  await noOverflow(page, 'mobile workbench');
  await shot(page, 'mobile-1-project-after-recreation');
  await page.locator('.workbench-tabs button', { hasText: 'Counters' }).click();
  await noOverflow(page, 'mobile counters');
  await shot(page, 'mobile-2-counters');
  await openNotes(page);
  await shot(page, 'mobile-3-notes');

  await menu(page, 'Projects', true).click();
  await page.locator('.project-card').nth(1).waitFor();
  await page.waitForTimeout(500);
  await noOverflow(page, 'mobile projects');
  await shot(page, 'mobile-4-projects');
  await page.locator('.project-card', { hasText: blue.name }).click();
  await expectProject(page, blue, 'first project after recreation', { mobile: true });

  await page.locator('.workbench-more').click();
  await page.getByRole('button', { name: 'Open pattern page' }).click();
  await openGeneralCounter(page, true);
  await generalCounterShows(page, 1); // unchanged by everything counted in the projects
  await page.waitForTimeout(500);
  await noOverflow(page, 'mobile general counter');
  await page.locator('.kt-panel--open .kt-close').click();
  await page.locator('.mobile-nav-back').click();

  // ST-164: the work carries on in My Studio: Continue names the project worked on last and opens its workbench.
  await openPlace(page, 'studio');
  const resume = page.locator('[data-studio-continue]');
  await resume.waitFor();
  await page.waitForTimeout(800);
  await noOverflow(page, 'mobile studio');
  await shot(page, 'mobile-5-studio');
  assert((await resume.innerText()).includes(green.name), 'My Studio offers the project worked on last');
  await resume.click();
  await expectProject(page, green, 'Continue opens the project worked on last in its own workbench', { mobile: true });

  const desktop = await openPage(browser, { signedIn: true });
  await desktop.goto(base);
  await openPlace(desktop, 'studio');
  await desktop.locator('[data-studio-continue]', { hasText: green.name }).waitFor();
  await desktop.waitForTimeout(800);
  await shot(desktop, 'desktop-8-studio-after-recreation');
  await menu(desktop, 'Settings').click();
  const settings = await desktop.locator('.settings-page').innerText();
  assert(!/GitHub/.test(settings), 'upstream release settings stay hidden');
  await desktop.locator('[data-settings-section=server]:visible').waitFor();
  await desktop.locator('[data-settings-section=import-ai]:visible').waitFor();

  // Sign out through the UI, then back in with the same account.
  await desktop.locator('.settings-page button:visible', { hasText: 'Account' }).first().click();
  await desktop.locator('.btn-logout:visible').click();
  await desktop.locator('.login-page').waitFor();
  const left = await desktop.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('stitch_project_v1:')));
  assert.deepEqual(left, [], 'nothing of a project remains after signing out');
  await desktop.locator('.login-page #username').fill(account.name);
  await desktop.locator('.login-page #password').fill(account.password);
  await desktop.waitForTimeout(600);
  await shot(desktop, 'desktop-9-sign-in');
  await desktop.locator('.login-btn').click();
  await desktop.locator('.home-page, .settings-page, .library').first().waitFor();
  await openProject(desktop, blue.name);
  await expectProject(desktop, blue, 'first project after signing in again');
  assert.equal(await originalHash(desktop, `/api/projects/${facts.projects[blue.name]}/assets/${facts.asset}`),
    sha256(fs.readFileSync(fixture)), 'pinned PDF bytes after recreation');
  assert.deepEqual([...page.problems, ...other.problems, ...desktop.problems], []);
  return { denied, deniedToMember };
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    console.log(JSON.stringify({ phase, ...(await (phase === 'before' ? before : after)(browser)) }));
  } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(context => context.pages()).entries()) {
      await page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`), timeout: 5_000 }).catch(() => undefined);
      console.error(`page ${index}:`, await page.locator('.save-state, .counter-value').allInnerTexts().catch(() => []));
    }
    throw error;
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
