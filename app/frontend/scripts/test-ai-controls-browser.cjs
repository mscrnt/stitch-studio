// Import connection settings. Invented keys and endpoints; configuring them sends no provider request.
const assert=require('node:assert/strict'),crypto=require('node:crypto'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const {setUp,addMember,token}=require('./accounts.cjs');
const {startProxy,database:query}=require('./proxy.cjs');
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
async function settings(page,wait=true){
  if(page.viewportSize().width<700){await page.locator('.mobile-nav-item-main').last().click();await page.locator('.app-menu-item:has(svg.lucide-settings)').click();if(await page.locator('.settings-page--section-open').count())await page.locator('.settings-back').click();await page.locator('.settings-mobile-row[data-settings-section="import-ai"]').click();}
  else{await page.locator('.desktop-nav-item:has(svg.lucide-settings)').click();await page.locator('.settings-nav-btn[data-settings-section="import-ai"]').click();}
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
  await step('create one private connection through a lost answer, then set an exact budget',async()=>{
    if(facts.previousConnection){
      const previous=(await state(page)).personal;assert.deepEqual(previous,[facts.previousConnection]);
      await api(page,'POST',`/api/import-ai/connections/${previous[0].id}/remove`,{operation_id:id(),version:previous[0].version});
    }
    assert.deepEqual((await state(page)).personal,[]);await settings(page);
    const form=await fillConnection(page,'Private import connection',facts.secrets[0]);
    proxy.lose(e=>e.method==='POST'&&e.url==='/api/import-ai/connections',1);await submit(page,form);
    let saved=await state(page);assert.equal(saved.personal.length,1);facts.personal=saved.personal[0].id;assert.equal(saved.personal[0].needs,'budget_missing');
    assert(!JSON.stringify(saved).includes(facts.secrets[0]));
    await page.locator('[data-import-ai-settings]').getByRole('button',{name:'Set spending limits',exact:true}).click();
    const budget=box(page);await budget.locator('[name=monthly_limit]').fill('2.123456');await budget.locator('[name=job_limit]').fill('0.5');await submit(page,budget);
    saved=await state(page);assert.equal(saved.limits.monthly_limit,'2.123456');assert.equal(saved.personal[0].needs,null);
    assert.equal(saved.personal[0].tested,false);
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
  await step('private visibility, shared hosted connection and operator-only local models',async()=>{
    assert.deepEqual((await state(admin)).personal,[]);const other=await open(browser,ben);assert.deepEqual((await state(other)).personal,[]);
    await settings(admin);await submit(admin,await fillConnection(admin,'Shared import connection',facts.secrets[1],{server:true}));
    facts.server=(await state(admin)).server[0].id;
    await settings(other);const shared=other.locator(`[data-import-ai-connection="${facts.server}"]`);await shared.waitFor();assert.equal(await shared.locator('button').count(),0);
    assert(!('monthly_limit' in(await state(other)).server[0].config));
    const localSection=admin.locator('[data-import-ai-settings] section').filter({has:admin.getByRole('heading',{name:'Approved local AI servers',exact:true})});
    await localSection.getByRole('button',{name:'Edit',exact:true}).click();const policy=box(admin);await policy.locator('[name=origins]').fill('http://local-ai.example.test:11434');await submit(admin,policy);
    await submit(admin,await fillConnection(admin,'Local import connection','',{local:true}));
    facts.local=(await state(admin)).personal.find(x=>x.config.billing==='local').id;assert.equal((await state(admin)).personal.find(x=>x.id===facts.local).needs,null);
    assert(!(await state(page)).personal.some(x=>x.id===facts.local));assert(!(await state(other)).server.some(x=>x.id===facts.local));
    await page.locator('[data-import-ai-settings]').getByRole('button',{name:'Add connection',exact:true}).click();
    const memberForm=box(page);assert.equal(await memberForm.locator('[name=provider] option[value=ollama]').count(),0);
    assert.equal(await memberForm.locator('[name=billing] option[value=local]').count(),0);await memberForm.getByRole('button',{name:'Close',exact:true}).click();
    const download=page.waitForEvent('download');await page.locator('[data-import-ai-settings] button:has(svg.lucide-download)').click();const downloaded=await download;
    const exported=JSON.parse(fs.readFileSync(await downloaded.path(),'utf8'));assert.equal(exported.connections.length,1);assert(!JSON.stringify(exported).includes(facts.secrets[0]));assert(!JSON.stringify(exported).includes(facts.secrets[1]));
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
      await form.locator('header button').click();
    }
  });
  facts.personalSaved=(await state(await open(browser,ana))).personal;facts.operatorSaved=(await state(admin)).personal;facts.serverSaved=(await state(admin)).server;facts.limits=(await state(await open(browser,ana))).limits;
}
async function after(browser){await step('settings and credentials survive recreation, then a managed backup',async()=>{
  const page=await open(browser,ana),admin=await open(browser,owner);assert.deepEqual((await state(page)).personal,facts.personalSaved);assert.deepEqual((await state(admin)).server,facts.serverSaved);
  assert.deepEqual((await state(admin)).personal,facts.operatorSaved);
  const count=(await api(admin,'GET','/api/admin/backups')).runs.length;await api(admin,'POST','/api/admin/backups',{});
  const run=await poll(async()=>{const {runs}=await api(admin,'GET','/api/admin/backups');return runs.length>count&&runs[0].status==='succeeded'&&runs[0];});
  const answer=await admin.request.get(target+`/api/admin/backups/${run.id}/download`);assert(answer.ok());fs.writeFileSync(path.join(output,'ai-controls-backup.zip'),await answer.body());
});}
async function restored(browser){await step('restore keeps config and budgets, removes keys, disables connections and clears local approval',async()=>{
  const mine=await state(await open(browser,ana)),shared=await state(await open(browser,owner));assert.deepEqual(mine.limits,facts.limits);assert.deepEqual(mine.local_policy.origins,[]);
  assert.deepEqual(mine.personal.map(x=>x.id),facts.personalSaved.map(x=>x.id));assert.deepEqual(shared.server.map(x=>x.id),facts.serverSaved.map(x=>x.id));
  assert.deepEqual(shared.personal.map(x=>x.id),facts.operatorSaved.map(x=>x.id));
  for(const [rows,old] of[[mine.personal,facts.personalSaved],[shared.personal,facts.operatorSaved],[shared.server,facts.serverSaved]])for(let i=0;i<rows.length;i++){
    assert.deepEqual(rows[i].config,old[i].config);assert.equal(rows[i].enabled,false);assert.equal(rows[i].key_set,false);assert(rows[i].version>old[i].version);
  }
  assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_keys')[0][0],0);assert.equal(query(container,'SELECT COUNT(*) FROM ai_import_requests')[0][0],0);
});}
(async()=>{fs.mkdirSync(output,{recursive:true});await new Promise(resolve=>proxy.server.listen(0,'127.0.0.1',resolve));base=`http://127.0.0.1:${proxy.server.address().port}`;const browser=await chromium.launch();
  try{await({earlier,before,after,restored})[phase](browser);assert.deepEqual(errors,[]);if(phase!=='restored')fs.writeFileSync(file,JSON.stringify(facts));console.log(JSON.stringify({phase,steps}));}
  catch(error){await Promise.all(pages.filter(p=>!p.isClosed()).map((p,i)=>p.screenshot({path:path.join(output,`failure-${phase}-${i}.png`)}).catch(()=>{})));throw error;}
  finally{await browser.close();proxy.server.closeAllConnections();proxy.server.close();}
})().catch(error=>{console.error(error);process.exit(1);});
