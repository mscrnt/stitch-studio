// ST-168: the spacing of Social and Community on a phone, measured. Native posts and Ravelry cards with covers in the
// feed, and Community's native and Ravelry entries, at 320x640, 400x868 (the owner's phone), 412x915 and a desktop:
// the page's gutters, a card's padding and the room between cards, a cover inside its card, nothing wider than the
// screen. At the end of each list the last thing to press, and Show more or Try now, stand clear of the phone's
// navigation (its bar and the handle that folds it, or folded, its round button) and are what a tap there reaches.
//   node scripts/test-mobile-spacing-browser.cjs <https front> <app's http address> <output dir>
//   JOURNEY_CONTAINER, JOURNEY_KEY, JOURNEY_CERT   as test-ravelry-connection-browser.cjs (the invented Ravelry, the front)
//   SPACING_REPORT_ONLY=1   measure and write geometry.json without failing on overlap (the before run)
// The browser never reaches Ravelry: its authorization page is a route here. Every account, word and picture is invented.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium, request: requests } = require('playwright');
const { setUp, token } = require('./accounts.cjs');

const [base, upstream, output] = process.argv.slice(2);
const container = process.env.JOURNEY_CONTAINER || '';
const reportOnly = process.env.SPACING_REPORT_ONLY === '1';
const admin = { username: 'space-admin', password: 'disposable-admin-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const CLIENT = { id: 'invented-client-id', secret: 'invented-client-secret-zz' };
const CALLBACK = `${base}/api/integrations/ravelry/callback`;
const SIZES = { narrow: { width: 320, height: 640 }, phone: { width: 400, height: 868 }, large: { width: 412, height: 915 }, desktop: { width: 1280, height: 860 } };
const problems = [], geometry = {}, failures = [];

const flag = (name, on) => execFileSync('docker', ['exec', container, 'sh', '-c', on ? `mkdir -p /tmp/fake-ravelry && touch /tmp/fake-ravelry/${name}` : `rm -f /tmp/fake-ravelry/${name}`]);
const check = (ok, what) => { if (!ok) failures.push(what); };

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
  return new Promise((resolve, reject) => { server.once('error', reject); server.listen(Number(new URL(base).port), '127.0.0.1', () => resolve(server)); });
}

async function ravelry(route) {
  const given = Object.fromEntries(new URL(route.request().url()).searchParams);
  const allow = `${CALLBACK}?${new URLSearchParams({ code: `invented.${given.code_challenge}.${crypto.randomBytes(6).toString('hex')}`, state: given.state })}`;
  await route.fulfill({ status: 200, contentType: 'text/html', body: `<!doctype html><title>Invented Ravelry</title><a id=allow href="${allow}">Allow</a>` });
}

async function addMember(page, who) {
  const made = await page.request.post(`${base}/api/admin/users`, { headers: await token(page.context()), data: { username: who.username } });
  assert.equal(made.status(), 200, await made.text());
  const { temporary_password } = await made.json();
  const own = await requests.newContext({ baseURL: base, ignoreHTTPSErrors: true });
  try {
    await own.post('/api/auth/login', { data: { username: who.username, password: temporary_password } });
    const changed = await own.put('/api/auth/change-password', { headers: await token(own), data: { old_password: temporary_password, new_password: who.password } });
    assert.equal(changed.status(), 200, await changed.text());
    await own.post('/api/auth/logout', { headers: await token(own), data: {} });
  } finally { await own.dispose(); }
}

