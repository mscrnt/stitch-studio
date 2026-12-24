// ST-171: My Studio's heading chooses its section and offers the Pattern Editor, and Settings has Preferences of its own.
// The Pattern Editor is no place and makes nothing by itself: cancelling it, or the form or import it opens, leaves the
// patterns and projects as they were, and Edit one of my patterns opens one's own pattern in its Edit (never kept for the
// next visit). Invented accounts on a disposable server; every address outside it is answered by this script.
//   node scripts/test-studio-preferences-browser.cjs <base url> <output dir>
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');

const [base, output] = process.argv.slice(2);
const owner = { username: 'studio-owner', password: 'disposable-studio-owner' };
const ana = { username: 'ana', password: 'disposable-studio-ana' };
const SIZES = { desktop: { width: 1280, height: 800 }, 'phone-412': { width: 412, height: 915 }, 'phone-320': { width: 320, height: 640 } };
const steps = [];
const problems = [];
const outside = [];

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ok: true, ms: Date.now() - started });
  console.log(`ok   ${name}`);
}
async function context(browser, size = 'desktop') {
  const small = size !== 'desktop';
  const made = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  await made.route(url => !url.href.startsWith(base), route => {
    outside.push(route.request().url());
    return route.fulfill({ status: 204, body: '' });
  });
  return made;
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
async function open(made, who) {
  const page = await made.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  await page.goto(base);
  if (who) await signIn(page, who);
  return page;
}
const send = async (page, method, url, data) => page.request.fetch(base + url, { method, ...(data === undefined ? {} : { data }), headers: await token(page.context()) });
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function poll(check, what, seconds = 10) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(resolve => { setTimeout(resolve, 80); })) if (await check()) return;
  assert.fail(`waited in vain: ${what}`);
}
function pdf(line) {
  const stream = `BT /F1 18 Tf 72 720 Td (${line}) Tj ET`;
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let body = '%PDF-1.4\n';
  const offsets = objects.map((object, index) => { const at = body.length; body += `${index + 1} 0 obj\n${object}\nendobj\n`; return at; });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map(at => `${String(at).padStart(10, '0')} 00000 n \n`).join('')}`;
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, 'latin1');
}
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' }); };
const small = page => page.viewportSize().width < 700;
const fits = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
/** How many patterns and projects this person has, from the server. */
async function counts(page) {
  return { patterns: (await api(page, 'GET', '/api/recipes?per_page=200')).total, projects: (await api(page, 'GET', '/api/projects')).projects.length };
}
async function studio(page) {
  await page.locator('[data-nav=studio]:visible').first().click();
  await page.locator('[data-workshop=studio]').waitFor();
}
const choice = page => page.locator('[data-workshop-select]');
const options = page => choice(page).locator('option').evaluateAll(all => all.map(item => item.value));
const dialog = page => page.locator('.pattern-editor-dialog');
async function patternEditor(page) {
  const was = await choice(page).inputValue();
  // As a person choosing in it: the select has the focus (Playwright's selectOption alone does not give it one).
  await choice(page).focus();
  await choice(page).selectOption('pattern-editor');
  await dialog(page).waitFor();
  assert.equal(await choice(page).inputValue(), was, 'the heading stays on the section one is in');
}
async function settings(page, section) {
  if (small(page)) {
    await page.locator('.mobile-nav-item-main').last().click();
    await page.locator('.app-menu-item:has(svg.lucide-settings)').click();
    if (await page.locator('.settings-page--section-open').count()) await page.locator('.settings-back').click();
    await page.locator(`.settings-mobile-row[data-settings-section="${section}"]`).click();
  } else {
    await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await page.locator(`.settings-nav-btn[data-settings-section="${section}"]`).click();
  }
}
/**
 * ST-171 R1: the Preferences form on a phone, measured as a person reads it. The start page's label is a word or two,
 * not a letter column; its choice shows the whole name of its widest option; the hint has a row of its own; the fixed
 * sections wrap as phrases with "always shown" on one line; the reading size and Save are whole targets.
 */
async function preferencesForm(page) {
  return page.locator('[data-settings-preferences] [data-menu-preferences]').evaluate(section => {
    const choice = section.querySelector('[data-start-page]'), style = getComputedStyle(choice);
    const probe = document.createElement('span');
    probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${style.font};letter-spacing:${style.letterSpacing}`;
    document.body.append(probe);
    const widest = Math.max(...[...choice.options].map(option => { probe.textContent = option.textContent; return probe.getBoundingClientRect().width; }));
    probe.remove();
    const box = element => { const rect = element.getBoundingClientRect(); return { w: Math.round(rect.width), h: Math.round(rect.height) }; };
    const lines = element => { const own = getComputedStyle(element); const line = parseFloat(own.lineHeight) || parseFloat(own.fontSize) * 1.25; return Math.round(element.getBoundingClientRect().height / line); };
    const start = section.querySelector('.menu-preference--start'), always = section.querySelector('.menu-preference--fixed small');
    return {
      widest: Math.ceil(widest), room: Math.floor(choice.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - 16),
      choice: box(choice), label: lines(start.querySelector(':scope > span')), labelWide: box(start.querySelector(':scope > span')).w,
      hint: box(start.querySelector('small')), names: box(section.querySelector('.menu-preference-names')), always: lines(always),
      scale: box(section.querySelector('[data-reading-scale]')), save: box(section.querySelector('[data-preferences-save]')),
      reset: box(section.querySelector('[data-preferences-reset]')), wide: document.documentElement.scrollWidth, screen: innerWidth,
    };
  });
}
const readable = (form, what) => assert(form.widest <= form.room + 1 && form.choice.h >= 44 && form.label <= 2 && form.labelWide >= 60
  && form.hint.w >= 150 && form.names.w >= 120 && form.always === 1 && form.scale.h >= 44 && form.save.h >= 44 && form.reset.h >= 44
  && form.wide <= form.screen, `Preferences readable ${what}: ${JSON.stringify(form)}`);

