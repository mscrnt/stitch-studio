// ST-161: Notes and links while reading. One person's private notes on a pattern, from the reader's More menu with no
// project, where the web addresses they wrote open in a new tab and nothing else in the notes becomes a link. Invented
// accounts on a disposable server; every address outside it is answered by this script (nothing leaves the computer),
// and none is asked for until the person clicks a link.
//   node scripts/test-pattern-notes-browser.cjs <base url> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { readingMenu, openReadingMenu } = require('./reading.cjs');

const [base, output] = process.argv.slice(2);
const owner = { username: 'notes-owner', password: 'disposable-notes-owner' };
const ana = { username: 'ana', password: 'disposable-notes-ana' };
const ben = { username: 'ben', password: 'disposable-notes-ben' };
const SIZES = { desktop: { width: 1280, height: 800 }, 'phone-412': { width: 412, height: 915 }, 'phone-320': { width: 320, height: 640 } };
// Errata, two stitch references, and everything that must stay words: other schemes, a relative path, an address
// without a scheme, HTML and Markdown. The punctuation that ends a sentence after an address stays in the sentence.
const NOTE = [
  'Errata: round 7 is 12 sc (not 14).',
  'Magic ring video: https://stitch.example/magic-ring?lang=en.',
  'Also see (https://ref.example/wiki/Puff_(stitch)), and javascript:alert(1) or data:text/html,<b>x</b>',
  '<a href="javascript:alert(2)">click</a> [md](javascript:alert(3)) /relative/path www.plain.example example.org; done!',
].join('\n');
const LINKS = [['https://stitch.example/magic-ring?lang=en', 'https://stitch.example/magic-ring?lang=en'],
  ['https://ref.example/wiki/Puff_(stitch)', 'https://ref.example/wiki/Puff_(stitch)']];
const OFFLINE = '\nWritten offline: https://offline.example/tip';
const steps = [];
const problems = [];
const outside = [];   // every request for an address outside the server: [when, url, referer]
let clicked = false;

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ok: true, ms: Date.now() - started });
  console.log(`ok   ${name}`);
}

