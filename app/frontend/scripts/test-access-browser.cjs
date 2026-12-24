// Can everybody read, reach and leave everything? Every page is measured in all eight palettes, light and dark, in all six
// languages and on narrow phones (measure-page.cjs), and every kind of dialog is opened, left and refused by keyboard, button
// and a click beside it. Started by scripts/smoke_compose.py --suite access, or against any disposable, empty installation:
//   node scripts/test-access-browser.cjs <before|after> <base url> <fixture.pdf> <output dir>
// ACCESS_PARTS=colours,windows,languages,dialogs,phone runs only some parts.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { measure } = require('./measure-page.cjs');
const { editPattern, openReadingMenu } = require('./reading.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const owner = { username: 'access-owner', password: 'disposable-owner-password' };
const nora = { username: 'nora', password: 'disposable-nora-password' };
const stateFile = path.join(output, 'session.json');
const factsFile = path.join(output, 'facts.json');
const PALETTES = ['studio', 'terracotta', 'rose', 'lavender', 'sage', 'berry', 'ocean', 'willow'];
const LANGUAGES = ['en', 'de', 'es', 'fr', 'hu', 'no'];
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 }, narrow: { width: 320, height: 640 } };
const steps = [];
const problems = [];
const id = () => crypto.randomUUID();

async function step(name, work) {
  const started = Date.now();
  let result;
  try { result = await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started, ...result });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, size = 'desktop', storageState) {
  const small = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, storageState, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base);
  return page;
}
const shot = (page, name) => page.screenshot({ path: path.join(output, `access-${name}.png`), animations: 'disabled' });
async function api(page, method, url, data, more = {}) {
  const answer = await page.request.fetch(base + url, { method, data, headers: await token(page.context()), ...more });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function poll(check, what, seconds = 8) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}

