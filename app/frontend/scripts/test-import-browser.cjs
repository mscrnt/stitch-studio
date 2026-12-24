// Joined native import, in the existing disposable smoke runner. Invented English instructions only.
// The UI case catches enrollment/approval/result/project wiring; account switching catches late client responses.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const {execFileSync}=require('node:child_process');
const path = require('node:path');
const { chromium } = require('playwright');
const { setUp, addMember, token } = require('./accounts.cjs');
const { startProxy, database: query } = require('./proxy.cjs');
const { editPattern } = require('./reading.cjs');
const { openPlace, place } = require('./places.cjs');   // ST-159: patterns in My Library, projects in My Studio
const [phase, target, , output, container] = process.argv.slice(2);
const owner = { username: 'import-owner', password: 'disposable-owner-password' };
const ana = { username: 'ana', password: 'disposable-ana-password' };
const ben = { username: 'ben', password: 'disposable-ben-password' };
const factsFile = path.join(output, 'facts.json');
const facts = phase === 'earlier' ? {} : JSON.parse(fs.readFileSync(factsFile, 'utf8'));
const proxy = startProxy(target), steps = [], pages = [], errors = [];
const words = fs.readFileSync(path.join(__dirname, '../../backend/tests/native_fixtures.py'), 'utf8').match(/^ROUNDS = """([\s\S]*?)"""/m)[1]
  + '\n5th round: dc(tr) in each st around (24 sts).\n6th round: 3 dc(tr) in next ch-2 space.\n7th round: [2 dc(tr),\nch 2, 3 dc(tr)]\nin each 2chsp around.\n\n## Rib study\nChain 9.\nRow 1: 1 sc(dc) in second ch from hook and in each ch to end (8 sts).\nRow 2: Sc(dc) blo to end (8 sts).\n';