async function context(browser, size = 'desktop') {
  const small = size !== 'desktop';
  const made = await browser.newContext({ viewport: SIZES[size], isMobile: small, hasTouch: small, reducedMotion: 'reduce' });
  // Nothing goes past this computer: an address outside the server gets a small page from here, and is written down.
  await made.route(url => !url.href.startsWith(base), route => {
    outside.push([clicked ? 'after a click' : 'unasked', route.request().url(), route.request().headers().referer ?? '']);
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>outside</title><p>outside</p>' });
  });
  return made;
}
async function open(made, who) {
  const page = await made.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('dialog', box => { problems.push(`the browser's own ${box.type()}: ${box.message()}`); void box.dismiss(); });
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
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
/** The pattern on the screen, the way a person comes back to it. */
async function show(page, me, recipeId) {
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: 'recipes', recipeId, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await page.waitForTimeout(200);
}
/** A one-page PDF with a line of pattern text, made here, so that the pattern opens to its own pages. */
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
const panel = page => page.locator('[data-reading-notes]');
const box = page => page.locator('[data-reading-notes] [data-pattern-notes-box]');
/** Opens Notes and links from the reader's More menu, unless it is open already, and checks its name. */
async function openNotes(page) {
  if (await panel(page).count() === 0) {
    const button = await openReadingMenu(page, '[data-read-notes]');
    assert.equal((await button.innerText()).trim(), 'Notes and links');
    assert.equal(await button.getAttribute('aria-label'), 'Notes and links');
    await readingMenu(page, '[data-read-notes]');
  }
  await box(page).waitFor();
  assert.equal(await panel(page).getAttribute('aria-label'), 'Notes and links');
  assert.equal((await panel(page).locator('h2').innerText()).trim(), 'Notes and links');
}
/** The links under the notes: exactly the safe ones, each opening in a new tab without telling the site where from. */
async function linksAre(page, expected) {
  const anchors = page.locator('[data-reading-notes] a');
  assert.equal(await anchors.count(), expected.length, 'only the safe addresses are links');
  for (const [index, [text, href]] of expected.entries()) {
    const link = page.locator('[data-reading-notes] [data-pattern-notes-link]').nth(index);
    assert.deepEqual(await link.evaluate(a => [a.getAttribute('href'), a.target, a.rel, a.querySelector('span').textContent]),
      [href, '_blank', 'noopener noreferrer', text]);
  }
  assert.equal(await page.getByRole('link', { name: /\(opens in a new tab\)$/ }).count(), expected.length, 'each link says it opens a new tab');
  const hrefs = await page.locator('a[href]').evaluateAll(list => list.map(a => a.getAttribute('href')));
  assert(!hrefs.some(href => /^(javascript|data|vbscript):/i.test(href)), 'no unsafe address is a link anywhere on the page');
}
/** The notes in the box, once the panel has its saved text (a panel opened again asks the server first). */
async function noteIs(page, expected, what) {
  await poll(async () => await box(page).inputValue() === expected, what, 8);
}
async function fits(page) {
  return page.evaluate(() => {
    const aside = document.querySelector('[data-reading-notes]');
    return document.documentElement.scrollWidth <= window.innerWidth && (!aside || aside.scrollWidth <= aside.clientWidth + 1);
  });
}
const shot = async (page, name) => { await page.waitForTimeout(250); await page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled' }); };

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  const record = { base, sizes: {} };
  let exit = 0;
  try {
    const adminContext = await context(browser);
    const admin = await open(adminContext);
    await step('the administrator and two invented members', async () => {
      await admin.locator('#setup-username').waitFor();
      await setUp(admin, owner);
      await admin.locator('.login-btn').click();
      await admin.locator('.app-shell').waitFor();
      await addMember(admin, base, ana);
      await addMember(admin, base, ben);
    });

    const anaContext = await context(browser);
    const page = await open(anaContext, ana);
    const me = (await api(page, 'GET', '/api/auth/me')).id;
    const made = await page.request.post(`${base}/api/recipes`, { headers: await token(anaContext), multipart: {
      title: 'Puff stitch hat', files: { name: 'hat.pdf', mimeType: 'application/pdf', buffer: pdf('Round 1: 6 sc in magic ring') } } });
    assert(made.ok(), await made.text());
    const recipeId = (await made.json()).id;
    record.pattern = 'invented PDF pattern';

    await step('desktop: Notes and links opens from More with no project, and only the safe addresses become links', async () => {
      await show(page, me, recipeId);
      await openNotes(page);
      await box(page).fill(NOTE);
      assert.equal(await box(page).inputValue(), NOTE, 'the box holds exactly what was typed');
      await linksAre(page, LINKS);
      await poll(async () => (await api(page, 'GET', `/api/recipes/${recipeId}/notes`)).body === NOTE, 'the exact note reaches the server');
      await page.locator('[data-pattern-notes-state="saved"]').waitFor();
      assert.deepEqual((await api(page, 'GET', `/api/projects?recipe_id=${recipeId}`)).projects, [], 'reading and noting needs no project');
      assert.equal(await fits(page), true, 'no sideways scrolling');
      await shot(page, 'desktop-1-notes-and-links');
    });

    await step('desktop: closing and opening again, fullscreen and a reload keep the notes exactly', async () => {
      await panel(page).getByRole('button', { name: 'Close' }).click();
      await panel(page).waitFor({ state: 'detached' });
      await openNotes(page);
      await noteIs(page, NOTE, 'the same after closing and opening again');
      await readingMenu(page, '[data-read-full]');
      await page.locator('.viewer--immersive').waitFor();
      record.fullscreenNotesShown = await box(page).isVisible();
      if (record.fullscreenNotesShown) await noteIs(page, NOTE, 'the same in fullscreen');
      await page.keyboard.press('Escape');
      await page.locator('.viewer--immersive').waitFor({ state: 'detached' });
      await openNotes(page);
      await noteIs(page, NOTE, 'the same after fullscreen');
      await show(page, me, recipeId);
      await openNotes(page);
      await noteIs(page, NOTE, 'the same after a reload');
      await linksAre(page, LINKS);
    });

    await step('desktop: written offline, the new link shows at once and the words are saved when the connection is back', async () => {
      await anaContext.setOffline(true);
      await box(page).fill(NOTE + OFFLINE);
      await linksAre(page, [...LINKS, ['https://offline.example/tip', 'https://offline.example/tip']]);
      await page.locator('[data-pattern-notes-state="offline"]').waitFor();
      assert.equal(await box(page).inputValue(), NOTE + OFFLINE);
      await anaContext.setOffline(false);
      await page.evaluate(() => window.dispatchEvent(new Event('online')));
      await poll(async () => (await api(page, 'GET', `/api/recipes/${recipeId}/notes`)).body === NOTE + OFFLINE, 'the offline words reach the server');
      await page.locator('[data-pattern-notes-state="saved"]').waitFor();
      assert.deepEqual(outside, [], 'nothing outside the server was asked for before a click');
    });

    await step('desktop: a link opens only when clicked, in a new tab that cannot reach back and is not told where it came from', async () => {
      clicked = true;
      const [tab] = await Promise.all([anaContext.waitForEvent('page'), page.locator('[data-pattern-notes-link]').first().click()]);
      await tab.waitForLoadState();
      assert.equal(tab.url(), LINKS[0][1]);
      assert.deepEqual(await tab.evaluate(() => [window.opener === null, document.referrer]), [true, '']);
      assert.deepEqual(outside, [['after a click', LINKS[0][1], '']], 'exactly the clicked address, with no referrer');
      await tab.close();
      assert.equal(page.url().startsWith(base), true, 'the reader stays where it was');
    });

    for (const size of ['phone-412', 'phone-320']) {
      await step(`${size}: the same notes and links, usable without sideways scrolling`, async () => {
        const phoneContext = await context(browser, size);
        const phone = await open(phoneContext, ana);
        await show(phone, me, recipeId);
        await openNotes(phone);
        await noteIs(phone, NOTE + OFFLINE, 'the saved notes on this screen');
        await linksAre(phone, [...LINKS, ['https://offline.example/tip', 'https://offline.example/tip']]);
        const link = phone.locator('[data-pattern-notes-link]').first();
        await link.scrollIntoViewIfNeeded();
        const height = await link.evaluate(a => a.getBoundingClientRect().height);
        assert(height >= 44, `a link is at least 44px tall (${height})`);
        assert.equal(await fits(phone), true, 'no sideways scrolling');
        await shot(phone, `${size}-1-notes-and-links`);
        record.sizes[size] = { linkHeight: Math.round(height) };
        await phoneContext.close();
      });
    }

    await step('another member cannot read or write these notes', async () => {
      const benContext = await context(browser);
      const other = await open(benContext, ben);
      for (const [method, data] of [['GET', undefined], ['PUT', { base_revision: 0, body: 'mine now' }]]) {
        assert.equal((await send(other, method, `/api/recipes/${recipeId}/notes`, data)).status(), 404, method);
      }
      assert.equal((await api(page, 'GET', `/api/recipes/${recipeId}/notes`)).body, NOTE + OFFLINE, 'unchanged');
      await benContext.close();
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
