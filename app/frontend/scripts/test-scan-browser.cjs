// Barcode scanning and shop links in a real browser at phone size, against the built container and a pretend shop.
// The camera is Chromium's fake device playing a film of drawn barcodes: real frames through the real reader, but no real lens.
// Started by scripts/smoke_compose.py --suite scan, which owns the disposable servers and makes the films.
//   node scripts/test-scan-browser.cjs <base url> <films dir> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp } = require('./accounts.cjs');

const [base, films, output] = process.argv.slice(2);
const owner = { username: 'scan-owner', password: 'disposable-smoke-password' };
const fixtures = path.resolve(__dirname, '../tests/barcodes');
const SHOP = 'http://shop.test/p/harbour';
const steps = [];
const problems = [];
const browsers = [];
let session;

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started });
}

// ── Helpers ────────────────────────────────────────────────────────────────

/** A signed-in phone. film: what its camera sees; without one it has no camera. */
async function phone({ film, allow = true, address = base, args = [], prepare, width = 390 } = {}) {
  // The small headless shell cannot refuse a camera (it answers NotSupportedError); the full browser can.
  const browser = await chromium.launch({ ...(allow ? {} : { channel: 'chromium' }), args: [
    // Never the real camera of the computer that runs this, also not for a device without one.
    ...(film ? ['--use-fake-device-for-media-stream', `--use-file-for-fake-video-capture=${path.join(films, film)}`] : ['--use-fake-device-for-media-stream=device-count=0']),
    allow ? '--use-fake-ui-for-media-stream' : '--deny-permission-prompts', ...args] });
  browsers.push(browser);
  const context = await browser.newContext({ viewport: { width, height: 844 }, isMobile: true, hasTouch: true });
  if (session) await context.addCookies(session.map(cookie => ({ ...cookie, domain: new URL(address).hostname })));
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('console', message => { if (/Content Security Policy|Permissions policy/i.test(message.text())) problems.push(message.text()); });
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(address)) problems.push(`external request: ${request.url()}`); });
  // Remembers every camera stream, so that a test can see whether it was really switched off.
  await page.addInitScript(() => {
    window.streams = [];
    window.scanStates=[];new MutationObserver(()=>{for(const el of document.querySelectorAll('[data-scan]'))window.scanStates.push(el.dataset.scan);}).observe(document,{childList:true,subtree:true,attributes:true,attributeFilter:['data-scan']});
    const devices = navigator.mediaDevices;
    if (!devices) return;
    const ask = devices.getUserMedia.bind(devices);
    window.hold = Promise.resolve();
    devices.getUserMedia = async wish => {
      window.wish = wish;
      const stream = await ask(wish);
      await window.hold;
      window.streams.push(stream);
      return stream;
    };
  });
  if (prepare) await page.addInitScript(prepare);
  await page.goto(address);
  return page;
}
const menu = (page, label) => ({click:async()=>{
  const previous=page.locator('.desktop-nav-item:visible',{hasText:label}).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
  if(await previous.count()){await previous.click();return;}
  assert.equal(label,'Stash');
  await page.locator('.desktop-nav-item:visible:has(svg.lucide-folder-heart),.mobile-nav-item-main:visible:has(svg.lucide-folder-heart)').first().click();
  await page.locator('[data-workshop-section=inventory]').click();
}});
const dialog = (page, title) => page.getByRole('dialog', { name: title, exact: true });
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const shot = async (page, name) => { await page.waitForTimeout(350); await page.screenshot({ path: path.join(output, `scan-${name}.png`), animations: 'disabled' }); };
const state = (page, name) => page.locator(`[data-scan="${name}"]`).waitFor();
const cameras = page => page.evaluate(() => window.streams.flatMap(stream => stream.getTracks().map(track => track.readyState)));
const cameraIsOff = async page => { const all = await cameras(page); assert(all.length && all.every(item => item === 'ended'), `camera: ${all}`); };
async function fits(page, label) {
  const wide = await page.evaluate(() => [document.documentElement, ...document.querySelectorAll('.project-dialog, .project-dialog-body, .stash-page')]
    .filter(box => box.scrollWidth > box.clientWidth + 1).map(box => `${box.className || box.tagName} ${box.scrollWidth} > ${box.clientWidth}`));
  assert.deepEqual(wide, [], `${label}: wider than the screen`);
}
async function api(page, method, url, data) {
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'knitting_csrf');
  const answer = await page.request.fetch(base + url, { method, data, headers: csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf.value) } : {} });
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}
async function scan(page) {
  await menu(page, 'Stash').click();
  await button(page.locator('.projects-head'), 'Scan barcode').click();
  return dialog(page, 'Scan barcode');
}
const onHand = async (page, id) => (await api(page, 'GET', `/api/inventory/${id}`)).on_hand;

