// Open the restored page in a fresh browser profile and exercise its real controls.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync,mkdtempSync,readFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout as wait} from 'node:timers/promises';

const [chrome,system,origin]=process.argv.slice(2);
if(!existsSync(join(system,'.disposable-operator-copy')) || !/^http:\/\/127\.0\.0\.1:\d+$/.test(origin))throw Error('Use a disposable local installation.');
const {ticket,end}=JSON.parse(readFileSync(0,'utf8'));
const profile=mkdtempSync(join(tmpdir(),'fhb-locations-browser-'));
const browser=spawn(chrome,['--headless=new','--no-first-run','--disable-sync','--disable-background-networking',
  '--disable-default-apps','--disable-dev-shm-usage','--no-sandbox','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],
  {stdio:'ignore'});
async function until(probe,message){
  for(let i=0;i<180;i++){
    if(browser.exitCode!==null)throw Error('The isolated browser exited.');
    const value=await probe();
    if(value)return value;
    await wait(150);
  }
  throw Error(message);
}
let socket;
try {
  const portFile=join(profile,'DevToolsActivePort');
  const port=await until(()=>existsSync(portFile)&&readFileSync(portFile,'utf8').split('\n')[0],'The isolated browser did not start.');
  const pages=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
  socket=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
  let seq=0;const requests=new Map();
  function send(method,params={}){
    const id=++seq;
    return new Promise((resolve,reject)=>{requests.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));});
  }
  const errors=[];
  socket.onmessage=e=>{
    const msg=JSON.parse(e.data);
    if(msg.method==="Runtime.exceptionThrown")errors.push(String(msg.params.exceptionDetails.exception?.description||msg.params.exceptionDetails.text).split("\n").slice(0,3).join(" "));
    if(msg.id){const pending=requests.get(msg.id);requests.delete(msg.id);if(msg.error)pending.reject(Error(msg.error.message));else pending.resolve(msg.result);}
    if(msg.method==='Fetch.requestPaused'){
      const p=msg.params,allowed=p.request.url.startsWith(origin+'/') || p.request.url.startsWith('data:');
      send(allowed?'Fetch.continueRequest':'Fetch.failRequest',allowed?{requestId:p.requestId}:{requestId:p.requestId,errorReason:'BlockedByClient'}).catch(()=>{});
    }
  };
  async function evaluate(expression){
    const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails)throw Error('Locations browser expression failed.');
    return r.result.value;
  }
  await send('Runtime.enable');
  await send('Fetch.enable',{patterns:[{urlPattern:'*'}]});
  await send('Page.navigate',{url:origin+'/locations?through='+end+'#fhb_ticket='+encodeURIComponent(ticket)});
  const button=text=>"Array.from(document.querySelectorAll('button')).find(b=>b.textContent.trim()==="+JSON.stringify(text)+")";
  async function click(label){await evaluate(button(label)+'?.click()');}
  const loaded="document.querySelector('#locations-root .lede')?.textContent";
  await until(()=>evaluate(loaded),'The Locations dashboard did not open.');
  for(const period of [7,90,30]){
    await click(period+'d');
    const from=new Date(end+'T12:00:00Z');from.setUTCDate(from.getUTCDate()-period+1);
    try {await until(async()=>String(await evaluate(loaded)).includes(from.toISOString().slice(0,10)),'A period change did not load the corresponding dates.');}
    catch(e){const observed=await evaluate(loaded);throw Error('Failed to display '+period+' days. Dates '+String(observed||'').match(/\d{4}-\d{2}-\d{2}/g)+'; '+errors.slice(-2).join(' | '));}
    await until(()=>evaluate("!!document.querySelector('.recharts-surface') && !!document.querySelector('path[data-fips]')"),'The daily chart or county map failed to render.');
  }
  await click('Changes');
  await until(()=>evaluate("!!document.querySelector('.drawer-body')"),'The targeting change history did not open.');
  const pageText=()=>evaluate("document.querySelector('.drawer-body')?.innerText || ''");
  const hasNext=await evaluate("!!("+button('Next')+")");
  if(hasNext){
    assert.match(await pageText(),/1–100 of/);
    await click('Next');
    await until(async()=>/101–[0-9,]+ of/.test(await pageText()),'The next page of source events was missing.');
    await click('Previous');
    await until(async()=>/1–100 of/.test(await pageText()),'The previous page of source events was missing.');
  } else assert.match(await pageText(),/No targeting changes|1–[0-9,]+ of/);
  assert.equal(await evaluate("document.body.innerText.includes('NaN')"),false);
  await send('Page.navigate',{url:origin+'/operations?desk=marketing'});
  await until(()=>evaluate("!!document.querySelector('a[href=\"/locations\"]')"),'The marketing desk has no link to Locations.');
  await evaluate("document.querySelector('a[href=\"/locations\"]').click()");
  await until(()=>evaluate(loaded),'The marketing desk link did not open Locations.');
  const path=join(system,'reports/Signed deal owner decisions.json');
  const record=existsSync(path)?JSON.parse(readFileSync(path,'utf8')):{};
  if(record.history?.length){
    const file=record.history.find(f=>f.events.length>1) || record.history[0];
    await send('Page.navigate',{url:origin+'/operations?desk=signed&view=history&file='+encodeURIComponent(file.id)});
    await until(()=>evaluate("!!document.querySelector('section[aria-label=\"Decision history\"] select')"),'The property history could not be opened.');
    const details=await evaluate(`(()=>{const s=document.querySelector('section[aria-label="Decision history"]');return {id:s.querySelector('select').value,count:s.querySelectorAll('ol > li').length};})()`);
    assert.deepEqual(details,{id:file.id,count:file.events.length});
    console.log('The restored signed desk opened the correct property and each dated historical event through the normal browser route.');
  }
  if(existsSync(join(system,'server/operating-library.json')) && existsSync(join(system,'reports/Business inventory.md'))){
    await send('Page.navigate',{url:origin+'/operations?desk=inventory'});
    await until(()=>evaluate("document.querySelector('#inventory-section')?.options.length > 1"),'The inventory section selector failed to load.');
    const selectedTitle=await evaluate("(()=>{const s=document.querySelector('#inventory-section');s.selectedIndex=1;s.dispatchEvent(new Event('change',{bubbles:true}));return s.options[1].textContent;})()");
    await until(async()=>await evaluate("document.querySelector('#inventory-section-title')?.textContent")===selectedTitle,'The selected inventory section failed to open.');
    const dictionary="a[href='/operations?desk=library&page=fhb-data-dictionary']";
    await evaluate('document.querySelector('+JSON.stringify(dictionary)+').click()');
    const opened=()=>evaluate("document.querySelector('#operating-document')?.value === 'fhb-data-dictionary' && document.querySelector('#operating-document-title')?.textContent === 'FHB data dictionary'");
    await until(opened,'The inventory could not open the field dictionary.');
    await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    await send('Page.reload');
    await until(opened,'The mobile deep link did not restore the same operating document.');
    assert.equal(await evaluate("document.querySelector('#operating-document').getBoundingClientRect().right <= window.innerWidth+1"),true);
    await send('Emulation.clearDeviceMetricsOverride');
    console.log('The inventory selector, linked playbook and mobile deep link opened in the recovered application.');
  }
  console.log('Browser verified the marketing desk link, county map, daily chart, three periods and '+(hasNext?'next and previous pages of targeting changes.':'the available targeting changes.'));
} finally {
  socket?.close();
  browser.kill('SIGTERM');
  for(let i=0;i<60 && browser.exitCode===null && browser.signalCode===null;i++)await wait(100);
  if(browser.exitCode===null && browser.signalCode===null)browser.kill('SIGKILL');
  rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}
