#!/usr/bin/env node
// Focused local acceptance QA for the saved Stage F publication.
// Node22+, installed Chrome, no downloads, no model execution, no external site.
// Adapted from repository scripts/check_article_site.mjs. Tests synthetic or real
// saved packages; the receipt records which. Never publish a synthetic fixture.
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import http from 'node:http';
import {createHash} from 'node:crypto';
import {spawn} from 'node:child_process';

const arg=(name,fallback)=>{const i=process.argv.indexOf(name);return i<0?fallback:process.argv[i+1];};
const site=path.resolve(arg('--site','.'));
const output=path.resolve(arg('--out',site+'-qa'));
const binary=arg('--browser',process.env.CHROME_BIN||'/usr/bin/google-chrome');
const prefix='/ai-race/v10/recursive/';
const data=JSON.parse(await fs.readFile(path.join(site,'data/publication.json'),'utf8'));
if(data.schema!=='recursive-f-publication/1')throw new Error('Unsupported saved publication schema');
await fs.mkdir(output,{recursive:true});
const profile=await fs.mkdtemp(path.join(os.tmpdir(),'recursive-f-site-qa-'));
const errors=[],networkErrors=[],pending=new Map();
const receipt={schema:'recursive-f-site-qa/1',status:'running',synthetic_fixture:!!data.synthetic_fixture,
  scope:'saved-page UI only; no model, search or inferential calculation',source_epoch:data.provenance.source_epoch,
  publication_sha256:createHash('sha256').update(await fs.readFile(path.join(site,'data/publication.json'))).digest('hex'),
  widths:[1440,390],checks:[],captures:[],page_errors:errors,network_errors:networkErrors};