// ── Scenarios. Each has its own browser; they run at the same time on one server ───────────────

const ids = {};

async function setup() {
  const page = await phone();
  await step('setup: one person, two dye lots under one barcode', async () => {
    await setUp(page, owner);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
    session = await page.context().cookies();
    const lot = (dye_lot, quantity, barcode) => api(page, 'POST', '/api/inventory', { operation_id: `setup-lot-${dye_lot}-000`, type: 'yarn', unit: 'skein', name: 'Sea Cotton',
      brand: 'Harbour', colour: 'Blue', dye_lot, quantity, barcode, price: '4.50', currency: 'USD', notes: 'from the fair', skein_weight: '50' });
    ids.a = (await lot('A17', '2', '0036000291452')).id;   // the same product in its two spellings
    ids.b = (await lot('B02', '1', '036000291452')).id;
  });
  await page.context().browser().close();
}

async function knownProduct() {
  const page = await phone({ film: 'upca.mjpeg' });
  const asked = [];
  page.on('request', request => { if (request.url().includes('/api/inventory/barcode')) asked.push(request.url()); });
  await step('the camera reads a barcode once and finds both dye lots', async () => {
    const box = await scan(page);
    await page.waitForFunction(()=>window.scanStates.includes('scanning'));
    await fits(page, 'scan result');
    const found = dialog(page, 'Barcode');
    await found.locator('[data-found]').nth(1).waitFor();
    assert.equal(await box.count(), 0, 'the scan dialog is gone');
    assert.deepEqual(await found.locator('[data-found]').evaluateAll(items => items.map(item => item.dataset.found).sort()), [ids.a, ids.b].sort());
    assert.match(await found.locator('.found-code').innerText(), /036000291452 UPC-A/);
    assert.equal(await page.evaluate(() => window.wish.video.facingMode.ideal), 'environment');
    assert.equal(await page.evaluate(() => window.wish.audio), false);
    await cameraIsOff(page);
    await page.waitForTimeout(800);   // the film goes on; nobody looks at it any more
    assert.equal(asked.length, 1, 'many frames, one answer');
    assert.equal((await cameras(page)).length, 1);
    assert.deepEqual([await onHand(page, ids.a), await onHand(page, ids.b)], ['2', '1'], 'scanning adds nothing');
    await fits(page, 'found');
    await shot(page, 'phone-02-found');
  });

  await step('a receipt after a scan is confirmed, and counts once when its answer is lost', async () => {
    const found = dialog(page, 'Barcode');
    await button(found.locator(`[data-found="${ids.b}"]`), 'Bought more').click();
    const form = dialog(page, 'Bought more');
    assert(await button(form, 'Save changes').isDisabled(), 'no quantity is assumed');
    await form.getByLabel(/^Quantity/).fill('3');
    const sent = [];
    await page.route('**/purchases', async route => {
      sent.push(route.request().postDataJSON().operation_id);
      const answer = await route.fetch();
      if (sent.length === 1) await route.abort('connectionreset'); else await route.fulfill({ response: answer });
    });
    await button(form, 'Save changes').click();
    await form.locator('.project-error').waitFor();
    await button(form, 'Try now').click();
    await dialog(page, 'Sea Cotton').locator('[data-lot-levels]', { hasText: '4 skeins' }).waitFor();
    assert.equal(sent.length, 2);
    assert.equal(sent[0], sent[1]);
    assert.deepEqual([await onHand(page, ids.a), await onHand(page, ids.b)], ['2', '4']);
    await button(dialog(page, 'Sea Cotton').locator('footer'), 'Close').click();
  });

  await step('another dye lot starts from what is known, without what has to be looked at', async () => {
    await scan(page);
    await button(dialog(page, 'Barcode'), 'Add another dye lot or entry').click();
    const form = dialog(page, 'Add to stash');
    const value = label => form.getByLabel(label, { exact: true }).inputValue();
    assert.deepEqual([await value('Item name'), await value('Brand'), await value('Colour'), await value('Grams per skein')], ['Sea Cotton', 'Harbour', 'Blue', '50']);
    assert.match(await form.getByLabel(/^Barcode/).inputValue(), /^0?036000291452$/);
    assert.deepEqual([await value('Dye lot'), await value('Notes'), await form.getByLabel(/^Price per skein/).inputValue(), await form.getByLabel(/^How much is there now/).inputValue()], ['', '', '', '']);
    await form.getByLabel('Dye lot', { exact: true }).fill('C33');
    await form.getByLabel(/^How much is there now/).fill('1');
    await button(form, 'Save changes').click();
    await dialog(page, 'Sea Cotton').locator('.lot-facts', { hasText: 'C33' }).waitFor();
    const lots = (await api(page, 'GET', '/api/inventory?search=Sea')).filter(lot => lot.name === 'Sea Cotton');
    assert.deepEqual(lots.map(lot => [lot.dye_lot, lot.on_hand]).sort(), [['A17', '2'], ['B02', '4'], ['C33', '1']]);
  });
}

