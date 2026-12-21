import { createRequire } from 'node:module';
import {join,resolve} from 'node:path';
import {readFileSync} from 'node:fs';
const req = createRequire(process.env.TASKFLOW_PLAYWRIGHT_ROOT ? resolve(process.env.TASKFLOW_PLAYWRIGHT_ROOT,'package.json') : new URL('../desktop/package.json',import.meta.url));
const { chromium } = req('playwright-core');
const base = 'http://127.0.0.1:' + Number(process.argv[2]);
const browser = await chromium.launch({
  executablePath: process.env.TASKFLOW_EDGE_PATH,
  headless: true, chromiumSandbox: true,
  args: ['--no-first-run','--disable-background-networking','--disable-sync','--no-proxy-server']
});
const steps=JSON.parse(readFileSync(0,"utf8"));
const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false,
  viewport: { width: 1280, height: 850 } });
import {writeFile, readFile, rename, lstat} from 'node:fs/promises';
import {setTimeout as delay} from 'node:timers/promises';
let seq=0;
await context.route('**/*', async route => {
  try {
    const r=route.request(), url=new URL(r.url());
    if(url.origin!==base || !['GET','POST'].includes(r.method()) || url.pathname.startsWith('//')) return route.abort();
    const file=join(process.argv[3],'_http_'+(++seq));
    const ask={url:url.pathname+url.search,method:r.method(),type:r.headers()['content-type']||'text/plain',
      data:r.postDataBuffer()?.toString('base64')||''};
    await writeFile(file+'.request', JSON.stringify(ask), {flag:'wx'});
    await rename(file+'.request',file+'.ask');
    for(let j=0;j<180;j++) {
      await delay(15);
      const info=await lstat(file+'.answer').catch(()=>null);
      if(!info) continue;
      if(!info.isFile() || info.nlink!==1 || info.size>3000000) break;
      const p=JSON.parse(await readFile(file+'.answer','utf8'));
      return await route.fulfill({status:p.status,contentType:p.contentType,body:Buffer.from(p.body,'base64')});
    }
    await route.abort();
  } catch { await route.abort().catch(()=>{}); }
});
if (context.routeWebSocket) await context.routeWebSocket(/.*/, s => s.close());
const faults=[];
context.on('page',p=>p.on('pageerror',err=>faults.push(err.message.slice(0,120))));
const page = await context.newPage();
page.setDefaultTimeout(2500);

let stage='首页';
const expect=async (loc,needle)=>{
  for(let i=0;i<50;i++){
    const s=await loc.innerText({timeout:500});
    if(needle===null?/\d/.test(s):s.includes(needle))return;
    await delay(45);
  }
  throw Error(needle===null?'未显示数字':'未显示预期文本');
};
try{
  const home=await page.goto(base+'/',{waitUntil:'load',timeout:6500});
  if(!home?.ok()||new URL(page.url()).origin!==base)throw Error('首页 HTTP '+home?.status());
  await page.locator('body').waitFor({state:'visible'});
  for(const [i,raw] of steps.entries()){
    const [op,selector,...rest]=raw.split('|');
    stage='第'+(i+1)+'步 '+op+' '+(selector||'');
    if(op==='reload'){await page.reload({waitUntil:'load',timeout:5000});continue;}
    if(op==='narrow'){
      await page.setViewportSize({width:390,height:810});await delay(160);
      if(!await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))throw Error('390px 横向溢出');
      continue;
    }
    const loc=page.locator('css='+selector).first();
    await loc.waitFor({state:'visible'});
    if(op==='click'){await loc.click();await delay(180);}
    else if(op==='fill'){
      const v=rest.join('|');
      if(await loc.evaluate(el=>el.tagName==='SELECT'))await loc.selectOption(v);
      else await loc.fill(v);
    }else if(op==='text'||op==='number')await expect(loc,op==='number'?null:rest.join('|'));
    else if(op!=='show')throw Error('无效操作');
  }
  await delay(180);
  if(faults.length)throw Error('页面异常 '+faults[0]);
  if(new URL(page.url()).origin!==base)throw Error('页面离开本地服务');
  process.stdout.write(JSON.stringify({ok:true}));
}catch(e){
  process.stdout.write(JSON.stringify({ok:false,summary:stage+' '+e.message.split('\n')[0].slice(0,220)}));
}finally{await browser.close();}