const id = () => crypto.randomUUID();
const database = (sql, ...args) => query(container, sql, ...args);
let base;
async function step(name, work) {
  console.error(`step: ${name}`);
  const started = Date.now(); let timer;
  try { await Promise.race([work(), new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('step exceeded two minutes')), 120_000); })]); }
  finally { clearTimeout(timer); }
  steps.push({ name, ms: Date.now() - started });
}
async function poll(work) {
  for (let end = Date.now() + 60_000; Date.now() < end;) {
    const value = await work(); if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  assert.fail('condition did not become true');
}
async function signIn(page, who) {
  await page.locator('.login-page #username').fill(who.username);
  await page.locator('.login-page #password').fill(who.password);
  await page.locator('.login-btn').click();
  await page.locator('.app-shell').waitFor();
}
async function open(browser, who) {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 860 }, reducedMotion: 'reduce' })).newPage();
  page.setDefaultTimeout(15_000); pages.push(page);
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base); if (who) await signIn(page, who);
  return page;
}
async function api(page, method, url, data) {
  const response = await page.request.fetch(target + url, { method, headers: await token(page.context()), ...(data === undefined ? {} : { data }) });
  assert(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`);
  return response.json();
}
async function pattern(page, recipe) {
  const me = (await api(page, 'GET', '/api/auth/me')).id;
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [`knitting_app_resume_v1_${me}`,
    JSON.stringify({ activeView: 'recipes', recipeId: recipe, initialViewMode: 'original', unsent: true, updatedAt: Date.now() })]);
  await page.reload(); await page.locator('.viewer').waitFor();
}
/** Edit, then Organise steps: a draft waiting there opens in its guided review (29026f0; NativeImport.tsx review()). */
async function organise(page) {
  await editPattern(page);
  // Beside Edit on a wide screen; on a phone, in the pattern's Actions panel (as the phone step below).
  const wide = page.locator('.viewer-actions [data-native-convert]');
  if (await wide.isVisible()) await wide.click();
  else { await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click(); await page.locator('.mobile-panel--actions.mobile-panel--open [data-native-convert]').click(); }
  const review = page.locator('.project-dialog[role=dialog]:not([inert])').last();
  await review.locator('[data-guided-import]').waitFor({ timeout: 60_000 });
  return review;
}
/** The detailed review of a draft is the guided review's Advanced tools, behind its More options (ST-173). */
async function advancedTools(page, review) {
  const options = review.locator('.import-guide-options');
  if (await options.getAttribute('open') === null) await options.locator('summary').click();
  await review.locator('[data-native-mode=guided]').click();
  const dialog = page.locator('.project-dialog[role=dialog]:not([inert])').last();
  await dialog.locator('[data-native-mode=advanced]').waitFor();
  return dialog;
}
async function earlier(browser) {
  await step('a previous-version private pattern and project', async () => {
    const admin = await open(browser); await setUp(admin, owner); await admin.locator('.login-btn').click(); await admin.locator('.app-shell').waitFor();
    for (const who of [ana, ben]) await addMember(admin, target, who);
    const page = await open(browser, ana);
    const staged = await api(page, 'POST', '/api/import/text', { title: 'Earlier private pattern', text: 'Cast on 4 sts.\nRow 1: k4 (4 sts).', format: 'plain' });
    facts.old = (await api(page, 'POST', `/api/import/confirm/${staged.recipe_id}`, { title: 'Earlier private pattern' })).recipe_id;
    facts.oldProject = (await api(page, 'POST', '/api/projects', { recipe_id: facts.old, creation_key: id() })).id;
    const source = (await api(page, 'GET', `/api/recipes/${facts.old}/extraction-sources`)).revisions[0];
    const extraction = await api(page, 'POST', `/api/recipes/${facts.old}/extractions`, { operation_id: id(), revision_id: source.id, asset_id: source.files.find(file => file.kind === 'text').asset_id });
    await poll(async () => (await api(page, 'GET', `/api/extractions/${extraction.id}`)).status === 'complete');
    // No profile: this approval must remain classic after the newer parser is deployed.
    const draft = await api(page, 'POST', `/api/recipes/${facts.old}/native-drafts`, { operation_id: id(), extraction_id: extraction.id, craft: 'knitting', language: 'en', terminology: 'us' });
    await poll(async () => (await api(page, 'GET', `/api/native-drafts/${draft.id}`)).status === 'open');
    const read = await api(page, 'GET', `/api/native-drafts/${draft.id}/document`);
    assert.equal(read.document.review.profile, undefined);
    const approved = await api(page, 'POST', `/api/native-drafts/${draft.id}/approve`, { operation_id: id(), version: read.draft.version,
      document_sha256: read.document_sha256, source_revision_id: read.draft.revision_id, manifest_sha256: read.draft.manifest_sha256, source_reviewed: true });
    facts.classicRevision = approved.revision.id; facts.classicSha = read.document_sha256;
  });
}
async function before(browser) {
  const page = await open(browser, ana);
  await step('modern paste import automatically makes a draft and keeps approval explicit', async () => {
    // The patterns live in the Workshop now (0.2.0 navigation), so this goes there by its place.
    await place(page, 'recipes');   // ST-159: My Library
    await page.getByRole('button', { name: /^Add pattern$/i }).first().click();
    const wizard = page.locator('.iw-modal');
    await wizard.getByRole('button', { name: 'Paste text', exact: true }).click();
    await wizard.getByLabel('Pattern name').fill('Native Pebble');
    await wizard.getByLabel('Pattern text').fill(words);
    await wizard.getByRole('button', { name: 'Look at it first', exact: true }).click();
    await page.locator('#iw-title').waitFor();
    const confirmed = page.waitForResponse(response => response.url().includes('/api/import/confirm/') && response.request().method() === 'POST');
    await wizard.getByRole('button', { name: /Save and open/ }).click();
    const answer = await confirmed; assert.equal(answer.status(), 200); facts.recipe = (await answer.json()).recipe_id;
    assert.equal(answer.request().postDataJSON().native_import, true);
    await page.locator('.viewer').waitFor();
    assert.equal(await wizard.count(),0,'a saved single import opens directly');
    // 29026f0/d6129fa: it opens on its original in the clean reader, and a draft waiting there is never opened by itself.
    const waiting = await poll(async () => { const { run } = await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`); return run?.state === 'review' && run; });
    assert.equal(await page.locator('[data-native-import]').count(), 0, 'reading does not open the waiting draft');
    // Edit, then Organise steps, takes up that same waiting draft: the same run and version, nothing replaced or approved.
    const review = await organise(page);
    const resumed = (await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run;
    assert.deepEqual([resumed.id, resumed.version, resumed.revision_id, resumed.draft_id, resumed.state],
      [waiting.id, waiting.version, waiting.revision_id, waiting.draft_id, 'review'], 'the same waiting draft');
    assert.equal(await page.locator('.viewer-content .text-version-panel, .viewer-content .pdf-viewer').count(), 0);
    assert.equal(database('SELECT COUNT(*) FROM pattern_revision_native WHERE revision_id IN (SELECT id FROM pattern_revisions WHERE recipe_id=?)', facts.recipe)[0][0], 0);
    facts.run = (await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run;
    const native = await api(page, 'GET', `/api/native-drafts/${facts.run.draft_id}/document`);
    assert.equal(native.document.review.profile, 'community-en/12');
    assert.equal(native.document.source.extractor_version, '1.5');
    const fifth = native.document.sections.flatMap(section => section.items).find(item => item.type === 'row' && item.from === 5);
    assert.equal(fifth.clauses[0].stitch, 'dc'); assert.deepEqual(fifth.computed, [24]);
    const sixth = native.document.sections.flatMap(section => section.items).find(item => item.type === 'row' && item.from === 6);
    assert.deepEqual(sixth.clauses[0].target, {kind:'space', where:'next', chains:2});
    assert.deepEqual(sixth.computed, [null]);
    const seventh=native.document.sections.flatMap(section=>section.items).find(item=>item.type==='row'&&item.from===7);
    assert.equal(seventh.clauses[0].type,'repeat');assert.equal(seventh.clauses[0].count,null);
    assert.deepEqual(seventh.clauses[0].body.map(c=>c.name),['dc(tr)','ch','dc(tr)']);
    assert.deepEqual(seventh.computed,[null]);
    const dialog = await advancedTools(page, review);   // the outline and approval are in its Advanced tools
    await dialog.locator('.native-outline').waitFor();
    await dialog.getByRole('button', { name: 'Use this pattern…', exact: true }).click();
    await dialog.getByRole('button', { name: 'Save this version', exact: true }).click();
    await page.locator('[data-native-result] .native-step').waitFor();
    facts.used = (await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run;
    assert.equal(facts.used.state, 'approved');
    const reader = page.locator('[data-native-result] [data-native-reader]');
    await reader.locator('details:has(.native-reader-outline) > summary').click();
    await reader.locator('.native-reader-outline li[data-type=row] button').nth(5).click();
    assert.match(await reader.locator('.native-step').innerText(), /3 dc\(tr\) in next ch-2 space/);
    assert.match(await reader.locator('[data-native-counts]').innerText(), /counted \?/);
    await reader.locator('[data-native-notes] [data-code=count_unknown]').waitFor();
    await reader.locator('.native-reader-outline li[data-type=row] button').nth(6).click();
    assert.match(await reader.locator('.native-step').innerText(),/in each 2chsp around/);
    await reader.locator('[data-native-enter]').click();
    assert(await reader.locator('.native-step').innerText().then(text=>text.includes('2 dc(tr) in next ch-2 space')&&text.includes('3 dc(tr) in same ch-2 space')));
    await reader.locator('.native-reader-outline li[data-type=row] button').last().click();
    assert.match(await reader.locator('.native-step').innerText(),/Sc\(dc\) blo to end/);
    assert.match(await reader.locator('[data-native-counts]').innerText(),/8/);
    const ribRows=native.document.sections.flatMap(s=>s.items).filter(i=>i.type==='row'&&i.from<=2&&i.clauses.some(c=>c.loop||c.skip));
    assert.equal(ribRows.length,2);assert.equal(ribRows[0].clauses[0].skip,1);assert.equal(ribRows[1].clauses[0].loop,'back');
    assert.deepEqual(ribRows.map(r=>r.computed),[[8],[8]]);
    assert.equal(database('SELECT COUNT(*) FROM project_sessions WHERE recipe_id=?', facts.recipe)[0][0], 0);
  });
  await step('the source is secondary and the project starts on the reviewed native version', async () => {
    const shape = run => [run.id, run.version, run.revision_id, run.draft_id, run.approved_revision_id, run.state];
    const approved = (await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run;
    const started = [], asked = request => { const where = new URL(request.url()).pathname;
      if (request.method() === 'POST' && (/\/native-import\/(start|choices)$/.test(where) || /^\/api\/pattern-authoring\/[^/]+\/retry$/.test(where))) started.push(where); };
    page.on('request', asked);
    // 29026f0: a pasted pattern has no pages, so its source is the editable copy (no Original tab).
    await page.locator('[data-editable-copy]').click();
    await page.locator('.text-version-panel, .markdown-view').first().waitFor();
    // ST-173: the Steps tab goes back to the approved steps; the copy's own Organise steps would start again.
    await page.locator('.viewer-native-tabs [data-native-primary]').click(); await page.locator('[data-native-result]').waitFor();
    page.off('request', asked);
    assert.deepEqual(shape((await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run), shape(approved), 'the same approved steps');
    assert.equal(approved.state, 'approved');
    assert.deepEqual(started, [], 'going back to the steps starts nothing');
    await page.locator('[data-import-project]').click();   // Add to project (ST-160): the chooser, then New project
    await page.locator('[data-project-chooser] [data-chooser-new]').click();
    const dialog = page.locator('.project-dialog[role=dialog]:not([inert])').last();
    assert.equal(await dialog.locator('select').inputValue(), facts.used.approved_revision_id);
    proxy.lose(entry => entry.method === 'PUT' && /^\/api\/projects\/[^/]+\/position$/.test(entry.url), 1);
    await dialog.locator('footer button[type=submit]').click();
    facts.project = await poll(() => database('SELECT id FROM project_sessions WHERE recipe_id=? AND revision_id=?', facts.recipe, facts.used.approved_revision_id)[0]?.[0]);
    const landed = await poll(async () => await page.locator('.workbench [data-native-reader]').isVisible() ? 'opened'
      : await dialog.locator('[role=alert]').isVisible() ? 'retry' : null);
    if (landed === 'retry') await dialog.locator('footer button[type=submit]').click();
    await page.locator('.workbench [data-native-reader]').waitFor();
    const project = await api(page, 'GET', `/api/projects/${facts.project}`);
    facts.native = project.revision.native.sha256;
    assert.equal(project.position.native.view, 'native');
    assert.equal(database('SELECT COUNT(*) FROM project_sessions WHERE recipe_id=?', facts.recipe)[0][0], 1);
    assert.equal(database('SELECT COUNT(*) FROM project_counter_events WHERE project_id=?', facts.project)[0][0], 0);
  });
  await step('ordinary member reads a source legend without AI, then chooses native changes',async()=>{
    const aiCalls=[];const watched=request=>{if(request.url().includes('/api/import-ai/'))aiCalls.push(request.url());};page.on('request',watched);
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12)\nfor y,t in [(750,'rd round'),(728,'X single crochet'),(706,'V 2 stitches into 1 stitch')]:c.drawString(60,y,t)\nc.showPage();c.setFont('Helvetica',12)\nfor y,t in [(750,'Ch 8.'),(728,'1. rd: (3X, V) 2 times (= 10 sts)'),(706,'2. rd: 10X (= 10 sts)'),(684,'3. rd: in every stitch of the round before 2X (= 20 sts)'),(662,'4. - 6. rd: 20X (= 20 sts)'),(640,'7. sr: 20X, turn'),(618,'8. rd*: 20X'),(596,'9. rd: 4X \u00b7 (continue into the stitches below) 2X (= 6 sts)'),(574,'10. rd: 3X \u00b7 (continue into the stitches above) 3X (= 6 sts)')]:c.drawString(60,y,t)\nc.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await page.request.post(target+'/api/recipes',{headers:await token(page.context()),multipart:{title:'Source legend study',files:{name:'legend.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());facts.sourceRecipe=(await upload.json()).id;
    await api(page,'POST',`/api/recipes/${facts.sourceRecipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const v=(await api(page,'GET',`/api/recipes/${facts.sourceRecipe}/native-import`)).run;return v?.state==='review'&&v;});
    facts.sourceDraft=run.draft_id;const original=await api(page,'GET',`/api/native-drafts/${facts.sourceDraft}/document`);
    assert.equal((await api(page,'GET','/api/auth/me')).is_admin,false);
    // 03051e5: every member has personal import AI settings now; this one has no AI at hand and cannot manage the server's (ST-173).
    const aiSettings=await page.request.get(target+'/api/import-ai/settings');assert.equal(aiSettings.status(),200);
    const ai=await aiSettings.json();assert.deepEqual([ai.personal,ai.server,ai.default.connection_id,ai.can_manage_server],[[],[],null,false]);
    const form=()=>page.locator('.project-dialog[role=dialog]:not([inert])').last();
    const openSource=async()=>{
      await pattern(page,facts.sourceRecipe);await advancedTools(page,await organise(page));
      await form().locator('[data-native-source-tools]').click();await form().locator('[data-ai-image-choice] img').waitFor();
      return form();
    };
    await pattern(page,facts.sourceRecipe);await advancedTools(page,await organise(page));
    const review=form(),row2=review.locator('.native-item').filter({hasText:'2. rd:'}),row3=review.locator('.native-item').filter({hasText:'3. rd:'});
    await row2.click();await review.getByLabel('Your wording',{exact:true}).fill('Round 2: 10 sc (10 sts)');
    await review.getByLabel('Note about this change',{exact:true}).fill('Checked beside the original.');
    await row3.click();await review.getByLabel('Your wording',{exact:true}).fill('Round 3: 2 sc in each st (20 sts)');
    await row2.click();assert.equal(await review.getByLabel('Your wording',{exact:true}).inputValue(),'Round 2: 10 sc (10 sts)');
    assert.equal(await review.getByLabel('Note about this change',{exact:true}).inputValue(),'Checked beside the original.');
    await review.locator('.native-source select').selectOption('1');
    await review.getByLabel('Your wording',{exact:true}).focus();
    assert.equal(await review.locator('.native-source select').inputValue(),'2');
    assert.match((await review.locator('.native-source mark').allTextContents()).join(''),/10X/);
    assert.match(await review.locator('.native-source').innerText(),/10X/);
    assert(!(await review.locator('.native-source').innerText()).includes('Round 2: 10 sc'));
    assert(await review.getByRole('button',{name:'Save my edits',exact:true}).isDisabled());
    assert(await review.getByRole('button',{name:'Back',exact:true}).isDisabled());
    await review.getByLabel('Your wording',{exact:true}).scrollIntoViewIfNeeded();
    const sourceBox=await review.locator('.native-source').boundingBox(),editorBox=await review.locator('.native-decide').boundingBox();
    assert(sourceBox.x+sourceBox.width<=editorBox.x+3,'fields and original are side by side');
    assert(Math.min(sourceBox.y+sourceBox.height,editorBox.y+editorBox.height)>Math.max(sourceBox.y,editorBox.y),'both panes remain in view');
    await review.locator('[data-native-original-page]').click();
    await review.getByRole('button',{name:'Zoom original page',exact:true}).click();
    assert.equal(await review.getByRole('button',{name:'Zoom original page',exact:true}).getAttribute('aria-pressed'),'true');
    await review.getByRole('button',{name:'Zoom original page',exact:true}).click();await review.locator('[data-native-original-text]').click();
    await page.screenshot({path:path.join(output,'native-edit-compare-desktop.png')});
    await page.keyboard.press('Escape');await page.getByRole('alertdialog').getByRole('button',{name:'Keep editing',exact:true}).click();
    assert.equal(await review.getByLabel('Your wording',{exact:true}).inputValue(),'Round 2: 10 sc (10 sts)');
    await review.getByRole('button',{name:'Undo these changes',exact:true}).click();
    await review.getByRole('button',{name:'Back to my edit',exact:true}).click();
    assert.equal(await review.getByLabel('Your wording',{exact:true}).inputValue(),'Round 3: 2 sc in each st (20 sts)');
    for(const width of [820,390,320]){
      await page.setViewportSize({width,height:844});const field=review.getByLabel('Your wording',{exact:true});await field.scrollIntoViewIfNeeded();
      await field.focus();await field.evaluate(element=>element.setSelectionRange(6,14));
      assert(!(await review.locator('.native-source').isVisible()));
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
      await page.screenshot({path:path.join(output,`native-edit-compare-${width}.png`)});
      await review.getByRole('button',{name:'Original',exact:true}).click();assert(await review.locator('.native-source').isVisible());
      await page.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getComputedTiming().endTime!==Infinity).map(a=>a.finished.catch(()=>{}))));
      assert(!(await review.locator('.native-edit-column').isVisible()));assert.match((await review.locator('.native-source mark').allTextContents()).join(''),/2X/);
      await page.screenshot({path:path.join(output,`native-original-${width}.png`)});
      if(width===820){await review.getByRole('button',{name:'Edit step',exact:true}).click();await poll(()=>field.evaluate(element=>document.activeElement===element));
        assert.deepEqual(await field.evaluate(element=>[element.selectionStart,element.selectionEnd]),[6,14]);
        await review.getByRole('button',{name:'Original',exact:true}).click();}
      await page.keyboard.press('Escape');await poll(()=>field.evaluate(element=>document.activeElement===element));
      assert.deepEqual(await field.evaluate(element=>[element.selectionStart,element.selectionEnd]),[6,14]);assert.equal(await page.getByRole('alertdialog').count(),0);
      await page.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getComputedTiming().endTime!==Infinity).map(a=>a.finished.catch(()=>{}))));
      assert.equal(await review.getByLabel('Your wording',{exact:true}).inputValue(),'Round 3: 2 sc in each st (20 sts)');
    }
    await review.getByRole('button',{name:'Undo these changes',exact:true}).click();
    assert(await review.locator('[data-native-source-tools]').isEnabled());
    assert.deepEqual(await api(page,'GET',`/api/native-drafts/${facts.sourceDraft}/document`),original,'typing and undo never alter the source or saved draft');
    await review.locator('header button').click();await page.setViewportSize({width:1280,height:860});
    await openSource();await page.keyboard.press('Escape');await page.locator('[data-source-readings]').waitFor({state:'detached'});
    await poll(()=>page.evaluate(()=>document.activeElement?.hasAttribute('data-native-source-tools')));
    await form().locator('header button').click();
    for(const [index,language] of ['en','de','fr','es','hu','no'].entries()){
      await api(page,'PUT','/api/auth/settings',{language,theme:index%2?'dark':'light',currency:'USD',colour_theme:'studio'});
      await page.setViewportSize({width:320,height:844});await page.reload();const dialog=await openSource();
      for(const [field,value] of Object.entries({left:'5',top:'5',right:'65',bottom:'25'}))await dialog.locator(`[name=ai-image-0-${field}]`).fill(value);
      await dialog.locator('[name=ai-image-0-bottom]').press('Enter');await dialog.locator('[data-source-reading]').first().waitFor();
      assert.equal(await dialog.locator('[data-source-reading]').count(),6);
      assert.equal(await dialog.locator('[data-source-interpreted]').count(),2);
      assert(!(await dialog.innerText()).includes('sourceReadings'));
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
      assert.equal(database('SELECT version FROM native_drafts WHERE id=?',facts.sourceDraft)[0][0],1);
      await page.screenshot({path:path.join(output,`source-readings-${language}-320.png`)});
      await dialog.locator('header button').click();await form().locator('header button').click();
    }
    await api(page,'PUT','/api/auth/settings',{language:'en',theme:'light',currency:'USD',colour_theme:'studio'});
    await page.setViewportSize({width:390,height:844});await page.reload();const dialog=await openSource();
    for(const [field,value] of Object.entries({left:'5',top:'5',right:'65',bottom:'25'}))await dialog.locator(`[name=ai-image-0-${field}]`).fill(value);
    await dialog.locator('footer button[type=submit]').click();await dialog.locator('[data-source-reading]').first().waitFor();
    const work=dialog.locator('[data-source-reading]').filter({hasText:'Round 9:'});
    await page.setViewportSize({width:320,height:844});await work.scrollIntoViewIfNeeded();
    assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(output,'source-work-320.png')});
    for(const card of await dialog.locator('[data-source-reading]').all())if(!(await card.innerText()).includes('Round 10:'))await card.locator('input[type=checkbox]').check();
    await dialog.locator('footer button[type=submit]').click();await page.locator('[data-source-readings]').waitFor({state:'detached'});
    const saved=await api(page,'GET',`/api/native-drafts/${facts.sourceDraft}/document`);
    assert.equal(saved.version,2);assert.deepEqual(saved.document.source,original.document.source);assert.equal(saved.draft.approved_revision_id,null);
    assert.deepEqual(saved.document.sections.flatMap(s=>s.items).filter(n=>n.type==='row').map(n=>n.computed),[[10],[10],[20],[20],[null]]);
    const range=saved.document.sections.flatMap(s=>s.items).find(n=>n.type==='row'&&n.from===4);
    assert.deepEqual([range.from,range.to],[4,6]);
    const unread=saved.document.sections.flatMap(s=>s.items).filter(n=>n.type==='prose'&&n.status==='unresolved');
    assert(unread.some(n=>n.text.includes('7. sr:')));assert(unread.some(n=>n.text.includes('8. rd*:')));
    assert(unread.some(n=>n.text.includes('10. rd:')));
    assert(saved.document.sections.flatMap(s=>s.items).find(n=>n.type==='row'&&n.from===9).clauses.some(n=>n.type==='work'&&n.text.includes('below')));
    assert.equal(database('SELECT COUNT(*) FROM ai_import_attempts')[0][0],0);assert.equal(aiCalls.length,0);
    page.off('request',watched);await form().locator('header button').click();await page.setViewportSize({width:1280,height:860});
  });
  await step('a delayed import answer cannot open the previous person’s pattern', async () => {
    await pattern(page, facts.recipe);
    let release; const hold = new Promise(resolve => { release = resolve; });
    const rule = { match: entry => entry.method === 'GET' && entry.url === `/api/recipes/${facts.recipe}/native-import`, times: 1, hold };
    proxy.rules.push(rule); await poll(() => rule.times === 0);
    try {
      await page.context().clearCookies(); await page.goto(base); await signIn(page, ben);
    } finally { release(); }
    await page.waitForTimeout(300);
    assert.equal(await page.locator('[data-native-import], [data-native-result]').count(), 0);
    assert(!((await page.locator('body').innerText()).includes('Native Pebble')));
  });
  await step('representative native result layout in English 390 px and German 320 px', async () => {
    const reader = await open(browser, ana);
    for (const [language, width] of [['en', 390], ['de', 320]]) {
      await api(reader, 'PUT', '/api/auth/settings', { language, theme: language === 'en' ? 'light' : 'dark', currency: 'EUR', colour_theme: 'studio' });
      await reader.setViewportSize({ width, height: 844 }); await pattern(reader, facts.recipe);
      await reader.locator('[data-native-result] .native-step').waitFor();
      await editPattern(reader);   // the source tabs are part of Edit (ST-157)
      await reader.locator('[data-editable-copy]').click();   // the pasted pattern's source (29026f0)
      await reader.locator('.text-version-panel, .markdown-view').first().waitFor();
      await reader.locator('.viewer-native-tabs [data-native-primary]').click();
      await reader.locator('[data-native-result] .native-step').waitFor();
      const sizes = await reader.evaluate(() => [document.body.scrollWidth, innerWidth]); assert(sizes[0] <= sizes[1] + 1, JSON.stringify(sizes));
      await reader.screenshot({ path: path.join(output, `import-${language}-${width}.png`) });
    }
    await api(reader, 'PUT', '/api/auth/settings', { language: 'en', theme: 'light', currency: 'EUR', colour_theme: 'studio' });
    const staged = await api(reader, 'POST', '/api/import/text', { title: 'Explicit phone conversion', text: 'Cast on 4 sts.\nRow 1: k4 (4 sts).', format: 'plain' });
    const recipe = (await api(reader, 'POST', `/api/import/confirm/${staged.recipe_id}`, { title: 'Explicit phone conversion' })).recipe_id;
    await pattern(reader, recipe);
    await editPattern(reader);   // ST-157: converting is an Edit action
    await reader.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
    await reader.locator('.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-book-open-check)').click();
    // The new draft opens in its guided review; closed, it waits in the pattern with Stop reading (ST-173).
    await reader.locator('.project-dialog[role=dialog]:not([inert]) [data-guided-import]').waitFor({ timeout: 60_000 });
    await reader.keyboard.press('Escape');
    await reader.locator('[data-native-import=review]').waitFor();
    await reader.getByRole('button', { name: 'Stop reading', exact: true }).click();
    await reader.locator('[data-native-import=cancelled]').waitFor();
  });
}
async function same(browser) {
  const page = await open(browser, ana);
  await step('native result and exact project version survive', async () => {
    const run = (await api(page, 'GET', `/api/recipes/${facts.recipe}/native-import`)).run;
    assert.equal(run.state, 'approved'); assert.equal(run.approved_revision_id, facts.used.approved_revision_id);
    const project = await api(page, 'GET', `/api/projects/${facts.project}`); assert.equal(project.revision.native.sha256, facts.native);
    assert.equal((await api(page, 'GET', `/api/recipes/${facts.old}/native-import`)).run, null, 'older patterns were not silently enrolled');
    const source = await api(page, 'GET', `/api/native-drafts/${facts.sourceDraft}/document`);
    assert.equal(source.version, 2); assert.equal(source.draft.approved_revision_id, null);
    const sourceRows=source.document.sections.flatMap(s => s.items).filter(n => n.type === 'row');
    assert.deepEqual(sourceRows.map(n => n.computed), [[10], [10], [20], [20], [null]]);
    const range=sourceRows.find(n=>n.from===4);assert.deepEqual([range.from,range.to],[4,6]);
    assert(sourceRows.find(n=>n.from===9).clauses.some(n=>n.type==='work'&&n.text.includes('below')));
    assert(source.document.sections.flatMap(s=>s.items).some(n=>n.type==='prose'&&n.text.includes('10. rd:')));
    const old = await page.request.get(target + `/api/recipes/${facts.old}/revisions/${facts.classicRevision}/native`);
    assert(old.ok()); assert.equal(crypto.createHash('sha256').update(await old.body()).digest('hex'), facts.classicSha);
    await pattern(page, facts.recipe); await page.locator('[data-native-result] .native-step').waitFor();
  });
}
async function after(browser) {
  await same(browser);
  await step('managed backup of the import, native instructions and project', async () => {
    // Finish the viewing phase before capturing the backup; an open reader can
    // otherwise save its reading place after the snapshot was taken.
    for (const page of pages) if (!page.isClosed()) await page.close();
    const admin = await open(browser, owner); const count = (await api(admin, 'GET', '/api/admin/backups')).runs.length;
    await api(admin, 'POST', '/api/admin/backups', {});
    const run = await poll(async () => { const { runs } = await api(admin, 'GET', '/api/admin/backups'); return runs.length > count && runs[0].status === 'succeeded' && runs[0]; });
    const response = await admin.request.get(target + `/api/admin/backups/${run.id}/download`); assert(response.ok());
    fs.writeFileSync(path.join(output, 'import-backup.zip'), await response.body());
  });
}
(async () => {
  fs.mkdirSync(output, { recursive: true });
  await new Promise(resolve => proxy.server.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${proxy.server.address().port}`;
  const browser = await chromium.launch();
  try {
    await ({ earlier, before, after, restored: same })[phase](browser);
    assert.deepEqual(errors, []); if (phase !== 'restored') fs.writeFileSync(factsFile, JSON.stringify(facts));
    console.log(JSON.stringify({ phase, steps }));
  } catch (error) {
    await Promise.all(pages.filter(page => !page.isClosed()).map((page, at) => page.screenshot({ path: path.join(output, `failure-${phase}-${at}.png`) }).catch(() => {})));
    throw error;
  } finally { await browser.close(); proxy.server.closeAllConnections(); proxy.server.close(); }
})().catch(error => { console.error(error); process.exit(1); });