async function newProduct() {
  const page = await phone({ film: 'ean13.mjpeg' });
  await step('an unknown barcode leads to the form, and a shop page suggests the rest', async () => {
    await scan(page);
    const found = dialog(page, 'Barcode');
    await found.getByText("This barcode isn't in your stash yet.").waitFor();
    await button(found, 'Add to stash').click();
    const form = dialog(page, 'Add to stash');
    assert.equal(await form.getByLabel(/^Barcode/).inputValue(), '4006381333931');
    await form.getByText('EAN-13').waitFor();
    await form.getByLabel(/^Brand/).fill('My own brand');
    await form.getByLabel(/^Link to the product/).fill(SHOP);
    const answer = page.waitForResponse('**/api/inventory/pages');
    await button(form, 'Read the page').click();
    ids.page = await (await answer).text();
    await form.locator('[data-page="found"]').waitFor();
    assert.equal(await form.getByLabel('Item name').inputValue(), '', 'two variants, and nobody has said which');
    await shot(page, 'phone-03-variants');
    await form.getByLabel('Which one is it?').selectOption({ label: 'Blue · 4.50 USD' });
    await form.locator('.lot-photo img').waitFor();
    const value = label => form.getByLabel(label).inputValue();
    assert.deepEqual([await value(/^Item name/), await value(/^Colour/), await value(/^Grams per skein/), await value(/^Metres per skein/), await value(/^Fibre/)],
      ['Harbour Cotton', 'Blue', '100', '210.312', '100% cotton']);
    // What the person typed or scanned stays; what the page says is next to it.
    assert.deepEqual([await value(/^Brand/), await value(/^Barcode/)], ['My own brand', '4006381333931']);
    await form.getByText('The page says: Harbour & Sons').waitFor();
    await form.getByText('The page says: 0036000291452').waitFor();
    // Another choice replaces the suggestions and nothing else.
    await form.getByLabel(/^Item name/).fill('Harbour Cotton, corrected');
    await form.getByLabel('Which one is it?').selectOption({ label: 'Red · 5.25 USD' });
    assert.deepEqual([await value(/^Item name/), await value(/^Colour/), await value(/^Brand/)], ['Harbour Cotton, corrected', 'Red', 'My own brand']);
    await form.locator('.lot-photo', { hasText: 'From the page' }).locator('img').waitFor();
    // The scanned number equals this variant's. It stays the person's own, also when the choice changes again.
    const own = form.locator('.stash-scan');
    assert.equal(await value(/^Barcode/),'4006381333931');
    await form.getByLabel('Which one is it?').selectOption({ label: 'Blue · 4.50 USD' });
    await own.getByText('The page says: 0036000291452').waitFor();
    assert.equal(await value(/^Barcode/), '4006381333931');
    await form.getByLabel('Which one is it?').selectOption({ label: 'Red · 5.25 USD' });
    await form.locator('.lot-photo', { hasText: 'From the page' }).locator('img').waitFor();
    assert.deepEqual([await value(/^Price per skein/), await value(/^Dye lot/), await value(/^How much is there now/)], ['', '', '']);
    await form.getByText('Price on the page: 5.25 USD').waitFor();
    await fits(page, 'form with a page');
    await form.locator('.page-import').scrollIntoViewIfNeeded();
    await shot(page, 'phone-04-suggested');
    await form.locator('.lot-photo').scrollIntoViewIfNeeded();
    await shot(page, 'phone-05-picture');
    assert(!(await api(page, 'GET', '/api/inventory')).some(lot => lot.name.startsWith('Harbour')), 'reading a page saves nothing');
    await button(form, 'Save changes').click();
    const detail = dialog(page, 'Harbour Cotton, corrected');
    await detail.locator('.lot-page', { hasText: '5.25 USD' }).scrollIntoViewIfNeeded();
    const link = detail.locator('.lot-page a');
    assert.deepEqual([await link.getAttribute('href'), await link.getAttribute('rel'), await link.getAttribute('target'), await link.getAttribute('referrerpolicy')],
      [SHOP, 'noopener noreferrer', '_blank', 'no-referrer']);
    await fits(page, 'detail with a page');
    await shot(page, 'phone-06-detail');
    const lot = (await api(page, 'GET', '/api/inventory')).find(item => item.name === 'Harbour Cotton, corrected');
    ids.import = lot.id;
    assert.deepEqual([lot.on_hand, lot.price, lot.barcode, lot.barcode_type, lot.product.page.price, lot.product.page.brand, lot.brand], ['0', null, '4006381333931', 'ean13', '5.25', 'Harbour & Sons', 'My own brand']);
    await button(detail.locator('footer'), 'Close').click();
    await page.locator(`[data-lot="${lot.id}"] .lot-picture img`).waitFor();
  });

  await step('the next import shows what is already there; saving the form again changes no snapshot', async () => {
    await button(page.locator('.projects-head'), 'Add to stash').click();
    const form = dialog(page, 'Add to stash');
    await form.getByLabel(/^Link to the product/).fill(`${SHOP}?variant=2`);
    await button(form, 'Read the page').click();
    await form.locator('.page-import .project-question', { hasText: 'You may already have this' }).waitFor();
    assert.equal(await form.getByLabel(/^Colour/).inputValue(), 'Red', 'the address names the variant');
    await button(form.locator('.page-import .project-question'), /corrected/).click();
    const detail = dialog(page, 'Harbour Cotton, corrected');
    await detail.locator('.lot-page').waitFor();
    const before = (await api(page, 'GET', `/api/inventory/${ids.import}`)).product;
    await button(detail.locator('footer'), 'Edit').click();
    const edit = dialog(page, 'Edit entry').or(page.getByRole('dialog').last());
    await edit.getByLabel(/^Place/).first().fill('Red box');
    await button(edit, 'Save changes').click();
    await detail.locator('.lot-facts', { hasText: 'Red box' }).waitFor();
    assert.deepEqual((await api(page, 'GET', `/api/inventory/${ids.import}`)).product, before);
    await button(detail.locator('footer'), 'Close').click();
  });

  await step('a page that cannot be read leaves the form usable and the link kept', async () => {
    await button(page.locator('.projects-head'), 'Add to stash').click();
    const form = dialog(page, 'Add to stash');
    const link = form.getByLabel(/^Link to the product/);
    for (const [address, outcome] of [['http://shop.test/p/empty', 'nothing'], ['http://shop.test/p/gone', 'missing'], ['http://nobody.test/x', 'unavailable'],
      ['http://shop.test/p/denied', 'blocked'], ['http://shop.test/p/robot', 'blocked']]) {
      await link.fill(address);
      await button(form, 'Read the page').click();
      await form.locator(`[data-page="${outcome}"]`).waitFor();
      assert.equal(await form.getByLabel('Item name').inputValue(), '', 'nothing is invented');
      assert.equal(await button(form, 'Use as the name').count(), outcome === 'nothing' ? 1 : 0);
      if (outcome === 'nothing') {
        await shot(page, 'phone-12-title');
        await button(form, 'Use as the name').click();
        assert.equal(await form.getByLabel('Item name').inputValue(), 'Harbour Cotton');
        await form.getByLabel('Item name').fill('');
      }
    }
    await shot(page, 'phone-07-blocked');
    for (const address of ['http://app/api/health', 'http://127.0.0.1/', 'http://shop.test/go-inside']) {
      await link.fill(address);
      await button(form, 'Read the page').click();
      await form.locator('.page-import .project-error', { hasText: 'not read' }).waitFor();
    }
    await link.fill('http://shop.test/p/robot');
    await form.getByLabel('Item name').fill('Typed by hand');
    await form.locator('.lot-photo input[type=file]').setInputFiles(path.join(fixtures, 'photo-tilted-036000291452.jpg'));
    await form.locator('.lot-photo img').waitFor();
    await button(form, 'Save changes').click();
    await dialog(page, 'Typed by hand').locator('.lot-page', { hasText: 'only the link is kept' }).waitFor();
    const lot = (await api(page, 'GET', '/api/inventory')).find(item => item.name === 'Typed by hand');
    assert.deepEqual([lot.product.url, lot.product.read_at, lot.picture.length], ['http://shop.test/p/robot', null, 68]);
  });
}

