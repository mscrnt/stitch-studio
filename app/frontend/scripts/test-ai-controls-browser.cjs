// Import connection settings. Invented keys and endpoints; configuring them sends no provider request.
const assert=require('node:assert/strict'),crypto=require('node:crypto'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const {setUp,addMember,token}=require('./accounts.cjs');
const {editPattern}=require('./reading.cjs');
const {startProxy,database:query}=require('./proxy.cjs');
const {execFileSync}=require('node:child_process');
const [phase,target,,output,container]=process.argv.slice(2);
const owner={username:'controls-owner',password:'disposable-controls-password'},ana={username:'ana',password:'disposable-ana-password'},ben={username:'ben',password:'disposable-ben-password'};
const file=path.join(output,'facts.json'),facts=phase==='earlier'?{}:JSON.parse(fs.readFileSync(file,'utf8'));
const proxy=startProxy(target),pages=[],errors=[],steps=[];let base;
const id=()=>crypto.randomUUID(),box=page=>page.locator('.project-dialog[role=dialog]:not([inert])').last();
async function step(name,work){const start=Date.now();let timer;console.error('step:',name);try{await Promise.race([work(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('step exceeded two minutes')),120_000);})]);}finally{clearTimeout(timer);}steps.push({name,ms:Date.now()-start});}
async function poll(work){for(const end=Date.now()+60_000;Date.now()<end;){const value=await work();if(value)return value;await new Promise(r=>setTimeout(r,100));}assert.fail('condition did not become true');}
async function signIn(page,who){await page.locator('.login-page #username').fill(who.username);await page.locator('.login-page #password').fill(who.password);await page.locator('.login-btn').click();await page.locator('.app-shell').waitFor();}
async function open(browser,who){const page=await(await browser.newContext({viewport:{width:1280,height:900},reducedMotion:'reduce'})).newPage();pages.push(page);page.setDefaultTimeout(15_000);page.on('pageerror',e=>errors.push(e.message));await page.goto(base);if(who)await signIn(page,who);return page;}
async function api(page,method,url,data){const response=await page.request.fetch(target+url,{method,headers:await token(page.context()),...(data===undefined?{}:{data})});assert(response.ok(),`${method} ${url}: ${response.status()} ${await response.text()}`);return response.json();}
const state=page=>api(page,'GET','/api/import-ai/settings');
async function pattern(page,recipe){
  const me=(await api(page,'GET','/api/auth/me')).id;
  await page.evaluate(([key,value])=>localStorage.setItem(key,value),[`knitting_app_resume_v1_${me}`,JSON.stringify({activeView:'recipes',recipeId:recipe,initialViewMode:'original',unsent:true,updatedAt:Date.now()})]);
  await page.reload();await page.locator('.viewer').waitFor();
  const run=(await api(page,'GET',`/api/recipes/${recipe}/native-import`)).run;
  if(run&&run.state!=='approved'){await editPattern(page);await page.locator('[data-native-convert]:visible').click();}
  if(run?.state==='review')await page.locator('[data-guided-import]').waitFor();
}
async function moreTools(page){
  const review=box(page);
  if(await review.locator('[data-guided-import]').count())await review.getByRole('button',{name:'Close',exact:true}).last().click();
  const help=page.locator('[data-import-help]');
  if(await help.count()&&await help.getAttribute('open')===null)await help.locator('summary').first().click();
}
async function askAi(page){
  await moreTools(page);await page.locator('[data-ai-assist-more]').click();
}
async function options(form){
  const more=form.locator('[data-ai-more-options]');
  if(await more.getAttribute('open')===null)await more.locator('summary').click();
}
async function applyChosen(page,form){
  const answer=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().includes('/api/import-ai/attempts/')&&r.url().endsWith('/apply'));
  await form.getByRole('button',{name:'Use chosen suggestions',exact:true}).click();
  const response=await answer;assert(response.ok(),await response.text());
  await form.locator('[data-ai-suggestions]').waitFor({state:'detached'});
  return (await response.json()).draft.id;
}
function seedUsage(actor,connection,extraction){
  const script=`import json,sys
from app.core.database import database
from app.ai_import import accounting as a
actor,connection,extraction=json.load(sys.stdin)
ids=[]
with database(write=True) as conn:
    source=conn.execute('SELECT * FROM extraction_jobs WHERE id=? AND owner_id=?',(extraction,actor)).fetchone()
    assert source
    for operation in ('invented-ui-known','invented-ui-unknown'):
        snapshot,sha=a.plan(conn,actor,connection,extraction,source['source_sha256'],'f'*64,100)
        row=a.reserve(conn,actor,operation,snapshot,sha)
        assert a.begin(conn,actor,row['id'],lambda *args:True)
        a.settle(conn,actor,row['id'],'succeeded' if operation.endswith('known') and not operation.endswith('unknown') else 'failed',{'input_tokens':10,'output_tokens':4,'unpriced_units':{}} if operation=='invented-ui-known' else None)
        ids.append(row['id'])
print(json.dumps(ids))`;
  return JSON.parse(execFileSync('docker',['exec','-i',container,'python','-B','-c',script],{input:JSON.stringify([actor,connection,extraction]),encoding:'utf8'}));
}
/** My Account is in sections: personal import assistance and its usage are two of them. */
async function settings(page,wait=true,scope='personal',part='import'){
  const section=scope==='server'?'import-ai':'account';
  if(page.viewportSize().width<700){await page.locator('.mobile-nav-item-main').last().click();await page.locator('.app-menu-item:has(svg.lucide-settings)').click();if(await page.locator('.settings-page--section-open').count())await page.locator('.settings-back').click();await page.locator(`.settings-mobile-row[data-settings-section="${section}"]`).click();}
  else{await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();await page.locator(`.settings-nav-btn[data-settings-section="${section}"]`).click();}
  if(scope!=='server'){const panel=page.locator(`[data-account-panel="${part}"]`);if(!await panel.count())await page.locator(`[data-account-part="${part}"]`).click();await panel.waitFor();
    if(part==='usage'){assert.equal(await page.locator('[data-import-ai-settings]').count(),0,'usage is a section of its own');await page.locator('[data-ai-usage]').waitFor();return;}
    assert.equal(await page.locator('[data-ai-usage]').count(),0,'usage no longer trails import assistance');}
  await page.locator(wait?'[data-import-ai-settings] section':'[data-import-ai-settings]').first().waitFor();
}
async function fillConnection(page,name,key,{server=false,local=false}={}){
  const panel=page.locator('[data-import-ai-settings]');await panel.getByRole('button',{name:server?'Add shared connection':'Add connection',exact:true}).click();
  const form=box(page);await form.locator('[name=name]').fill(name);if(local)await form.locator('[name=provider]').selectOption('ollama');
  await form.locator('[name=base_url]').fill(local?'http://local-ai.example.test:11434':'https://provider.example.test/v1');
  await form.locator('[name=model]').fill(local?'local-invented-model':'private-invented-model');
  if(key)await form.locator('[name=api_key]').fill(key);
  if(!local){await form.locator('[name=input_rate]').fill('0.25');await form.locator('[name=output_rate]').fill('0.50');await form.locator('[name=rate_date]').fill('2026-12-18');}
  if(server){await form.locator('[name=monthly_limit]').fill('5');await form.locator('[name=member_limit]').fill('1');await form.locator('[name=job_limit]').fill('0.4');}
  await form.getByRole('checkbox',{name:'Offer this connection for imports',exact:true}).check();return form;
}
async function submit(page,form){await form.locator('footer button[type=submit]').click();const result=await poll(async()=>await form.count()===0?'done':await form.locator('[role=alert]').isVisible()?'retry':null);if(result==='retry')await form.locator('footer button[type=submit]').click();await poll(async()=>await form.count()===0);}
async function earlier(browser){await step('previous image: private source, project and any available import settings',async()=>{
  const admin=await open(browser);await setUp(admin,owner);await admin.locator('.login-btn').click();await admin.locator('.app-shell').waitFor();for(const who of[ana,ben])await addMember(admin,target,who);
  const page=await open(browser,ana),staged=await api(page,'POST','/api/import/text',{title:'Earlier private source',text:'Cast on 4 sts.\nRow 1: k4 (4 sts).',format:'plain'});
  facts.recipe=(await api(page,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Earlier private source'})).recipe_id;
  facts.project=(await api(page,'POST','/api/projects',{recipe_id:facts.recipe,creation_key:id()})).id;
  facts.secrets=['invented-ai-personal-key','invented-ai-server-key','invented-ai-local-key','Private import connection','private-invented-model','invented-prior-ai-key'];
  const controls=await page.request.get(target+'/api/import-ai/settings');
  if(controls.status()!==404){
    assert(controls.ok(),await controls.text());
    facts.previousConnection=await api(page,'POST','/api/import-ai/connections',{operation_id:id(),scope:'personal',api_key:facts.secrets[5],
      config:{name:'Earlier private connection',provider:'openai_compatible',base_url:'https://earlier.example.test/v1',model:'earlier-model',
        billing:'hosted',currency:'USD',input_rate:'0.1',output_rate:'0.2',rate_date:'2026-12-18',output_limit:4096,enabled:false}});
  }
});}
async function before(browser){const page=await open(browser,ana),admin=await open(browser,owner);
  // These retained scenarios exercise explicit reruns, now under More import tools.
  // Default background assistance is covered separately by the execution scenarios.
  await step('a member chooses automatic AI and OCR in My Account and the choice survives reload',async()=>{
    await settings(page);const controls=page.locator('[data-import-preferences]');
    assert.equal(await controls.locator('[data-auto-ai]').isChecked(),true);
    await controls.locator('[data-auto-ai]').uncheck();
    await poll(async()=>!(await state(page)).preferences.enabled);
    await controls.locator('[data-auto-ocr]').uncheck();
    await poll(async()=>!(await state(page)).preferences.ocr_enabled);
    await page.reload();await settings(page);
    assert.equal(await controls.locator('[data-auto-ai]').isChecked(),false);
    assert.equal(await controls.locator('[data-auto-ocr]').isChecked(),false);
    await controls.locator('[data-auto-ocr]').check();
    await poll(async()=>(await state(page)).preferences.ocr_enabled);
    const preferences=(await state(admin)).preferences;
    await api(admin,'PUT','/api/import-ai/preferences',{...preferences,enabled:false});
  });
  await step('the operator changes assistance and timezone in the app without a restart',async()=>{
    await admin.locator('.desktop-nav-item:has(svg.lucide-settings)').click();
    await admin.locator('[data-settings-section="server"]:visible').click();
    const panel=admin.locator('[data-server-settings]');
    await panel.locator('[name=server_ai_enabled]').uncheck();
    await panel.locator('[name=server_timezone]').fill('Asia/Tokyo');
    await panel.getByRole('button',{name:'Save Changes',exact:true}).click();
    await panel.getByRole('status').waitFor();
    assert.equal((await api(admin,'GET','/api/branding')).features.ai,false);
    assert.equal((await page.request.get(target+'/api/import-ai/settings',{headers:await token(page.context())})).status(),200);
    await panel.getByRole('button',{name:'Set up AI connections',exact:true}).click();
    await admin.locator('[data-ai-setup-off]').waitFor();
    await admin.locator('[data-import-ai-settings]').getByRole('button',{name:'Add shared connection',exact:true}).click();
    await admin.locator('.project-dialog[role=dialog]:not([inert])').last().locator('[name=name]').waitFor();
    await admin.locator('.project-dialog[role=dialog]:not([inert])').last().getByRole('button',{name:'Cancel',exact:true}).click();
    assert.equal((await api(admin,'GET','/api/branding')).features.ai,false);
    await admin.reload();await admin.locator('.app-shell').waitFor();
    await admin.locator('[data-settings-section="server"]:visible').click();
    assert.equal(await panel.locator('[name=server_timezone]').inputValue(),'Asia/Tokyo');
    await panel.locator('[name=server_ai_enabled]').check();
    await panel.getByRole('button',{name:'Save Changes',exact:true}).click();
    await panel.getByRole('status').waitFor();
    assert.equal((await api(admin,'GET','/api/branding')).features.ai,true);
    for(const width of [390,320]){
      await admin.setViewportSize({width,height:844});
      const entry=admin.locator('.settings-mobile-row[data-settings-section="server"]');
      if(await entry.isVisible())await entry.click();
      await panel.locator('[name=server_timezone]').waitFor();
      assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1),'server controls fit a phone');
      await admin.screenshot({path:path.join(output,`server-settings-en-${width}.png`)});
    }
    await admin.setViewportSize({width:1280,height:900});
    await page.reload();await page.locator('.app-shell').waitFor();
  });
  await step('create one private connection through a lost answer, then set an exact budget',async()=>{
    if(facts.previousConnection){
      const previous=(await state(page)).personal;assert.deepEqual(previous,[facts.previousConnection]);
      await api(page,'POST',`/api/import-ai/connections/${previous[0].id}/remove`,{operation_id:id(),version:previous[0].version});
    }
    assert.deepEqual((await state(page)).personal,[]);await settings(page);
    const form=await fillConnection(page,'Private import connection',facts.secrets[0]);
    assert.equal(await form.locator('[name=response_mode]').inputValue(),'prompt');await form.locator('[name=response_mode]').selectOption('json_schema');
    proxy.lose(e=>e.method==='POST'&&e.url==='/api/import-ai/connections',1);await submit(page,form);
    let saved=await state(page);assert.equal(saved.personal.length,1);facts.personal=saved.personal[0].id;assert.equal(saved.personal[0].needs,'budget_missing');
    assert(!JSON.stringify(saved).includes(facts.secrets[0]));
    await page.locator('[data-import-ai-settings]').getByRole('button',{name:'Set spending limits',exact:true}).click();
    const budget=box(page);await budget.locator('[name=monthly_limit]').fill('2.123456');await budget.locator('[name=job_limit]').fill('0.5');await submit(page,budget);
    saved=await state(page);assert.equal(saved.limits.monthly_limit,'2.123456');assert.equal(saved.personal[0].needs,null);
    assert.equal(saved.personal[0].tested,false);
    assert.equal(saved.personal[0].config.response_mode,'json_schema');
  });
  await step('stale editor cannot overwrite a newer setting; reopening uses that version and never prefills a key',async()=>{
    const card=page.locator(`[data-import-ai-connection="${facts.personal}"]`);await card.getByRole('button',{name:'Edit',exact:true}).click();
    let form=box(page);assert.equal(await form.locator('[name=api_key]').inputValue(),'');await form.locator('[name=model]').fill('my-stale-model');
    const current=(await state(page)).personal.find(x=>x.id===facts.personal);
    await api(page,'PUT',`/api/import-ai/connections/${current.id}`,{operation_id:id(),version:current.version,config:{...current.config,enabled:current.enabled,model:'newer-model'}});
    await form.locator('footer button[type=submit]').click();await form.locator('[role=alert]').filter({hasText:'changed elsewhere'}).waitFor();
    assert.equal((await state(page)).personal.find(x=>x.id===facts.personal).config.model,'newer-model');
    await form.getByRole('button',{name:'Close',exact:true}).click();await page.getByRole('button',{name:'Discard',exact:true}).click();
    await card.getByRole('button',{name:'Edit',exact:true}).click();form=box(page);assert.equal(await form.locator('[name=model]').inputValue(),'newer-model');await form.getByRole('button',{name:'Close',exact:true}).click();
  });
  await step('native tools and thinking are explicit saved choices and provider changes reset unsupported options',async()=>{
    const card=page.locator(`[data-import-ai-connection="${facts.personal}"]`);await card.getByRole('button',{name:'Edit',exact:true}).click();
    let form=box(page);assert.equal(await form.locator('[name=thinking]').inputValue(),'default');
    await form.locator('[name=response_mode]').selectOption('native_tools');await form.locator('[name=thinking]').selectOption('off');
    await form.locator('[name=provider]').selectOption('anthropic');assert.equal(await form.locator('[name=thinking]').count(),0);
    await form.locator('[name=provider]').selectOption('openai_compatible');
    assert.equal(await form.locator('[name=response_mode]').inputValue(),'prompt');assert.equal(await form.locator('[name=thinking]').inputValue(),'default');
    await form.locator('[name=response_mode]').selectOption('native_tools');await form.locator('[name=thinking]').selectOption('off');await submit(page,form);
    const saved=(await state(page)).personal.find(x=>x.id===facts.personal);assert.equal(saved.config.response_mode,'native_tools');assert.equal(saved.config.thinking,'off');
    await card.getByRole('button',{name:'Edit',exact:true}).click();form=box(page);
    assert.equal(await form.locator('[name=response_mode]').inputValue(),'native_tools');assert.equal(await form.locator('[name=thinking]').inputValue(),'off');
    await form.getByRole('button',{name:'Close',exact:true}).click();
  });
  await step('private visibility, shared hosted connection and operator-only local models',async()=>{
    assert.deepEqual((await state(admin)).personal,[]);const other=await open(browser,ben);assert.deepEqual((await state(other)).personal,[]);
    await settings(admin,true,'server');await submit(admin,await fillConnection(admin,'Shared import connection',facts.secrets[1],{server:true}));
    facts.server=(await state(admin)).server[0].id;
    const sharedAdmin=admin.locator(`[data-import-ai-connection="${facts.server}"]`);
    proxy.lose(e=>e.method==='PUT'&&e.url==='/api/import-ai/default',1);
    await sharedAdmin.getByRole('button',{name:'Use as default',exact:true}).click();
    const defaultSaved=await poll(async()=>await sharedAdmin.getByRole('button',{name:'Clear default',exact:true}).count()?'done':await admin.locator('[data-import-ai-settings] > [role=alert]').count()?'retry':null);
    if(defaultSaved==='retry')await sharedAdmin.getByRole('button',{name:'Use as default',exact:true}).click();
    await sharedAdmin.getByRole('button',{name:'Clear default',exact:true}).waitFor();
    assert.equal((await state(page)).default.connection_id,facts.server);
    await settings(other);const shared=other.locator(`[data-import-ai-connection="${facts.server}"]`);await shared.waitFor();assert.equal(await shared.locator('button').count(),0);
    assert(!('monthly_limit' in(await state(other)).server[0].config));
    const localSection=admin.locator('[data-import-ai-settings] section').filter({has:admin.getByRole('heading',{name:'Approved local AI servers',exact:true})});
    await localSection.getByRole('button',{name:'Edit',exact:true}).click();const policy=box(admin);await policy.locator('[name=origins]').fill('http://local-ai.example.test:11434');await submit(admin,policy);
    await settings(admin);await submit(admin,await fillConnection(admin,'Local import connection','',{local:true}));
    facts.local=(await state(admin)).personal.find(x=>x.config.billing==='local').id;assert.equal((await state(admin)).personal.find(x=>x.id===facts.local).needs,null);
    assert(!(await state(page)).personal.some(x=>x.id===facts.local));assert(!(await state(other)).server.some(x=>x.id===facts.local));
    await page.locator('[data-import-ai-settings]').getByRole('button',{name:'Add connection',exact:true}).click();
    const memberForm=box(page);assert.equal(await memberForm.locator('[name=provider] option[value=ollama]').count(),0);
    assert.equal(await memberForm.locator('[name=billing] option[value=local]').count(),0);await memberForm.getByRole('button',{name:'Close',exact:true}).click();
    const [downloaded]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Download your settings without keys',exact:true}).click()]);
    const exported=JSON.parse(fs.readFileSync(await downloaded.path(),'utf8'));assert.equal(exported.connections.length,1);assert(!JSON.stringify(exported).includes(facts.secrets[0]));assert(!JSON.stringify(exported).includes(facts.secrets[1]));
  });
  await step('only operators choose whether members can use personal hosted connections',async()=>{
    await settings(admin,true,'server');const allowed=admin.locator('[data-allow-personal-ai]');
    assert(await allowed.isChecked());await allowed.uncheck();
    await poll(async()=>!(await state(admin)).local_policy.allow_personal);
    await settings(page);await page.locator('[data-personal-ai-disabled]').waitFor();
    assert(await page.locator('[data-import-ai-settings]').getByRole('button',{name:'Add connection',exact:true}).isDisabled());
    const row=(await state(page)).personal.find(item=>item.id===facts.personal);assert.equal(row.needs,'personal_not_allowed');assert.equal(row.key_set,true);
    assert.equal(await page.locator('[data-settings-section="import-ai"]').count(),0,'members have no operator section');
    await allowed.check();await poll(async()=>(await state(admin)).local_policy.allow_personal);
    await settings(page);assert.equal((await state(page)).personal.find(item=>item.id===facts.personal).needs,null);
  });
  await step('native import shows exact text, funding and destination before any request is sent',async()=>{
    await api(page,'POST',`/api/recipes/${facts.recipe}/native-import/start`,{operation_id:id(),settings:{craft:'knitting',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const value=(await api(page,'GET',`/api/recipes/${facts.recipe}/native-import`)).run;return value?.state==='review'&&value;});
    facts.extraction=run.extraction_id;
    const versions=query(container,'SELECT COUNT(*) FROM pattern_revisions WHERE recipe_id=?',facts.recipe)[0][0];
    await pattern(page,facts.recipe);await askAi(page);const form=box(page);
    await poll(async()=>await form.locator('[name=ai-connection]').inputValue()===facts.server);
    await options(form);
    assert.equal(await form.locator('[name=ai-page-labels]').isChecked(),false);
    await form.locator('[name=ai-first-passage]').fill('2');await form.locator('[name=ai-page-labels]').check();
    assert.equal(await form.locator('[name=ai-first-passage]').inputValue(),'1');await form.locator('[name=ai-page-labels]').uncheck();
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-text]').waitFor();
    assert((await form.locator('[data-ai-request-text]').innerText()).includes('Cast on 4 sts.'));
    assert((await form.innerText()).includes('https://provider.example.test/v1'));assert((await form.innerText()).includes('Server-funded usage'));
    assert(await form.getByRole('button',{name:'Send this request',exact:true}).isDisabled());
    await form.locator('[name=send-confirm]').check();assert(await form.getByRole('button',{name:'Send this request',exact:true}).isEnabled());
    for(const width of[390,320]){await page.setViewportSize({width,height:844});assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(output,`consent-en-${width}.png`)});}
    await form.getByRole('button',{name:'Close',exact:true}).click();
    await askAi(page);const own=box(page);await own.locator('[name=ai-connection]').selectOption(facts.personal);
    await own.getByRole('button',{name:'Preview the request',exact:true}).click();await own.locator('[data-ai-request-text]').waitFor();
    assert((await own.innerText()).includes('Native pattern tools'));assert((await own.innerText()).includes('Keep it quick'));
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0],0);
    await own.getByRole('button',{name:'Close',exact:true}).click();
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0],0);
    assert.equal(query(container,'SELECT COUNT(*) FROM pattern_revisions WHERE recipe_id=?',facts.recipe)[0][0],versions);
    await page.setViewportSize({width:1280,height:900});await settings(page);
  });
  await step('usage separates unknown costs and a checked amount survives a lost reply',async()=>{
    const actor=(await api(page,'GET','/api/auth/me')).id;[facts.knownAttempt,facts.unknownAttempt]=seedUsage(actor,facts.personal,facts.extraction);
    await page.reload();await settings(page,true,'personal','usage');const row=page.locator(`[data-ai-attempt="${facts.unknownAttempt}"]`);await row.waitFor();assert((await row.innerText()).includes('Cost unknown'));
    await row.getByRole('button',{name:'Record checked cost',exact:true}).click();const form=box(page);await form.locator('[name=amount]').fill('0.001000');await form.locator('[name=cost-confirm]').check();
    proxy.lose(e=>e.method==='POST'&&e.url===`/api/import-ai/usage/${facts.unknownAttempt}/reconcile`,1);await submit(page,form);
    await poll(async()=>((await api(page,'GET','/api/import-ai/usage')).attempts.find(x=>x.id===facts.unknownAttempt)?.recorded_cost)==='0.001000');
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_reconciliations WHERE attempt_id=?',facts.unknownAttempt)[0][0],1);
    const download=page.waitForEvent('download');await page.getByRole('button',{name:'Download your usage',exact:true}).click();const exported=JSON.parse(fs.readFileSync(await(await download).path(),'utf8'));
    assert.equal(exported.attempts.length,2);assert(!JSON.stringify(exported).includes(facts.secrets[0]));assert(!JSON.stringify(exported).includes('Cast on 4 sts.'));
  });
  await step('operator fixture request becomes a source-linked native draft only after choosing wording',async()=>{
    const current=await state(admin);
    await api(admin,'PUT','/api/import-ai/local-policy',{operation_id:id(),version:current.local_policy.version,origins:[...current.local_policy.origins,'http://ai-fixture.test:8081']});
    const connection=await api(admin,'POST','/api/import-ai/connections',{operation_id:id(),scope:'personal',config:{name:'Controlled import fixture',provider:'openai_compatible',
      base_url:'http://ai-fixture.test:8081',model:'structured',response_mode:'json_schema',billing:'local',currency:'USD',input_rate:null,output_rate:null,rate_date:null,output_limit:4096,enabled:true}});
    const staged=await api(admin,'POST','/api/import/text',{title:'Invented assisted pattern',text:'Cast on 4 sts.\nRow 1: Knit four stitches (4 sts).\n'+Array.from({length:13},(_,i)=>`Row ${i+2}: k4 (4 sts).`).join('\n'),format:'plain'});
    facts.assistedRecipe=(await api(admin,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Invented assisted pattern'})).recipe_id;
    await api(admin,'POST',`/api/recipes/${facts.assistedRecipe}/native-import/start`,{operation_id:id(),settings:{craft:'knitting',language:'en',terminology:'us'}});
    await poll(async()=>((await api(admin,'GET',`/api/recipes/${facts.assistedRecipe}/native-import`)).run)?.state==='review');
    await pattern(admin,facts.assistedRecipe);await askAi(admin);let form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);
    await options(form);await form.locator('[name=ai-passage-count]').fill('12'); // Keep the existing two-batch regression.
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[name=send-confirm]').check();
    proxy.lose(e=>e.method==='POST'&&/\/consents\/[^/]+\/confirm$/.test(e.url),1);
    await form.getByRole('button',{name:'Send this request',exact:true}).click();
    await poll(async()=>{
      if(await admin.locator('[data-ai-suggestions] [data-ai-suggestion]').count())return 'done';
      if(await form.locator('[role=alert]').count())return 'retry';
      if(await admin.locator('[data-ai-suggestions]').count()){
        const attempt=(await api(admin,'GET','/api/import-ai/usage')).attempts.find(x=>x.billing==='local');
        if(attempt&&['failed','cancelled'].includes(attempt.state))assert.fail(JSON.stringify({state:attempt.state,code:attempt.failure_code}));
      }
      return null;
    });
    if(await form.locator('[role=alert]').count())await form.getByRole('button',{name:'Send this request',exact:true}).click();
    form=box(admin);await form.locator('[data-ai-suggestion]').first().waitFor();
    facts.assistedAttempt=query(container,'SELECT attempt_id FROM ai_import_results')[0][0];
    const result=await poll(async()=>{const value=await api(admin,'GET',`/api/import-ai/attempts/${facts.assistedAttempt}`);return value.result?.draft.status==='open'&&value;});
    assert.equal(result.attempt.state,'succeeded');assert.equal(result.result.draft.version,1);assert(result.result.entries.some(e=>e.text.includes('k4')));
    assert.deepEqual(result.result.passages,{first:1,last:12,total:15});
    assert.equal(query(container,'SELECT COUNT(*) FROM pattern_revision_native WHERE source_revision_id=?',result.result.draft.revision_id)[0][0],0);
    const first=form.locator('[data-ai-suggestion]').first();assert((await first.innerText()).includes('Original wording'));
    const fragment=form.locator('[data-ai-suggestion]').filter({hasText:'Original full instruction'});assert.equal(await fragment.count(),1);
    await fragment.locator('summary').click();assert((await fragment.innerText()).includes('Row 1: Knit four stitches (4 sts).'));
    assert(await form.getByRole('button',{name:'Use chosen suggestions',exact:true}).isDisabled());
    for(const check of await form.locator('[data-ai-suggestion] input[type=checkbox]').all())await check.check();
    assert(await form.getByRole('button',{name:'Preview next part',exact:true}).isDisabled());
    await form.getByRole('button',{name:'Use chosen suggestions',exact:true}).click();
    await form.locator('[data-ai-suggestions]').waitFor({state:'detached'});
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts WHERE billing=?','local')[0][0],1);
    await form.getByRole('button',{name:'Back',exact:true}).click();await form.getByRole('button',{name:'Preview next part',exact:true}).click();
    form=box(admin);await form.locator('[name=ai-first-passage]').waitFor();assert.equal(await form.locator('[name=ai-first-passage]').inputValue(),'13');
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();assert((await form.locator('[data-ai-passage-range]').innerText()).includes('13–15 / 15'));
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts WHERE billing=?','local')[0][0],1);
    await form.locator('[name=send-confirm]').check();await form.getByRole('button',{name:'Send this request',exact:true}).click();
    form=box(admin);await form.locator('[data-ai-suggestion]').first().waitFor();assert.equal(await form.locator('[data-ai-suggestion]').count(),3);
    const beforeResume=query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0];
    await form.getByRole('button',{name:'Close',exact:true}).click();
    await pattern(admin,facts.assistedRecipe);
    await moreTools(admin);await admin.locator('[data-ai-resume]').click();
    form=box(admin);await form.locator('[data-ai-suggestion]').first().waitFor();
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0],beforeResume,'resuming never sends another provider request');
    await form.locator('[data-ai-try-all]').click();await form.locator('[data-ai-suggestions]').waitFor({state:'detached'});
    const applied=await api(admin,'GET',`/api/import-ai/attempts/${facts.assistedAttempt}`);
    const draft=await api(admin,'GET',`/api/native-drafts/${applied.result.draft.id}/document`);assert.equal(draft.document.summary.blocking,0);assert.equal(draft.draft.status,'open');
    assert.equal(draft.version,3);assert.equal(draft.document.review.corrections.length,15);
    await form.locator('.import-guide-options summary').click();
    await form.locator('[data-native-mode=guided]').click();
    await form.locator('[data-native-mode=advanced]').waitFor();
    await admin.screenshot({path:path.join(output,'assisted-native-review.png')});
    await form.getByRole('button',{name:'Use this pattern…',exact:true}).click();
    await box(admin).locator('footer button[type=submit]').click();
    await admin.locator('[data-native-result] [data-native-reader]').waitFor();
    const finished=(await api(admin,'GET',`/api/recipes/${facts.assistedRecipe}/native-import`)).run;
    assert.equal(finished.state,'approved');facts.assistedRevision=finished.approved_revision_id;
    assert.equal(await admin.locator('.project-dialog[role=dialog]:not([inert])').count(),0,'saving returns from resumed help to the native pattern');
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts WHERE billing=?','local')[0][0],2);
    assert.equal((await state(page)).personal.some(x=>x.id===connection.id),false);
    facts.assistedConnection=connection.id;
  });
  await step('no useful changes shows an honest result and keeps the native source unchanged',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,config:{...connection.config,enabled:true,model:'no-changes'}});
    const run=(await api(admin,'GET',`/api/recipes/${facts.assistedRecipe}/native-import`)).run;
    const shown=await api(admin,'POST',`/api/recipes/${facts.assistedRecipe}/import-ai/preview`,{operation_id:id(),extraction_id:run.extraction_id,
      connection_id:connection.id,craft:'knitting',language:'en',terminology:'us'});
    const receipt=await api(admin,'POST',`/api/import-ai/consents/${shown.id}/confirm`,{operation_id:id(),consent_sha256:shown.consent_sha256,confirm:true});
    const result=await poll(async()=>{const value=await api(admin,'GET',`/api/import-ai/attempts/${receipt.id}`);return value.result?.draft.status==='open'&&value;});
    assert.equal(result.attempt.state,'succeeded');assert.deepEqual(result.result.entries,[]);
    const before=await api(admin,'GET',`/api/native-drafts/${result.result.draft.id}/document`);
    await settings(admin,true,'personal','usage');await admin.locator(`[data-ai-attempt="${receipt.id}"]`).getByRole('button',{name:'View suggestions',exact:true}).click();
    let form=box(admin);await form.locator('[data-ai-no-changes]').waitFor();assert.equal(await form.getByRole('button',{name:'Use chosen suggestions',exact:true}).count(),0);
    await admin.setViewportSize({width:320,height:844});assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
    await admin.screenshot({path:path.join(output,'no-changes-320.png')});await admin.setViewportSize({width:1280,height:900});
    await form.getByRole('button',{name:'Open my draft',exact:true}).click();await form.locator('[data-ai-suggestions]').waitFor({state:'detached'});
    const after=await api(admin,'GET',`/api/native-drafts/${result.result.draft.id}/document`);assert.equal(after.document_sha256,before.document_sha256);
    assert.equal(query(container,'SELECT COUNT(*) FROM pattern_revision_native WHERE source_revision_id=?',result.result.draft.revision_id)[0][0],1);
    await form.locator(':scope > header > .project-icon-button').click();
  });
  await step('source facts and assembly become native content only after explicit choices',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'native-tools',response_mode:'native_tools',thinking:'off'}});
    const text='2 balls of Invented Cotton in Moss.\n13 sts and 8 rows to 10 cm square.\nUS terms.\nMagic ring.\nRound 1: 4 sc in ring (4 sts).\nSew the side seams and weave in the ends.';
    const staged=await api(admin,'POST','/api/import/text',{title:'Invented document plan',text,format:'plain'});
    const recipe=(await api(admin,'POST',`/api/import/confirm/${staged.recipe_id}`,{title:'Invented document plan'})).recipe_id;
    await api(admin,'POST',`/api/recipes/${recipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const r=(await api(admin,'GET',`/api/recipes/${recipe}/native-import`)).run;return r?.state==='review'&&r;});
    const before=await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`);
    await pattern(admin,recipe);await askAi(admin);let form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);
    await options(form);await form.locator('[name=ai-craft]').selectOption('crochet');await form.locator('[name=ai-terms]').selectOption('us');
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[name=send-confirm]').check();
    await form.getByRole('button',{name:'Send this request',exact:true}).click();form=box(admin);
    await form.locator('[data-ai-suggestion]').first().waitFor();assert.equal(await form.locator('[data-ai-suggestion]').count(),3);
    assert.equal(await form.getByRole('heading',{name:'Suggested pattern details',exact:true}).count(),2);
    assert.equal(await form.getByRole('heading',{name:'Assembly or finishing step',exact:true}).count(),1);
    assert.equal((await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`)).document_sha256,before.document_sha256);
    for(const input of await form.locator('[data-ai-suggestion] input[type=checkbox]').all())await input.check();
    const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`),items=after.document.sections.flatMap(s=>s.items);
    assert.deepEqual(after.document.source,before.document.source);assert.equal(after.document.summary.blocking,0);
    assert.equal(after.draft.approved_revision_id,null);assert.deepEqual(items.find(n=>n.type==='row').computed,[4]);
    assert(items.some(n=>n.field==='materials'&&n.text==='Materials: 2 balls of Invented Cotton in Moss.'));
    assert(items.some(n=>n.type==='work'&&n.status==='reviewed'&&n.text==='Sew the side seams and weave in the ends.'));
    await admin.screenshot({path:path.join(output,'native-document-details.png')});await form.locator(':scope > header > .project-icon-button').click();
  });
  await step('source image crops are previewed before consent and accompany one chosen native import',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'structured',response_mode:'json_schema'}});
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12);c.drawString(60,750,'Cast on 4 sts.');c.drawString(60,725,'Row 1: Knit four stitches (4 sts).');c.setFillColorRGB(1,0,0);c.rect(80,650,100,40,fill=1);c.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await admin.request.post(base+'/api/recipes',{headers:await token(admin.context()),multipart:{title:'Invented image context',files:{name:'image-context.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());const recipe=(await upload.json()).id;
    await api(admin,'POST',`/api/recipes/${recipe}/native-import/start`,{operation_id:id(),settings:{craft:'knitting',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const value=(await api(admin,'GET',`/api/recipes/${recipe}/native-import`)).run;return value?.state==='review'&&value;});
    await pattern(admin,recipe);await askAi(admin);let form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);
    assert.equal(await form.locator('[data-ai-image-choice]').count(),0);
    const attempts=query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0];
    await form.locator('[name=ai-include-images]').check();await form.locator('[data-ai-image-choice] img').waitFor();
    const originalImage=form.locator('[data-ai-image-choice] img');await originalImage.scrollIntoViewIfNeeded();const bounds=await originalImage.boundingBox();
    await admin.mouse.move(bounds.x+bounds.width*.1,bounds.y+bounds.height*.1);await admin.mouse.down();
    await admin.mouse.move(bounds.x+bounds.width*.6,bounds.y+bounds.height*.3);await admin.mouse.up();
    assert(Math.abs(Number(await form.locator('[name=ai-image-0-left]').inputValue())-10)<1);
    assert(Math.abs(Number(await form.locator('[name=ai-image-0-bottom]').inputValue())-30)<1);
    await form.locator('[name=ai-image-0-left]').fill('5');await form.locator('[name=ai-image-0-top]').fill('5');
    await form.locator('[name=ai-image-0-right]').fill('65');await form.locator('[name=ai-image-0-bottom]').fill('25');
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-images] img').waitFor();
    assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0],attempts);
    assert.equal(await form.locator('[data-ai-request-images] img').count(),1);
    const saved=query(container,'SELECT c.payload_json,i.images_json FROM ai_import_consents c JOIN ai_import_consent_images i ON i.consent_id=c.id WHERE c.recipe_id=?',recipe)[0];
    const preview={...JSON.parse(saved[0]),images:JSON.parse(saved[1])};
    assert.equal(preview.input.scope.text_only,false);assert.deepEqual(preview.images[0].crop,[.05,.05,.65,.25]);
    assert.equal(await form.locator('[data-ai-request-images] img').getAttribute('src'),'data:image/png;base64,'+preview.images[0].image.base64);
    assert.equal(preview.input.library.schema,'stitch-import-library/12');
    assert.equal(preview.images[0].context.status,'text');
    const textEvidence=form.locator('[data-ai-image-text]');
    await textEvidence.locator('summary').click();
    assert.deepEqual(await textEvidence.locator('li').allTextContents(),preview.images[0].context.lines.map(line=>line.text));
    assert((await textEvidence.innerText()).includes('Knit four stitches'));
    await admin.setViewportSize({width:320,height:844});assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
    await admin.screenshot({path:path.join(output,'source-image-consent-320.png')});
    assert(await form.getByRole('button',{name:'Send this request',exact:true}).isDisabled());
    await form.locator('[name=send-confirm]').check();await form.getByRole('button',{name:'Send this request',exact:true}).click();
    await form.locator('[data-ai-suggestion]').first().waitFor();assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_attempts')[0][0],attempts+1);
    for(const input of await form.locator('[data-ai-suggestion] input[type=checkbox]').all())await input.check();
    const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`);
    assert.deepEqual(after.document.sections.flatMap(s=>s.items).find(n=>n.type==='row').computed,[4]);assert.equal(after.draft.approved_revision_id,null);
    await form.locator(':scope > header > .project-icon-button').click();await admin.setViewportSize({width:1280,height:860});
  });
  await step('source-built readings stay clearly labelled when the model supplies no wording',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'no-source-wording',response_mode:'json_schema'}});
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12)\nfor y,t in [(750,'rd round'),(728,'X single crochet'),(706,'V 2 stitches into 1 stitch')]:c.drawString(60,y,t)\nc.showPage();c.setFont('Helvetica',12)\nfor y,t in [(750,'Ch 8.'),(728,'1. rd: (3X, V) 2 times (= 10 sts)'),(706,'2. rd: 10X (= 10 sts)'),(684,'3. rd: in every stitch of the round before 2X (= 20 sts)')]:c.drawString(60,y,t)\nc.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await admin.request.post(base+'/api/recipes',{headers:await token(admin.context()),multipart:{title:'Invented source legend',files:{name:'source-legend.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());const recipe=(await upload.json()).id;
    await api(admin,'POST',`/api/recipes/${recipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const value=(await api(admin,'GET',`/api/recipes/${recipe}/native-import`)).run;return value?.state==='review'&&value;});
    const original=await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`);
    await pattern(admin,recipe);await askAi(admin);const form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);
    await form.locator('[name=ai-include-images]').check();await form.locator('[data-ai-image-choice] img').waitFor();
    for(const [field,value] of Object.entries({left:'5',top:'5',right:'65',bottom:'25'}))await form.locator(`[name=ai-image-0-${field}]`).fill(value);
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-images] img').waitFor();
    await form.locator('[data-ai-source-tools-hint]').waitFor();
    await form.locator('[name=send-confirm]').check();await form.getByRole('button',{name:'Send this request',exact:true}).click();
    await form.locator('[data-ai-source-built]').first().waitFor();assert.equal(await form.locator('[data-ai-source-built]').count(),3);
    assert((await form.innerText()).includes('AI did not review this reading'));
    await admin.setViewportSize({width:320,height:844});await form.locator('[data-ai-source-built]').first().scrollIntoViewIfNeeded();
    assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
    await admin.screenshot({path:path.join(output,'source-built-reading-320.png')});
    for(const input of await form.locator('[data-ai-suggestion] input[type=checkbox]').all())await input.check();
    const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`);
    assert.deepEqual(after.document.source,original.document.source);assert.equal(after.draft.approved_revision_id,null);
    assert(after.document.review.corrections.every(change=>change.reason.startsWith('Source legend reading chosen.')));
    assert.deepEqual(after.document.sections.flatMap(s=>s.items).filter(n=>n.type==='row').map(n=>n.computed),[[10],[10],[20]]);
    await form.locator(':scope > header > .project-icon-button').click();await admin.setViewportSize({width:1280,height:860});
  });
  await step('a chosen custom stitch becomes readable native work with unchecked counts',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'custom-work',response_mode:'json_schema'}});
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12)\nfor y,t in [(750,'rd round'),(728,'X single crochet'),(706,'Z petal stitch'),(650,'Chain 7.'),(625,'1. rd: 2X, 1Z, 2X (= 5 sts)')]:c.drawString(60,y,t)\nc.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await admin.request.post(base+'/api/recipes',{headers:await token(admin.context()),multipart:{title:'Invented custom stitch',files:{name:'custom.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());facts.interpretedRecipe=(await upload.json()).id;
    await api(admin,'POST',`/api/recipes/${facts.interpretedRecipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const v=(await api(admin,'GET',`/api/recipes/${facts.interpretedRecipe}/native-import`)).run;return v?.state==='review'&&v;});
    facts.interpretedDraft=run.draft_id;const original=await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`);
    await pattern(admin,facts.interpretedRecipe);await askAi(admin);const form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);await form.locator('[name=ai-include-images]').check();
    await form.locator('[data-ai-image-choice] img').waitFor();
    for(const [field,value] of Object.entries({left:'5',top:'5',right:'70',bottom:'25'}))await form.locator(`[name=ai-image-0-${field}]`).fill(value);
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-images] img').waitFor();
    await form.locator('[name=send-confirm]').check();await form.getByRole('button',{name:'Send this request',exact:true}).click();
    await form.locator('[data-ai-interpreted-work]').waitFor();const card=form.locator('[data-ai-suggestion]:has([data-ai-interpreted-work])');
    assert((await card.innerText()).includes('Round 1: sc 2, make 1 petal stitch, sc 2 (5 sts)'));
    await admin.setViewportSize({width:320,height:844});await card.scrollIntoViewIfNeeded();
    assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await admin.screenshot({path:path.join(output,'interpreted-native-work-320.png')});
    await card.locator('input[type=checkbox]').check();const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`);
    assert.deepEqual(after.document.source,original.document.source);assert.equal(after.draft.approved_revision_id,null);
    const row=after.document.sections.flatMap(s=>s.items).find(n=>n.type==='row');assert.deepEqual(row.computed,[null]);
    assert.equal(row.clauses.find(n=>n.type==='work').text,'make 1 petal stitch');
    facts.interpretedDraft=chosen;facts.interpretedSource=after.document.source;
    await form.locator(':scope > header > .project-icon-button').click();await admin.setViewportSize({width:1280,height:860});
  });
  await step('source shortened rows and markers stay in chosen native work',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'qualified-sequence',response_mode:'json_schema'}});
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12)\nfor y,t in [(750,'rd round'),(728,'sr shortened row'),(706,'X single crochet'),(650,'Chain 4.'),(625,'37 - 39. rd: 4X (= 5 sts)'),(600,'40. sr: 4X, turn (= 4 sts)'),(575,'41. rd*: 4X (= 4 sts)'),(550,'* Keep the stitch marker at the displaced end.')]:c.drawString(60,y,t)\nc.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await admin.request.post(base+'/api/recipes',{headers:await token(admin.context()),multipart:{title:'Invented qualified work',files:{name:'qualified.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());facts.qualifiedRecipe=(await upload.json()).id;
    await api(admin,'POST',`/api/recipes/${facts.qualifiedRecipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const v=(await api(admin,'GET',`/api/recipes/${facts.qualifiedRecipe}/native-import`)).run;return v?.state==='review'&&v;});
    facts.qualifiedDraft=run.draft_id;const original=await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`);
    await pattern(admin,facts.qualifiedRecipe);await askAi(admin);const form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);await form.locator('[name=ai-include-images]').check();
    await form.locator('[data-ai-image-choice] img').waitFor();
    for(const [field,value] of Object.entries({left:'5',top:'5',right:'85',bottom:'42'}))await form.locator(`[name=ai-image-0-${field}]`).fill(value);
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-images] img').waitFor();
    await form.locator('[data-ai-source-tools-hint]').waitFor();await form.locator('[name=send-confirm]').check();
    await form.getByRole('button',{name:'Send this request',exact:true}).click();await form.locator('[data-ai-interpreted-work]').first().waitFor();
    const work=form.locator('[data-ai-suggestion]:has([data-ai-interpreted-work])');assert.equal(await work.count(),2);
    assert((await work.nth(0).innerText()).includes('Shortened row 40: 4 sc, turn (4 sts)'));
    assert((await work.nth(1).innerText()).includes('Round 41*: 4 sc (4 sts)'));
    await admin.setViewportSize({width:320,height:844});await work.nth(0).scrollIntoViewIfNeeded();
    assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await admin.screenshot({path:path.join(output,'qualified-native-work-320.png')});
    for(const input of await work.locator('input[type=checkbox]').all())await input.check();
    await form.locator('[data-ai-suggestion]').filter({hasText:'Rounds 37-39:'}).locator('input[type=checkbox]').check();
    const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`);
    assert.deepEqual(after.document.source,original.document.source);assert.equal(after.draft.approved_revision_id,null);
    const nodes=after.document.sections.flatMap(s=>s.items);
    assert.deepEqual(nodes.filter(n=>n.type==='work').map(n=>n.text),['Shortened row 40: 4 sc, turn (4 sts)','Round 41*: 4 sc (4 sts)\n* Keep the stitch marker at the displaced end.']);
    assert(nodes.some(n=>n.type==='prose'&&n.text.includes('displaced end')));assert(after.document.diagnostics.some(d=>d.code==='count_mismatch'));
    facts.qualifiedDraft=chosen;facts.qualifiedSource=after.document.source;
    await form.locator(':scope > header > .project-icon-button').click();await admin.setViewportSize({width:1280,height:860});
  });
  await step('ordered source work keeps conditions and compound symbol choices through native selection',async()=>{
    const connection=(await state(admin)).personal.find(x=>x.id===facts.assistedConnection);
    await api(admin,'PUT',`/api/import-ai/connections/${connection.id}`,{operation_id:id(),version:connection.version,
      config:{...connection.config,enabled:true,model:'source-slots',response_mode:'json_schema'}});
    const pdf=execFileSync('docker',['exec',container,'python','-B','-c',
      "import io,sys;from reportlab.pdfgen import canvas;v=io.BytesIO();c=canvas.Canvas(v);c.setFont('Helvetica',12)\nfor y,t in [(800,'rd round'),(780,'sr shortened row'),(760,'X single crochet'),(740,'O chain'),(720,'slip stitch'),(700,'crochet 1 slip stitch into the previous slip stitch'),(640,'Chain 9.'),(615,'6. rd: 7X \\u00b7 (continue into the stitches below) 2X (= 9 sts)'),(590,'7. sr: \\u00b7 7X \\u00b7 1 \\u00b7 1O \\u00b7 turn (= 9 sts)'),(565,'8. rd: 5X (= 4 sts)')]:c.drawString(40,y,t)\nc.showPage();c.save();sys.stdout.buffer.write(v.getvalue())"]);
    const upload=await admin.request.post(base+'/api/recipes',{headers:await token(admin.context()),multipart:{title:'Invented ordered source',files:{name:'ordered.pdf',mimeType:'application/pdf',buffer:pdf}}});
    assert(upload.ok(),await upload.text());facts.orderedRecipe=(await upload.json()).id;
    await api(admin,'POST',`/api/recipes/${facts.orderedRecipe}/native-import/start`,{operation_id:id(),settings:{craft:'crochet',language:'en',terminology:'us'}});
    const run=await poll(async()=>{const v=(await api(admin,'GET',`/api/recipes/${facts.orderedRecipe}/native-import`)).run;return v?.state==='review'&&v;});
    facts.orderedDraft=run.draft_id;const original=await api(admin,'GET',`/api/native-drafts/${run.draft_id}/document`);
    await pattern(admin,facts.orderedRecipe);await askAi(admin);const form=box(admin);
    await form.locator('[name=ai-connection]').selectOption(connection.id);await form.locator('[name=ai-include-images]').check();
    await form.locator('[data-ai-image-choice] img').waitFor();
    for(const [field,value] of Object.entries({left:'3',top:'3',right:'98',bottom:'40'}))await form.locator(`[name=ai-image-0-${field}]`).fill(value);
    await form.getByRole('button',{name:'Preview the request',exact:true}).click();await form.locator('[data-ai-request-images] img').waitFor();
    await form.locator('[name=send-confirm]').check();await form.getByRole('button',{name:'Send this request',exact:true}).click();
    await form.locator('[data-ai-interpreted-work]').first().waitFor();
    const card=form.locator('[data-ai-suggestion]').filter({hasText:'Shortened row 7: crochet 1 slip stitch into the previous slip stitch'});
    assert.equal(await card.count(),1);assert((await card.innerText()).includes('7 sc, 1 slip stitch, ch 1, turn (9 sts)'));
    await admin.setViewportSize({width:320,height:844});await card.scrollIntoViewIfNeeded();
    assert(await admin.evaluate(()=>document.body.scrollWidth<=innerWidth+1));await admin.screenshot({path:path.join(output,'ordered-source-work-320.png')});
    for(const label of ['Round 6:','Shortened row 7:','Round 8:'])await form.locator('[data-ai-suggestion]').filter({hasText:label}).locator('input[type=checkbox]').check();
    const chosen=await applyChosen(admin,form);assert.equal(chosen,run.draft_id,'accepted suggestions update the current import draft');
    const after=await api(admin,'GET',`/api/native-drafts/${chosen}/document`);
    assert.deepEqual(after.document.source,original.document.source);assert.equal(after.draft.approved_revision_id,null);
    const nodes=after.document.sections.flatMap(s=>s.items);
    assert.equal(nodes.find(n=>n.type==='work').text,'Shortened row 7: crochet 1 slip stitch into the previous slip stitch, 7 sc, 1 slip stitch, ch 1, turn (9 sts)');
    assert.deepEqual(nodes.filter(n=>n.type==='row').map(n=>n.computed),[[null],[5]]);
    assert(nodes.find(n=>n.type==='row').clauses.some(n=>n.type==='work'&&n.text.includes('continue into the stitches below')));
    assert(after.document.diagnostics.some(d=>d.code==='count_mismatch'));facts.orderedDraft=chosen;facts.orderedSource=after.document.source;
    await form.locator(':scope > header > .project-icon-button').click();await admin.setViewportSize({width:1280,height:860});
  });
  await step('a held settings body cannot show the previous person’s private connection',async()=>{
    let release;const hold=new Promise(resolve=>{release=resolve;}),rule={match:e=>e.method==='GET'&&e.url==='/api/import-ai/settings',times:1,hold};proxy.rules.push(rule);
    await page.reload();await settings(page,false);
    await poll(()=>rule.times===0);
    try{await page.context().clearCookies();await page.goto(base);await signIn(page,ben);}finally{release();}
    await settings(page);assert(!(await page.locator('[data-import-ai-settings]').innerText()).includes('Private import connection'));
    assert.deepEqual((await state(page)).personal,[]);
  });
  await step('six languages, phone widths, dark mode and the real rate/key form',async()=>{
    const reader=await open(browser,ana);
    for(const language of['en','de','fr','es','hu','no'])for(const width of[390,320]){
      await api(reader,'PUT','/api/auth/settings',{language,theme:width===320?'dark':'light',currency:'USD',colour_theme:'studio'});
      await reader.setViewportSize({width,height:844});await reader.reload();await settings(reader);
      const card=reader.locator(`[data-import-ai-connection="${facts.personal}"]`);await card.locator('button:has(svg.lucide-pencil)').click();
      const form=box(reader);await form.locator('[name=api_key]').waitFor();assert.equal(await form.locator('[name=api_key]').inputValue(),'');
      const measured=await reader.evaluate(()=>[document.body.scrollWidth,innerWidth,...Array.from(document.querySelectorAll('.project-dialog')).flatMap(e=>[e.scrollWidth,e.clientWidth])]);
      assert(measured[0]<=measured[1]+1,JSON.stringify(measured));for(let i=2;i<measured.length;i+=2)assert(measured[i]<=measured[i+1]+1,JSON.stringify(measured));
      assert(!(await form.innerText()).includes('importAi'));
      await reader.screenshot({path:path.join(output,`settings-${language}-${width}.png`)});
      await form.locator(':scope > header > .project-icon-button').click();
    }
  });
  const sourceOwner=await open(browser,ana);
  facts.pendingRequest={operation_id:id(),extraction_id:facts.extraction,connection_id:facts.server,craft:'knitting',language:'en',terminology:'us'};
  facts.pendingPreview=(await api(sourceOwner,'POST',`/api/recipes/${facts.recipe}/import-ai/preview`,facts.pendingRequest)).id;
  facts.personalSaved=(await state(sourceOwner)).personal;facts.operatorSaved=(await state(admin)).personal;facts.serverSaved=(await state(admin)).server;facts.defaultSaved=(await state(admin)).default;facts.limits=(await state(sourceOwner)).limits;
}
async function after(browser){await step('settings and credentials survive recreation, then a managed backup',async()=>{
  const page=await open(browser,ana),admin=await open(browser,owner);assert.deepEqual((await state(page)).personal,facts.personalSaved);assert.deepEqual((await state(admin)).server,facts.serverSaved);
  assert.deepEqual((await state(admin)).personal,facts.operatorSaved);
  assert.deepEqual((await state(admin)).default,facts.defaultSaved);
  assert.equal((await api(admin,'GET',`/api/import-ai/attempts/${facts.assistedAttempt}`)).result.draft.approved_revision_id,facts.assistedRevision);
  await interpretedSurvives(admin);
  assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_consents')[0][0],0);
  facts.pendingRequest.operation_id=id();
  facts.pendingPreview=(await api(page,'POST',`/api/recipes/${facts.recipe}/import-ai/preview`,facts.pendingRequest)).id;
  assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_consents')[0][0],1);
  const count=(await api(admin,'GET','/api/admin/backups')).runs.length;await api(admin,'POST','/api/admin/backups',{});
  const run=await poll(async()=>{const {runs}=await api(admin,'GET','/api/admin/backups');return runs.length>count&&runs[0].status==='succeeded'&&runs[0];});
  const answer=await admin.request.get(target+`/api/admin/backups/${run.id}/download`);assert(answer.ok());fs.writeFileSync(path.join(output,'ai-controls-backup.zip'),await answer.body());
});}
async function restored(browser){await step('restore keeps config and budgets, removes keys, disables connections and clears local approval',async()=>{
  const mine=await state(await open(browser,ana)),shared=await state(await open(browser,owner));assert.deepEqual(mine.limits,facts.limits);assert.deepEqual(mine.local_policy.origins,[]);
  assert.deepEqual(mine.personal.map(x=>x.id),facts.personalSaved.map(x=>x.id));assert.deepEqual(shared.server.map(x=>x.id),facts.serverSaved.map(x=>x.id));
  assert.deepEqual(shared.personal.map(x=>x.id),facts.operatorSaved.map(x=>x.id));
  assert.deepEqual(shared.default,facts.defaultSaved);assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_consents')[0][0],0);
  assert.equal((await api(await open(browser,owner),'GET',`/api/import-ai/attempts/${facts.assistedAttempt}`)).result.draft.approved_revision_id,facts.assistedRevision);
  const recorded=(await api(await open(browser,ana),'GET','/api/import-ai/usage')).attempts.find(x=>x.id===facts.unknownAttempt);assert.equal(recorded.recorded_cost,'0.001000');
  for(const [rows,old] of[[mine.personal,facts.personalSaved],[shared.personal,facts.operatorSaved],[shared.server,facts.serverSaved]])for(let i=0;i<rows.length;i++){
    assert.deepEqual(rows[i].config,old[i].config);assert.equal(rows[i].enabled,false);assert.equal(rows[i].key_set,false);assert(rows[i].version>old[i].version);
  }
  assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_keys')[0][0],0);assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_requests')[0][0],0);
  await interpretedSurvives(await open(browser,owner));
});}
async function interpretedSurvives(page){
  const ordered=await api(page,'GET',`/api/native-drafts/${facts.orderedDraft}/document`);
  assert.deepEqual(ordered.document.source,facts.orderedSource);assert.equal(ordered.draft.approved_revision_id,null);
  assert(ordered.document.sections.flatMap(s=>s.items).some(n=>n.type==='work'&&n.text.includes('into the previous slip stitch, 7 sc, 1 slip stitch, ch 1, turn')));
  const kept=await api(page,'GET',`/api/native-drafts/${facts.interpretedDraft}/document`);
  assert.deepEqual(kept.document.source,facts.interpretedSource);assert.equal(kept.draft.approved_revision_id,null);
  const row=kept.document.sections.flatMap(s=>s.items).find(n=>n.type==='row');assert.deepEqual(row.computed,[null]);
  assert.equal(row.clauses.find(n=>n.type==='work').text,'make 1 petal stitch');
  const qualified=await api(page,'GET',`/api/native-drafts/${facts.qualifiedDraft}/document`);
  assert.deepEqual(qualified.document.source,facts.qualifiedSource);assert.equal(qualified.draft.approved_revision_id,null);
  const steps=qualified.document.sections.flatMap(s=>s.items);
  assert.deepEqual(steps.filter(n=>n.type==='work').map(n=>n.text),['Shortened row 40: 4 sc, turn (4 sts)','Round 41*: 4 sc (4 sts)\n* Keep the stitch marker at the displaced end.']);
  assert.deepEqual(steps.filter(n=>n.type==='row').map(n=>[n.from,n.to,n.computed]),[[37,39,[4]]]);
}
(async()=>{fs.mkdirSync(output,{recursive:true});await new Promise(resolve=>proxy.server.listen(0,'127.0.0.1',resolve));base=`http://127.0.0.1:${proxy.server.address().port}`;const browser=await chromium.launch();
  try{await({earlier,before,after,restored})[phase](browser);assert.deepEqual(errors,[]);if(phase!=='restored')fs.writeFileSync(file,JSON.stringify(facts));console.log(JSON.stringify({phase,steps}));}
  catch(error){await Promise.all(pages.filter(p=>!p.isClosed()).map((p,i)=>p.screenshot({path:path.join(output,`failure-${phase}-${i}.png`)}).catch(()=>{})));throw error;}
  finally{await browser.close();proxy.server.closeAllConnections();proxy.server.close();}
})().catch(error=>{console.error(error);process.exit(1);});
