// The stash, project materials, shopping list and calculators in a real browser against the built container.
// Started by scripts/smoke_compose.py --suite stock, which owns the disposable server and recreates it between the phases.
//   node scripts/test-stock-browser.cjs <before|after> <base url> <pdf fixture> <output dir>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember } = require('./accounts.cjs');
const { readingMenu } = require('./reading.cjs');

const [phase, base, fixture, output] = process.argv.slice(2);
const owner = { username: 'stock-owner', password: 'disposable-smoke-password' };
const member = { username: 'stock-member', password: 'another-disposable-smoke-password' };
const factsFile = path.join(output, 'facts.json');
const steps = [];
const problems = [];

async function step(name, work) {
  const started = Date.now();
  try { await work(); } catch (error) { throw new Error(`${name}: ${error.message}`, { cause: error }); }
  steps.push({ name, ms: Date.now() - started });
}

// ── Helpers ────────────────────────────────────────────────────────────────

async function open(browser, who, { mobile = false } = {}) {
  const context = await browser.newContext({ viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 860 }, isMobile: mobile, hasTouch: mobile });
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  page.on('pageerror', error => problems.push(error.message));
  page.on('request', request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(base)) problems.push(`external request: ${request.url()}`); });
  await page.goto(base);
  if (who) {
    await page.locator('.login-page #username').fill(who.username);
    await page.locator('.login-page #password').fill(who.password);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
  }
  return page;
}
const shot = async (page, name) => { await page.waitForTimeout(350); await page.screenshot({ path: path.join(output, `stock-${name}.png`), animations: 'disabled' }); };
async function fits(page, label) {
  const wide = await page.evaluate(() => {
    const boxes = [document.documentElement, ...document.querySelectorAll('.project-dialog, .project-dialog-body, .stash-page, .workbench-side')];
    return boxes.filter(box => box.scrollWidth > box.clientWidth + 1).map(box => `${box.className || box.tagName} ${box.scrollWidth} > ${box.clientWidth}`);
  });
  assert.deepEqual(wide, [], `${label}: wider than the screen`);
}

async function send(page, method, url, data) {
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'knitting_csrf');
  return page.request.fetch(base + url, { method, data, headers: csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf.value) } : {} });
}
async function api(page, method, url, data) {
  const answer = await send(page, method, url, data);
  assert(answer.ok(), `${method} ${url}: ${answer.status()} ${await answer.text()}`);
  return answer.json();
}

const menu = (page, label) => ({click:async()=>{
  const previous=page.locator('.desktop-nav-item:visible',{hasText:label}).or(page.locator(`.mobile-nav-item-main[aria-label="${label}"]:visible`)).first();
  if(await previous.count()){await previous.click();return;}
  const section={Stash:'inventory',Projects:'projects'}[label];assert(section,`Unknown workshop section: ${label}`);
  const workshop=page.locator('.desktop-nav-item:visible:has(svg.lucide-folder-heart),.mobile-nav-item-main:visible:has(svg.lucide-folder-heart)').first();
  if(!await workshop.count())await page.locator('.mobile-nav-back:visible').first().click();
  await workshop.click();{const choice=page.locator('[data-workshop-select]');await choice.waitFor({state:'attached'});if(await choice.isVisible())await choice.selectOption(section);else await page.locator(`[data-workshop-section=${section}]`).click();}   // ST-135: a list on a phone
}});
const tab = (page, label) => page.locator('.stash-tabs button', { hasText: label });
const dialog = (page, title) => page.getByRole('dialog', { name: title, exact: true });
const button = (box, name) => box.getByRole('button', { name, exact: typeof name === 'string' });
const lotCard = (page, text) => page.locator('.lot-card[data-lot]', { hasText: text });