async function leaving() {
  const page = await phone({ film: 'nothing.mjpeg' });
  await step('cancel, Escape, the background and a late permission all switch the camera off', async () => {
    let box = await scan(page);
    await state(page, 'scanning');
    await button(box.locator('footer'), 'Cancel').click();
    await box.waitFor({ state: 'detached' });
    await cameraIsOff(page);
    await scan(page);
    await state(page, 'scanning');
    await page.keyboard.press('Escape');
    await box.waitFor({ state: 'detached' });
    await cameraIsOff(page);

    box = await scan(page);
    await state(page, 'scanning');
    const hide = hidden => page.evaluate(value => {
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => value });
      document.dispatchEvent(new Event('visibilitychange'));
    }, hidden);
    await hide(true);
    await state(page, 'paused');
    await cameraIsOff(page);
    await hide(false);
    assert.equal((await cameras(page)).length, 3, 'it does not come back by itself');
    await button(box, 'Use the camera').click();
    await state(page, 'scanning');
    await page.evaluate(() => window.streams.at(-1).getTracks()[0].dispatchEvent(new Event('ended')));   // taken away by the system
    await state(page, 'busy');
    await cameraIsOff(page);
    await button(box.locator('footer'), 'Cancel').click();

    await page.evaluate(() => { window.hold = new Promise(resolve => { window.allow = resolve; }); });
    await scan(page);
    await state(page, 'starting');
    await button(box.locator('footer'), 'Cancel').click();
    const before = (await cameras(page)).length;
    await page.evaluate(() => window.allow());
    await page.waitForFunction(count => window.streams.length > count, before);
    await cameraIsOff(page);

    await page.evaluate(() => { window.hold = new Promise(resolve => { window.allow = resolve; }); });
    await scan(page);
    await state(page, 'starting');
    await hide(true);
    await page.evaluate(() => window.allow());
    await state(page, 'paused');
    await cameraIsOff(page);
  });
}

