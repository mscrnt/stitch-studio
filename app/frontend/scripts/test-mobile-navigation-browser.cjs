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
  let language = 'en', theme = 'light';
  await page.route('**/src/App.jsx*', async route => {
    const original = await (await route.fetch()).text();
    const contextPath = original.match(/from "([^"]*AppContext[^"]*)"/)[1];
    await route.fulfill({ contentType: 'application/javascript', body: `
      import React from '/node_modules/.vite/deps/react.js';
      import {AppProvider,useApp} from '${contextPath}';
      import AppShell from '/src/components/AppShell.jsx';
      import Library from '/src/pages/Library.jsx';
      import {LibraryNav,StudioNav} from '/src/projects/WorkshopNav.tsx';
      import {primarySection,resolveNavigation} from '/src/projects/navigationModel.ts';
      function Fixture() {
        const {user}=useApp();
        const [view,setView]=React.useState('home'), [tools,setTools]=React.useState(false), [action,setAction]=React.useState(''), [uploads,setUploads]=React.useState(0);
        // As the app does: only the My Library and My Studio buttons' own requests are resolved, to the section each opens.
        return React.createElement(AppShell,{activeView:view,onNavigate:asked=>setView(resolveNavigation(asked)),toolsOpen:tools,onOpenTools:()=>setTools(true),
          onImportRecipe:()=>setAction('import'),onAddYarn:()=>setAction('yarn'),onAddTool:()=>setAction('tool')},
          React.createElement('div',{className:'surface-view','data-view':view,'data-action':action,'data-uploads':uploads,'data-user':user?.username,style:{padding:view==='recipes'?0:'80px 20px'}},
            primarySection(view)==='library'&&React.createElement(LibraryNav,{view,onNavigate:setView}),
            primarySection(view)==='studio'&&React.createElement(StudioNav,{view,onNavigate:setView,onCreate:()=>setAction('create')}),
            view==='recipes'?React.createElement(Library,{onRecipeClick:()=>{},onUploadClick:()=>{setAction('recipe');setUploads(n=>n+1);}}):React.createElement('h1',null,view),
            view==='calculators'&&React.createElement('button',{className:'surface-tools-open',onClick:()=>setTools(true)},'Open tools'),
            tools&&React.createElement('button',{className:'surface-tools-close',onClick:()=>setTools(false)},'Close tools')));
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
          if (view === 'projects') {   // ST-159: My Studio's row fits every width and language, wrapping rather than spilling
            const fit = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth, screen: innerWidth,
              create: document.querySelector('[data-studio-create]').getBoundingClientRect().toJSON() }));
            assert(fit.wide <= fit.screen && fit.create.right <= fit.screen && fit.create.height >= 44, `My Studio at ${width} in ${language}: ${JSON.stringify(fit)}`);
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
  // My Studio opens Projects; its places are one labelled select, with Create a pattern beside it.
  await main.nth(2).click();
  await page.locator('.surface-view[data-view="projects"]').waitFor();
  assert.equal(await page.locator('[data-workshop-select]').inputValue(),'projects','My Studio opens the projects');
  assert.deepEqual(await page.locator('[data-workshop-select] option').evaluateAll(items=>items.map(item=>item.value)),['projects','inventory','calculators'],'Projects, the stash, then the tools');
  assert.equal(await page.locator('[data-pattern-select]').count(),0,'no pattern collections in My Studio');
  assert.equal(await page.locator('[data-workshop-section]:visible').count(),0,'phone shows tabs as well as selects');
  await usable('[data-workshop-select]');
  for(const route of ['inventory','calculators','projects']){
    await page.locator('[data-workshop-select]').selectOption(route);await page.locator(`.surface-view[data-view="${route}"]`).waitFor();await verify(2);
  }
  const create=page.locator('[data-studio-create]');
  assert(await create.evaluate(el=>{const r=el.getBoundingClientRect();return r.height>=44&&r.right<=innerWidth;}),'Create a pattern is a whole target on the screen');
  await create.click();
  await page.locator('.surface-view[data-action="create"]').waitFor();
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
  // ST-157: the owner on the try-out build: "I feel like we take up a lot of space with the menus." The Workshop's two
  // choices are one short row whose names are read out but not drawn, and the patterns begin in the first third of a
  // roomy phone screen. Without this the labels and a second row push the first card out of reach.
  const chrome=await page.locator('[data-workshop-selects]').evaluate(row=>({
    tops:[...row.querySelectorAll('select')].map(item=>Math.round(item.getBoundingClientRect().top)),
    names:[...row.querySelectorAll('label > span')].map(item=>({words:item.textContent.trim(),wide:item.getBoundingClientRect().width})),
    tall:Math.round(row.getBoundingClientRect().height)}));
  assert.equal(chrome.tops.length,1,'My Library has one choice, its collection');
  assert(chrome.names.length===1&&chrome.names.every(name=>name.words&&name.wide<=1),'the choice is named for a screen reader, and that name takes no room: '+JSON.stringify(chrome.names));
  assert(chrome.tall<=56,'the Workshop chrome is one short row, not '+chrome.tall);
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
  console.log('PASS My Library, Social, My Studio and Menu (the four places first) navigation, Create a pattern in My Studio, related pattern tabs, contextual Add, six locales, light/dark themes, Tools and collapse');
})().catch(error => { console.error(error); process.exitCode = 1; }).finally(async () => {
  await browser?.close(); server.kill();
});
