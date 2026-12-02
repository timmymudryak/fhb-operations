'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const puppeteer = require('/opt/fhb-tc-browser/node_modules/puppeteer-core');

const base = 'https://leo.sm3marketing.com';
const keyDir = '/srv/fhb/keys';
const name = 'FHB TC Automation';
const selector = 'input[type=checkbox],button[role=checkbox],[role=checkbox]';

async function openControl(page, selector, text) {
  await page.waitForFunction((selector, text) => [...document.querySelectorAll(selector)]
    .some(e => e.textContent.trim() === text && e.getBoundingClientRect().height > 0), {}, selector, text);
  await page.evaluate((selector,text) => {
    const found = [...document.querySelectorAll(selector)].filter(e => e.textContent.trim() === text
      && e.getBoundingClientRect().height > 0 && getComputedStyle(e).visibility === 'visible'
      && !e.disabled && e.getAttribute('aria-disabled') !== 'true');
    if (found.length !== 1) throw Error('Control missing or ambiguous');
    found[0].scrollIntoView({block:'center',inline:'center'});
    found[0].click();
  }, selector, text);
}

// Read the same user-facing checkbox that the TC desk renders. Frozen history is disabled.
function controlState({selector,label,expectedUrl,action}) {
  if (location.origin + location.pathname !== expectedUrl) return 'Wrong deal';
  const labels = el => [el.getAttribute('aria-label'), el.title,
    ...Array.from(el.labels || [], x=>x.innerText),
    (el.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>document.getElementById(id)?.innerText || '').join(' ')];
  const matches = [...document.querySelectorAll(selector)].filter(el =>
    labels(el).some(text=>text?.trim() === label) && el.getBoundingClientRect().height > 0
    && getComputedStyle(el).visibility === 'visible' && !el.disabled && el.getAttribute('aria-disabled') !== 'true');
  if (matches.length !== 1) return 'Missing or ambiguous control';
  const el = matches[0];
  const checked = el.matches('input[type=checkbox]') ? String(el.checked) : el.getAttribute('aria-checked');
  if (checked === 'true') return 'Already checked';
  if (checked !== 'false') return 'Indeterminate';
  if (action !== 'complete') return 'Open';
  el.scrollIntoView({block:'center',inline:'center'});
  el.click();
  return 'Submitted';
}

async function main() {
  const [mode, lead, slug, label] = process.argv.slice(2);
  if (!['probe','complete'].includes(mode) || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(lead)
      || !/^[a-z_]+$/.test(slug) || !label || label.length > 130) throw Error('Invalid input');
  const identity = JSON.parse(fs.readFileSync(path.join(keyDir,'leo-tc-identity.json'),'utf8'));
  const profile = path.join(keyDir,'leo-tc-profile');
  fs.mkdirSync(profile,{mode:0o700,recursive:true});
  const info = fs.lstatSync(profile);
  if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o077)) throw Error('Invalid profile permissions');
  const browser = await puppeteer.launch({browser:'firefox',executablePath:'/usr/bin/firefox',headless:true,userDataDir:profile,
    defaultViewport:{width:1600,height:1000},timeout:110000,protocolTimeout:70000,
    extraPrefsFirefox:{'dom.ipc.processCount':1,'dom.ipc.processCount.webIsolated':1,'browser.shell.checkDefaultBrowser':false}});
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(105000);
    page.setDefaultNavigationTimeout(90000);
    await page.goto(base,{waitUntil:'domcontentloaded'});
    const account = 'button[aria-label="Account menu"]';
    await page.waitForFunction(account=>document.querySelector('input[type=password]') || document.querySelector(account)?.title,{},account);
    if (new URL(page.url()).origin !== base) throw Error('Unexpected login destination');
    if (await page.$('input[type=password]')) {
      await page.locator('input[type=email]').fill(identity.email);
      await page.locator('input[type=password]').fill(fs.readFileSync(path.join(keyDir,'leo-tc-password'),'utf8'));
      await openControl(page,'button','Sign in');
    }
    await page.waitForFunction((sel,name)=>document.querySelector(sel)?.title===name,{},account,name);
    if (new URL(page.url()).origin !== base) throw Error('Unexpected Leo user');
    const expectedUrl = base + '/leads/' + lead;
    await page.goto(expectedUrl,{waitUntil:'domcontentloaded'});
    await openControl(page,'button,[role=tab]','TC');
    const args = {selector,label,expectedUrl,action:'read'};
    await page.waitForFunction(controlStateReady, {}, args);
    const state = await page.evaluate(controlState,args);
    if (mode === 'probe' || state === 'Already checked') {
      console.log(state);
      return;
    }
    if (state !== 'Open') throw Error('Control unavailable');
    execFileSync('/usr/bin/python3',['-B',path.join(__dirname,'tc_writer.py'),'authorize',lead,slug,label],{timeout:90000,stdio:'ignore'});
    const result = await page.evaluate(controlState,{...args,action:'complete'});
    if (result === 'Already checked') { console.log(result); return; }
    if (result !== 'Submitted') throw Error('Control changed');
    await page.waitForFunction(controlStateReady, {}, {...args,requiresCheck:true});
    console.log('Checked');
  } finally {
    await browser.close();
  }
}

// Wait for the actual checklist, independently of the presentation-mode switch.
function controlStateReady({selector,label,expectedUrl,requiresCheck}) {
  return location.origin+location.pathname === expectedUrl && [...document.querySelectorAll(selector)].some(el => {
    const labels = [el.getAttribute('aria-label'),el.title,...Array.from(el.labels||[],x=>x.innerText),
      (el.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>document.getElementById(id)?.innerText||'').join(' ')];
    return labels.some(x=>x?.trim()===label) && el.getBoundingClientRect().height>0 && !el.disabled
      && el.getAttribute('aria-disabled')!=='true' && (!requiresCheck || el.checked===true || el.getAttribute('aria-checked')==='true');
  });
}

main().catch(() => { console.error('Leo checklist control could not be verified.'); process.exitCode=1; });
