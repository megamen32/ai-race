#!/usr/bin/env node
// Exercise the generated public page in a new, isolated Chromium process.
// Node 22+ is required; no browser is downloaded and no existing profile is used.
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {spawn} from 'node:child_process';
import {readArticleChartData, ru, signed} from './article_chart_data.mjs';
const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const charts=await readArticleChartData(root);
const expectedGain=lambda=>signed(charts.veto.intercept+lambda*charts.veto.slope,3);
const expectedCell=charts.cells.find(c=>c.horizon===6&&c.fee===.1);
const expectedCountry=signed((charts.countries[0].multiple-1)*100,1)+'%';
const arg=(n,d)=>{const i=process.argv.indexOf(n);return i<0?d:process.argv[i+1];};
const binary=arg('--browser',process.env.CHROME_BIN);
if(!binary)throw new Error('Pass --browser with the installed Chromium executable path.');
const site=path.resolve(arg('--site',path.join(root,'_site')));
const baseUrl=arg('--url',null);
const output=path.resolve(arg('--out',path.join(root,'_site-qa')));
await fs.mkdir(output,{recursive:true});
const profile=await fs.mkdtemp(path.join(os.tmpdir(),'ai-race-qa-'));
const browser=spawn(binary,['--headless','--no-sandbox','--disable-dev-shm-usage','--no-first-run','--no-default-browser-check','--disable-background-networking','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:['ignore','ignore','pipe']});
let stderr='';browser.stderr.on('data',x=>stderr+=x.toString());
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
let socket,session,id=0;const pending=new Map(),errors=[];
const call=(method,params={},sessionId=session)=>new Promise((resolve,reject)=>{
  const seq=++id,timer=setTimeout(()=>{pending.delete(seq);reject(new Error('CDP timeout: '+method));},15000);
  pending.set(seq,{resolve:v=>{clearTimeout(timer);resolve(v);},reject:e=>{clearTimeout(timer);reject(e);}});
  socket.send(JSON.stringify({id:seq,method,params,...(sessionId?{sessionId}:{})}));
});
const evaluate=async(expression)=>{
  const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
  if(r.exceptionDetails)throw new Error(r.exceptionDetails.text+': '+JSON.stringify(r.exceptionDetails.exception));
  return r.result.value;
};
const click=async selector=>{
  const point=await evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.scrollIntoView({behavior:'instant',block:'center'});const b=e.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`);
  await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...point});
  await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...point});
};
const key=async(selector,key,code,number)=>{
  await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus()`);
  await call('Input.dispatchKeyEvent',{type:'keyDown',key,code,windowsVirtualKeyCode:number,nativeVirtualKeyCode:number});
  await call('Input.dispatchKeyEvent',{type:'keyUp',key,code,windowsVirtualKeyCode:number,nativeVirtualKeyCode:number});
};
const txt=s=>evaluate(`document.querySelector(${JSON.stringify(s)}).textContent`);
const check=(condition,label,checks)=>{if(!condition)throw new Error(label);checks.push(label);};
const navigate=async(width,height)=>{
  await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
  const targetUrl=baseUrl??pathToFileURL(path.join(site,'index.html')).href;
  const url=targetUrl+(targetUrl.includes('?')?'&':'?')+'qa='+Date.now();
  await call('Page.navigate',{url});
  let ready=false;
  for(let n=0;n<100;n++){try{ready=await evaluate(`location.href===${JSON.stringify(url)} && document.readyState==='complete' && !!document.querySelector('#veto-figure')`);if(ready)break;}catch{}await sleep(30);}
  if(!ready)throw new Error('Article did not load at '+width+' pixels.');
  await evaluate("document.documentElement.style.setProperty('scroll-behavior','auto','important')");
};
const screenshot=async(name,selector=null)=>{
  if(selector)await evaluate(`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({behavior:'instant',block:'start'})`);
  else await evaluate("window.scrollTo({top:0,behavior:'instant'})");
  await evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
  const bounds=selector?await evaluate(`(()=>{const b=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return {top:b.top,bottom:b.bottom,width:b.width};})()`):null;
  if(bounds&&!(bounds.top>=0&&bounds.top<160))throw new Error('Chart not visible for screenshot: '+selector);
  const image=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
  await fs.writeFile(path.join(output,name+'.png'),Buffer.from(image.data,'base64'));
  return {name,bounds};
};
const receipt={status:'running',checks:[],captures:[],page_errors:errors};
try{
  let port;
  for(let n=0;n<200;n++){
    try {port=(await fs.readFile(path.join(profile,'DevToolsActivePort'),'utf8')).trim().split('\n');break;}catch{if(browser.exitCode!==null)throw new Error(stderr);await sleep(50);}
  }
  if(!port)throw new Error('Chromium did not expose its isolated debugging port. '+stderr.slice(-500));
  socket=new WebSocket('ws://127.0.0.1:'+port[0]+port[1]);
  await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
  socket.addEventListener('message',e=>{
    const m=JSON.parse(e.data);
    if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(new Error(JSON.stringify(m.error))):p.resolve(m.result);}}
    if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text);
  });
  const target=await call('Target.createTarget',{url:'about:blank'},null);
  session=(await call('Target.attachToTarget',{targetId:target.targetId,flatten:true},null)).sessionId;
  await call('Page.enable');await call('Runtime.enable');
  for(const [width,height] of [[1440,1000],[390,844],[360,844]]){
    const checks=[];await navigate(width,height);
    check(await evaluate("document.querySelectorAll('.article h2').length===7"),'seven sections',checks);
    check(await evaluate("(()=>{const a=document.querySelector('[data-rule-output]').getBoundingClientRect(),b=document.querySelector('[data-rule-note]').getBoundingClientRect();return a.right<=b.left || a.bottom<=b.top;})()"),'matrix value and explanation do not overlap',checks);
    check(await evaluate("document.querySelectorAll('.toc a').length===7 && !!document.querySelector('#source-8')"),'navigation and citation anchors',checks);
    check(await evaluate(`document.getElementById('toc-details').open===${width>760}`),'correct table-of-contents default',checks);
    if(width<=760){await click('.toc-mobile-summary');check(await evaluate("document.getElementById('toc-details').open"),'mobile contents opens',checks);await click('.toc-mobile-summary');}
    await click('[data-control-state=after]');check(await txt('[data-control-index]')==='0,36','control updates',checks);
    await key('#influence-price','Home','Home',36);check(await txt('[data-gain]')===expectedGain(0),'range keyboard: positive payoff',checks);
    await key('#influence-price','End','End',35);check(await txt('[data-gain]')===expectedGain(2),'range keyboard: negative payoff',checks);
    await click('[data-horizon="6"][data-cost="10"]');check(await txt('[data-rule-output]')===expectedCell.label,'matrix selected gain',checks);check((await txt('[data-rule-note]')).includes('не доказательство'),'cost mechanism caveat',checks);
    await click('[data-horizon="24"][data-cost="0"]');check((await txt('[data-rule-note]')).includes('неотличима от шума'),'noise caveat',checks);
    await click('[data-country-mode=growth]');check(await txt('[data-country-value]')===expectedCountry,'country growth mode',checks);
    await key('#capacity-money','Home','Home',36);check(await txt('[data-running-label]')==='дата-центр можно запустить','one plural',checks);
    await key('#capacity-money','ArrowRight','ArrowRight',39);check(await txt('[data-running-label]')==='дата-центра можно запустить','two plural',checks);
    check(await evaluate('document.documentElement.scrollWidth<=innerWidth'),'no horizontal page overflow',checks);
    check(await evaluate("[...document.querySelectorAll('.widget')].every(e=>{const b=e.getBoundingClientRect();return b.left>=0&&b.right<=innerWidth+1;})"),'all charts inside viewport',checks);
    receipt.checks.push({width,height,checks});
    await navigate(width,height);
    if(width===1440){receipt.captures.push(await screenshot('desktop'));receipt.captures.push(await screenshot('matrix-desktop','#rules-figure'));}
    if(width===390){receipt.captures.push(await screenshot('mobile'));for(const [n,s] of [['veto-mobile','#veto-figure'],['matrix-mobile','#rules-figure'],['countries-mobile','#countries-figure']])receipt.captures.push(await screenshot(n,s));}
  }
  if(errors.length)throw new Error(errors.join('\n'));
  receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);process.exitCode=1;}
finally{
  if(socket){try{await call('Browser.close',{},null);}catch{}socket.close();}
  if(browser.exitCode===null){browser.kill('SIGTERM');await new Promise(resolve=>{browser.once('exit',resolve);setTimeout(resolve,3000);});}
  await fs.writeFile(path.join(output,'qa.json'),JSON.stringify(receipt,null,2));
  await fs.rm(profile,{recursive:true,force:true,maxRetries:10,retryDelay:200});
}
console.log(JSON.stringify(receipt));
