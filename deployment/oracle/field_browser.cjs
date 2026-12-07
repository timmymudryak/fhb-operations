'use strict';

// This helper uses only ordinary visible Leo controls, in the existing restricted service seat.
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const base = 'https://leo.sm3marketing.com';
const keys = '/srv/fhb/keys';
const account = 'button[aria-label="Account menu"]';
const user = 'FHB TC Automation';
const labels = {asking_price:'Asking price','custom_fields.mortgage':'Mortgage','custom_fields.property_condition':'Property condition','custom_fields.reason_for_selling':'Reason for selling'};

async function openNamed(page, label) {
  const match = (label, click) => {
    const items = [...document.querySelectorAll('button,[role=tab]')].filter(e =>
      e.textContent.trim()===label && e.getBoundingClientRect().height>0 &&
      getComputedStyle(e).visibility==='visible' && !e.disabled && e.getAttribute('aria-disabled')!=='true');
    if(items.length!==1) return false;
    if(click) items[0].click();
    return true;
  };
  await page.waitForFunction(match,{polling:400},label,false);
  if(!await page.evaluate(match,label,true)) throw Error('navigation control changed');
}

function assess({r,action,base,user,account}) {
  if(location.origin+location.pathname!==base+'/leads/'+r.lid || document.querySelector(account)?.title!==user)
    return 'unexpected record or service account';
  const norm=s=>String(s||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
  const addr=[r.address,[r.street,r.unit,r.city,r.state].filter(Boolean).join(', ')];
  const allowed=new Set(addr.map(norm));
  // The address must appear as an entire standalone line in the deal heading, before the workspace.
  const top=document.body.innerText.split('\n').slice(0,100);
  if(!top.some(s=>allowed.has(norm(s)))) return 'property heading does not match';
  const visible=e=>e.getBoundingClientRect().height>0 && getComputedStyle(e).visibility==='visible';
  const enabled=e=>!e.disabled && !e.readOnly && e.getAttribute('aria-disabled')!=='true';
  const inRow=e=>e.closest('dd')?.parentElement?.querySelector(':scope > dt')?.innerText.trim()===r.label;
  if(action==='open') {
    const controls=[...document.querySelectorAll('button')].filter(e=>visible(e) &&
      [e.title,e.getAttribute('aria-label')].includes('Edit '+r.label));
    if(controls.length!==1 || !enabled(controls[0]) || !inRow(controls[0])) return 'exact native editor unavailable';
    if(controls[0].innerText.trim()!=='Add') return 'visible value is protected';
    controls[0].click();
    return 'opened';
  }
  const editors=[...document.querySelectorAll('input,textarea')].filter(e=>visible(e) && e.getAttribute('aria-label')===r.label);
  if(editors.length!==1 || !enabled(editors[0]) || !inRow(editors[0]) || document.activeElement!==editors[0])
    return 'focused native editor unavailable';
  if(!editors[0].matches('input[type=text]')) return 'unknown native form';
  return editors[0].value===(action==='typed'?r.value:'')?'ready':'editor value changed';
}

async function diagnosticSurface(page,r){
  if(process.env.FHB_FIELD_PROBE_TRACE!=='1')return;
  const facts=await Promise.race([page.evaluate(({lid,account,user})=>{
    const names=new Set(['Acquisitions','Dispositions','Deal','Property','TC','Contacts','Activity','Notes','Numbers','Overview','Documents','Appointments','Timeline','Showings','Back','Home','Details']);
    const fields=new Set(['Edit Asking price','Edit Property condition','Edit Reason for selling','Edit Mortgage']);
    const controls=[...document.querySelectorAll('a,button,[role=tab]')].filter(e=>e.getBoundingClientRect().height>0 && getComputedStyle(e).visibility==='visible');
    return {route:location.pathname==='/leads/'+lid?'/leads/:id':['/login','/','/leads','/transactions'].includes(location.pathname)?location.pathname:'other',
      title:/sign in|log in/i.test(document.title)?'Sign in':/Leo/i.test(document.title)?'Leo CRM':'other',
      account:document.querySelector(account)?.title===user?'FHB TC Automation':document.querySelector(account)?.title?'different named user':'unavailable',
      tabs:controls.filter(e=>names.has(e.innerText.trim())).map(e=>[e.tagName,e.innerText.trim()]).slice(0,28),
      editors:controls.map(e=>e.title||e.getAttribute('aria-label')).filter(t=>fields.has(t)),
      ready:document.readyState,restricted:/access denied|do not have (?:access|permission)|not authorized|lead not found/i.test(document.body.innerText)};
  },{lid:r.lid,account,user}),new Promise(resolve=>setTimeout(()=>resolve(null),10000))]);
  console.error(JSON.stringify({at:new Date().toISOString(),probe_surface:facts||'protocol pending'}));
}

async function main(mode=process.argv[2]) {
  let browser,page,request,submitted=false,stage='request';
  const progress=step=>{stage=step;if(mode==='probe' && process.env.FHB_FIELD_PROBE_TRACE==='1')console.error(new Date().toISOString()+' probe '+step);};
  const reply=(state,reason)=>console.log(JSON.stringify({state,submitted,...(reason?{reason}:{})}));
  try {
    const r=JSON.parse(fs.readFileSync(0,'utf8'));
    request=r;
    const reviewed=/^[a-f0-9]{64}$/.test(r.review_fingerprint||'');
    const portfolio=/^[a-f0-9]{64}$/.test(r.portfolio_fingerprint||'');
    const guardScript=portfolio?'portfolio_writer.py':'field_browser.py';
    if((r.portfolio_fingerprint && !portfolio) || (portfolio && reviewed) || (r.review_fingerprint && !reviewed) || (r.field==='custom_fields.reason_for_selling' && !reviewed && !portfolio) || !['probe','write'].includes(mode) || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(r.lid)
      || !Object.hasOwn(labels,r.field) || labels[r.field]!==r.label || typeof r.value!=='string' ||
      !r.value || r.value.length>(reviewed?500:160) || !r.address || !r.street || !r.contact || !r.phone) throw Error('invalid target');
    progress('service-profile');
    const profile=path.join(keys,'leo-tc-profile');
    const stat=fs.lstatSync(profile);
    if(!stat.isDirectory() || stat.uid!==process.getuid() || (stat.mode & 0o077)) throw Error('invalid service profile');
    const puppeteer=require('/opt/fhb-tc-browser/node_modules/puppeteer-core');
    progress('launch');
    browser=await puppeteer.launch({browser:'firefox',executablePath:'/usr/bin/firefox',headless:true,userDataDir:profile,
      defaultViewport:{width:1600,height:1000},timeout:150000,protocolTimeout:200000,
      extraPrefsFirefox:{'dom.ipc.processCount':1,'dom.ipc.processCount.webIsolated':1,'browser.shell.checkDefaultBrowser':false,'browser.startup.page':0,'browser.sessionstore.resume_from_crash':false,'dom.ipc.processPrelaunch.enabled':false,'permissions.default.image':2,'browser.display.use_document_fonts':0,'media.autoplay.default':5,'image.animation_mode':'none','network.prefetch-next':false,'browser.newtabpage.enabled':false}});
    progress('new-page');
    // A persistent Firefox service profile already owns an initial page. Reuse it to avoid
    // loading the full CRM dashboard in a second tab on the small Oracle instance.
    page=(await browser.pages())[0] || await browser.newPage();
    await page.bringToFront();
    page.setDefaultTimeout(145000);
    page.setDefaultNavigationTimeout(145000);
    progress('login-open');
    const expectedUrl=base+'/leads/'+r.lid;
    await page.goto(expectedUrl,{waitUntil:'domcontentloaded'});
    if(mode==='probe')await diagnosticSurface(page,r);
    progress('login-page-ready');
    await page.waitForFunction(s=>document.querySelector('input[type=password]') || document.querySelector(s)?.title,{polling:400},account);
    if(new URL(page.url()).origin!==base) throw Error('unexpected login origin');
    if(await page.$('input[type=password]')) {
      progress('login-submit');
      const identity=JSON.parse(fs.readFileSync(path.join(keys,'leo-tc-identity.json'),'utf8'));
      await page.locator('input[type=email]').fill(identity.email);
      await page.locator('input[type=password]').fill(fs.readFileSync(path.join(keys,'leo-tc-password'),'utf8'));
      await openNamed(page,'Sign in');
    }
    progress('account-ready');
    await page.waitForFunction((s,user)=>document.querySelector(s)?.title===user,{polling:400},account,user);
    progress('deal-open');
    if(new URL(page.url()).origin!==base)throw Error('unexpected authenticated origin');
    if(new URL(page.url()).pathname!=='/leads/'+r.lid)
      await page.goto(expectedUrl,{waitUntil:'domcontentloaded'});
    if(mode==='probe')await diagnosticSurface(page,r);
    progress('acquisitions-panel');
    const locate=(label,choice)=>{
      const names=['Acquisitions','Deal','Property'];
      const visi=e=>e.getBoundingClientRect().height>0 && getComputedStyle(e).visibility==='visible' &&
        !e.closest('[inert],[aria-hidden="true"]') && !e.disabled && e.getAttribute('aria-disabled')!=='true';
      const buttons=[...document.querySelectorAll('button,[role=tab]')].filter(visi);
      const editor=buttons.some(e=>[e.title,e.getAttribute('aria-label')].includes('Edit '+label));
      if(choice==='editor')return editor;
      if(choice==='ready')return editor || buttons.some(e=>names.includes(e.textContent.trim()));
      const matches=buttons.filter(e=>e.textContent.trim()===choice);
      if(matches.length===1){matches[0].click();return true;}return false;
    };
    await page.waitForFunction(locate,{polling:400},r.label,'ready');
    for(const panel of ['Acquisitions','Deal','Property']){
      if(await page.evaluate(locate,r.label,'editor'))break;
      if(await page.evaluate(locate,r.label,panel)){
        await page.waitForFunction(locate,{polling:400,timeout:12000},r.label,'editor').catch(()=>{});
      }
    }
    const ctx={r,base,account,user};
    progress('editor-discovery');
    await page.waitForFunction(label=>[...document.querySelectorAll('button')].some(e=>e.getBoundingClientRect().height>0 &&
      [e.title,e.getAttribute('aria-label')].includes('Edit '+label)),{polling:400},r.label);
    const checked=action=>page.evaluate(assess,{...ctx,action});
    progress('open-blank-editor');
    const opened=await checked('open');
    if(opened!=='opened') {reply('held',opened);return;}
    progress('focused-blank-editor');
    await page.waitForFunction(label=>document.activeElement?.getAttribute('aria-label')===label,{polling:200},r.label);
    const state=await checked('blank');
    if(state!=='ready'){reply('held',state);return;}
    progress('live-evidence-guard');
    execFileSync('/usr/bin/python3',['-B',path.join(__dirname,guardScript),'guard'],
      {input:JSON.stringify(r),stdio:['pipe','ignore','ignore'],timeout:90000});
    progress('blank-recheck');
    const final=await checked('blank');
    if(final!=='ready'){reply('held',final);return;}
    if(mode==='probe') {await page.keyboard.press('Escape');reply('open');return;}
    // Any edit may be persisted on blur. From this point every error requires independent readback.
    progress('native-entry');
    submitted=true;
    await page.keyboard.type(r.value);
    if(await checked('typed')!=='ready'){await page.keyboard.press('Escape');reply('unverified','entered value changed');return;}
    try {
      execFileSync('/usr/bin/python3',['-B',path.join(__dirname,guardScript),'guard-blank'],
        {input:JSON.stringify(r),stdio:['pipe','ignore','ignore'],timeout:55000});
    } catch {
      await page.keyboard.press('Escape');reply('unverified','native field changed while the editor was open');return;
    }
    if(await checked('typed')!=='ready'){await page.keyboard.press('Escape');reply('unverified','native editor changed before save');return;}
    progress('native-save');
    await page.keyboard.press('Enter');
    await page.waitForFunction(label=>document.activeElement?.getAttribute('aria-label')!==label,{timeout:12000,polling:250},r.label);
    reply('submitted');
  } catch(error) {
    if(page && request && mode==='probe' && process.env.FHB_FIELD_PROBE_TRACE==='1') {
      try {await diagnosticSurface(page,request);} catch {}
    }
    const known=new Set(['TimeoutError','ProtocolError','TargetCloseError','AbortError']);
    const kind=known.has(error?.name)?error.name:['EACCES','ENOENT','EAGAIN','ETIMEDOUT'].includes(error?.code)?error.code:'unavailable';
    reply(submitted?'unverified':'held','service browser '+stage+' '+kind);
  } finally {
    if(browser) {progress('close');await browser.close().catch(()=>{});progress('closed');}
  }
}

if(require.main===module) main();
