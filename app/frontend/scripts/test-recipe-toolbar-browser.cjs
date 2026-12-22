// Run after npm ci and npx playwright install chromium.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const path = require('node:path');
const frontend = path.resolve(__dirname, '..');
const server = spawn(process.execPath, [path.join(frontend, 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', '5179', '--strictPort'], { cwd: frontend, stdio: 'ignore', windowsHide: true });
let browser;
process.on('exit', () => server.kill());
const assert = require('node:assert/strict');
(async () => {
 const deadline=Date.now()+20000;
 while(true) { try { const response=await fetch('http://127.0.0.1:5179'); if(response.ok) break; } catch {} if(Date.now()>deadline) throw Error('Vite did not start'); await new Promise(resolve=>setTimeout(resolve,200)); }
 browser=await chromium.launch({headless:true});
 let fixtureLanguage='no', fixtureTheme='light', fixtureText=true, fixtureAI=true, fixtureSource='both';
 const page=await browser.newPage({viewport:{width:390,height:844}});
 const errors=[]; page.on('pageerror',e=>errors.push(e.message));
 // ST-157: a pattern opens to reading. This suite is about the authoring chrome (sources, surfaces, the reader's own
 // bar), so its page opens in Edit; the reading view has its own section at the end.
 const stub = page => page.route('**/src/App.jsx*',async route=>{ const original=await (await route.fetch()).text(); const contextPath=original.match(/from "([^"]*AppContext[^"]*)"/)[1]; return route.fulfill({contentType:'application/javascript',body:
   "import React from '/node_modules/.vite/deps/react.js'; import {AppProvider,useApp} from 'CONTEXT_PATH'; import RecipeViewer from '/src/pages/RecipeViewer.jsx'; import AppShell from '/src/components/AppShell.jsx'; const SignedIn=({children})=>useApp().loading?null:children; export default function App(){const [recipe,setRecipe]=React.useState(true);return React.createElement(AppProvider,null,React.createElement(SignedIn,null,React.createElement(AppShell,{activeView:recipe?'recipes':'home',recipeMode:recipe,onNavigate:()=>setRecipe(false),onRecipeBack:()=>setRecipe(false)},recipe?React.createElement(RecipeViewer,{recipeId:'qa',initialMode:window.QA_MODE||'edit',onBack:()=>setRecipe(false)}):React.createElement('div',{className:'surface-home'},'Home'))));}".replace("CONTEXT_PATH",contextPath)});});
 const served = page => page.route('**/api/**', async route=>{
  const p=new URL(route.request().url()).pathname;
  if (/pdf-pages\/|images\//.test(p)) return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="900"><rect width="600" height="900" fill="#faf5ed"/><text x="30" y="80" font-size="28">Knitting pattern test page</text></svg>'});
  let data={};
  if(p==='/api/recipes/qa') data={id:'qa',title:'QA recipe',file_type:fixtureSource==='pdf'?'pdf':'images',has_pdf:fixtureSource!=='images',has_images:fixtureSource!=='pdf',images:fixtureSource==='pdf'?[]:['one.jpg','two.jpg'],tags:[],categories:[],project_status:'not_started',sessions:[]};
  else if(p.endsWith('/pdf-pages')) data={pages:['one.jpg','two.jpg','three.jpg']};
  else if(p.endsWith('/annotations')) data=[];
  else if(p.includes('/annotations/')) data=[];
  else if(p.endsWith('/text-version')) data={exists:fixtureText===true,ai_enabled:fixtureAI,is_outdated:true,format_version:'legacy',content_markdown:fixtureText?('# Pattern\n\nKnit every row.\n\n').repeat(80):''};
  else if(p==='/api/auth/me') data={id:'1',username:'QA',language:fixtureLanguage,theme:fixtureTheme};
  else if(p.includes('work-queue')) data={jobs:[]};
  return route.fulfill({json:data});
 });
 await stub(page); await served(page);
 await page.goto('http://127.0.0.1:5179');
 await page.locator('.pdf-page-block canvas').first().waitFor().catch(async e=>{console.log('errors',errors);console.log(await page.locator('body').innerText());throw e;});
 await page.waitForTimeout(800);
 const assertRecipeNav = async () => {
  const result=await page.locator('.mobile-nav--recipe').evaluate(nav=>{
   const back=nav.querySelector('.mobile-nav-back'), style=getComputedStyle(back), bounds=nav.getBoundingClientRect();
   const luminance=color=>color.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
   const a=luminance(style.color), b=luminance(style.backgroundColor);
   return {contrast:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),label:back.textContent,buttons:[...nav.querySelectorAll('.mobile-nav-item-main,.mobile-nav-recipe-split-btn')].map(el=>{const r=el.getBoundingClientRect();return {width:r.width,height:r.height,left:r.left,right:r.right,top:r.top};}),left:bounds.left,right:bounds.right};
  });
  assert(result.contrast>=4.5,'Back contrast '+result.contrast);
  assert(result.label.trim(),'Back has a visible label');
  assert.equal(result.buttons.length,5,'five balanced reader actions');
  for(const [i,button] of result.buttons.entries()) {
   assert(button.width>=44 && button.height>=44,'touch target '+JSON.stringify(button));
   assert(button.left>=result.left && button.right<=result.right,'action stays inside bar');
   if(i) assert(button.left>=result.buttons[i-1].right && Math.abs(button.top-result.buttons[0].top)<1,'actions form one aligned row');
  }
 };
 const assertSurface = async (type, selector) => {
  await page.waitForFunction(()=>document.querySelector('meta[name="theme-color"]').content===getComputedStyle(document.documentElement).backgroundColor);
  const surface=await page.evaluate(selector=>{
   const style=el=>getComputedStyle(el);
   const root=style(document.documentElement), body=style(document.body), shell=style(document.querySelector('.app-shell'));
   return {type:document.documentElement.dataset.recipeSurface,root:root.backgroundColor,body:body.backgroundColor,shell:shell.backgroundColor,reader:style(document.querySelector(selector)).backgroundColor,wallpaper:body.backgroundImage,backdrop:getComputedStyle(document.querySelector('.app-shell'),'::before').backgroundImage};
  },selector);
  assert.equal(surface.type,type);
  assert.equal(surface.root,surface.body,'safe areas match the page canvas');
  assert.equal(surface.root,surface.shell,'navigation space matches the page canvas');
  assert.equal(surface.root,surface.reader,'reader matches the surrounding canvas');
  assert.equal(surface.wallpaper,'none','wallpaper hidden while reading');
  assert.equal(surface.backdrop,'none','fixed shell backdrop has no wallpaper');
  await assertRecipeNav();
 };
 await assertSurface('document','.pdf-pages-wrap');
 console.log('errors',errors);
 await page.evaluate(()=>{document.documentElement.style.setProperty('--safe-top','59px');document.documentElement.style.setProperty('--safe-bottom','34px');});
 for (const width of [320,375,390,430,768,844,899,900]) {
  await page.setViewportSize({width,height:width>768?430:844}); await page.waitForTimeout(150);
  const geometry=await page.evaluate(()=>{const v=document.querySelector('.viewer'),r=document.querySelector('.pdf-pages-wrap');return {width:innerWidth,documentWidth:document.documentElement.scrollWidth,viewer:v.getBoundingClientRect().toJSON(),reader:r.getBoundingClientRect().toJSON()};});
  assert(geometry.documentWidth<=width,'horizontal overflow '+width);
  assert(geometry.reader.y>=59,'top safe area '+width);
  assert(geometry.reader.bottom<= (width>768?430:844),'bottom clipping '+width);
  if(width<900) await assertRecipeNav();
  console.log('geometry',JSON.stringify(geometry));
 }
 await page.setViewportSize({width:390,height:844});
 // ST-159: Edit is entered from reading, so the editor bar's first button goes back there.
 assert.equal(await page.locator('.mobile-nav-back').innerText(),'Les');
 assert.equal(await page.locator('.mobile-nav-back').getAttribute('aria-label'),'Tilbake til lesing');
 await page.locator('.mobile-nav--recipe .mobile-nav-collapse').click();
 await page.locator('.mobile-nav-peek').waitFor();
 await page.locator('.mobile-nav-peek').click();
 await page.locator('.mobile-nav-back').waitFor();
 await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
 await page.locator('.mobile-panel--actions.mobile-panel--open').waitFor();
 await page.locator('.mobile-panel--actions .mobile-panel-handle').click();
 await page.locator('.mobile-panel--actions.mobile-panel--open').waitFor({state:'detached'});
 await page.locator('.pdf-pages-wrap').evaluate(el=>{el.dispatchEvent(new WheelEvent('wheel'));el.scrollTop=400;});
 await page.locator('.recipe-reading-compact').waitFor({state:'visible'});
 assert.equal(await page.locator('.recipe-reading-compact button[aria-pressed]').count(),3);
 const before=await page.locator('.pdf-pages-wrap').evaluate(el=>el.scrollTop);
 await page.waitForTimeout(150);
 assert.equal(await page.locator('.pdf-pages-wrap').evaluate(el=>el.scrollTop),before);
 if(process.env.QA_SCREENSHOT) await page.screenshot({path:process.env.QA_SCREENSHOT,fullPage:true});
 await page.locator('.recipe-reading-compact button[aria-pressed]').last().click();
 await page.locator('.text-version-panel').waitFor();
 await page.locator('.recipe-markdown h1').first().waitFor();
 await assertSurface('text','.text-version-panel');
 assert.equal(await page.locator('.recipe-reader-settings:visible').count(),0,'settings hidden by default');
 assert.equal(await page.locator('.recipe-reader-document:visible').count(),0,'document actions hidden by default');
 assert(await page.locator('.recipe-reader-bar').evaluate(el=>el.getBoundingClientRect().height<=56),'compact reader bar');
 await page.locator('[data-reader-panel="appearance"]').click();
 for (let i=0;i<4;i++) await page.locator('.recipe-reader-settings input').press('ArrowRight');
 assert.equal(await page.locator('.recipe-markdown').evaluate(el=>getComputedStyle(el).fontSize),'22px');
 await page.locator('.recipe-reader-settings select').selectOption('2');
 assert.equal(await page.locator('.recipe-markdown').evaluate(el=>getComputedStyle(el).lineHeight),'44px');
 await page.locator('.recipe-reader-settings button').click();
 await page.locator('.recipe-reader .markdown-view').waitFor();
 await page.locator('.recipe-reader-settings button').click();
 await page.locator('.recipe-markdown h1').first().waitFor();
 await page.keyboard.press('Escape');
 assert.equal(await page.locator('[data-reader-panel="appearance"]').getAttribute('aria-expanded'),'false');
 await page.locator('[data-reader-panel="contents"]').click();
 await page.locator('.recipe-reader-contents a').first().waitFor();
 await page.locator('[data-reader-panel="document"]').click();
 assert.equal(await page.locator('.recipe-reader-contents:visible').count(),0,'only one disclosure opens');
 await page.locator('.recipe-reader-document .text-version-warning').waitFor();
 // The editable copy is edited from its own row (the document disclosure keeps the version notes); stale selector.
 await page.locator('.text-version-actions button:has(svg.lucide-pencil)').click();
 await page.locator('.text-version-editor').waitFor();
 await page.locator('.text-version-actions button').filter({hasText:'Avbryt'}).click();
 await page.locator('.recipe-reader-bar').waitFor();
 await page.locator('.recipe-reader-tools button[aria-pressed]').click();
 await page.locator('.recipe-reader--focus').waitFor();
 await page.keyboard.press('Shift+Tab');
 assert(await page.evaluate(()=>document.activeElement.closest('.recipe-reader--focus') && document.activeElement.getClientRects().length>0),'focus stays on visible reader controls');
 await page.keyboard.press('Escape');
 await page.locator('.recipe-reader--focus').waitFor({state:'detached'});
 if(process.env.QA_READER_SCREENSHOT) await page.screenshot({path:process.env.QA_READER_SCREENSHOT,fullPage:true});
 await page.locator('.text-version-panel').evaluate(el=>{el.dispatchEvent(new WheelEvent('wheel'));el.scrollTop=400;});
 await page.locator('.recipe-reading-compact').waitFor({state:'visible'});
 await page.locator('.recipe-reading-compact button[aria-pressed]').first().click();
 await page.locator('.pdf-pages-wrap').waitFor();
 await page.locator('.pdf-pages-wrap').evaluate(el=>{el.dispatchEvent(new WheelEvent('wheel'));el.scrollTop=0;});
 await page.locator('.recipe-reading-compact').waitFor({state:'detached'});
 await page.locator('.recipe-reading-expanded button[aria-pressed]').nth(1).click();
 await page.locator('.image-viewer-main').waitFor();
 await assertSurface('document','.image-viewer-main');
 assert.equal(await page.locator('.recipe-reading-compact').count(),0);
 await page.locator('.recipe-reading-fullscreen').click();
 await page.locator('.image-viewer.fullscreen').waitFor();
 await page.locator('.fullscreen-exit-btn').click();

 for (const language of ['no','en','de','fr','es','hu']) {
  for (const theme of ['light','dark']) {
   fixtureLanguage=language; fixtureTheme=theme;
   await page.reload(); await page.locator('.pdf-page-block canvas').first().waitFor();
   await page.waitForTimeout(800);
   await assertSurface('document','.pdf-pages-wrap');
   console.log('checking', language, theme);
   await page.evaluate(()=>{const style=document.documentElement.style;style.setProperty('--safe-top','59px');style.setProperty('--safe-left','20px');style.setProperty('--safe-right','20px');});
   await page.setViewportSize({width:320,height:844});
   await page.locator('.pdf-pages-wrap').evaluate(el=>{el.dispatchEvent(new WheelEvent('wheel'));el.scrollTop=400;});
   await page.locator('.recipe-reading-compact').waitFor({state:'visible'});
   const bounds=await page.locator('.recipe-reading-compact .recipe-reading-controls').evaluate(el=>({width:el.getBoundingClientRect().width,overflow:el.scrollWidth>el.clientWidth,text:el.textContent}));
   assert(!bounds.overflow && bounds.width<=260, 'compact overflow '+language+' '+theme);
   assert(!bounds.text.includes('readingTextView'), 'missing translation');
   await page.locator('.recipe-reading-compact button[aria-pressed]').last().click();
   await page.locator('.recipe-reader-bar').waitFor();
   await assertSurface('text','.text-version-panel');
   assert(await page.locator('.recipe-reader-bar').evaluate(el=>el.scrollWidth<=el.clientWidth),'reader toolbar overflow '+language+' '+theme);
   await page.locator('[data-reader-panel="appearance"]').click();
   assert(await page.locator('.recipe-reader-settings').evaluate(el=>el.scrollWidth<=el.clientWidth),'reader settings overflow '+language+' '+theme);
   await page.locator('[data-reader-panel="appearance"]').click();
   await page.locator('.recipe-reading-expanded button[aria-pressed]').first().click();
   await page.locator('.pdf-pages-wrap').waitFor();
   await page.locator('.pdf-pages-wrap').evaluate(el=>{el.dispatchEvent(new WheelEvent('wheel'));el.scrollTop=0;});
   await page.locator('.recipe-reading-compact').waitFor({state:'detached'});
   assert(await page.locator('.recipe-reading-expanded .recipe-reading-controls').evaluate(el=>el.scrollWidth<=el.clientWidth), 'expanded overflow '+language);
  }
 }
 await page.locator('.recipe-reading-expanded button[aria-pressed]').last().click();
 for (const width of [768,1024,1440]) {
  await page.setViewportSize({width,height:900});
  await page.locator('.recipe-reader-bar').waitFor();
  assert(await page.locator('.recipe-reader-bar').evaluate(el=>el.scrollWidth<=el.clientWidth),'wide reader toolbar '+width);
 }
 await page.locator('.viewer-mode-tab').first().click();
 await page.setViewportSize({width:390,height:844});
 // An editable copy is offered for every uploaded pattern, so a text view is always one of the choices (stale counts).
 for (const [source,saved,ai,count] of [['pdf',false,false,2],['images',false,false,2],['both',false,false,3],['pdf',true,false,2],['pdf','inside the PDF',false,2],['pdf',false,true,2]]) {
  fixtureSource=source; fixtureText=saved; fixtureAI=ai;
  await page.reload(); await page.locator('.recipe-reading-expanded').waitFor({state:'visible'});
  await page.waitForFunction(expected=>document.querySelectorAll('.recipe-reading-expanded button[aria-pressed]').length===expected,count);
  assert.equal(await page.locator('.recipe-reading-expanded button[aria-pressed]').count(),count,'availability '+[source,saved,ai]);
 }
 assert.deepEqual(errors,[]);
 await page.locator('.mobile-nav-back').click();
 await page.locator('.viewer--read').waitFor();   // ST-159: back to reading first, then out of the pattern
 await page.locator('.viewer-topbar--read .viewer-back:visible').click();
 await page.locator('.surface-home').waitFor();
 assert(await page.evaluate(()=>!document.documentElement.hasAttribute('data-recipe-surface') && getComputedStyle(document.body).backgroundImage!=='none'),'wallpaper restored after leaving the recipe');
 assert.equal(await page.locator('meta[name="theme-color"]').getAttribute('content'),'#f8f4ea','browser tint restored');

 // ── ST-157: reading is what a pattern opens to ────────────────────────────
 // Until now nothing here showed what a person sees before they ask to edit: that the pages come with no cover, drawing,
 // source or crochet chrome around them, that the document itself opens the whole screen while a drag or two fingers
 // keep doing their own work, that the buttons over it go away and come back, and that Edit still has everything.
 fixtureLanguage='en'; fixtureTheme='light'; fixtureText=true; fixtureAI=false; fixtureSource='both';
 const reading=await browser.newContext({viewport:{width:412,height:915},isMobile:true,hasTouch:true,reducedMotion:'reduce'});
 const read=await reading.newPage();
 read.setDefaultTimeout(15000);
 read.on('pageerror',error=>errors.push(error.message));
 await read.addInitScript(()=>{window.QA_MODE='read';});
 await stub(read); await served(read);
 await read.goto('http://127.0.0.1:5179');
 await read.locator('.viewer--read .reading-page img').first().waitFor();
 const readMenuEdit=async tab=>{await tab.locator('[data-viewer-action-menu] > summary').click();await tab.locator('[data-edit-mode]').click();await tab.locator('.mobile-nav--recipe').waitFor();};
 const shotTo=async name=>{ if(process.env.QA_READ_DIR) await read.screenshot({path:require('node:path').join(process.env.QA_READ_DIR,`read-${name}.png`),animations:'disabled'}); };
 for(const gone of ['.set-cover-btn','.annotation-toggle','[data-native-source]','[data-editable-copy]','[data-native-convert]','[data-pdf-zoom]','.recipe-reading-expanded','.mobile-nav--recipe','.pdf-page-block','.image-controls','.pdf-controls']){
  assert.equal(await read.locator(gone).count(),0,gone+' in the reading view');
 }
 assert.equal(await read.locator('.mobile-nav--compact, .mobile-nav--home').count(),1,'the app keeps its own navigation while reading');
 assert.equal(await read.locator('.viewer-topbar--read .viewer-back:visible').count(),1,'one way back to the patterns');
 await shotTo('412');
 // Everything that is not reading waits in one menu, and the crochet tools are not in it.
 await read.locator('[data-viewer-action-menu] > summary').click();
 const items=read.locator('.viewer-action-menu-list');
 for(const item of ['[data-read-source=pdf]','[data-read-source=text]','[data-read-info]','[data-read-notes]','[data-read-project]','[data-read-full]','[data-edit-mode]']) await items.locator(item).waitFor();
 assert.equal(await items.locator('svg.lucide-wrench').count(),0,'the crochet tools in the reading menu');
 // ST-159: reading first, then the project, then one named group for sharing, then the way into My Studio. Writing the
 // pattern (its versions, extraction, chart drafts and Delete) waits behind Edit in My Studio.
 const order=await items.evaluate(list=>['[data-read-info]','[data-read-notes]','[data-read-project]','[data-read-share-group]','[data-edit-mode]']
   .map(selector=>[...list.children].indexOf(list.querySelector(':scope > '+selector))));
 assert(order.every((at,i)=>at>=0&&(!i||at>order[i-1])),'the order of the reading menu: '+order);
 assert.equal(await items.locator('svg.lucide-history, svg.lucide-scan-text, svg.lucide-trash-2, [data-read-chart]').count(),0,'authoring in the reading menu');
 const group=items.locator('[data-read-share-group]');
 assert.equal(await group.getAttribute('open'),null,'the sharing group starts closed');
 assert.equal((await group.locator('> summary').innerText()).trim(),'Share and export');
 assert.equal(await read.locator('[data-share-pattern]:visible, [data-export-pattern]:visible, [data-offer-pattern]:visible').count(),0,'sharing shown before it was asked for');
 assert.equal((await items.locator('[data-edit-mode]').innerText()).trim(),'Edit in My Studio');
 assert.equal(await items.locator('[role=menu], [role=menuitem]').count(),0,'a disclosure, not a menu role');
 await group.locator('> summary').click();
 for(const item of ['[data-share-pattern]','[data-export-pattern]','[data-offer-pattern]']) await group.locator(item).waitFor();
 // Escape closes the group and the menu together and gives the keyboard back to the menu's button.
 await read.keyboard.press('Escape');
 await read.locator('[data-viewer-action-menu][open]').waitFor({state:'detached'});
 assert.equal(await group.getAttribute('open'),null,'the group stayed open behind the closed menu');
 assert(await read.locator('[data-viewer-action-menu] > summary').evaluate(summary=>document.activeElement===summary),'the keyboard is back on More actions');
 // A press beside it closes it too, group and all.
 await read.locator('[data-viewer-action-menu] > summary').click();
 await group.locator('> summary').click();
 await read.locator('.viewer-read-body').click({position:{x:12,y:12}});
 await read.locator('[data-viewer-action-menu][open]').waitFor({state:'detached'});
 assert.equal(await group.getAttribute('open'),null,'the group stayed open after a press beside the menu');
 await read.locator('[data-viewer-action-menu] > summary').click();
 await read.keyboard.press('Escape');
 const touch=await reading.newCDPSession(read);
 const box=await read.locator('.reading-scroll').boundingBox();
 const cx=box.x+box.width/2, cy=box.y+box.height/2;
 const tap=async(x=cx,y=cy)=>{ await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y,id:0}]}); await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]}); await read.waitForTimeout(400); };
 const zoomNow=async()=>Number(await read.locator('.reading-zoom').getAttribute('data-zoom'));
 const placeNow=async()=>read.locator('.reading-scroll').evaluate(element=>element.scrollTop);
 // One finger moves the pages, and moving is not tapping.
 await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:cx,y:cy+150,id:0}]});
 for(const y of [120,80,40,0,-40]) await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:cx,y:cy+y,id:0}]});
 await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
 await read.waitForTimeout(500);
 assert.equal(await read.locator('.reader--immersive').count(),0,'a drag asked for the whole screen');
 assert(await placeNow()>50,'one finger did not move the pages');
 // Two fingers zoom, and they do not ask for the whole screen either.
 const fingers=gap=>[{x:cx-gap,y:cy,id:0},{x:cx+gap,y:cy,id:1}];
 await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:fingers(40)});
 for(const gap of [52,64,76,88]){ await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:fingers(gap)}); await read.waitForTimeout(40); }
 await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
 await read.waitForTimeout(500);
 assert.equal(await read.locator('.reader--immersive').count(),0,'two fingers asked for the whole screen');
 const zoomed=await zoomNow();
 assert(zoomed>1.5,`two fingers zoomed: ${zoomed}`);
 const place=await placeNow();
 // A tap on the document itself: the pattern takes the screen, with its buttons over it.
 await tap();
 await read.locator('.reader--immersive [data-reading-exit]').waitFor();
 assert.equal(await read.locator('.reading-bar[data-reading-controls=shown]').count(),1,'the buttons on the way in');
 // One modest row over the pattern, not a block of them: every button on the same line.
 const barRows=()=>read.locator('.reading-bar[data-immersive]').evaluate(bar=>Math.round(bar.getBoundingClientRect().height/Math.max(1,...[...bar.children].filter(item=>item.getClientRects().length).map(item=>item.getBoundingClientRect().height))));
 assert.equal(await barRows(),1,'the buttons over the pattern took more than one row at 412');
 await shotTo('412-immersive');
 // They go away by themselves, and take no taps while they are away.
 await read.locator('.reading-bar[data-reading-controls=hidden]').waitFor();
 assert.equal(await read.locator('.reading-bar').evaluate(element=>getComputedStyle(element).pointerEvents),'none','the buttons that are away still take taps');
 // One tap brings them back, and the keyboard finds them even while they are away.
 await tap();
 await read.locator('.reading-bar[data-reading-controls=shown]').waitFor();
 await read.locator('.reading-bar[data-reading-controls=hidden]').waitFor();
 await read.locator('[data-reading-exit]').focus();
 await read.locator('.reading-bar[data-reading-controls=shown]').waitFor();
 assert.equal(await read.locator('.reading-bar').evaluate(element=>getComputedStyle(element).pointerEvents),'auto','the buttons the keyboard reached take no taps');
 await read.evaluate(()=>document.activeElement?.blur());
 // A menu that is open keeps them, whatever the time.
 await read.locator('.reader--immersive [data-viewer-action-menu] > summary').click();
 await read.waitForTimeout(3500);
 assert.equal(await read.locator('.reading-bar[data-reading-controls=hidden]').count(),0,'the buttons went away with the menu open');
 // Asked to stay, they stay, and this device remembers it.
 await read.locator('[data-keep-controls=off]').click();
 await read.waitForTimeout(3500);
 assert.equal(await read.locator('.reading-bar[data-reading-controls=shown]').count(),1,'the buttons went away after they were asked to stay');
 assert.equal(await read.evaluate(()=>localStorage.getItem('stitch_reading_controls_v1')),'keep');
 // The way out keeps the place, the zoom and the pages as they were.
 await read.locator('[data-reading-exit]').click();
 await read.locator('.reader--immersive').waitFor({state:'detached'});
 assert.equal(await zoomNow(),zoomed,'the whole screen changed the zoom');
 assert(Math.abs(await placeNow()-place)<=2,'the whole screen moved the reading');
 // The written pattern comes without the editable-copy row, and the pages are where they were on the way back.
 const left=await placeNow();
 await read.locator('[data-viewer-action-menu] > summary').click();
 await read.locator('[data-read-source=text]').click();
 await read.locator('.text-version-panel .recipe-markdown').waitFor();
 assert.equal(await read.locator('.text-version-header').count(),0,'the editable copy is promoted while reading');
 await read.locator('[data-viewer-action-menu] > summary').click();
 await read.locator('[data-read-source=pdf]').click();
 await read.locator('.reading-page img').first().waitFor();
 await read.waitForTimeout(400);
 assert(Math.abs(await placeNow()-left)<=8,`the pages came back at ${await placeNow()} instead of ${left}`);
 assert.equal(await zoomNow(),zoomed,'the other source changed the zoom of the pages');
 // Edit still has all of it: the cover, the drawing and the reader's own bar.
 await read.locator('[data-viewer-action-menu] > summary').click();
 await read.locator('[data-edit-mode]').click();
 await read.locator('.pdf-page-block .set-cover-btn').first().waitFor();
 // ST-159: editing is work in My Studio: the navigation says so, and says so no longer once reading again.
 await read.locator('.desktop-nav-item[data-nav=studio].active').waitFor({state:'attached'});
 assert.equal(await read.locator('.desktop-nav-item.active').count(),1,'one place marked while editing');
 assert.equal(await read.locator('.mobile-nav--recipe [data-back-to-reading]:visible').count(),1,'a visible way back to reading on the phone');
 await read.locator('.annotation-toggle').first().waitFor();
 await read.locator('.mobile-nav--recipe').waitFor();
 await read.locator('[data-pdf-zoom]').waitFor();
 // Back to reading from the phone's own actions, where Edit keeps its menu.
 await read.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
 await read.locator('.mobile-panel--actions.mobile-panel--open [data-read-mode-row]').click();
 await read.locator('.viewer--read .reading-page img').first().waitFor();
 await read.locator('.desktop-nav-item[data-nav=library].active').waitFor({state:'attached'});   // the Studio mark went with Edit
 // And the editor bar's own first button does the same.
 await readMenuEdit(read);
 await read.locator('.mobile-nav--recipe [data-back-to-reading]').click();
 await read.locator('.viewer--read .reading-page img').first().waitFor();
 assert.equal(await read.locator('.desktop-nav-item[data-nav=studio].active').count(),0,'Studio still marked after reading again');
 // The same reading view on a narrow phone and on a desktop.
 for(const [name,size] of [['320',{width:320,height:640}],['desktop',{width:1280,height:860}]]){
  await read.setViewportSize(size);
  await read.waitForTimeout(250);
  assert(await read.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`the reading view is wider than ${name}`);
  assert.equal(await read.locator('.reading-bar:not([data-immersive]):visible').count(),name==='320'?0:1,`the zoom buttons at ${name}`);
  await shotTo(name);
  if(name==='320'){
   await read.locator('[data-viewer-action-menu] > summary').click();
   await read.locator('[data-read-full]').click();
   await read.locator('.reader--immersive [data-reading-exit]').waitFor();
   assert.equal(await barRows(),1,'the buttons over the pattern took more than one row at 320');
   assert(await read.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'the whole screen is wider than 320');
   await shotTo('320-immersive');
   await read.locator('[data-reading-exit]').focus();
   await read.locator('[data-reading-exit]').click();
   await read.locator('.reader--immersive').waitFor({state:'detached'});
  }
 }
 await touch.detach();
 await reading.close();
 console.log('PASS balanced reader navigation, Back contrast and navigation, 44px targets, collapse/actions, continuous PDF/Images/Text surfaces, wallpaper restoration, all locales/themes, fullscreen, and the reading view with its whole screen');
 await browser.close();
})().catch(async e=>{console.error(e); await browser?.close(); process.exitCode=1;}).finally(()=>server.kill());