/** A box's height, and whether it stays on the screen. */
const target = locator => locator.evaluate(el => { const box = el.getBoundingClientRect(); return { h: Math.round(box.height), inside: box.left >= 0 && box.right <= innerWidth + 0.5 }; });

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  const record = { base, sizes: {} };
  let exit = 0;
  try {
    const adminContext = await context(browser);
    const admin = await open(adminContext);
    await step('the administrator and an invented member', async () => {
      await admin.locator('#setup-username').waitFor();
      await setUp(admin, owner);
      await admin.locator('.login-btn').click();
      await admin.locator('.app-shell').waitFor();
      await addMember(admin, base, ana);
    });
    const anaContext = await context(browser);
    const page = await open(anaContext, ana);
    const made = await page.request.post(`${base}/api/recipes`, { headers: await token(anaContext), multipart: {
      title: 'Owned cable hat', files: { name: 'hat.pdf', mimeType: 'application/pdf', buffer: pdf('Round 1: 6 sc in magic ring') } } });
    assert(made.ok(), await made.text());
    const recipeId = (await made.json()).id;
    await api(page, 'POST', '/api/projects', { recipe_id: recipeId, name: 'Blue cable hat', status: 'active', creation_key: crypto.randomUUID() });
    const before = await counts(page);
    record.before = before;

    await step('desktop: the Studio heading chooses Projects, Stash and Tools, offers the Pattern Editor, and there is no Create button', async () => {
      await page.reload();
      await page.locator('.app-shell').waitFor();
      await studio(page);
      await page.locator('.projects-list').waitFor();
      assert.equal(await page.locator('[data-studio-heading]').textContent(), 'Projects');
      assert.equal(await page.locator('h1[data-studio-heading]').count(), 1, 'heard as a heading');
      assert.equal(await choice(page).getAttribute('aria-label'), 'Studio section');
      assert.deepEqual(await options(page), ['projects', 'inventory', 'pattern-editor', 'calculators'], 'Tools stays last');
      assert.equal(await page.locator('[data-studio-create], [data-workshop-section]').count(), 0, 'no separate Create a pattern or section row');
      await page.locator('[data-studio-continue]').waitFor();
      for (const [view, name] of [['inventory', 'Stash'], ['calculators', 'Tools'], ['projects', 'Projects']]) {
        await choice(page).selectOption(view);
        await poll(async () => (await page.locator('[data-studio-heading]').textContent()) === name, `the heading names ${name}`);
      }
      assert.equal(await fits(page), true, 'no sideways scrolling');
      await shot(page, 'desktop-1-studio-heading');
    });

    await step('desktop: opening and cancelling the Pattern Editor makes nothing, and focus returns to the heading', async () => {
      await patternEditor(page);
      assert.deepEqual(await dialog(page).locator('[data-pattern-editor-way]').evaluateAll(all => all.map(item => item.dataset.patternEditorWay)), ['write', 'import', 'edit']);
      await shot(page, 'desktop-2-pattern-editor');
      await dialog(page).locator('footer .project-button--main').click();
      await dialog(page).waitFor({ state: 'detached' });
      await poll(() => page.evaluate(() => document.activeElement?.matches('[data-workshop-select]')), 'focus back on the heading');
      await patternEditor(page);
      await page.keyboard.press('Escape');
      await dialog(page).waitFor({ state: 'detached' });
      assert.deepEqual(await counts(page), before, 'nothing was made');
    });

    await step('desktop: Write a new pattern opens the same form, and closing it makes nothing', async () => {
      await patternEditor(page);
      await dialog(page).locator('[data-pattern-editor-way=write]').click();
      const wizard = page.locator('.iw-modal');
      await wizard.waitFor();
      assert.equal(await wizard.locator('[data-import-way-select] select').inputValue(), 'create', 'the create-from-scratch way of the one form');
      assert.equal(await dialog(page).count(), 0, 'the chooser has closed');
      await shot(page, 'desktop-3-write');
      await wizard.locator('.iw-close').first().click();
      await wizard.waitFor({ state: 'detached' });
      assert.deepEqual(await counts(page), before, 'nothing was made');
    });

    await step('desktop: Import a pattern opens the same import, and closing it makes nothing', async () => {
      await studio(page);
      await patternEditor(page);
      await dialog(page).locator('[data-pattern-editor-way=import]').click();
      const wizard = page.locator('.iw-modal');
      await wizard.waitFor();
      assert.notEqual(await wizard.locator('[data-import-way-select] select').inputValue(), 'create', 'the import way');
      await wizard.locator('.iw-close').first().click();
      await wizard.waitFor({ state: 'detached' });
      assert.deepEqual(await counts(page), before, 'nothing was made');
    });

    await step('desktop: Edit one of my patterns opens my pattern in Edit; back to reading, back to My patterns, and Edit is not kept', async () => {
      await studio(page);
      await patternEditor(page);
      await dialog(page).locator('[data-pattern-editor-way=edit]').click();
      await dialog(page).locator('[data-pattern-editor-search]').fill('cable');
      const mine = dialog(page).locator(`[data-pattern-editor-pattern="${recipeId}"]`);
      await mine.waitFor();
      assert.equal(await dialog(page).locator('[data-pattern-editor-pattern]').count(), 1);
      await dialog(page).locator('[data-pattern-editor-search]').fill('no such pattern here');
      await dialog(page).locator('[data-pattern-editor-none]').waitFor();
      await dialog(page).locator('footer .project-button:not(.project-button--main)').click();   // Back to the three ways
      await dialog(page).locator('[data-pattern-editor-way=edit]').click();
      await dialog(page).locator(`[data-pattern-editor-pattern="${recipeId}"]`).click();
      await page.locator('[data-back-to-reading]:visible').waitFor();
      assert.equal(await page.locator('[data-read-bar]').count(), 0, 'opened in Edit');
      await shot(page, 'desktop-4-edit');
      await page.locator('[data-back-to-reading]:visible').click();
      await page.locator('[data-read-bar]').waitFor();
      // Opened in Edit once more, a reload brings the pattern back to read: Edit is never kept for the next visit.
      await page.locator('[data-read-back]').click();
      await studio(page);
      await patternEditor(page);
      await dialog(page).locator('[data-pattern-editor-way=edit]').click();
      await dialog(page).locator(`[data-pattern-editor-pattern="${recipeId}"]`).click();
      await page.locator('[data-back-to-reading]:visible').waitFor();
      await page.reload();
      await page.locator('[data-read-bar]').waitFor();
      assert.equal(await page.locator('[data-back-to-reading]:visible').count(), 0, 'a reload opens the pattern to read, not to Edit');
      await page.locator('[data-read-back]').click();
      await poll(async () => (await page.locator('[data-pattern-select]').count()) === 1 && (await page.locator('[data-pattern-select]').inputValue()) === 'recipes', 'back in My patterns');
      // Codex design review: after Edit through the chooser, an ordinary opening is the clean reader, and makes no project.
      await page.locator('.recipe-card', { has: page.locator('.recipe-card-title', { hasText: 'Owned cable hat' }) }).click();
      await page.locator('[data-read-bar]').waitFor();
      assert.equal(await page.locator('[data-back-to-reading]:visible').count(), 0, 'opened to read');
      await page.locator('[data-read-back]').click();
      await page.locator('[data-pattern-select]').waitFor();
      assert.deepEqual(await counts(page), before, 'nothing was made');
    });

    await step('desktop: Preferences is its own section; Appearance keeps theme and background; a start page is kept after signing in again', async () => {
      await settings(page, 'appearance');
      await page.locator('.theme-swatch-grid:visible').first().waitFor();
      assert.equal(await page.locator('[data-menu-preferences]').count(), 0, 'no menu choices under Appearance');
      await settings(page, 'preferences');
      const section = page.locator('[data-settings-preferences] [data-menu-preferences]');
      await section.waitFor();
      assert.equal((await page.locator('[data-settings-preferences] h3').textContent()).trim(), 'Preferences');
      await section.locator('[data-start-page]').selectOption('projects');
      await section.locator('[data-preferences-save]').click();
      await page.locator('[data-preferences-state="saved"]').waitFor();
      await shot(page, 'desktop-5-preferences');
      await api(page, 'POST', '/api/auth/logout', {});
      await page.goto(base);
      await signIn(page, ana);
      await page.locator('.projects-list').waitFor();
      assert.equal(await page.locator('[data-studio-heading]').textContent(), 'Projects', 'starts on Projects');
      assert.equal((await api(page, 'GET', '/api/me/preferences')).start_page, 'projects');
    });

    for (const size of ['phone-412', 'phone-320']) {
      await step(`${size}: the heading and the Pattern Editor fit as whole targets; Preferences, Appearance pickers and Connections return`, async () => {
        const phoneContext = await context(browser, size);
        const phone = await open(phoneContext, ana);
        await phone.waitForLoadState('networkidle');
        await studio(phone);
        await phone.locator('.projects-list').waitFor();
        const heading = await target(choice(phone));
        assert(heading.h >= 44 && heading.inside, `the heading's choice ${JSON.stringify(heading)}`);
        assert.equal(await fits(phone), true, 'no sideways scrolling on Projects');
        await shot(phone, `${size}-1-studio-heading`);
        await patternEditor(phone);
        for (const way of ['write', 'import', 'edit']) {
          const box = await target(dialog(phone).locator(`[data-pattern-editor-way=${way}]`));
          assert(box.h >= 44 && box.inside, `${way} ${JSON.stringify(box)}`);
        }
        await shot(phone, `${size}-2-pattern-editor`);
        await dialog(phone).locator('[data-pattern-editor-way=edit]').click();
        const mine = dialog(phone).locator(`[data-pattern-editor-pattern="${recipeId}"]`);
        await mine.waitFor();
        const row = await target(mine);
        assert(row.h >= 44 && row.inside, `a pattern ${JSON.stringify(row)}`);
        assert.equal(await fits(phone), true, 'no sideways scrolling with the chooser');
        await shot(phone, `${size}-3-pattern-editor-edit`);
        await dialog(phone).locator('footer .project-button--main').click();
        await dialog(phone).waitFor({ state: 'detached' });

        await settings(phone, 'preferences');
        await phone.locator('[data-settings-preferences] [data-menu-preferences]').waitFor();
        assert.equal(await fits(phone), true, 'no sideways scrolling in Preferences');
        await shot(phone, `${size}-4-preferences`);
        await phone.locator('.settings-back').click();
        await phone.locator('.settings-mobile-row[data-settings-section="appearance"]').click();
        await phone.locator('.appearance-option-row').first().click();
        await phone.locator('.appearance-picker-page').waitFor();
        await phone.locator('.appearance-picker-back').click();
        await phone.locator('.appearance-mobile-options').waitFor();
        assert.equal(await phone.locator('[data-menu-preferences]').count(), 0, 'Appearance holds no menu choices');
        await phone.locator('.settings-back').click();
        await phone.locator('.settings-mobile-row[data-settings-section="account"]').click();
        const panel = phone.locator('[data-account-panel="connections"]');
        if (!await panel.count()) await phone.locator('[data-account-part="connections"]:visible').click();
        await panel.waitFor();
        await phone.locator('.settings-back').click();
        await poll(async () => (await phone.locator('[data-account-panel="connections"]:visible').count()) === 0, 'Back leaves Connections');
        record.sizes[size] = { heading: heading.h, pattern: row.h };
        await phoneContext.close();
      });
    }

    for (const [size, chosen, heading] of [['phone-412', 'inventory', 'Stash'], ['phone-320', 'projects', 'Projects']]) {
      await step(`${size}: Preferences reads whole in six languages, Save and the reading size are reachable, and the start page is kept after signing in`, async () => {
        const phoneContext = await context(browser, size);
        const phone = await open(phoneContext, ana);
        record.sizes[size].preferences = {};
        try {
          for (const language of ['en', 'de', 'es', 'fr', 'hu', 'no']) {
            await api(phone, 'PUT', '/api/auth/settings', { language });
            await phone.reload();
            await phone.locator('.app-shell').waitFor();
            await settings(phone, 'preferences');
            const start = phone.locator('[data-settings-preferences] [data-start-page]');
            await start.waitFor();
            await poll(async () => !(await start.isDisabled()), 'the saved choices are known');
            const form = await preferencesForm(phone);
            record.sizes[size].preferences[language] = form;
            readable(form, `at ${size} in ${language}`);
            if (language === 'en' || language === 'de') {
              await start.scrollIntoViewIfNeeded();
              await shot(phone, `${size}-5-preferences-start-${language}`);
            }
          }
        } finally {
          await api(phone, 'PUT', '/api/auth/settings', { language: 'en' });
        }
        await phone.reload();
        await phone.locator('.app-shell').waitFor();
        await settings(phone, 'preferences');
        const section = phone.locator('[data-settings-preferences] [data-menu-preferences]');
        await poll(async () => !(await section.locator('[data-start-page]').isDisabled()), 'the saved choices are known');
        await section.locator('[data-start-page]').selectOption(chosen);
        await section.locator('[data-preferences-save]').scrollIntoViewIfNeeded();
        await shot(phone, `${size}-6-preferences-size-and-save`);
        await section.locator('[data-preferences-save]').click();
        await phone.locator('[data-preferences-state="saved"]').waitFor();
        await api(phone, 'POST', '/api/auth/logout', {});
        await phone.goto(base);
        await signIn(phone, ana);
        await phone.locator('[data-studio-heading]').waitFor();
        assert.equal(await phone.locator('[data-studio-heading]').textContent(), heading, `starts on ${heading} after signing in again`);
        assert.equal((await api(phone, 'GET', '/api/me/preferences')).start_page, chosen);
        await phoneContext.close();
      });
    }

    await step('phone-412: with Projects hidden, Continue and the shopping summary are still there, and the heading offers what is shown', async () => {
      const now = await api(page, 'GET', '/api/me/preferences');
      await api(page, 'PUT', '/api/me/preferences', { schema: 1, base_version: now.version, hidden: ['projects'], reading_scale: now.reading_scale, start_page: 'library' });
      const phoneContext = await context(browser, 'phone-412');
      const phone = await open(phoneContext, ana);
      // The saved choices arrive after the page; My Studio is asked for once they are known, as a person would.
      await phone.waitForLoadState('networkidle');
      await studio(phone);
      await phone.locator('[data-studio-heading]').waitFor();
      assert.equal(await phone.locator('[data-studio-heading]').textContent(), 'Stash', 'My Studio opens the stash');
      assert.deepEqual(await options(phone), ['inventory', 'pattern-editor', 'calculators']);
      await phone.locator('.studio-shopping .home-shopping').waitFor();
      await phone.locator('[data-studio-continue]').click();
      await phone.locator('.workbench-title h1').waitFor();
      assert.deepEqual((await api(phone, 'GET', '/api/me/preferences')).hidden, ['projects'], 'opening the project hid or unhid nothing');
      await phoneContext.close();
      assert.deepEqual(await counts(page), before, 'nothing was made');
    });
    assert.deepEqual(problems, [], 'no page error or browser dialog');
  } catch (error) {
    exit = 1;
    console.error(error.stack || String(error));
  } finally {
    record.steps = steps;
    record.outside = outside;
    record.problems = problems;
    fs.writeFileSync(path.join(output, 'journey.json'), `${JSON.stringify(record, null, 1)}\n`);
    await browser.close();
    console.log(`journey done ${steps.length} steps`);
    process.exit(exit);
  }
})();