let server,browser,browserClosed,socket,session,origin,id=0,stderr='',startupError;
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const check=(condition,label,checks)=>{if(!condition)throw new Error(label);checks.push(label);};
const call=(method,params={},sessionId=session)=>new Promise((resolve,reject)=>{
  const sequence=++id,timer=setTimeout(()=>{pending.delete(sequence);reject(new Error('CDP timeout: '+method));},15000);
  pending.set(sequence,{resolve:v=>{clearTimeout(timer);resolve(v);},reject:e=>{clearTimeout(timer);reject(e);}});
  socket.send(JSON.stringify({id:sequence,method,params,...(sessionId?{sessionId}:{})}));
});
const evaluate=async expression=>{
  const result=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
  if(result.exceptionDetails)throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
};
const settled=()=>evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
async function savedLinks(){
  const manifest=JSON.parse(await fs.readFile(path.join(site,'manifest.json'),'utf8'));
  if(!!manifest.synthetic_fixture!==!!data.synthetic_fixture)throw new Error('Manifest fixture label differs');
  let files=0,local=0,external=0;
  for(const [name,record] of Object.entries(manifest.files)){
    const file=path.resolve(site,name);if(!file.startsWith(site+path.sep))throw new Error('Manifest path escaped publication');
    const stat=await fs.stat(file);if(!stat.isFile()||stat.size!==record.bytes)throw new Error('Missing/size-mismatched manifest artifact: '+name);files++;
  }
  async function target(value,document){
    if(value.startsWith('#'))return;
    if(/^https?:\/\//.test(value)){
      const url=new URL(value);external++;
      if(url.hostname==='github.com'&&url.pathname.startsWith('/megamen32/ai-race/blob/')&&!url.pathname.startsWith('/megamen32/ai-race/blob/'+(data.provenance.executed_revision||data.provenance.checkout_revision)+'/'))throw new Error('Unpinned model source link: '+value);
      return;
    }
    if(/^[a-z][a-z0-9+.-]*:/i.test(value))throw new Error('Unsupported generated link protocol: '+value);
    const clean=decodeURIComponent(value.split(/[?#]/,1)[0]);if(!clean)return;
    let file=path.resolve(path.dirname(document),clean);
    if(file===path.dirname(site)&&data.synthetic_fixture)return; // Synthetic fixture has no main article; browser checks its subpath.
    let stat=await fs.stat(file);if(stat.isDirectory()){file=path.join(file,'index.html');stat=await fs.stat(file);}
    if(!stat.isFile())throw new Error('Generated target is not a file: '+value);local++;
  }
  for(const name of ['index.html','model.md','report.md']){
    const file=path.join(site,name),text=await fs.readFile(file,'utf8');
    const pattern=name.endsWith('.html')?/(?:href|src)="([^"]+)"/g:/\]\(([^)]+)\)/g;
    for(const match of text.matchAll(pattern))await target(match[1],file);
  }
  for(const c of data.cases.filter(c=>c.status==='completed')){
    for(const link of [...Object.values(c.charts),...Object.values(c.charts_mobile)])await target(link,path.join(site,'index.html'));
    for(const s of Object.values(c.profiles))for(const key of ['observables_chart','observables_chart_mobile'])if(s[key])await target(s[key],path.join(site,'index.html'));
  }
  for(const e of data.evidence_files)if(e.path)await target(e.path,path.join(site,'index.html'));
  receipt.generated_links={manifest_artifacts:files,local_targets:local,external_citations:external,
    external_scope:'URL form and frozen-revision pin checked; no external HTTP requests performed'};
}
async function waitFor(expression,label){
  for(let n=0;n<200;n++){
    try{if(await evaluate(expression))return;}catch{/* Navigation may replace the context. */}
    await sleep(50);
  }
  throw new Error(label);
}
async function click(selector){
  const p=await evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e||e.disabled)throw Error('Missing/disabled control');e.scrollIntoView({behavior:'instant',block:'center'});const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...p});
  await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...p});await settled();
}
async function select(selector,value){
  await evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e||![...e.options].some(o=>o.value===${JSON.stringify(value)}))throw Error('Missing select option');e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));})()`);await settled();
}
async function pick(c){
  await click('[data-stage="'+c.stage+'"]');await select('#measure',c.case.gdp_measure);
  await select('#focal',c.case.focal);await select('#structure',c.id);
}
async function images(){
  await evaluate("document.querySelectorAll('#case-view img').forEach(image=>image.loading='eager')");
  await waitFor("[...document.querySelectorAll('#case-view img')].every(i=>i.complete&&i.naturalWidth>0)",'A saved chart did not load');
}
async function layout(checks){
  check(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'no horizontal page overflow',checks);
  check(await evaluate("[...document.querySelectorAll('.wrap,.profile-grid,.chart-card,.filters,.table-shell,.card,.coverage-grid,.case-header')].every(e=>{const r=e.getBoundingClientRect();return !r.width||(r.left>=-1&&r.right<=innerWidth+1)})"),'panels remain in viewport; wide tables scroll internally',checks);
}
async function capture(name,selector=null){
  await evaluate(selector?`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({behavior:'instant',block:'start'})`:"window.scrollTo({top:0,behavior:'instant'})");
  await settled();const result=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
  const filename=name+'.png';await fs.writeFile(path.join(output,filename),Buffer.from(result.data,'base64'));receipt.captures.push(filename);
}
async function scenarios(width){
  const checks=[];await call('Emulation.setDeviceMetricsOverride',{width,height:width===390?844:1000,deviceScaleFactor:1,mobile:false});
  await call('Page.navigate',{url:origin+prefix});
  await waitFor("document.readyState==='complete'&&!!document.querySelector('#case-view > *')&&!document.querySelector('#load-status').textContent.includes('Загружаем')",'Page did not initialize');
  check(await evaluate('!document.querySelector("#load-status").classList.contains("notice-danger")'),'saved JSON initialized without an error',checks);
  check(await evaluate(`document.querySelector('#synthetic-warning').hidden===${!data.synthetic_fixture}`),'synthetic evidence is visibly labeled exactly when applicable',checks);
  check(await evaluate("new URL(document.querySelector('.brand').href).pathname==='/ai-race/v10/'"),'parent link preserves the GitHub Pages project subpath',checks);
  check(await evaluate(`document.querySelector('link[rel="stylesheet"]').href.includes('v='+${JSON.stringify(data.asset_version)})&&document.querySelector('script[src]').src.includes('v='+${JSON.stringify(data.asset_version)})`),'CSS and JavaScript URLs pin the publication revision',checks);
  check(await evaluate("document.querySelectorAll('#focal option').length===6"),'all six focal-country controls are available',checks);
  await capture('overview-'+width);
  const completed=data.cases.find(c=>c.status==='completed'&&c.stage==='f2')||data.cases.find(c=>c.status==='completed');
  if(completed){
    await pick(completed);
    for(const objective of data.objectives){
      await select('#objective',objective);await images();
      const expected=['D','T','H','mixed'].filter(f=>completed.objectives[objective].selected[f]).map(f=>{
        const s=completed.profiles[completed.objectives[objective].selected[f]],key={gdp:'gdp_mean',race:'race_mean',p5:'gdp_p5',catastrophe:'catastrophe_mean'}[objective];
        const percent=objective==='race'||objective==='catastrophe';return new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2,minimumFractionDigits:2}).format(s[key]*(percent?100:1))+(percent?'%':'');
      });
      const actual=await evaluate("[...document.querySelectorAll('.profile-card .value')].map(e=>e.textContent)");
      check(JSON.stringify(actual)===JSON.stringify(expected),'objective '+objective+' uses its own frozen profiles and saved values',checks);
      check(await evaluate(`document.querySelector('#case-view>.chart-card img').currentSrc.includes('-mobile.svg')===${width===390}`),'correct responsive SVG for '+objective,checks);
      await layout(checks);
      if(objective==='gdp'||objective==='catastrophe')await capture(objective+'-'+width,'#case-view');
    }
    await click('.observables>summary');await images();
    check(await evaluate("document.querySelector('.observables').textContent.includes('цензурирование')&&document.querySelector('.observables').textContent.includes('не определена')"),'Lag80 censoring and undefined D4 language remain visible',checks);
    await layout(checks);await capture('observables-'+width,'.observables');
  }
  const mixed=data.cases.find(c=>c.status==='completed'&&c.validation_matrix.length);
  if(mixed){
    await pick(mixed);await select('#objective','gdp');await click('.matrix-wrap>summary');
    check(await evaluate(`document.querySelectorAll('.matrix-table tbody tr').length===${mixed.validation_matrix.length}`),'all saved validation class sequences remain visible',checks);
    const onlyValidation=mixed.validation_matrix.some(r=>Object.values(r.objectives).some(v=>!v.final_evaluated));
    if(onlyValidation)check(await evaluate("!!document.querySelector('.validation-tag')"),'validation-only cells are not presented as final outcomes',checks);
    await layout(checks);await capture('class-matrix-'+width,'.matrix-wrap');
  }
  const incomplete=data.cases.find(c=>c.status!=='completed');
  if(incomplete){
    await pick(incomplete);check(await evaluate("!!document.querySelector('.empty-case')&&!document.querySelector('.profile-card')&&!document.querySelector('#case-view img')"),'incomplete cases reveal no partial outcome cards or charts',checks);
    await layout(checks);await capture('incomplete-'+width,'#case-view');
  }
  for(const stage of ['f2','f3','f4']){
    await click('[data-stage="'+stage+'"]');check(await evaluate(`document.querySelector('[data-stage="${stage}"]').getAttribute('aria-pressed')==='true'`),'stage selector '+stage+' changes the active view',checks);
  }
  await select('#measure','ppp');check(await evaluate("document.querySelector('#measure').value==='ppp'"),'PPP selector remains distinct from political rules',checks);
  await layout(checks);
  receipt.checks.push({width,checks});
}

try{
  await savedLinks();
  const types={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json; charset=utf-8','.svg':'image/svg+xml','.md':'text/markdown; charset=utf-8','.csv':'text/csv; charset=utf-8','.gz':'application/gzip'};
  server=http.createServer(async(req,res)=>{
    try{
      if(!['GET','HEAD'].includes(req.method)){res.writeHead(405);res.end();return;}
      const pathname=decodeURIComponent(new URL(req.url,'http://127.0.0.1').pathname);
      if(pathname==='/favicon.ico'){res.writeHead(204);res.end();return;}
      if(!pathname.startsWith(prefix)){res.writeHead(404);res.end();return;}
      let file=path.resolve(site,pathname.slice(prefix.length));
      if(file!==site&&!file.startsWith(site+path.sep)){res.writeHead(403);res.end();return;}
      if((await fs.stat(file)).isDirectory())file=path.join(file,'index.html');
      const bytes=await fs.readFile(file);res.writeHead(200,{'Content-Type':types[path.extname(file)]||'application/octet-stream','Cache-Control':'no-store'});res.end(req.method==='HEAD'?undefined:bytes);
    }catch{res.writeHead(404);res.end('Not found');}
  });
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});origin='http://127.0.0.1:'+server.address().port;
  browser=spawn(binary,['--headless','--no-sandbox','--disable-dev-shm-usage','--no-first-run','--no-default-browser-check','--disable-background-networking','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:['ignore','ignore','pipe']});
  browserClosed=new Promise(resolve=>browser.once('close',resolve));browser.stderr.on('data',chunk=>{stderr=(stderr+chunk.toString()).slice(-1048576);});browser.once('error',e=>startupError=e);
  let endpoint;const start=Date.now();
  while(Date.now()-start<30000){
    if(startupError)throw startupError;
    if(browser.exitCode!==null||browser.signalCode!==null)throw new Error('Chrome exited during startup');
    const value=stderr.match(/DevTools listening on (ws:\/\/\S+)/)?.[1];
    if(value){const u=new URL(value);if(u.protocol==='ws:'&&u.hostname==='127.0.0.1'&&/^\/devtools\/browser\/[A-Za-z0-9-]+$/.test(u.pathname)&&!u.username&&!u.password&&!u.search&&!u.hash){endpoint=u.href;break;}}
    await sleep(100);
  }
  if(!endpoint)throw new Error('No isolated loopback Chrome endpoint within 30 seconds');
  socket=new WebSocket(endpoint);await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
  socket.addEventListener('message',event=>{
    const m=JSON.parse(event.data),request=pending.get(m.id);
    if(request){pending.delete(m.id);m.error?request.reject(new Error(JSON.stringify(m.error))):request.resolve(m.result);}
    if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text);
    if(m.method==='Runtime.consoleAPICalled'&&m.params.type==='error')errors.push(m.params.args.map(x=>x.value||x.description).join(' '));
    if(m.method==='Network.loadingFailed'&&!m.params.canceled)networkErrors.push(m.params.errorText);
    if(m.method==='Network.responseReceived'&&m.params.response.status>=400)networkErrors.push(m.params.response.status+' '+m.params.response.url);
  });
  const target=await call('Target.createTarget',{url:'about:blank'},null);session=(await call('Target.attachToTarget',{targetId:target.targetId,flatten:true},null)).sessionId;
  await call('Page.enable');await call('Runtime.enable');await call('Network.enable');
  for(const width of receipt.widths)await scenarios(width);
  if(errors.length||networkErrors.length)throw new Error('Browser page/console/network errors recorded');receipt.status='passed';
}catch(error){
  receipt.status='failed';receipt.error=String(error);process.exitCode=1;
  if(socket&&session)try{await fs.writeFile(path.join(output,'failure-dom.json'),JSON.stringify(await evaluate("({url:location.href,width:innerWidth,scrollWidth:document.documentElement.scrollWidth,text:document.body.innerText,html:document.body.outerHTML})"),null,2));await capture('failure');}catch(e){receipt.snapshot_error=String(e);}
}finally{
  try{
    if(browser){
      if(socket?.readyState===WebSocket.OPEN)socket.send(JSON.stringify({id:++id,method:'Browser.close'}));else browser.kill('SIGTERM');
      let timeout;const closed=await Promise.race([browserClosed.then(()=>true),new Promise(resolve=>{timeout=setTimeout(()=>resolve(false),3000);})]);clearTimeout(timeout);
      if(!closed){browser.kill('SIGKILL');await browserClosed;}
    }
    socket?.close();if(server){server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
    await fs.rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200});
  }catch(error){receipt.cleanup_error=String(error);receipt.status='failed';process.exitCode=1;}
  if(receipt.status==='failed')await fs.writeFile(path.join(output,'browser-stderr.log'),stderr);
  await fs.writeFile(path.join(output,'qa.json'),JSON.stringify(receipt,null,2)+'\n');
}
console.log(JSON.stringify(receipt));
