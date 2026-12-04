import {createRequire} from 'node:module';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url);
const {chromium}=require('/srv/workspace/users/1000/bilai-kg-agents-slides-20261106/node_modules/playwright');
const host=process.argv[2]||'localhost:4296', origin='https://'+host;
const output=new URL('../../artifacts/',import.meta.url).pathname;
const browser=await chromium.launch({headless:true,proxy:host==='wikiapiary.com'?{server:'socks5://127.0.0.1:9050'}:undefined});
const results=[];
async function verify(width,js=true){
 const context=await browser.newContext({viewport:{width,height:1000},javaScriptEnabled:js,ignoreHTTPSErrors:host.startsWith('localhost:')});
 if(host.startsWith('localhost:'))await context.route('**/*',route=>route.request().url().startsWith(origin+'/')?route.continue():route.abort());
 const page=await context.newPage();page.setDefaultTimeout(45000);
 const errors=[],bad=[],flows=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.url().startsWith(origin)&&r.status()>=400)bad.push({url:r.url(),status:r.status()});});
 async function ready(){
  await page.waitForFunction(()=>getComputedStyle(document.documentElement).getPropertyValue('--wa-brand').trim()==='#f5b700');
  if(js)await page.waitForFunction(()=>window.mw?.loader?.getState('skins.foreground.js')==='ready');
  await page.waitForFunction(()=>[...document.images].filter(x=>x.src.includes('WikiApiary_')).every(x=>x.complete&&x.naturalWidth>0));
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'horizontal overflow');
 }
 try{
  const r=await page.goto(origin+'/wiki/Main_Page',{waitUntil:'load',timeout:60000});assert.equal(r.status(),200);await ready();
  await page.screenshot({path:`${output}browser-${host}-${width}-${js?'js':'nojs'}.png`});
  flows.push('native skin and logos');console.log(host,width,'skin loaded');
  if(js){
   if(width<600){await page.locator('.toggle-topbar > a').click();assert.equal(await page.locator('.toggle-topbar > a').getAttribute('aria-expanded'),'true');}
   const sparql=page.locator('#wikiapiary-sparql');assert.equal(await sparql.getAttribute('href'),'https://wikiapiary.graph.dobriy.ai/');
   if(width>=600){const a=await sparql.boundingBox(),b=await page.locator('#searchInput').boundingBox();assert(a.x<b.x);}
   await page.locator('#searchInput').fill('VideoLAN');
   await Promise.all([page.waitForNavigation({waitUntil:'domcontentloaded'}),page.locator('#searchform button').click()]);await ready();
   assert.match(await page.locator('body').innerText(),/VideoLAN/);flows.push('search');console.log(host,width,'search passed');
   await page.goto(origin+'/wiki/VideoLAN_Wiki/General',{waitUntil:'domcontentloaded'});await ready();flows.push('wiki profile');
   const action=page.locator('#actions-button');await action.click();assert.equal(await action.getAttribute('aria-expanded'),'true');
   const menu=await page.locator('#actions').boundingBox();assert(menu.width<400);assert(menu.x>=0&&menu.x+menu.width<=width);await page.keyboard.press('Escape');flows.push('Actions menu');
   for(const name of ['UserLogin','CreateAccount']){
    const response=await page.goto(origin+'/wiki/Special:'+name,{waitUntil:'domcontentloaded'});assert.equal(response.status(),200);await ready();
    assert(await page.locator('input[name=wpName]').count()>0);assert(await page.locator('input[type=password]').count()>0);flows.push(name+' form');
   }
  }
  assert.deepEqual(bad,[]);assert.deepEqual(errors,[]);
  results.push({width,js,flows,errors,bad,passed:true});
 }catch(e){results.push({width,js,flows,errors,bad,passed:false,error:e.message});console.log(host,width,'failed',e.message.slice(0,100));}
 await context.close();
}
try{await verify(1440);await verify(390);await verify(1440,false);}finally{await browser.close();}
await fs.writeFile(output+'browser-'+host+'.json',JSON.stringify(results,null,2));
console.log(JSON.stringify(results,null,2));
if(results.some(x=>!x.passed))process.exitCode=1;