async function severalInView() {
  const page = await phone({ film: 'two.mjpeg' });
  await step('two barcodes in view: the person chooses, with the camera off', async () => {
    const box = await scan(page);
    await button(box, /036000291452/).waitFor();
    assert.equal(await box.locator('.project-question button').count(), 2);
    await cameraIsOff(page);
    await button(box, /036000291452/).click();
    await dialog(page, 'Barcode').locator(`[data-found="${ids.a}"]`).waitFor();
  });
  await page.context().browser().close();
}

async function withoutCamera() {
  const page = await phone({ film: 'upca.mjpeg', allow: false });
  await step('a refused camera leaves photo and typing', async () => {
    const box = await scan(page);
    await state(page, 'denied');
    await fits(page, 'denied');
    await shot(page, 'phone-08-denied');
    const photo = name => box.locator('input[type=file]').setInputFiles(path.join(fixtures, name));
    for (const name of ['unreadable.jpg', 'no-barcode.jpg', 'wrong-check-digit.png']) {
      await photo(name);
      await box.locator('.project-error', { hasText: "We couldn't find an EAN or UPC barcode" }).waitFor();
    }
    await box.locator('input[type=file]').setInputFiles({ name: 'x.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('no picture') });
    await box.locator('.project-error', { hasText: "We couldn't read this photo" }).waitFor();
    await photo('two-036000291452-4006381333931.jpg');
    await box.locator('.project-question').waitFor();
    assert.equal(await box.locator('.project-question button').count(), 2);
    await shot(page, 'phone-09-several');
    await button(box, /4006381333931/).click();
    await dialog(page, 'Barcode').locator('.found-code', { hasText: '4006381333931 EAN-13' }).waitFor();
    for (const [name, expected] of [['photo-tilted-036000291452.jpg', '036000291452 UPC-A'], ['photo-sideways-4006381333931.jpg', '4006381333931 EAN-13'], ['photo-upside-down-96385074.jpg', '96385074 EAN-8'], ['upce-04252614.png', '04252614 UPC-E']]) {
      await button(dialog(page, 'Barcode'), 'Scan another one').click();
      await state(page, 'denied');
      await photo(name);
      await dialog(page, 'Barcode').locator('.found-code', { hasText: expected }).waitFor();
    }
    await button(dialog(page, 'Barcode'), 'Scan another one').click();
    const number = box.getByLabel(/^Or type the number/);
    await number.fill('036000291453');
    await button(box, 'Use this number').click();
    await box.locator('.project-error', { hasText: 'not an EAN or UPC number' }).waitFor();
    await number.fill('0 36000 29145 2');
    await number.press('Enter');
    await dialog(page, 'Barcode').locator(`[data-found="${ids.a}"]`).waitFor();
    assert.equal((await cameras(page)).length, 0, 'the camera was never on');
  });

  await step('scanning into the form fills only the barcode', async () => {
    await button(dialog(page, 'Barcode').locator('footer'), 'Close').click();
    await button(page.locator('.projects-head'), 'Add to stash').click();
    const form = dialog(page, 'Add to stash');
    await form.getByLabel('Item name').fill('Half typed');
    await button(form, 'Scan barcode').click();
    const box = dialog(page, 'Scan barcode');
    await box.locator('input[type=file]').setInputFiles(path.join(fixtures, 'ean8-96385074.png'));
    await box.waitFor({ state: 'detached' });
    assert.deepEqual([await form.getByLabel('Item name').inputValue(), await form.getByLabel(/^Barcode/).inputValue()], ['Half typed', '96385074']);
    await button(dialog(page,'Barcode').locator('footer'),'Close').click();
    await form.getByLabel(/^Barcode/).fill('96385075');
    await form.getByText('The last digit does not fit the others.').waitFor();
    await fits(page, 'form');
  });
}

async function otherDevices() {
  await step('an address without https explains itself, and photos still work', async () => {
    const address = `http://stitch.test:${new URL(base).port}`;
    const page = await phone({ film: 'upca.mjpeg', address, args: ['--host-resolver-rules=MAP stitch.test 127.0.0.1'] });
    const box = await scan(page);
    await state(page, 'insecure');
    assert.equal(await page.evaluate(() => window.isSecureContext), false);
    assert.equal(await button(box, 'Use the camera').count(), 0);
    await shot(page, 'phone-10-insecure');
    await box.locator('input[type=file]').setInputFiles(path.join(fixtures, 'upca-036000291452.png'));
    await dialog(page, 'Barcode').locator(`[data-found="${ids.a}"]`).waitFor();
    await page.context().browser().close();
  });
  await step('a device without a camera', async () => {
    const page = await phone();
    await scan(page);
    await state(page, 'none');
    await page.context().browser().close();
  });
  await step('the browser\'s own reader is used when it is complete, and replaced when it fails', async () => {
    const wasm = page => { const list = []; page.on('request', request => { if (request.url().includes('.wasm')) list.push(request.url()); }); return list; };
    const complete = () => {
      window.BarcodeDetector = class {
        static getSupportedFormats() { return Promise.resolve(['ean_13', 'ean_8', 'upc_a', 'upc_e', 'qr_code']); }
        detect() {
          if (window.broken) return Promise.reject(new Error('service not available'));
          return Promise.resolve([{ format: 'qr_code', rawValue: 'https://evil.test' }, { format: 'ean_13', rawValue: '0036000291452' }, { format: 'ean_13', rawValue: '4006381333932' }]);
        }
      };
    };
    let page = await phone({ film: 'nothing.mjpeg', prepare: complete });
    let loaded = wasm(page);
    await scan(page);
    await dialog(page, 'Barcode').locator('.found-code', { hasText: '036000291452 UPC-A' }).waitFor();
    assert.equal(loaded.length, 0);
    await page.context().browser().close();

    page = await phone({ film: 'ean13.mjpeg', prepare: `window.broken = true; (${complete})()` });
    loaded = wasm(page);
    await scan(page);
    await dialog(page, 'Barcode').locator('.found-code', { hasText: '4006381333931' }).waitFor();
    assert.equal(loaded.length, 1);
    await page.context().browser().close();

    // Without a service worker: it would fetch the reader itself, where the test cannot stop it.
    page = await phone({ film: 'ean13.mjpeg', prepare: () => { delete Navigator.prototype.serviceWorker; window.BarcodeDetector = class { static getSupportedFormats() { return Promise.resolve(['qr_code']); } }; } });
    loaded = wasm(page);
    await page.route('**/*.wasm', route => route.abort());
    const box = await scan(page);
    await state(page, 'reader');
    await cameraIsOff(page);
    await page.unroute('**/*.wasm');
    await button(box, 'Use the camera').click();
    await dialog(page, 'Barcode').locator('.found-code', { hasText: '4006381333931' }).waitFor();
    await page.context().browser().close();
  });
}

async function languages() {
  const page = await phone({ width: 360 });
  await step('every language fits a small phone', async () => {
    await page.locator('.app-shell').waitFor();
    const tabs = page.locator('.mobile-nav-item-main:visible');
    const tab = await tabs.evaluateAll(items => items.findIndex(item => item.getAttribute('aria-label') === 'Stash'));
    assert(tab >= 0);
    // This round is about layout, and a person may only read ten pages a minute: the shop's earlier answer again.
    await page.route('**/api/inventory/pages', route => route.fulfill({ contentType: 'application/json', body: ids.page }));
    for (const code of ['no', 'de', 'fr', 'es', 'hu', 'en']) {
      await api(page, 'PUT', '/api/auth/settings', { language: code });
      await page.reload();
      await tabs.first().waitFor();
      await tabs.nth(tab).click();
      const head = page.locator('.projects-head .project-button');
      await head.first().waitFor();
      await fits(page, `${code} stash`);
      await head.first().click();
      await state(page, 'none');
      await fits(page, `${code} scan`);
      if (code === 'de') await shot(page, 'phone-11-german');
      await page.keyboard.press('Escape');
      await head.last().click();
      const form = page.getByRole('dialog');
      await form.locator('input[type=url]').fill(SHOP);
      await form.locator('.page-link button').click();
      await form.locator('[data-page="found"]').waitFor();
      await form.locator('[data-page="found"] select').selectOption('1');
      await fits(page, `${code} form`);
      await page.keyboard.press('Escape');
    }
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  try {
    await setup();
    // languages() changes the language of the account, so it has to come last.
    const results = await Promise.allSettled([knownProduct(), newProduct(), leaving(), severalInView(), withoutCamera(), otherDevices()]);
    for (const [index, page] of browsers.flatMap(browser => browser.contexts()).flatMap(context => context.pages()).entries()) {
      if (results.some(item => item.status === 'rejected')) await page.screenshot({ path: path.join(output, `failure-${index}.png`) }).catch(() => undefined);
    }
    const failures = results.filter(item => item.status === 'rejected').map(item => item.reason.stack);
    if (!failures.length) await languages();
    assert.deepEqual([...failures, ...problems], []);
    console.log(JSON.stringify({ steps }));
  } finally {
    await Promise.all(browsers.map(browser => browser.close().catch(() => undefined)));
  }
})().catch(error => { console.error(error.stack); process.exit(1); });
