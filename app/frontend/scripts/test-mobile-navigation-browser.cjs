// Real AppShell controls with lightweight page fixtures; no household data.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const path = require('node:path');
const assert = require('node:assert/strict');
const frontend = path.resolve(__dirname, '..');
const url = 'http://127.0.0.1:5183';
const server = spawn(process.execPath, [path.join(frontend, 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', '5183', '--strictPort'], { cwd: frontend, stdio: 'ignore', windowsHide: true });
process.on('exit', () => server.kill());
let browser;
(async () => {
  const deadline = Date.now() + 20000;
  while (true) {
    try { if ((await fetch(url)).ok) break; } catch {}
    if (Date.now() > deadline) throw Error('Vite did not start');
    await new Promise(resolve => setTimeout(resolve, 200));
  }
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (process.env.QA_FIT_REPORT) await page.addInitScript(() => { window.QA_DEBUG_FIT = true; });
  let language = 'en', theme = 'light';
  await page.route('**/src/App.jsx*', async route => {
    const original = await (await route.fetch()).text();
    const contextPath = original.match(/from "([^"]*AppContext[^"]*)"/)[1];
    await route.fulfill({ contentType: 'application/javascript', body: `
      import React from '/node_modules/.vite/deps/react.js';
      import {AppProvider,useApp} from '${contextPath}';
      import AppShell from '/src/components/AppShell.jsx';
      import Library from '/src/pages/Library.jsx';
      import {LibraryHeading,LibraryPlace,StudioHeading,StudioNav,StudioPlace} from '/src/projects/WorkshopNav.tsx';
      import {primarySection,resolveNavigation} from '/src/projects/navigationModel.ts';
      function Fixture() {
        const {user}=useApp();
        const [view,setView]=React.useState('home'), [tools,setTools]=React.useState(false), [action,setAction]=React.useState(''), [uploads,setUploads]=React.useState(0);
        // As the app does: only the My Library and My Studio buttons' own requests are resolved, to the section each opens.
        return React.createElement(AppShell,{activeView:view,onNavigate:asked=>setView(resolveNavigation(asked)),toolsOpen:tools,onOpenTools:()=>setTools(true),
          onImportRecipe:()=>setAction('import'),onAddYarn:()=>setAction('yarn'),onAddTool:()=>setAction('tool')},
          // ST-165: as App does, My Library's place is given to the pages, whose heading chooses between its collections.
          React.createElement(LibraryPlace.Provider,{value:primarySection(view)==='library'?{view,onNavigate:setView}:null},
          // ST-171: and My Studio's, whose heading chooses its section or asks for the Pattern Editor.
          React.createElement(StudioPlace.Provider,{value:primarySection(view)==='studio'?{view,onNavigate:setView,onPatternEditor:()=>setAction('pattern-editor')}:null},
          React.createElement('div',{className:'surface-view','data-view':view,'data-action':action,'data-uploads':uploads,'data-user':user?.username,style:{padding:view==='recipes'?0:'80px 20px'}},
            primarySection(view)==='studio'&&React.createElement(StudioNav,{onOpenProject:()=>{}}),
            view==='recipes'?React.createElement(Library,{onRecipeClick:()=>{},onUploadClick:()=>{setAction('recipe');setUploads(n=>n+1);}})
              :React.createElement(primarySection(view)==='studio'?StudioHeading:LibraryHeading,null,view),
            view==='calculators'&&React.createElement('button',{className:'surface-tools-open',onClick:()=>setTools(true)},'Open tools'),
            tools&&React.createElement('button',{className:'surface-tools-close',onClick:()=>setTools(false)},'Close tools')))));
      }
      export default function App(){return React.createElement(AppProvider,null,React.createElement(Fixture));}
    ` });
  });
  await page.route('**/api/**', route => {
    const pathname = new URL(route.request().url()).pathname;
    const data = pathname === '/api/auth/me' ? { id: '1', username: 'QA', language, theme }
      : pathname === '/api/setup/status' ? { setup_required: false }
      : ['/api/categories','/api/tags'].includes(pathname) ? []
      : pathname==='/api/pattern-folders' ? {folders:[]}
      : pathname === '/api/recipes' ? { recipes: Array.from({length:40},(_,i)=>({id:'qa-'+i,title:'Test pattern '+i,file_type:'pdf',categories:[],tags:[],project_status:'none',created_date:'2026-11-24'})),total:40,pages:1,page:1 } : {};
    return route.fulfill({ json: data });
  });
  const nav = page.locator('.mobile-nav');
  const main = nav.locator('.mobile-nav-item-main');
  const verify = async selectedIndex => {
    const result = await nav.evaluate(nav => {
      const rect = nav.getBoundingClientRect();
      const luminance = color => color.match(/[\d.]+/g).slice(0, 3).map(Number).map(v => {
        v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
      }).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
      const buttons = [...nav.querySelectorAll('.mobile-nav-item-main,.mobile-nav-main-split-btn')].map(el => {
        const r = el.getBoundingClientRect(), style = getComputedStyle(el), label = getComputedStyle(el.querySelector('span'));
        const text=el.querySelector('span');
        return { left: r.left, right: r.right, top: r.top, width: r.width, height: r.height, visibleLabel: label.opacity !== '0' && label.maxHeight !== '0px', fullLabel: text.scrollWidth<=text.clientWidth, text:text.textContent, active: el.classList.contains('active'), color: style.color, background: style.backgroundColor };
      });
      const active = buttons.find(button => button.active), a = luminance(active.color), b = luminance(active.background);
      return { buttons, left: rect.left, right: rect.right, height: rect.height, contrast: (Math.max(a, b) + .05) / (Math.min(a, b) + .05) };
    });
    assert.equal(result.height, 64);
    assert.equal(result.buttons.length, 4);
    assert(result.contrast >= 4.5, 'selected tab contrast ' + result.contrast);
    assert.equal(result.buttons.filter(button => button.active).length, 1);
    assert(result.buttons[selectedIndex].active);
    for (const [i, button] of result.buttons.entries()) {
      assert(button.width >= 44 && button.height >= 44, 'touch target ' + JSON.stringify(button));
      assert(button.visibleLabel, 'labels stay visible on every tab');
      assert(button.fullLabel, 'navigation caption fits: '+button.text);
      assert(button.left >= result.left && button.right <= result.right, 'button inside navigation');
      if (i) assert(button.left >= result.buttons[i - 1].right && Math.abs(button.top - result.buttons[0].top) < 1, 'one aligned row');
    }
  };
  for (language of ['en', 'no', 'de', 'fr', 'es', 'hu']) {
    for (theme of ['light', 'dark']) {
      await page.goto(url);
      await page.waitForFunction(theme => document.documentElement.dataset.theme === theme && document.querySelector('.surface-view[data-user="QA"]'), theme);
      for (const width of [320, 390, 768, 844]) {
        await page.setViewportSize({ width, height: width > 768 ? 430 : 844 });
        // ST-164: four places on a phone, in this order: My Library (its patterns), Social, My Studio (its projects) and the Menu.
        for (const [index, view, selected] of [[0, 'recipes', 0], [1, 'home', 1], [2, 'projects', 2]]) {
          await main.nth(index).click();
          await page.locator(`.surface-view[data-view="${view}"]`).waitFor();
          await verify(selected);
          if (view === 'recipes') {   // ST-165: the heading's choice shows every collection's whole name, beside Add pattern
            const fit = await page.locator('[data-pattern-select]').evaluate(select => {
              const style = getComputedStyle(select), probe = document.createElement('span');
              probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${style.font};letter-spacing:${style.letterSpacing}`;
              document.body.append(probe);
              const widest = Math.max(...[...select.options].map(option => { probe.textContent = option.textContent; return probe.getBoundingClientRect().width; }));
              probe.textContent = select.selectedOptions[0].textContent; const current = probe.getBoundingClientRect().width;
              const addButton = document.querySelector('.collection-toolbar-heading .collection-primary-action').getBoundingClientRect().width;
              probe.remove();
              const room = select.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
              const add = document.querySelector('.collection-toolbar-heading .collection-primary-action').getBoundingClientRect();
              const box = select.getBoundingClientRect();
              const apart = box.right <= add.left + 1 || box.bottom <= add.top + 1;
              return { widest: Math.ceil(widest), current: Math.ceil(current), room: Math.floor(room), right: Math.round(box.right), apart, addWide: Math.round(addButton),
                font: style.fontSize, tall: box.height, screen: innerWidth, wide: document.documentElement.scrollWidth,
                ...(window.QA_DEBUG_FIT ? { wrap: getComputedStyle(select.closest('.collection-toolbar-heading')).flexWrap, sizing: CSS.supports('field-sizing', 'content'),
                  selectWide: select.offsetWidth, copy: select.closest('.collection-toolbar-heading-copy').offsetWidth, ua: navigator.userAgent.match(/Chrome\/[\d]+/)?.[0] } : {}) };
            });
            if (process.env.QA_FIT_REPORT) console.log('FIT', language, width, JSON.stringify(fit));
            if (process.env.QA_FIT_REPORT !== 'only') assert(fit.current <= fit.room + 1 && fit.right <= fit.screen && fit.wide <= fit.screen && fit.apart && fit.tall >= 44,
              `the collection shown is not cut off, and leaves Add pattern its place, at ${width} in ${language}: ${JSON.stringify(fit)}`);
          }
          if (view === 'projects') {   // ST-171: My Studio's heading choice fits every width and language, a whole target
            const fit = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth, screen: innerWidth,
              choice: document.querySelector('[data-workshop-select]').getBoundingClientRect().toJSON(), create: document.querySelectorAll('[data-studio-create]').length }));
            assert(fit.wide <= fit.screen && fit.choice.right <= fit.screen && fit.choice.height >= 44 && fit.create === 0, `My Studio at ${width} in ${language}: ${JSON.stringify(fit)}`);
          }
          if (process.env.QA_NAV_SCREENSHOTS && language === 'no' && theme === 'light' && width === 390) {
            await nav.screenshot({ path: path.join(process.env.QA_NAV_SCREENSHOTS, `navigation-${view}.png`) });
          }
        }
      }
      console.log('PASS navigation layouts', language, theme);
    }
  }
  await page.setViewportSize({ width: 390, height: 844 });
  // ST-164: the Menu names the four places in the order of the bar, My Account last of them, then what the person may hide.
  for (const [index, view] of [[3, 'account'], [4, 'stats'], [5, 'help'], [6, 'settings']]) {
    await main.last().click();
    if (index === 3) assert.deepEqual(await page.locator('.app-menu-item').evaluateAll(items => items.map(item => item.dataset.menuItem)), ['library', 'home', 'studio', 'account', 'stats', 'help', 'settings']);
    await page.locator('.app-menu-item').nth(index).click();
    await page.locator(`.surface-view[data-view="${view}"]`).waitFor();
    await verify(3);
  }
  const usable=async selector=>{const box=await page.locator(selector).evaluate(el=>({h:el.getBoundingClientRect().height,font:parseFloat(getComputedStyle(el).fontSize),
    label:el.closest('label')?.querySelector('span')?.textContent?.trim()}));assert(box.h>=44&&box.font>=16&&box.label,'a usable labelled select '+selector+' '+JSON.stringify(box));};
  // My Studio opens Projects; its heading is one labelled select of its places and the Pattern Editor, Tools last (ST-171).
  await main.nth(2).click();
  await page.locator('.surface-view[data-view="projects"]').waitFor();
  assert.equal(await page.locator('[data-workshop-select]').inputValue(),'projects','My Studio opens the projects');
  assert.deepEqual(await page.locator('[data-workshop-select] option').evaluateAll(items=>items.map(item=>item.value)),['projects','inventory','pattern-editor','calculators'],'Projects, the stash, the Pattern Editor, then the tools, last');
  assert.equal(await page.locator('[data-studio-heading]').textContent(),await page.locator('[data-workshop-select] option:checked').textContent(),'heard as the section shown, a heading');
  assert.equal(await page.locator('[data-pattern-select]').count(),0,'no pattern collections in My Studio');
  assert.equal(await page.locator('[data-workshop-section]:visible').count(),0,'phone shows tabs as well as selects');
  await usable('[data-workshop-select]');
  for(const route of ['inventory','calculators','projects']){
    await page.locator('[data-workshop-select]').selectOption(route);await page.locator(`.surface-view[data-view="${route}"]`).waitFor();await verify(2);
  }
  assert.equal(await page.locator('[data-studio-create]').count(),0,'ST-171: no separate Create a pattern button');
  // Choosing the Pattern Editor asks for it and stays on the section one is in: it is no place.
  await page.locator('[data-workshop-select]').selectOption('pattern-editor');
  await page.locator('.surface-view[data-action="pattern-editor"]').waitFor();
  assert.equal(await page.locator('[data-workshop-select]').inputValue(),'projects','the heading still names Projects');
  await page.locator('.surface-view[data-view="projects"]').waitFor();
  // My Library opens one's own patterns, and its three collections are chosen once.
  await main.nth(0).click();
  await page.locator('.surface-view[data-view="recipes"]').waitFor();
  assert.equal(await page.locator('[data-pattern-select]').inputValue(),'recipes','My Library opens the patterns');
  assert.equal(await page.locator('[data-workshop-select]').count(),0,'no second, section select in My Library');
  assert.equal(await page.locator('[data-pattern-tab]:visible').count(),0,'phone shows tabs as well as selects');
  await usable('[data-pattern-select]');
  for(const collection of ['sharedPatterns','community'])
  {await page.locator('[data-pattern-select]').selectOption(collection);await page.locator(`.surface-view[data-view=${collection}]`).waitFor();await verify(0);}
  await page.locator('[data-pattern-select]').selectOption('recipes');
  await page.locator('.recipe-grid .recipe-card').first().waitFor();
  assert(await page.locator('.recipe-grid .recipe-card').first().evaluate(el=>el.getBoundingClientRect().top<innerHeight-120),'a real pattern card is in the first phone screen');
  // ST-157: the owner on the try-out build: "I feel like we take up a lot of space with the menus." ST-165, by the owner's
  // choice: the choice of collection is the page's heading itself, beside Add pattern, so there is no row of menus at all.
  // Its name is read out but not drawn, and the patterns begin in the first third of a roomy phone screen.
  const chrome=await page.locator('[data-workshop=library]').evaluate(row=>({
    selects:row.querySelectorAll('select').length,
    names:[...row.querySelectorAll('label > span')].map(item=>({words:item.textContent.trim(),wide:item.getBoundingClientRect().width})),
    tall:Math.round(row.getBoundingClientRect().height), inHeader:Boolean(row.closest('.collection-toolbar-heading'))}));
  assert.equal(chrome.selects,1,'My Library has one choice, its collection');
  assert(chrome.names.length===1&&chrome.names.every(name=>name.words&&name.wide<=1),'the choice is named for a screen reader, and that name takes no room: '+JSON.stringify(chrome.names));
  assert(chrome.tall<=56&&chrome.inHeader,'the choice is the heading row beside Add pattern: '+JSON.stringify(chrome));
  // ST-165: the heading says where one is and nothing more; the choice is a combobox of its own, named for what it chooses.
  assert.equal(await page.getByRole('heading',{level:1}).count(),1,'one heading');
  const chosen=await page.locator('[data-pattern-select]').evaluate(select=>({current:select.selectedOptions[0].textContent.trim(),
    name:select.getAttribute('aria-label')?.trim(),label:select.labels[0]?.querySelector('span')?.textContent.trim()}));
  assert.equal((await page.getByRole('heading',{level:1}).textContent()).trim(),chosen.current,'the heading is the place one is in, not the list of the others');
  assert.equal(await page.getByRole('heading',{level:1}).locator('select, option').count(),0,'no choices inside the heading');
  assert(chosen.name&&chosen.name!==chosen.current&&chosen.name===chosen.label,'the choice has a name of its own: '+JSON.stringify(chosen));
  assert.equal(await page.getByRole('combobox',{name:chosen.name,exact:true}).count(),1,'the choice is one named combobox');
  await page.setViewportSize({width:412,height:915});
  await page.locator('.recipe-grid .recipe-card').first().waitFor();
  const card=await page.locator('.recipe-grid .recipe-card').first().evaluate(el=>Math.round(el.getBoundingClientRect().top));
  assert(card<=380,`the patterns begin at ${card} on a 412x915 screen: the menus above them grew`);
  await page.setViewportSize({width:390,height:844});
  const headerAdd=page.locator('.collection-toolbar-heading .collection-primary-action');
  await headerAdd.waitFor();
  assert(await headerAdd.evaluate(el=>el.getBoundingClientRect().width>=44 && el.getBoundingClientRect().height>=44));
  await headerAdd.click();
  await page.locator('.surface-view[data-uploads="1"]').waitFor();
  await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
  const compactAdd=page.locator('.collection-compact-search.visible .collection-primary-action');
  await compactAdd.waitFor();
  await page.waitForFunction(()=>{
    const bar=document.querySelector('.collection-compact-search.visible');
    const r=bar?.getBoundingClientRect();
    return r && r.top>=0 && r.bottom<=innerHeight && getComputedStyle(bar).opacity==='1';
  });
  await compactAdd.click();
  await page.locator('.surface-view[data-uploads="2"]').waitFor();
  assert(await page.locator('.collection-compact-search-inner').evaluate(el=>el.scrollWidth<=el.clientWidth),'compact search and Add fit together');
  await page.evaluate(()=>window.scrollTo(0,0));
  // ST-165, the owner on a phone: "There is a select button that doesn't need to be there. When i check a box, it should
  // say select all. On mobile, the 4 options should be a drop down" and "The footer gets in the way of selected options".
  // Every card has its own checkbox, so there is no Select mode; the count is said once, in the singular for one; a phone
  // has the four things to do with the selection in one menu; and the bar keeps clear of the navigation, shown or folded.
  const shots=process.env.QA_NAV_SCREENSHOTS;
  language='en';theme='light';
  await page.goto(url);
  await page.waitForFunction(()=>document.querySelector('.surface-view[data-user="QA"]'));
  await main.nth(0).click();
  await page.locator('.surface-view[data-view="recipes"]').waitFor();
  const said=()=>page.evaluate(()=>(document.body.innerText.match(/\bselected\b/gi)||[]).length);
  const uncovered=()=>page.evaluate(()=>{
    const bar=document.querySelector('.selection-toolbar');const box=bar.getBoundingClientRect();
    const hit=element=>{const r=element.getBoundingClientRect();const at=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return Boolean(at&&(at===element||element.contains(at)));};
    const ways=[...document.querySelectorAll('.mobile-nav-collapse, .mobile-nav-peek, .mobile-nav-item-main')].filter(element=>element.getClientRects().length&&getComputedStyle(element).visibility!=='hidden');
    return {inside:box.top>=0&&box.bottom<=innerHeight&&box.left>=0&&box.right<=innerWidth,
      actions:[...bar.querySelectorAll('button')].map(button=>({words:button.textContent.trim(),reached:hit(button),tall:Math.round(button.getBoundingClientRect().height)})),
      ways:ways.map(element=>({way:element.className,reached:hit(element)}))};
  });
  // A screenshot waits for the bar to finish sliding in (headless frames are few).
  const settled=()=>page.evaluate(()=>Promise.all(document.getAnimations().map(animation=>animation.finished.catch(()=>undefined))));
  const clear=async()=>{const cancel=page.locator('.selection-toolbar .selection-btn--ghost');if(await cancel.count())await cancel.click();await page.locator('.selection-toolbar').waitFor({state:'detached'});};
  // ST-165 R2 review: also 640 px tall, where the open menu may overlap the bar: everything must still be reached.
  const reach=[];
  for(const [width,height] of [[320,640],[412,640],[320,700],[412,915]]){
    await page.setViewportSize({width,height});
    await page.locator('.recipe-grid .recipe-card').first().waitFor();
    assert.equal(await page.locator('.select-mode-btn').count(),0,'a Select mode button beside cards that have checkboxes');
    assert.equal(await page.locator('[data-select-all]').count(),0,'Select all before anything is selected');
    await page.locator('.recipe-card-check input').first().check();
    await page.locator('[data-selection-count]').waitFor();
    assert.equal((await page.locator('[data-selection-count]').innerText()).trim(),'1 pattern selected');
    assert.equal(await said(),1,'the count is said once, not on two bars');
    assert.equal(await page.locator('[data-select-all=all]').innerText(),'Select all');
    // The four actions are one menu on a phone; opening and closing it changes nothing that is selected.
    const menu=page.locator('[data-selection-menu]');
    assert.equal(await menu.getAttribute('aria-expanded'),'false');
    assert.equal(await page.locator('[data-offer-selected]').count(),0,'four stacked buttons on a phone');
    assert(await menu.evaluate(el=>el.getBoundingClientRect().height>=44&&el.getBoundingClientRect().right<=innerWidth),'the menu button is a whole target');
    await menu.click();
    const list=page.locator('[data-selection-menu-list]');
    await list.waitFor();
    assert.deepEqual(await list.locator('button').allInnerTexts(),['Move to folder','Share in a post','Send to someone','Share with Community']);
    assert(await list.evaluate(el=>{const r=el.getBoundingClientRect();return r.right<=innerWidth&&r.left>=0;}),'the menu fits the screen');
    if(shots&&width===412){await settled();await page.screenshot({path:path.join(shots,`selection-menu-${width}.png`)});}
    await page.keyboard.press('Escape');
    await list.waitFor({state:'detached'});
    assert.equal(await page.evaluate(()=>document.activeElement?.hasAttribute('data-selection-menu')),true,'Escape returns to the menu button');
    assert.equal(await page.locator('.recipe-card-check input:checked').count(),1,'opening the menu changed the selection');
    // The bar and the navigation: every action and every way out can be reached, shown and folded.
    // Each of the four in the open menu is reached by a tap, scrolled to when it has to be, the navigation shown or folded.
    const menuReach=async()=>{
      await menu.click();await list.waitFor();
      const found=[];
      for(const button of await list.locator('button').all()){
        await button.scrollIntoViewIfNeeded();
        found.push(await button.evaluate(el=>{const r=el.getBoundingClientRect();const at=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
          return {words:el.textContent.trim(),reached:Boolean(at&&(at===el||el.contains(at))),inside:r.top>=0&&r.bottom<=innerHeight};}));
      }
      await page.keyboard.press('Escape');await list.waitFor({state:'detached'});
      return found;
    };
    let opened=await menuReach();
    reach.push({width,height,navigation:'shown',menu:opened});
    assert(opened.length===4&&opened.every(one=>one.reached&&one.inside),`menu, navigation shown at ${width}x${height}: ${JSON.stringify(opened)}`);
    let seen=await uncovered();
    reach.push({width,height,navigation:'shown',bar:seen});
    assert(seen.inside&&seen.actions.length>=3&&seen.actions.every(one=>one.reached&&one.tall>=44)&&seen.ways.length&&seen.ways.every(one=>one.reached),`navigation shown at ${width}: ${JSON.stringify(seen)}`);
    if(shots){await settled();await page.screenshot({path:path.join(shots,`selection-${width}-navigation.png`)});}
    await nav.locator('.mobile-nav-collapse').click();
    await page.locator('.mobile-nav-peek').waitFor();
    seen=await uncovered();
    reach.push({width,height,navigation:'folded',bar:seen});
    assert(seen.inside&&seen.actions.every(one=>one.reached)&&seen.ways.some(one=>one.way.includes('peek')&&one.reached),`navigation folded at ${width}: ${JSON.stringify(seen)}`);
    opened=await menuReach();
    reach.push({width,height,navigation:'folded',menu:opened});
    assert(opened.length===4&&opened.every(one=>one.reached&&one.inside),`menu, navigation folded at ${width}x${height}: ${JSON.stringify(opened)}`);
    if(shots&&height===640){await menu.click();await list.waitFor();await settled();await page.screenshot({path:path.join(shots,`selection-menu-${width}x640-folded.png`)});await page.keyboard.press('Escape');await list.waitFor({state:'detached'});}

    if(shots){await settled();await page.screenshot({path:path.join(shots,`selection-${width}-folded.png`)});}
    await page.locator('.mobile-nav-peek').click();
    await nav.waitFor();
    // Select all, then Select none.
    await page.locator('[data-select-all=all]').click();
    await page.waitForFunction(()=>document.querySelector('[data-selection-count]')?.textContent.trim()==='40 patterns selected');
    await page.locator('[data-select-all=none]').click();
    await page.locator('.selection-toolbar').waitFor({state:'detached'});
    assert.equal(await page.locator('.recipe-card-check input:checked').count(),0);
    if(shots){await settled();await page.screenshot({path:path.join(shots,`library-heading-${width}.png`)});}
  }
  if(shots)require('node:fs').writeFileSync(path.join(shots,'selection-reach.json'),JSON.stringify(reach,null,1));
  // A desktop has room for the four actions as a row, and no phone navigation to keep clear of.
  await page.setViewportSize({width:1280,height:800});
  await page.locator('.recipe-card-check input').nth(1).check();
  await page.locator('[data-offer-selected]').waitFor();
  assert.equal(await page.locator('[data-selection-menu]').count(),0,'a desktop keeps the row');
  assert.equal(await said(),1);
  const desk=await uncovered();
  assert(desk.inside&&desk.actions.every(one=>one.reached),`desktop selection bar: ${JSON.stringify(desk)}`);
  if(shots){await settled();await page.screenshot({path:path.join(shots,'selection-desktop.png')});}
  await clear();
  if(shots){await settled();await page.screenshot({path:path.join(shots,'library-heading-desktop.png')});}
  await page.setViewportSize({width:390,height:844});
  for (const action of ['import','yarn','tool']) {
    await main.last().click();
    await page.locator('.app-menu-create').click();
    await page.locator(`[data-add-action="${action}"]`).click();
    await page.locator(`.surface-view[data-action="${action}"]`).waitFor();
    await page.locator('.add-menu').waitFor({ state: 'detached' });
  }
  await main.nth(2).click();
  await page.locator('[data-workshop-select]').selectOption('calculators');
  await page.locator('.surface-tools-open').click();
  await nav.waitFor({ state: 'hidden' });   // kept, so that the keyboard can return to its button
  await page.locator('.surface-tools-close').click();
  await nav.waitFor();
  await nav.locator('.mobile-nav-collapse').click();
  await page.locator('.mobile-nav-peek').click();
  await verify(2);   // the tools are part of My Studio
  assert.deepEqual(errors, []);
  console.log('PASS My Library, Social, My Studio and Menu (the four places first) navigation, the Pattern Editor in My Studio, related pattern tabs, contextual Add, six locales, light/dark themes, Tools and collapse');
})().catch(error => { console.error(error); process.exitCode = 1; }).finally(async () => {
  await browser?.close(); server.kill();
});