async function stash(page) {
  await menu(page, 'Stash').click();
  await tab(page, 'Stash').click();
  await page.locator('.stash-filters').waitFor();
}
async function project(page, name, mobile = false) {
  await menu(page, 'Projects').click();
  await page.locator('.projects-page .project-card', { hasText: name }).click();
  await page.locator('.workbench-title h1', { hasText: name }).waitFor();
  if (mobile) await page.locator('.workbench-tabs button', { hasText: 'Materials' }).click();
  await button(page.locator('.materials-panel'), 'Record use').last().waitFor();
}
/** Available, in the house and held, as the open detail shows them. */
async function levels(box, available, house, held) {
  await box.locator('[data-lot-levels]').filter({ hasText: new RegExp(`Available\\s*${available}\\s*In the house\\s*${house}\\s*Held for projects\\s*${held}$`) }).waitFor()
    .catch(async () => { throw new Error(`expected ${available} / ${house} / ${held}, shown: ${(await box.locator('[data-lot-levels]').innerText()).replace(/\s+/g, ' ')}`); });
}
const material = (page, text) => page.locator('.material[data-material]', { hasText: text });
async function materialShows(page, text, held, used) {
  await material(page, text).filter({ hasText: new RegExp(`Held\\s*${held}\\s*Used\\s*${used}\\s*Available`) }).waitFor()
    .catch(async () => { throw new Error(`expected held ${held}, used ${used}, shown: ${(await material(page, text).allInnerTexts()).join('|').replace(/\s+/g, ' ')}`); });
}
/** The server's own numbers of one lot, whatever the screen says. */
async function books(page, id, onHand, reserved) {
  const lot = await api(page, 'GET', `/api/inventory/${id}`);
  assert.deepEqual([lot.on_hand, lot.reserved, Number(lot.available)], [onHand, reserved, Number(onHand) - Number(reserved)]);
}

// ── Before the container is recreated ──────────────────────────────────────

