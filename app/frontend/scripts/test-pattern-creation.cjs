// The existing import browser tests cannot catch losing authored fields when
// moving through a new wizard, nor a double creation after a lost answer.
const assert=require('node:assert/strict');
module.exports=async function creation({page,api,library,startImport,step,shot}){
 await step('write a private pattern on a phone, keep fields between stages, and retry a lost creation answer once',async()=>{
  await library(page);await page.setViewportSize({width:390,height:844});
  await startImport(page);
  const wizard=page.locator('.iw-modal');await wizard.getByRole('button',{name:'Write your own',exact:true}).click();
  const form=wizard.locator('.create-pattern');
  await form.getByLabel('Pattern name',{exact:true}).fill('My own soft square');
  await form.getByLabel('Creator (optional)',{exact:true}).fill('Invented maker');
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await form.getByLabel('Sizes',{exact:true}).fill('S, M');
  await form.getByLabel('Yarn and other supplies',{exact:true}).fill('Soft blue cotton');
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await form.getByLabel('Section name (optional)',{exact:true}).fill('The square');
  await form.getByLabel('Instructions',{exact:true}).fill('Make a ring and work into it.\nKeep the yarn loose.\n\nRepeat until it fits.');
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await form.getByRole('button',{name:'Back',exact:true}).click();
  assert.match(await form.getByLabel('Instructions',{exact:true}).inputValue(),/Keep the yarn loose/);
  await form.getByRole('button',{name:'Next',exact:true}).click();
  await shot(page,'phone-authored-preview');
  let requests=0,body;
  await page.route('**/api/pattern-authoring',async route=>{
   if(route.request().method()!=='POST')return route.continue();
   requests++;const next=route.request().postDataJSON();if(body)assert.deepEqual(next,body);else body=next;
   const response=await route.fetch();if(requests===1){await route.abort('connectionreset');return;}await route.fulfill({response});
  });
  await form.getByRole('button',{name:'Create my pattern',exact:true}).click();
  await form.getByRole('alert').waitFor();await form.getByRole('button',{name:'Create my pattern',exact:true}).click();
  await form.getByRole('heading',{name:'Your pattern is ready',exact:true}).waitFor({timeout:60000});
  assert.equal(requests,2);await page.unroute('**/api/pattern-authoring');
  const patterns=await api(page,'GET','/api/recipes?search=My%20own%20soft%20square');assert.equal(patterns.total,1);
  const id=patterns.recipes[0].id;
  await form.getByRole('button',{name:'Open my pattern',exact:true}).click();await wizard.waitFor({state:'hidden'});
  await page.locator('[data-native-reader]').waitFor();
  await page.getByText('Written in Stitch Studio',{exact:false}).waitFor();
  assert.match(await page.locator('[data-native-reader]').innerText(),/Keep the yarn loose/);
  await page.locator('[data-native-materials] summary').click();
  await page.locator('[data-native-materials]').getByText('Soft blue cotton',{exact:true}).waitFor();
  await shot(page,'phone-authored-reader');
  await library(page);await api(page,'DELETE','/api/recipes/'+id,{keep_projects:true});
  await page.setViewportSize({width:1280,height:860});
 });
};