/** Shows one page of the app the way a person comes back to it. */
async function show(page, facts, view, place = {}) {
  // ST-164: a reload returns to the saved place only in a tab the app has already placed since sign-in (projects/placed.ts);
  // a page reloaded before that opens the start page. So wait for that first.
  await page.waitForFunction(me => sessionStorage.getItem(`stitch_placed_${me}`) === '1', facts.me);
  await page.evaluate(([key, value]) => localStorage.setItem(key, value),
    [`knitting_app_resume_v1_${facts.me}`, JSON.stringify({ activeView: view, ...place, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await page.waitForTimeout(250);
}
/** Until colours have stopped changing, and what fades in is there. Some things turn for ever. */
const settled = page => page.evaluate(() => Promise.all(document.getAnimations().filter(item => item.effect.getComputedTiming().endTime !== Infinity).map(item => item.finished.catch(() => undefined))));
const viewsOf = facts => ({
  home: {}, projects: {}, workbench: { activeView: 'projects', projectId: facts.project }, recipes: {},
  pattern: { activeView: 'recipes', recipeId: facts.recipes[0] }, photo: { activeView: 'recipes', recipeId: facts.recipes[1] },
  community: {}, inventory: {}, yarnDatabase: {}, shopping: {}, calculators: {}, settings: {}, stats: {}, help: {},
});

const found = {};
const note = (label, result) => { for (const [kind, lines] of Object.entries(result)) if (kind !== 'onPicture') for (const line of lines) ((found[kind] ??= {})[line.replace(/ "[^"]*"$/, '')] ??= []).push(`${label}: ${line}`); };
function nothingFound(what) {
  const lines = Object.entries(found).flatMap(([kind, places]) => Object.values(places).map(list => `  ${kind} (${list.length}x) ${list[0]}`));
  for (const key of Object.keys(found)) delete found[key];
  assert.equal(lines.length, 0, `${what}\n${lines.join('\n')}`);
}

// ── Made-up data ───────────────────────────────────────────────────────────

async function fill(page) {
  const pdf = fs.readFileSync(fixture);
  const picture = await page.screenshot({ clip: { x: 0, y: 0, width: 600, height: 800 } });
  const pattern = async (title, name, mimeType, buffer) => {
    const made = await page.request.post(`${base}/api/recipes`, { headers: await token(page.context()), multipart: { title, files: { name, mimeType, buffer } } });
    assert(made.ok(), await made.text());
    return (await made.json()).id;
  };
  const recipes = [
    await pattern('Amigurumi whale with a very long name that has to fit somewhere', 'p.pdf', 'application/pdf', pdf),
    await pattern('Photo shawl', 'p.png', 'image/png', picture),
    await pattern('Ribbed beanie', 'p.pdf', 'application/pdf', pdf),
    await pattern('Nobody makes this', 'p.pdf', 'application/pdf', pdf),
  ];
  const project = async (recipe, name, status) => {
    const made = await api(page, 'POST', '/api/projects', { recipe_id: recipes[recipe], name, status: status === 'planned' ? 'planned' : 'active', creation_key: id() });
    if (!['planned', 'active'].includes(status)) await api(page, 'PUT', `/api/projects/${made.id}`, { status, version: made.version });
    return made.id;
  };
  const first = await project(0, 'Whale for the baby', 'active');
  for (const [recipe, name, status] of [[2, 'Beanie', 'paused'], [1, 'Cardigan', 'planned'], [1, 'First shawl', 'completed'], [2, 'Given up', 'abandoned'], [2, 'Unravelled', 'frogged']]) await project(recipe, name, status);
  await api(page, 'POST', `/api/projects/${first}/counter-events`, { event_id: id(), kind: 'delta', counter: 'row', delta: 12 });
  const lot = await api(page, 'POST', '/api/inventory', { type: 'yarn', unit: 'skein', name: 'Sea Cotton', colour: 'Harbour blue', brand: 'Harbour', dye_lot: 'A17', skein_weight: '50', skein_length: '125', quantity: '5', operation_id: id() });
  await api(page, 'POST', '/api/inventory', { type: 'tool', unit: 'each', name: 'Aluminium hook', hook_size: '4', quantity: '1', operation_id: id() });
  await api(page, 'PUT', `/api/projects/${first}/materials/${lot.id}`, { operation_id: id(), quantity: '2', expected: '0' });
  await api(page, 'POST', '/api/shopping', { name: 'Stitch markers', quantity: '10', unit: 'each', basis: 'estimated', operation_id: id() });
  return { recipes, project: first, lot: lot.id, me: (await api(page, 'GET', '/api/auth/me')).id };
}

// ── Reading ────────────────────────────────────────────────────────────────

/** Four pages at once take turns at the views. */
async function shared(browser, size, facts, work) {
  const waiting = Object.entries(viewsOf(facts));
  await Promise.all([1, 2, 3, 4].map(async () => {
    const page = await open(browser, size, stateFile);
    for (let next = waiting.shift(); next; next = waiting.shift()) { await show(page, facts, ...next); await work(page, next[0]); }
    await page.context().close();
  }));
}

async function colours(browser, facts) {
  for (const size of ['desktop', 'phone']) {
    await step(`every text is readable in eight palettes, light and dark: ${size}`, async () => {
      let looked = 0;
      await shared(browser, size, facts, async (page, view) => {
        note(`${size} ${view}`, await page.evaluate(measure, { phone: size === 'phone' }));
        for (const palette of PALETTES) for (const theme of ['light', 'dark']) {
          await page.evaluate(([colour, mode]) => Object.assign(document.documentElement.dataset, { colourTheme: colour, theme: mode }), [palette, theme]);
          await settled(page);
          note(`${size} ${view} ${palette} ${theme}`, await page.evaluate(measure, { contrastOnly: true }));
          looked += 1;
        }
      });
      assert.equal(looked, Object.keys(viewsOf(facts)).length * PALETTES.length * 2);
      nothingFound('cannot be read or used by everybody');
      return { looked };
    });
  }
}

/** What only appears after a tap: sections, panels, menus and the less common windows. */
async function windows(browser, facts) {
  const project = { activeView: 'projects', projectId: facts.project };
  const pattern = { activeView: 'recipes', recipeId: facts.recipes[0] };
  for (const size of ['desktop', 'phone']) {
    const small = size === 'phone';
    const press = label => page => page.getByRole('button', { name: label }).filter({ visible: true }).first().click();
    const tap = selector => page => page.locator(selector).first().click();
    // A way to add patterns: a labelled choice on a phone (ST-135), a button on a wide screen.
    const way = label => async page => { const choice = page.locator('.iw-modal [data-import-way-select] select'); await choice.waitFor({ state: 'attached' }); if (await choice.isVisible()) await choice.selectOption({ label }); else await press(label)(page); };
    // Some of the viewer's actions are in its "More actions" menu since e5d7b5e (stale selectors, fixed with ST-156).
    const viewer = label => async page => {
      // ST-159: sharing and export wait in their own group of the menu.
      if (!await page.getByRole('button', { name: label }).filter({ visible: true }).count()) await openReadingMenu(page, `.viewer-action-btn[aria-label="${label}"]`);
      await press(label)(page);
    };
    const tab = name => async page => { if (small) await page.locator('.workbench-tabs button', { hasText: name }).click(); };
    const more = async page => { if (small) await tap('.workbench-more')(page); };
    // A desktop opens the crochet tools from the Calculators page now; the sidebar has no Tools button (stale selector, fixed with ST-156).
    const tools = press('My crochet tools');   // on every screen from My Studio's Tools (the phone's bar button went with 03051e5)
    const cases = [
      ...[0, 1, 2].map(index => [`tools ${index + 1}`, 'calculators', {}, tools, page => page.locator('.kt-panel--open .kt-tab').nth(index).click()]),
      ...['Appearance', 'My Account', 'User Management', 'Backups', 'Live Logs', 'Mail Server', 'Pattern PDFs'].map(name => [`settings ${name}`, 'settings', {}, press(new RegExp(`^${name}`))]),
      ['new person', 'settings', {}, press(/^User Management/), press(/Add (a )?(person|user)/i)],
      ['scan', 'inventory', {}, press('Scan barcode')],
      ['stash entry', 'inventory', {}, press(/Sea Cotton/)],
      ['received', 'shopping', {}, press('Received')],
      ['filters', 'recipes', {}, press('Filters')],
      ['chosen patterns', 'recipes', {}, page => page.locator('.recipe-card-check input').first().check()],   // ST-173: each card has its own checkbox
      ['paste text', 'recipes', {}, press('Add pattern'), way('Paste text')],
      ['web address', 'recipes', {}, press('Add pattern'), way('Web address')],
      ['new counter', 'workbench', project, tab('Counters'), press('New counter')],
      ['notes', 'workbench', project, async page => { if (small) await page.locator('[data-notes-toggle]').click(); }],   // over the pattern on a phone (ST-156)
      ['keep offline', 'workbench', project, more, press('Keep offline')],
      ['export', 'workbench', project, more, press('Export')],
      ['hold', 'workbench', project, tab('Materials'), press('Change hold')],
      ['use', 'workbench', project, tab('Materials'), press('Record use')],
      ['need', 'workbench', project, tab('Materials'), press('Add a need')],
      ['drawing', 'pattern', pattern, editPattern, press('Draw on the page')],   // ST-157: drawing belongs to Edit
      ...(small ? [['pattern reading menu', 'pattern', pattern, tap('[data-viewer-action-menu] > summary')],   // ST-157: the one menu of a pattern being read
        ['pattern actions', 'pattern', pattern, editPattern, page => page.locator('.mobile-nav--recipe button').last().click()], ['pattern details', 'pattern', pattern, editPattern, tap('.mobile-nav-recipe-split-btn')]]
        : [['start a project', 'pattern', pattern, editPattern, press('Start another project')], ['edit a project', 'pattern', pattern, editPattern, press('Edit project session')],   // the project panel is part of Edit (ST-157)
           ['export a pattern', 'pattern', pattern, viewer('Export')]]),
    ];
    await step(`panels and windows are readable, named and large enough: ${size}`, async () => {
      const count = cases.length;
      await Promise.all([1, 2, 3, 4].map(async () => {
        const page = await open(browser, size, stateFile);
        for (let next = cases.shift(); next; next = cases.shift()) {
          const [name, view, place, ...presses] = next;
          await show(page, facts, view, place);
          try { for (const once of presses) await once(page); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
          await page.waitForTimeout(350);
          for (const theme of ['light', 'dark']) {
            await page.evaluate(mode => { document.documentElement.dataset.theme = mode; }, theme);
            await settled(page);
            const result = await page.evaluate(measure, { phone: small });
            delete result.headings;   // asked for on the pages themselves
            result.keys = result.keys.filter(text => text !== '{USERNAME}');   // a placeholder of the mail texts, shown on purpose
            note(`${size} ${name} ${theme}`, result);
          }
        }
        await page.context().close();
      }));
      nothingFound('cannot be read or used by everybody');
      return { looked: count };
    });
  }
}

async function languages(browser, facts) {
  const account = await open(browser, 'desktop', stateFile);
  const speak = language => api(account, 'PUT', '/api/auth/settings', { theme: 'light', language, currency: 'EUR', colour_theme: 'studio' });
  for (const language of LANGUAGES) {
    await step(`${language} fits on 390 and 320 px, is complete and has names`, async () => {
      await speak(language);
      await shared(browser, 'phone', facts, async (page, view) => {
        assert.equal(await page.evaluate(() => document.documentElement.lang), language);
        for (const size of ['phone', 'narrow']) {
          await page.setViewportSize(SIZES[size]);
          await page.waitForTimeout(100);
          note(`${language} ${SIZES[size].width} ${view}`, await page.evaluate(measure, { phone: true }));
          if (view === 'home' && ['de', 'hu'].includes(language)) await shot(page, `${size}-${language}-home`);
        }
        await page.setViewportSize(SIZES.phone);
      });
      nothingFound('does not fit, or has no name');
    });
  }
  await speak('en');
  await account.context().close();
}

// ── Opening and leaving ────────────────────────────────────────────────────

// A closed panel may stay on the page as long as nothing in it can be reached.
const OPEN = ':is([aria-modal=true], [role=alertdialog]):not([inert], [inert] *)';
const top = page => page.locator(OPEN).last();
const question = page => page.locator('[role=alertdialog]');
const focus = page => page.evaluate(() => {
  const at = document.activeElement;
  return { what: `${at.tagName}.${at.className}`, inside: !!at.closest('[role=dialog],[role=alertdialog]') };
});

/** Tab and Shift+Tab stay inside, and nothing beside the dialog can be reached or is read aloud. */
async function contained(page, name) {
  assert((await focus(page)).inside, `${name}: the keyboard starts inside`);
  const called = await top(page).evaluate(box => box.getAttribute('aria-label') || document.getElementById(box.getAttribute('aria-labelledby'))?.textContent);
  assert(called?.trim(), `${name}: the dialog has no name`);
  for (const key of ['Tab', 'Shift+Tab']) for (let press = 0; press < 30; press += 1) {
    await page.keyboard.press(key);
    const now = await focus(page);
    assert(now.inside, `${name}: ${key} left the dialog for ${now.what}`);
  }
  const beside = await page.evaluate(open => {
    const box = [...document.querySelectorAll(open)].at(-1);
    return [...document.querySelectorAll('button,a[href],input,select,textarea')].filter(item => !box.contains(item) && item.getClientRects().length
      && !item.closest('[inert],[data-backdrop]')).map(item => item.outerHTML.slice(0, 90));
  }, OPEN);
  assert.deepEqual(beside, [], `${name}: still in reach behind it`);
  note(`${name} dialog`, await page.evaluate(measure, { phone: page.viewportSize().width < 900 }));
}
const back = (page, opener, name) => poll(() => opener.evaluate(element => document.activeElement === element), `${name}: the keyboard is back where the dialog was opened`);
/** Beside the dialog, where a click means "away from here". */
async function pressBeside(page) {
  const spot = await page.evaluate(open => {
    const box = [...document.querySelectorAll(open)].at(-1);
    const frame = box.getBoundingClientRect();
    for (const [x, y] of [[4, 4], [innerWidth - 4, 4], [4, innerHeight / 2], [innerWidth - 4, innerHeight / 2], [innerWidth / 2, Math.max(4, frame.top - 8)]]) {
      if (x < frame.left || x > frame.right || y < frame.top || y > frame.bottom) return [x, y];
    }
    return null;
  }, OPEN);
  if (spot) await page.mouse.click(...spot);
  return !!spot;
}

/**
 * Opens one dialog with the keyboard and tries every way out. `type` is a field and what is typed there; without it
 * there is nothing to lose, and the dialog has to close without a question.
 */
async function ways(page, name, { opener, type, menu }) {
  // ST-159: an opener in a menu (the editor's More actions) is reached through that menu, and when the menu has closed
  // the keyboard comes back to the menu's own button, the one a person sees.
  const returns = menu ? menu.locator('> summary') : opener;
  const enter = async () => {
    if (menu && await menu.getAttribute('open') === null) await menu.locator('> summary').click();
    await opener.focus();
    await page.keyboard.press('Enter');
    await top(page).waitFor();
    await page.waitForTimeout(60);
  };
  const gone = way => poll(async () => await page.locator(OPEN).count() === 0, `${name}: closed by ${way}`);

  await enter();
  await contained(page, name);
  await shot(page, `dialog-${name.replace(/\W+/g, '-')}-${page.viewportSize().width}`);
  await page.keyboard.press('Escape');
  await gone('Escape, with nothing to lose');
  await back(page, returns, name);
  if (!type) { await enter(); if (await pressBeside(page)) { await gone('a click beside it'); await back(page, returns, name); } else { await page.keyboard.press('Escape'); await gone('Escape'); } return; }

  const leave = {
    Escape: () => page.keyboard.press('Escape'),
    'a click beside it': () => pressBeside(page),
    'its own button': () => top(page).getByRole('button', { name: /^(Close|Cancel)$/ }).first().click(),
  };
  for (const [way, out] of Object.entries(leave)) {
    await enter();
    const [field, text] = type;
    await top(page).locator(field).first().fill(text);
    if (await out() === false) { await page.keyboard.press('Escape'); }
    await question(page).waitFor({ timeout: 3000 }).catch(() => assert.fail(`${name}: ${way} dropped what was typed without asking`));
    assert.equal(await question(page).getByRole('button', { name: 'Keep editing' }).evaluate(element => document.activeElement === element), true, `${name}: the safe answer has the focus`);
    if (way === 'Escape') { await contained(page, `${name} question`); await page.keyboard.press('Escape'); } else await question(page).getByRole('button', { name: 'Keep editing' }).click();
    await question(page).waitFor({ state: 'detached' });
    assert.equal(await top(page).locator(field).first().inputValue(), text, `${name}: the text is still there after ${way}`);
    assert((await focus(page)).inside, `${name}: the keyboard is back in the form after ${way}`);
    await out() === false && await page.keyboard.press('Escape');
    await question(page).getByRole('button', { name: 'Discard' }).click();
    await gone(`${way} and Discard`);
    await back(page, returns, `${name} after ${way}`);
  }
}

async function dialogs(browser, facts) {
  for (const size of ['desktop', 'phone']) {
    const page = await open(browser, size, stateFile);
    const button = label => page.locator('main').getByRole('button', { name: label, exact: typeof label === 'string' }).and(page.locator(':visible')).first();
    const cases = [
      ['new project', 'projects', {}, { opener: button('New project'), type: ['input[type=text],input:not([type])', 'Something typed'] }],
      ['add to the stash', 'inventory', {}, { opener: button('Add to stash'), type: ['input[name=name],input[type=text],input:not([type])', 'Something typed'] }],
      ['shopping', 'shopping', {}, { opener: button('Add an entry'), type: ['input[type=text],input:not([type])', 'Something typed'] }],
      ['yarn', 'yarnDatabase', {}, { opener: button('Add yarn/thread'), type: ['input[type=text],input:not([type=file])', 'Something typed'] }],
      ['import', 'recipes', {}, { opener: button(/^Add pattern/) }],
      // The phone's Tools button in the bottom bar went with 03051e5; on every screen the tools open from My Studio's Tools.
      ['tools', 'calculators', {}, { opener: page.getByRole('button', { name: 'My crochet tools', exact: true }).and(page.locator(':visible')).first() }],
      // ST-159: both are in the editor's own menu, behind Edit in My Studio.
      ['history', 'pattern', { activeView: 'recipes', recipeId: facts.recipes[0] }, { opener: button('Originals and versions'), only: 'desktop', editor: true, menu: page.locator('[data-viewer-action-menu]').first() }],
      ['edit pattern', 'pattern', { activeView: 'recipes', recipeId: facts.recipes[0] }, { opener: button('Edit pattern'), type: ['input[type=text],input:not([type])', 'Something typed'], only: 'desktop', editor: true, menu: page.locator('[data-viewer-action-menu]').first() }],
    ];
    for (const [name, view, place, how] of cases) {
      if (how.only && how.only !== size) continue;
      await step(`${name}, ${size}: in, round and out by keyboard, button and beside it`, async () => {
        await show(page, facts, view, place);
        if (how.editor) await editPattern(page);
        await ways(page, name, how);
      });
    }
    await page.context().close();
    await step(`dialogs are readable and fit: ${size}`, () => nothingFound('in a dialog'));
  }

  await step('small menus: the page stays in reach, and leaving or Escape closes them', async () => {
    const page = await open(browser, 'desktop', stateFile);
    for (const [view, opener, name] of [['home', page.getByRole('button', { name: 'Add something' }).first(), 'Add something'], ['recipes', page.locator('.collection-sort-btn'), 'Sort by']]) {
      const menu = page.getByRole('dialog', { name, exact: true });
      await show(page, facts, view);
      await opener.focus();
      await page.keyboard.press('Enter');
      await menu.waitFor();
      assert((await focus(page)).inside, `${name}: the keyboard starts inside`);
      await page.keyboard.press('Escape');
      await menu.waitFor({ state: 'detached' });
      await back(page, opener, name);
      await page.keyboard.press('Enter');
      await menu.waitFor();
      for (let press = 0; press < 15 && await menu.count(); press += 1) await page.keyboard.press('Tab');
      assert.equal(await menu.count(), 0, `${name}: closed once the keyboard has left it`);
    }
    await page.context().close();
  });

  await step('skip link, landmarks and the current page', async () => {
    const page = await open(browser, 'desktop', stateFile);
    await show(page, facts, 'projects');
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press('Tab');
    const skip = page.getByRole('button', { name: 'Skip to the page' });
    assert.equal(await skip.evaluate(element => document.activeElement === element), true, 'the skip link comes first');
    assert((await skip.boundingBox()).y >= 0, 'and is on the screen once it has the focus');
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'page');
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => !!document.activeElement.closest('main')), true, 'the next stop is on the page, not in the menu');
    assert.equal(await page.getByRole('main').count(), 1);
    const current = page.getByRole('navigation', { name: 'Main menu' }).locator('[aria-current=page]');
    assert.deepEqual(await current.allInnerTexts(), ['My Studio']);   // ST-159: Projects are part of My Studio
    await page.context().close();
  });

  await step('deleting a pattern says how many projects of one’s own still use it', async () => {
    const page = await open(browser, 'desktop', stateFile);
    const errors = problems.length;
    await show(page, facts, 'pattern', { activeView: 'recipes', recipeId: facts.recipes[2] });
    await editPattern(page);   // ST-159: Delete is in the editor's menu, behind Edit in My Studio
    await page.locator('[data-viewer-action-menu] > summary').click();
    const remove = page.getByRole('button', { name: 'Delete pattern' }).first();
    await remove.click();
    await question(page).waitFor();
    const said = await question(page).innerText();
    assert.match(said, /Projects using this pattern: 3\./);   // the wording of the delete question, as the privacy suite reads it
    assert.doesNotMatch(said, /nora|secret/i);
    await shot(page, 'delete-in-use');
    await page.keyboard.press('Escape');
    await back(page, page.locator('[data-viewer-action-menu] > summary'), 'delete');   // ST-159: the menu closed, so its own button
    assert.equal((await page.request.get(`${base}/api/recipes/${facts.recipes[2]}`)).status(), 200);
    assert.equal(problems.length, errors);
    await page.context().close();
  });
}

/** What is closed on the phone cannot be reached, and what is open can be left. */
async function phone(browser, facts) {
  await step('closed panels are out of reach on a phone', async () => {
    const page = await open(browser, 'phone', stateFile);
    for (const [view, place] of [['home', {}], ['pattern', { activeView: 'recipes', recipeId: facts.recipes[0] }], ['workbench', { activeView: 'projects', projectId: facts.project }]]) {
      await show(page, facts, view, place);
      await page.evaluate(() => document.activeElement?.blur());
      const outside = new Set();
      for (let press = 0; press < 60; press += 1) {
        await page.keyboard.press('Tab');
        const at = await page.evaluate(() => {
          const element = document.activeElement, box = element.getBoundingClientRect();
          if (element === document.body || element.classList.contains('skip-link')) return null;
          return box.width < 1 || box.right <= 0 || box.left >= innerWidth || getComputedStyle(element).visibility === 'hidden' ? element.outerHTML.slice(0, 100) : null;
        });
        if (at) outside.add(at);
      }
      assert.deepEqual([...outside], [], `${view}: the keyboard went to something that cannot be seen`);
    }
    await page.context().close();
  });
  await step('the menu of a phone: in, round and back', async () => {
    const page = await open(browser, 'phone', stateFile);
    await show(page, facts, 'home');
    const menu = page.locator('.mobile-nav-item-main[aria-expanded]');
    await ways(page, 'menu', { opener: menu });
    nothingFound('in the menu');
    await page.context().close();
  });
}

(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });   // never the camera of this computer
  try {
    const result = {};
    if (phase === 'before') {
      const page = await open(browser);
      await page.locator('#setup-username').waitFor();
      await settled(page);
      note('first account', await page.evaluate(measure, {}));
      await setUp(page, owner);
      await page.locator('.login-btn').click();
      // ST-164/171: signing in lands on the start page, My Library by default; Home is opened by its own button.
      await page.locator('[data-workshop=library]').waitFor();
      await page.locator('[data-nav=home]:visible').first().click();
      await page.locator('[data-social-home]').waitFor();   // .home-first has not been drawn since 03051e5
      await settled(page);
      note('empty home', await page.evaluate(measure, {}));
      await shot(page, 'empty-home');
      await addMember(page, base, nora);
      const facts = await fill(page);
      const hers = await open(browser);
      await hers.locator('#username').fill(nora.username);
      await hers.locator('#password').fill(nora.password);
      await hers.locator('.login-btn').click();
      await hers.locator('.app-shell').waitFor();
      const made = await hers.request.post(`${base}/api/recipes`, { headers: await token(hers.context()), multipart: { title: 'Ribbed beanie', files: { name: 'p.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
      assert(made.ok(), await made.text());
      await api(hers, 'POST', '/api/projects', { recipe_id: (await made.json()).id, name: 'Secret present', status: 'active', creation_key: id() });
      await hers.context().close();
      const stranger = await open(browser, 'phone');
      await stranger.locator('.login-page #username').fill('nora');
      await stranger.locator('.login-page #password').fill('not-her-password');
      await stranger.locator('.login-btn').click();
      await stranger.locator('.login-error').waitFor();
      await stranger.locator('.login-btn:enabled').waitFor();
      await settled(stranger);
      note('refused sign-in', await stranger.evaluate(measure, { phone: true }));
      await stranger.context().close();
      nothingFound('before anybody is signed in, or while there is nothing yet');
      fs.writeFileSync(factsFile, JSON.stringify(facts));
      await page.context().storageState({ path: stateFile });
    } else {
      const facts = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
      const parts = { dialogs, phone, windows, colours, languages };
      for (const part of process.env.ACCESS_PARTS?.split(',') ?? Object.keys(parts)) await parts[part](browser, facts);
      if (!process.env.ACCESS_PARTS) fs.rmSync(stateFile);   // a signed-in session does not belong to the evidence
    }
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ ...result, steps }));
  } catch (error) {
    for (const [index, page] of browser.contexts().flatMap(context => context.pages()).entries()) await page.screenshot({ path: path.join(output, `FAILED-${phase}-${index}.png`) }).catch(() => undefined);
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