async function open(browser, size, who = ana, theme = 'light') {
  const touch = size !== 'desktop';
  const context = await browser.newContext({ viewport: SIZES[size], isMobile: touch, hasTouch: touch, reducedMotion: 'reduce', ignoreHTTPSErrors: true, colorScheme: theme });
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
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
const shot = (page, name, full = false) => page.screenshot({ path: path.join(output, `${name}.png`), animations: 'disabled', fullPage: full });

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
async function openView(page, view, shown) {
  const me = (await (await page.request.get(`${base}/api/auth/me`)).json()).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`, JSON.stringify({ activeView: view, unsent: true, updatedAt: Date.now() })]);
  await page.reload();
  await page.locator('.app-shell').waitFor();
  await page.locator(shown).waitFor();
}
async function home(page) {
  const item = page.viewportSize().width < 700 ? page.locator('.mobile-nav-item-main[data-nav=home]') : page.locator('.desktop-nav-item:visible', { hasText: 'Social' }).first();
  await item.click();
  await page.locator('[data-social-home]').waitFor();
}

/** The geometry of a list on the screen as it is now: gutters, padding, gaps and covers, measured in the page. */
const layout = (page, cards) => page.evaluate(selector => {
  const round = value => Math.round(value * 10) / 10;
  const shown = [...document.querySelectorAll(selector)].filter(card => card.getBoundingClientRect().height > 0);
  const boxes = shown.map(card => {
    const box = card.getBoundingClientRect(), style = getComputedStyle(card), cover = card.querySelector('.ravelry-cover');
    const inner = cover?.getBoundingClientRect();
    return { kind: card.matches('.ravelry-item, .ravelry-card-wrap') ? 'ravelry' : card.matches('.community-card') ? 'community' : 'post',
      left: round(box.left), right: round(innerWidth - box.right), top: round(box.top), bottom: round(box.bottom), width: round(box.width),
      padding: [style.paddingTop, style.paddingRight, style.paddingBottom, style.paddingLeft].map(parseFloat),
      edge: parseFloat(style.borderLeftWidth),
      cover: inner ? { top: round(inner.top - box.top), left: round(inner.left - box.left), right: round(box.right - inner.right), height: round(inner.height),
        radius: getComputedStyle(cover).borderRadius } : null };
  });
  // The room between two cards one under the other in the same column.
  const gaps = [];
  for (let n = 1; n < boxes.length; n += 1) if (Math.abs(boxes[n].left - boxes[n - 1].left) < 1 && boxes[n].top > boxes[n - 1].bottom) gaps.push(round(boxes[n].top - boxes[n - 1].bottom));
  const headings = [...document.querySelectorAll('.ravelry-group > h2, .ravelry-group > h3')].map(heading => {
    const box = heading.getBoundingClientRect(), group = heading.parentElement, before = group.previousElementSibling;
    const above = before ? before.getBoundingClientRect().bottom : null;
    return { text: heading.textContent.trim().slice(0, 40), above: above === null ? null : round(box.top - above), below: null };
  });
  return { viewport: innerWidth, wider: document.documentElement.scrollWidth - innerWidth, cards: boxes.slice(0, 8), count: boxes.length, gaps: [...new Set(gaps)].slice(0, 6), headings };
}, cards);

/** What stands at the bottom of a phone screen over the page: the bar and its fold handle, or the round button. */
const chrome = page => page.evaluate(() => {
  const rect = selector => { const box = document.querySelector(selector)?.getBoundingClientRect(); return box && box.height ? { top: Math.round(box.top), bottom: Math.round(box.bottom), left: Math.round(box.left), right: Math.round(box.right) } : null; };
  return { nav: rect('.mobile-nav'), handle: rect('.mobile-nav .mobile-nav-collapse'), peek: rect('.mobile-nav-peek') };
});

/** Scrolled to the very end: the last thing to press in the list, and More or Try now, against what floats over them. */
async function atEnd(page, list) {
  for (let n = 0; n < 60; n += 1) {
    const before = await page.evaluate(() => scrollY);
    await page.mouse.wheel(0, 900);
    await page.waitForTimeout(120);
    if (await page.evaluate(() => innerHeight + scrollY >= document.documentElement.scrollHeight - 1) && (await page.evaluate(() => scrollY)) === before) break;
  }
  await page.waitForTimeout(400);
  await page.locator('[data-feed-end]').last().evaluate(end => end.dataset.feedEnd).catch(() => '');
  for (let n = 0; n < 40 && await page.locator('[data-feed-end=loading], [data-feed-end=waiting]').count(); n += 1) await page.waitForTimeout(250);   // the failed page's own retry
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await page.waitForTimeout(300);
  return page.evaluate(selector => {
    const visible = element => { const box = element.getBoundingClientRect(), style = getComputedStyle(element); return box.height > 0 && box.width > 0 && style.visibility !== 'hidden'; };
    const lists = [...document.querySelectorAll(selector)];
    const pressable = lists.flatMap(list => [...list.querySelectorAll('a[href], button:not([disabled]), [data-more]')]).filter(visible);
    const covered = element => {
      const box = element.getBoundingClientRect();
      const x = Math.min(innerWidth - 1, Math.max(0, box.left + box.width / 2)), y = Math.min(innerHeight - 1, Math.max(0, box.top + box.height / 2));
      const hit = document.elementFromPoint(x, y);
      return { text: (element.textContent || element.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 30), top: Math.round(box.top), bottom: Math.round(box.bottom),
        hit: Boolean(hit && (hit === element || element.contains(hit) || hit.closest('.ravelry-item-open') && element.closest('.ravelry-item')?.contains(hit))),
        under: hit ? `${hit.tagName.toLowerCase()}.${[...hit.classList].slice(0, 2).join('.')}` : '' };
    };
    const last = pressable.at(-1);
    const more = [...document.querySelectorAll('[data-more]')].filter(visible);
    const ends = [...document.querySelectorAll('.social-end, [data-feed-end]')].filter(visible);
    return { last: last ? covered(last) : null, more: more.map(covered), moreCount: more.length, ends: ends.length,
      endState: document.querySelector('[data-feed-end]')?.getAttribute('data-feed-end') || '', scrollY: Math.round(scrollY), height: innerHeight };
  }, list);
}
/** The end measured twice: with the bar out and folded. Each must leave the last item and More above what floats. */
async function ends(page, name, list) {
  const out = { expanded: { ...(await atEnd(page, list)), chrome: await chrome(page) } };
  await shot(page, `${name}-end-expanded`);
  const fold = page.locator('.mobile-nav .mobile-nav-collapse');
  if (await fold.count() && await fold.isVisible()) {
    const label = await fold.getAttribute('aria-label');
    await fold.click();
    await page.locator('.mobile-nav-peek').waitFor();
    out.collapsed = { ...(await atEnd(page, list)), chrome: await chrome(page), foldLabel: label };
    await shot(page, `${name}-end-collapsed`);
    await page.locator('.mobile-nav-peek').click();
    await page.locator('.mobile-nav').waitFor();
  }
  for (const [state, seen] of Object.entries(out)) {
    if (!seen.chrome || (!seen.chrome.nav && !seen.chrome.peek)) continue;
    const floats = [seen.chrome.nav?.top, seen.chrome.handle?.top, seen.chrome.peek?.top].filter(value => typeof value === 'number');
    const ceiling = Math.min(...floats);
    for (const item of [seen.last, ...seen.more].filter(Boolean)) {
      check(item.bottom <= ceiling, `${name} ${state}: "${item.text}" ends at ${item.bottom}, under what floats from ${ceiling}`);
      check(item.hit, `${name} ${state}: a tap on "${item.text}" reaches ${item.under}`);
    }
    check(seen.moreCount <= 1, `${name} ${state}: ${seen.moreCount} More buttons`);
  }
  return out;
}

/** Keyboard: Tab to the last thing to press in the list, scrolled there as the browser does, and not under the bar. */
async function focusLast(page, name, list) {
  const target = await page.evaluate(selector => {
    const items = [...document.querySelectorAll(selector)].flatMap(one => [...one.querySelectorAll('a[href], button:not([disabled])')]).filter(element => element.getBoundingClientRect().height > 0);
    const last = items.at(-1);
    if (!last) return null;
    window.scrollTo(0, 0);
    last.focus();
    const box = last.getBoundingClientRect();
    return { bottom: Math.round(box.bottom), text: last.textContent.trim().slice(0, 30), focused: document.activeElement === last };
  }, list);
  const floats = await chrome(page);
  const ceiling = Math.min(...[floats.nav?.top, floats.handle?.top].filter(value => typeof value === 'number'));
  if (target && Number.isFinite(ceiling)) check(target.focused && target.bottom <= ceiling, `${name}: focused "${target.text}" ends at ${target.bottom}, under the bar from ${ceiling}`);
  return { ...target, ceiling: Number.isFinite(ceiling) ? ceiling : null };
}

async function picture(page, colour) {
  const data = await page.evaluate(value => { const canvas = document.createElement('canvas'); canvas.width = 640; canvas.height = 480;
    const pen = canvas.getContext('2d'); pen.fillStyle = value; pen.fillRect(0, 0, 640, 480); pen.fillStyle = '#fff'; pen.fillRect(160, 120, 320, 240);
    return canvas.toDataURL('image/png').split(',')[1]; }, colour);
  return { name: `${colour}.png`, mimeType: 'image/png', buffer: Buffer.from(data, 'base64') };
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const server = await front();
  const browser = await chromium.launch();
  let code = 0;
  try {
    // An administrator, Ana with her own (invented) Ravelry connection, posts of her own and Community patterns.
    const operator = await open(browser, 'desktop', null);
    await setUp(operator, admin);
    await operator.locator('.login-btn').click();
    await operator.locator('.app-shell').waitFor();
    await addMember(operator, ana);
    await settings(operator, 'server');
    const setup = operator.locator('[data-ravelry-accounts]');
    await setup.waitFor();
    await setup.locator('input[name=ravelry_client_id]').fill(CLIENT.id);
    await setup.locator('input[name=ravelry_client_secret]').fill(CLIENT.secret);
    await setup.locator('input[name=ravelry_origin]').fill(base);
    await setup.locator('button[type=submit]').click();
    await setup.locator('[data-ravelry-ready="yes"]').waitFor();
    const headers = await token(operator.context());
    for (let n = 0; n < 30; n += 1) {
      const made = await operator.request.post(`${base}/api/admin/community`, { headers, data: { key: `st168-invented-${n}`, title: n % 5 ? `Invented cowl ${String(n).padStart(2, '0')}` : `An invented long-titled granny-square blanket with a border, number ${n}`,
        summary: 'An invented pattern to measure the cards with.', content: 'Row 1: invented.\n', format: 'plain', craft: n % 3 ? 'crochet' : 'knitting', language: 'en', tested: n % 2 === 0,
        details: { difficulty: n % 2 ? 'easy' : 'intermediate', terminology: 'us' }, attribution: 'Invented designer', permission: 'Invented for this test.', terms_name: 'Invented terms', terms: 'Invented terms.' } });
      assert.equal(made.status(), 200, await made.text());
      const entry = await made.json();
      const shown = await operator.request.put(`${base}/api/admin/community/state/${entry.id}`, { headers, data: { action: 'publish', revision: entry.revision, version: 1 } });
      assert.equal(shown.status(), 200, await shown.text());
    }
    flag('st167', true);
    {
      const page = await open(browser, 'large');
      await settings(page, 'account');
      const panel = page.locator('[data-account-panel="connections"]');
      if (!await panel.count()) await page.locator('[data-account-part="connections"]:visible').click();
      await page.locator('[data-ravelry-connection] .project-button--main').click();
      await page.waitForURL(/^https:\/\/auth\.ravelry\.com\/oauth2\/auth\?/);
      await page.locator('#allow').click();
      await page.locator('[data-ravelry-outcome="connected"]').waitFor();
      const ask = async (method, url, data, multipart) => {
        const answer = await page.request.fetch(`${base}${url}`, { method, headers: await token(page.context()), ...(multipart ? { multipart } : { data }) });
        assert.ok(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
        return answer.json();
      };
      const words = ['Finished the invented cowl today. The border took two evenings, and the blocking made all the difference to the drape.',
        'A short one.', 'Swatching for the next invented blanket: three colours, one hook, and a long list of questions about the edging.'];
      for (const [n, body] of words.entries()) {
        const pictures = [];
        if (n !== 1) {
          const upload = await ask('POST', '/api/social/uploads', null, { op_id: crypto.randomUUID(), file: await picture(page, n ? 'teal' : 'orange') });
          pictures.push({ upload: upload.id });
        }
        await ask('POST', '/api/social/posts', { op_id: crypto.randomUUID(), audience: 'followers', body, pictures });
      }
      await page.context().close();
    }

    for (const size of ['narrow', 'phone', 'large', 'desktop']) {
      for (const theme of size === 'large' ? ['light', 'dark'] : ['light']) {
        const name = `${size}${theme === 'dark' ? '-dark' : ''}`;
        const page = await open(browser, size, ana, theme);
        if (theme === 'dark') await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
        const seen = geometry[name] = {};
        // Social: the feed's own posts, then Ravelry's with covers.
        await home(page);
        await page.locator('.social-post').first().waitFor();
        await page.locator('[data-ravelry-suggestions] [data-ravelry-item]').first().waitFor({ state: 'attached' });
        await page.waitForTimeout(500);
        await shot(page, `social-top-${name}`);
        seen.socialTop = await layout(page, '.social-post, [data-ravelry-suggestions] .ravelry-card-wrap');
        await page.locator('[data-ravelry-suggestions] .ravelry-card-wrap').first().scrollIntoViewIfNeeded();
        await page.locator('[data-ravelry-suggestions] [data-cover-state=shown]').first().waitFor();   // covers come near the screen only
        await page.waitForTimeout(600);
        await shot(page, `social-ravelry-${name}`);
        seen.socialRavelry = await layout(page, '.social-post, [data-ravelry-suggestions] .ravelry-card-wrap');
        check(seen.socialTop.wider <= 0 && seen.socialRavelry.wider <= 0, `${name}: Social is wider than the screen`);
        if (size !== 'desktop') {
          seen.socialEnd = await ends(page, `social-${name}`, '.home-feed');
          seen.socialFocus = await focusLast(page, `social-${name}`, '.home-feed');
        }
        // Community: the top with the filters closed, then open, then the end of the list.
        await openView(page, 'community', '.community-page [data-entry] >> nth=0');
        await page.locator('.community-page [data-ravelry-from] [data-ravelry-item]').first().waitFor().catch(() => {});
        await page.waitForTimeout(500);
        await shot(page, `community-top-${name}`);
        seen.communityTop = await layout(page, '.community-list .community-card, .community-page .ravelry-card-wrap');
        seen.communityFirst = await page.evaluate(() => Math.round(document.querySelector('.community-list [data-entry]').getBoundingClientRect().top));
        seen.communityColumns = await page.locator('.community-list').evaluate(grid => getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length);
        await page.locator('[data-filters]').click();
        await page.locator('#community-filter-panel').waitFor();
        await shot(page, `community-filters-${name}`);
        seen.communityFilters = await page.evaluate(() => {
          const panel = document.querySelector('#community-filter-panel').getBoundingClientRect();
          return { height: Math.round(panel.height), bottom: Math.round(panel.bottom), wider: document.documentElement.scrollWidth - innerWidth,
            fields: [...document.querySelectorAll('#community-filter-panel select')].map(select => Math.round(select.getBoundingClientRect().height)) };
        });
        check(seen.communityFilters.wider <= 0, `${name}: the open filters are wider than the screen`);
        check(seen.communityFilters.fields.every(height => height >= 44), `${name}: a filter is shorter than 44px`);
        await page.locator('select[data-filter=craft]').selectOption('crochet');
        await page.waitForTimeout(700);
        check(await page.locator('.community-list [data-entry]').evaluateAll(cards => cards.every(card => card.dataset.craft === 'crochet')), `${name}: the craft filter`);
        await page.locator('select[data-filter=craft]').selectOption('');
        await page.locator('[data-filters]').click();
        await page.waitForTimeout(700);
        check(seen.communityTop.wider <= 0, `${name}: Community is wider than the screen`);
        if (size !== 'desktop') {
          await page.locator('.community-page [data-ravelry-from] [data-ravelry-item]').first().scrollIntoViewIfNeeded().catch(() => {});
          await page.waitForTimeout(400);
          await shot(page, `community-ravelry-${name}`);
          seen.communityRavelry = await layout(page, '.community-list .community-card, .community-page .ravelry-card-wrap');
          seen.communityEnd = await ends(page, `community-${name}`, '.community-page');
        }
        await page.context().close();
        if (size === 'desktop' || theme === 'dark') continue;
        // The end of each list when its next page fails, as the server could: Try now is the last thing on the page.
        const stalled = await open(browser, size, ana, theme);
        await stalled.route('**/api/integrations/ravelry/discover?after=*', route => route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":{"code":"unavailable","message":"Invented trouble"}}' }));
        await stalled.route('**/api/community/page', route => (route.request().postDataJSON()?.after
          ? route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":{"code":"unavailable","message":"Invented trouble"}}' }) : route.continue()));
        await home(stalled);
        await stalled.locator('.social-post').first().waitFor();
        seen.socialStalled = await ends(stalled, `social-stalled-${name}`, '.home-feed');
        check(seen.socialStalled.expanded.moreCount === 1, `${name}: Social shows Try now once when its next page fails`);
        await openView(stalled, 'community', '.community-page [data-entry] >> nth=0');
        seen.communityStalled = await ends(stalled, `community-stalled-${name}`, '.community-page');
        check(seen.communityStalled.expanded.moreCount === 1, `${name}: Community shows Try now once when its next page fails`);
        await stalled.context().close();
      }
    }
  } catch (error) {
    console.error(error.stack || error.message);
    code = 1;
  } finally {
    await browser.close();
    server.close();
    fs.writeFileSync(path.join(output, 'geometry.json'), `${JSON.stringify({ reportOnly, failures, problems, geometry }, null, 1)}\n`);
  }
  if (problems.length) { console.error(`problems:\n${problems.join('\n')}`); code = code || 1; }
  console.error(failures.length ? `layout failures (${failures.length}):\n${failures.join('\n')}` : 'layout: no failures');
  if (failures.length && !reportOnly) code = code || 2;
  process.exit(code);
})();