async function before(browser) {
  const page = await open(browser);
  const ids = {};

  await step('setup: one pattern, two projects, two people', async () => {
    await setUp(page, owner);
    await page.locator('.login-btn').click();
    await page.locator('.app-shell').waitFor();
    const csrf = decodeURIComponent((await page.context().cookies()).find(cookie => cookie.name === 'knitting_csrf').value);
    const made = await page.request.post(`${base}/api/recipes`, { headers: { 'X-CSRF-Token': csrf }, multipart: {
      title: 'Stock square', files: { name: 'square.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(fixture) } } });
    assert.equal(made.status(), 200, await made.text());
    const recipe = (await made.json()).id;
    for (const name of ['Blue blanket', 'Green blanket']) {
      ids[name] = (await api(page, 'POST', '/api/projects', { recipe_id: recipe, name, status: 'active', creation_key: `creation-${name.split(' ')[0]}` })).id;
    }
    await addMember(page, base, member);
  });

  await step('add two dye lots of one yarn, and a hook', async () => {
    await stash(page);
    await button(page, 'Add to stash').click();
    let form = dialog(page, 'Add to stash');
    await form.getByLabel('Item name').fill('Sea Cotton');
    await form.getByLabel(/^How much is there now/).fill('5');
    await form.getByLabel('Brand').fill('Harbour');
    await form.getByLabel('Colour', { exact: true }).fill('Blue');
    await form.getByLabel('Dye lot', { exact: true }).fill('A17');
    await form.getByLabel('Yarn weight').selectOption('3');
    await form.getByLabel('Grams per skein').fill('50');
    await form.getByLabel('Metres per skein').fill('125');
    await form.getByLabel('Price per skein').fill('4,50');
    await form.getByLabel('Currency').selectOption('EUR');
    await form.getByLabel('Place', { exact: true }).fill('Blue box');
    await fits(page, 'add form');
    await shot(page, 'desktop-01-add');
    await button(form, 'Save changes').click();
    await levels(dialog(page, 'Sea Cotton'), '5 skeins', '5 skeins', '0 skeins');
    ids.lot = await page.locator('.lot-card[data-lot]').first().getAttribute('data-lot');
    await button(dialog(page, 'Sea Cotton').locator('footer'), 'Close').click();

    await button(page, 'Add to stash').click();
    form = dialog(page, 'Add to stash');
    await form.getByLabel('Item name').fill('Sea Cotton');
    await form.getByLabel(/^How much is there now/).fill('2.5');
    await form.getByLabel('Colour', { exact: true }).fill('Blue');
    await form.getByLabel('Dye lot', { exact: true }).fill('B02');
    await form.getByLabel('Yarn weight').selectOption('3');
    await button(form, 'Save changes').click();
    await levels(dialog(page, 'Sea Cotton'), '2.5 skeins', '2.5 skeins', '0 skeins');
    await button(dialog(page, 'Sea Cotton').locator('footer'), 'Close').click();

    await button(page, 'Add to stash').click();
    form = dialog(page, 'Add to stash');
    await button(form, 'Hooks and tools').click();
    await form.getByLabel('Item name').fill('Bamboo hook');
    await form.getByLabel(/^Category/).selectOption('hook');
    await form.getByLabel('Hook size in mm').fill('4');
    await form.getByLabel(/^How much is there now/).fill('1');
    await button(form, 'Save changes').click();
    await levels(dialog(page, 'Bamboo hook'), '1 pc', '1 pc', '0 pcs');
    ids.hook = await lotCard(page, 'Bamboo hook').getAttribute('data-lot');
    await button(dialog(page, 'Bamboo hook').locator('footer'), 'Close').click();
    await lotCard(page, 'Bamboo hook').waitFor();
    assert.equal(await lotCard(page, 'Sea Cotton').count(), 2, 'dye lots stay apart');
    await fits(page, 'stash');
    await shot(page, 'desktop-02-stash');
  });

  await step('search and filters', async () => {
    const search = page.locator('.stash-filters input');
    await search.fill('b02');
    await page.waitForFunction(() => document.querySelectorAll('.lot-card[data-lot]').length === 1);
    assert((await lotCard(page, 'Sea Cotton').innerText()).includes('B02'));
    await search.fill('');
    await button(page.locator('.stash-page > .projects-filter'), 'Hooks and tools').click();
    await page.locator('.stash-filters select').last().selectOption('hook');
    await page.waitForFunction(() => document.querySelectorAll('.lot-card[data-lot]').length === 1);
    await lotCard(page, 'Bamboo hook').waitFor();
    await button(page.locator('.stash-page > .projects-filter'), 'All').click();
    await page.waitForFunction(() => document.querySelectorAll('.lot-card[data-lot]').length === 3);
  });

  const hold = async (name, choice, quantity) => {
    await project(page, name);
    await button(page.locator('.materials-panel'), 'Hold material').click();
    const form = dialog(page, 'Hold material');
    const value = await form.locator('option', { hasText: choice }).getAttribute('value');
    await form.getByLabel('From the stash').selectOption(value);
    await form.getByLabel(/^Held for this project/).fill(quantity);
    await button(form, 'Save changes').click();
  };

  await step('a new yarn label with skeins is counted once, also when the answer is lost', async () => {
    const barcode='012345678905';
    const submitted=await api(page,'POST','/api/catalog/submissions',{op_id:'stock-catalog-photo',kind:'new',barcode,barcode_type:'upca',
      fields:{kind:'yarn',name:'Catalog moss yarn',brand:'Invented mill',fibre:'wool',package_weight_g:'100',package_length_m:'200',image_url:'https://images.example.test/moss.png'},confirm:true});
    const review=await api(page,'GET',`/api/admin/catalog/submissions/${submitted.submission.id}`);
    await api(page,'POST',`/api/admin/catalog/submissions/${review.id}/decision`,{op_id:'stock-catalog-approve',version:review.version,round:review.round,expect_revision:0,action:'approve',feedback:''});
    const csrf=decodeURIComponent((await page.context().cookies()).find(cookie=>cookie.name==='knitting_csrf').value);
    const upload=await page.request.post(base+'/api/inventory/pictures',{headers:{'X-CSRF-Token':csrf},multipart:{file:{name:'invented.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAwAAAAMCAIAAADZF8uwAAAAFklEQVR4nGNkaGhgIASYCKoYVTQAigDQGwEYPEgi1AAAAABJRU5ErkJggg==','base64')}}});
    assert(upload.ok(),await upload.text());const photo=(await upload.json()).picture;
    // Transport/content checks are backend scenarios. This checks private photo prefill in the actual menu flow.
    await page.route('**/api/catalog/entries/*/picture',route=>route.fulfill({json:{picture:photo}}));
    await page.locator('.desktop-add-btn').click();
    await page.locator('.add-menu').getByRole('button',{name:/Add yarn\/thread/}).click();
    const form = page.locator('.yum-modal');
    await form.locator('.yum-field', { hasText: 'Yarn name' }).locator('input').fill('Moss Wool');
    await form.locator('input[type=number]').last().fill('3');
    await form.locator('[data-lot-barcode] input').fill(barcode);
    await form.locator('[data-lookup-barcode]').click();
    await page.locator('[data-use-reference]').click();
    await form.locator('.yum-image-preview').waitFor();
    assert.equal(await form.locator('.yum-field',{hasText:'Yarn name'}).locator('input').inputValue(),'Moss Wool');
    assert.equal(await form.locator('input[type=number]').last().inputValue(),'3');
    let lost = 0;
    await page.route('**/api/inventory', async route => {
      if (route.request().method() !== 'POST') { await route.continue(); return; }
      const answer = await route.fetch();
      lost += 1;
      if (lost === 1) await route.abort('connectionreset'); else await route.fulfill({ response: answer });
    });
    await form.locator('.yum-btn-save').click();
    await form.locator('.yum-error').waitFor();
    await form.locator('.yum-btn-save').click();
    await form.waitFor({ state: 'detached' });
    await page.unroute('**/api/inventory');
    const yarns = (await api(page, 'GET', '/api/yarns')).filter(yarn => yarn.name === 'Moss Wool');
    const lots = (await api(page, 'GET', '/api/inventory')).filter(lot => lot.name === 'Moss Wool');
    assert.deepEqual([lost, yarns.length, lots.map(lot => lot.on_hand)], [2, 1, ['3']]);
    assert.equal(lots[0].barcode,barcode);assert.equal(lots[0].picture,photo);assert.equal(lots[0].brand,'Invented mill');
    await page.unroute('**/api/catalog/entries/*/picture');
    ids.label = yarns[0].id;
    // The label is used by the stash, so it cannot be deleted, and the person is told why.
    await stash(page);
    assert.equal((await send(page, 'DELETE', `/api/yarns/${ids.label}`)).status(), 409);
  });

  await step('two projects hold different amounts', async () => {
    await hold('Blue blanket', 'A17', '2');
    await materialShows(page, 'A17', '2 skeins', '0 skeins');
    await hold('Green blanket', 'A17', '1.5');
    await materialShows(page, 'A17', '1.5 skeins', '0 skeins');
    await hold('Green blanket', 'Bamboo', '1');
    await material(page, 'Bamboo hook').waitFor();
    await shot(page, 'desktop-03-materials');
    await fits(page, 'materials');
    await books(page, ids.lot, '5', '3.5');
    await stash(page);
    await lotCard(page, 'A17').filter({ hasText: '1.5 skeins available' }).waitFor();
    await lotCard(page, 'A17').click();
    await levels(dialog(page, 'Sea Cotton'), '1.5 skeins', '5 skeins', '3.5 skeins');
    await button(dialog(page, 'Sea Cotton').locator('footer'), 'Close').click();
  });

  await step('more than is available is refused', async () => {
    await project(page, 'Blue blanket');
    await button(material(page, 'A17'), 'Change hold').click();
    const form = dialog(page, 'Hold material');
    await form.getByLabel(/^Held for this project/).fill('3.501');
    await button(form, 'Save changes').click();
    await form.locator('.project-error', { hasText: 'not that much available' }).waitFor();
    await button(form, 'Cancel').click();
    await button(page.getByRole('alertdialog'), 'Discard').click();   // the refused amount is still typed in
    await books(page, ids.lot, '5', '3.5');
  });

  await step('use, release the rest, and use beyond the hold only after a yes', async () => {
    await button(material(page, 'A17'), 'Record use').click();
    let form = dialog(page, 'Record use');
    await form.getByLabel(/^Used just now/).fill('1');
    await button(form, 'Save changes').click();
    await materialShows(page, 'A17', '1 skein', '1 skein');
    await button(material(page, 'A17'), 'Release').click();
    await materialShows(page, 'A17', '0 skeins', '1 skein');
    await books(page, ids.lot, '4', '1.5');
    await project(page, 'Green blanket');
    await button(material(page, 'A17'), 'Record use').click();
    form = dialog(page, 'Record use');
    await form.getByLabel(/^Used just now/).fill('2');
    await button(form, 'Save changes').click();
    await form.locator('.project-question', { hasText: '0.5 skeins' }).waitFor();
    await shot(page, 'desktop-04-beyond');
    await books(page, ids.lot, '4', '1.5');
    await button(form, 'Yes, use it').click();
    await materialShows(page, 'A17', '0 skeins', '2 skeins');
    await button(material(page, 'A17'), 'Give back').click();
    form = dialog(page, 'Give back');
    await form.getByLabel(/^Left over/).fill('0.25');
    await button(form, 'Save changes').click();
    await materialShows(page, 'A17', '0 skeins', '1.75 skeins');
    await books(page, ids.lot, '2.25', '0');
  });

  await step('a purchase whose answer is lost counts once', async () => {
    await stash(page);
    await lotCard(page, 'A17').click();
    await button(dialog(page, 'Sea Cotton'), 'Bought more').click();
    const form = dialog(page, 'Bought more');
    await form.getByLabel(/^Quantity/).fill('1');
    const sent = [];
    await page.route('**/purchases', async route => {
      sent.push(route.request().postDataJSON().operation_id);
      const answer = await route.fetch();
      if (sent.length === 1) await route.abort('connectionreset'); else await route.fulfill({ response: answer });
    });
    await button(form, 'Save changes').click();
    await form.locator('.project-error', { hasText: 'it will count only once' }).waitFor();
    assert(await form.getByLabel(/^Quantity/).isDisabled(), 'the same change is sent again, not another one');
    await shot(page, 'desktop-05-lost-answer');
    await button(form, 'Try now').click();
    await levels(dialog(page, 'Sea Cotton'), '3.25 skeins', '3.25 skeins', '0 skeins');
    await page.unroute('**/purchases');
    assert.equal(sent.length, 2);
    assert.equal(sent[0], sent[1]);
    const log = await api(page, 'GET', `/api/inventory/${ids.lot}/log`);
    assert.equal(log.filter(entry => entry.kind === 'purchase').length, 1);
  });

  await step('a correction, undone; both stay in the history', async () => {
    const detail = dialog(page, 'Sea Cotton');
    await button(detail, 'Correct the count').click();
    const form = dialog(page, 'Correct the count');
    await form.getByLabel(/^Quantity/).fill('0.75');
    await form.getByLabel('Reason').fill('Counted again');
    await button(form, 'Save changes').click();
    await levels(detail, '2.5 skeins', '2.5 skeins', '0 skeins');
    await button(detail.locator('.lot-entry', { hasText: 'Counted again' }), 'Undo').click();
    await button(dialog(page, 'Undo').locator('footer'), 'Undo').click();
    await levels(detail, '3.25 skeins', '3.25 skeins', '0 skeins');
    assert.deepEqual((await detail.locator('.lot-entry').evaluateAll(items => items.map(item => item.dataset.kind))).sort(),
      ['adjustment', 'consumption', 'consumption', 'opening', 'purchase', 'return', 'reversal']);
  });

  await step('history, facts and similar yarn', async () => {
    const detail = dialog(page, 'Sea Cotton');
    await detail.locator('.lot-matches li', { hasText: 'B02' }).waitFor();
    await shot(page, 'desktop-06-detail');
    await detail.locator('.project-dialog-body').evaluate(box => box.scrollTo(0, 420));
    await shot(page, 'desktop-07-history');
    await fits(page, 'detail');
    await button(detail.locator('footer'), 'Close').click();
  });

  await step('a need shows what is missing and goes on the shopping list', async () => {
    await project(page, 'Blue blanket');
    await button(page.locator('.materials-panel'), 'Add a need').click();
    const form = dialog(page, 'Needed material');
    await form.getByLabel('For what').fill('Main colour');
    await form.getByLabel(/^Quantity/).fill('500');
    const value = await form.locator('option', { hasText: 'A17' }).getAttribute('value');
    await form.getByLabel(/^Compare with/).selectOption(value);
    await button(form, 'Save changes').click();
    // 500 g = 10 skeins of 50 g; 1 is used and 3.25 are here, so 5.75 are missing: buy 6.
    await page.locator('[data-need]', { hasText: '287.5 g short' }).waitFor();
    await button(page.locator('[data-need]'), 'Put 6 skeins on the shopping list').click();
    await page.locator('.materials-panel .project-note', { hasText: 'on the shopping list' }).waitFor();
    await page.locator('[data-need]').scrollIntoViewIfNeeded();
    await shot(page, 'desktop-08-need');
  });

  await step('ticking and the CSV change nothing; receiving does, once', async () => {
    await menu(page, 'Stash').click();
    await tab(page, 'Shopping list').click();
    const entry = page.locator('.shopping-entry', { hasText: 'Main colour' });
    await entry.getByRole('checkbox').click();
    await page.locator('.shopping-entry--checked').waitFor();
    for (const url of ['/api/inventory/export.csv', '/api/shopping/export.csv', `/api/projects/${ids['Blue blanket']}/materials.csv`]) {
      const answer = await page.request.get(base + url);
      assert.equal(answer.status(), 200, url);
      assert.match(answer.headers()['content-type'], /text\/csv/);
    }
    await books(page, ids.lot, '3.25', '0');
    await shot(page, 'desktop-09-shopping');
    await button(entry, 'Received').click();
    const form = dialog(page, 'Received');
    assert.equal(await form.getByLabel(/^How much arrived/).inputValue(), '6');
    await shot(page, 'desktop-10-receive');
    await button(form, 'Add to the stash').click();
    await entry.locator('.project-badge', { hasText: '6 skeins in the stash' }).waitFor();
    await books(page, ids.lot, '9.25', '0');
    await button(page, 'Add an entry').click();
    const other = dialog(page, 'Add an entry');
    await other.getByLabel('What to buy').fill('Stitch markers');
    await other.getByLabel('How sure is this?').selectOption('unknown');
    await button(other, 'Save changes').click();
    await page.locator('.shopping-entry', { hasText: 'Stitch markers' }).waitFor();
    await fits(page, 'shopping');
  });

  await step('without a connection nothing can be changed', async () => {
    await stash(page);
    await page.context().setOffline(true);
    await page.waitForFunction(() => [...document.querySelectorAll('.projects-head button')].every(item => item.disabled)
      || document.querySelector('.needs-connection'));
    await shot(page, 'desktop-11-offline');
    await menu(page, 'Projects').click();
    await page.context().setOffline(false);
  });

  await step('ending a project says what it frees', async () => {
    await project(page, 'Green blanket');
    await page.locator('.workbench-status').selectOption('completed');
    const question = page.getByRole('alertdialog');
    assert.match(await question.innerText(), /Bamboo hook.*1 pc/);
    await question.getByRole('button', { name: 'Continue', exact: true }).click();
    await page.locator('.materials-panel .project-note', { hasText: 'has ended' }).waitFor();
    await books(page, ids.hook, '1', '0');
  });

  await step('statistics keep units apart, and the pattern page explains finishing', async () => {
    await menu(page, 'Statistics').click();
    await page.locator('.stats-tile-grid', { hasText: '14.75 skeins · 1 pc' }).waitFor();
    await page.locator('.stats-panel', { hasText: 'Hooks, tools and supplies' }).filter({ hasText: /Hooks & needles\s*1/ }).waitFor();
    await shot(page, 'desktop-17-statistics');
    await project(page, 'Blue blanket');
    await button(page, 'Open pattern page').click();
    // d6129fa: the pattern opens in the clean reader, where Pattern info (which holds the project's details) starts closed;
    // it is opened from the reader's own menu (reading.cjs).
    await readingMenu(page, '[data-read-info]');
    await page.locator('.ps-finish-hint:visible', { hasText: 'releases material' }).waitFor();
    await page.locator('.ps-finish-hint:visible').scrollIntoViewIfNeeded();
    await shot(page, 'desktop-18-pattern-page');
  });

  await step('calculators', async () => {
    await menu(page, 'Stash').click();
    await tab(page, 'Calculators').click();
    await page.getByLabel('Stitches in the swatch').fill('18');
    await page.getByLabel('Rows in the swatch').fill('20');
    await page.getByLabel('Width you want').fill('50');
    await page.getByLabel('Height you want').fill('40');
    await page.locator('[data-answer="stitches"]', { hasText: '90 stitches' }).waitFor();
    await page.locator('[data-answer="rows"]', { hasText: '80 rows' }).waitFor();
    await shot(page, 'desktop-12-calculator');
    await fits(page, 'calculator');
    await button(page, 'Increase or decrease').click();
    await page.getByLabel('Stitches now').fill('18');
    await page.getByLabel('Stitches needed').fill('24');
    await page.locator('[data-answer="shaping"]').waitFor();
    const text = await page.locator('.calc-result').innerText();
    assert(text.includes('Uses 18 stitches and makes 24.'), text);
    await shot(page, 'desktop-13-shaping');
    await button(page, 'Hook sizes').click();
    await page.locator('.hook-table tbody tr').nth(5).waitFor();
    await shot(page, 'desktop-14-hooks');
    await books(page, ids.lot, '9.25', '0');
  });

  fs.writeFileSync(factsFile, JSON.stringify({ ids, books: await snapshot(page, ids) }));
}

/** Everything the server knows about the stock, to compare before and after. */
const snapshot = async (page, ids) => ({
  lots: await api(page, 'GET', '/api/inventory'), log: await api(page, 'GET', `/api/inventory/${ids.lot}/log`), shopping: await api(page, 'GET', '/api/shopping'),
  blue: await api(page, 'GET', `/api/projects/${ids['Blue blanket']}/materials`), green: await api(page, 'GET', `/api/projects/${ids['Green blanket']}/materials`),
});

// ── After it was recreated from the image ──────────────────────────────────

async function after(browser) {
  const { ids, books: expected } = JSON.parse(fs.readFileSync(factsFile, 'utf8'));
  const page = await open(browser, owner, { mobile: true });
  let other;

  await step('everything survived the new container', async () => {
    assert.deepEqual(await snapshot(page, ids), expected);
  });

  await step('phone: stash, details and history', async () => {
    await stash(page);
    await lotCard(page, 'A17').filter({ hasText: '9.25 skeins available' }).waitFor();
    await fits(page, 'phone stash');
    await shot(page, 'phone-01-stash');
    await button(page, 'Add to stash').click();
    await fits(page, 'phone add form');
    await shot(page, 'phone-02-add');
    await button(dialog(page, 'Add to stash'), 'Cancel').click();
    await lotCard(page, 'A17').click();
    const detail = dialog(page, 'Sea Cotton');
    await levels(detail, '9.25 skeins', '9.25 skeins', '0 skeins');
    await fits(page, 'phone detail');
    await shot(page, 'phone-03-detail');
    await detail.locator('.lot-log').scrollIntoViewIfNeeded();
    await shot(page, 'phone-04-history');
    await button(detail.locator('footer'), 'Close').click();
  });

  await step('phone: materials, hold and release', async () => {
    await project(page, 'Blue blanket', true);
    await fits(page, 'phone materials');
    await shot(page, 'phone-05-materials');
    await button(material(page, 'A17'), 'Change hold').click();
    const form = dialog(page, 'Hold material');
    await form.getByLabel(/^Held for this project/).fill('4');
    await shot(page, 'phone-06-hold');
    await button(form, 'Save changes').click();
    await materialShows(page, 'A17', '4 skeins', '1 skein');
    await books(page, ids.lot, '9.25', '4');
  });

  await step('phone: shopping list and calculators', async () => {
    await menu(page, 'Stash').click();
    await tab(page, 'Shopping list').click();
    await page.locator('.shopping-entry', { hasText: 'Stitch markers' }).waitFor();
    await fits(page, 'phone shopping');
    await shot(page, 'phone-07-shopping');
    await tab(page, 'Calculators').click();
    for (const name of ['Size and gauge', 'Another gauge', 'Increase or decrease', 'Yarn needed', 'Hook sizes']) {
      await button(page, name).click();
      await fits(page, `phone ${name}`);
    }
    await shot(page, 'phone-08-hooks');
    await button(page, 'Yarn needed').click();
    await page.getByLabel('Yarn in the swatch').fill('6');
    await page.getByLabel('Width you want').fill('100');
    await page.getByLabel('Height you want').fill('120');
    // 12 000 cm² × 6 g ÷ 100 cm² = 720 g, and 10 % more: 792 g.
    await page.locator('[data-answer="yarn"]', { hasText: '792 grams' }).waitFor();
    await page.locator('.calc-result').scrollIntoViewIfNeeded();
    await shot(page, 'phone-09-yarn');
  });

  await step('somebody else has a stash of their own, and learns nothing of this one', async () => {
    other = await open(browser, member);
    await stash(other);
    await shot(other, 'desktop-15-other-person');
    assert.equal(await other.locator('.lot-card[data-lot]').count(), 0);
    const seen = [];
    for (const url of ['/api/inventory', '/api/shopping', '/api/shopping/export.csv', '/api/inventory/export.csv', '/api/stats', '/api/projects', '/api/yarns']) {
      const answer = await other.request.get(base + url);
      assert.equal(answer.status(), 200, url);
      seen.push(await answer.text());
    }
    const all = seen.join('\n');
    for (const secret of ['Sea Cotton', 'A17', ids.lot, 'Blue blanket', 'Green blanket', ids['Blue blanket'], ids['Green blanket']]) assert(!all.includes(secret), `${secret} is private`);
    for (const url of ['', '/log', '/matches']) assert.equal((await other.request.get(`${base}/api/inventory/${ids.lot}${url}`)).status(), 404, url);
    const mine = `/api/projects/${ids['Blue blanket']}`;
    // Each request is valid in itself, so that only the owner check can refuse it.
    const id = { operation_id: 'intruder-operation-1' };
    const need = { name: 'Taken', quantity: '1', unit: 'g', basis: 'measured', item_id: null, note: '' };
    for (const [method, url, body] of [['GET', '/materials'], ['GET', '/materials.csv'],
      ['PUT', `/materials/${ids.lot}`, { ...id, quantity: '1', expected: '4' }], ['POST', `/materials/${ids.lot}/use`, { ...id, quantity: '1', beyond_reservation: '1', note: '' }],
      ['POST', `/materials/${ids.lot}/return`, { ...id, quantity: '1', note: '' }], ['POST', '/needs', { ...id, ...need }],
      ['PUT', `/needs/${expected.blue.needs[0].id}`, { ...need, version: 1 }], ['DELETE', `/needs/${expected.blue.needs[0].id}`]]) {
      assert.equal((await send(other, method, mine + url, body)).status(), 404, `${method} ${url}`);
    }
    await books(page, ids.lot, '9.25', '4');
  });

  await step('nothing without signing in', async () => {
    const stranger = await browser.newContext();
    for (const url of ['/api/inventory', '/api/inventory/export.csv', `/api/inventory/${ids.lot}/log`, '/api/shopping', '/api/shopping/export.csv',
      `/api/projects/${ids['Blue blanket']}/materials`, `/api/projects/${ids['Blue blanket']}/materials.csv`]) {
      assert.equal((await stranger.request.get(base + url)).status(), 401, url);
    }
    await stranger.close();
  });

  await step('dark theme', async () => {
    await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
    await stash(page);
    await shot(page, 'phone-10-dark');
    await other.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
    await shot(other, 'desktop-16-dark');
  });
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    await (phase === 'before' ? before : after)(browser);
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    for (const [index, context] of browser.contexts().entries()) {
      for (const page of context.pages()) await page.screenshot({ path: path.join(output, `failure-${phase}-${index}.png`) }).catch(() => undefined);
    }
    throw error;
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
