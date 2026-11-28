import {readFile, writeFile, rename} from 'node:fs/promises';
import {join} from 'node:path';
import {randomUUID} from 'node:crypto';

const names = new Map([
  ['counties-10m.json','topology.json'],
  ['geojson-counties-fips.json','counties.json'],
  ['us_cities.csv','cities.csv'],
]);

export function mapName(url) {
  const parsed = new URL(url, 'http://localhost');
  if (parsed.origin !== 'http://localhost' || !parsed.pathname.startsWith('/geography/')) return null;
  const name = parsed.pathname.slice('/geography/'.length);
  return Array.from(names.values()).includes(name) ? name : null;
}

export async function readMap(url) {
  const name = mapName(url);
  if (!name) throw Error('Unknown local geography source.');
  const bytes = await readFile(join(process.env.FHB_NUCLEUS_SYSTEM,'maps',name));
  return new Response(bytes, {headers:{'Content-Type':name.endsWith('.csv')?'text/csv':'application/json'}});
}

export async function saveMap(file) {
  const name=names.get(file.name);
  if (!name || file.size > 75_000_000) throw Error('Unrecognized geography file.');
  const folder=join(process.env.FHB_NUCLEUS_SYSTEM,'maps');
  const raw=Buffer.from(await file.arrayBuffer());
  let output=raw;
  if (name.endsWith('.json')) {
    let parsed;
    try { parsed=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw)); }
    catch { parsed=JSON.parse(new TextDecoder('windows-1252').decode(raw)); }
    if (!(parsed.objects||parsed.features)) throw Error('Invalid geography data.');
    output=Buffer.from(JSON.stringify(parsed));
  } else if (!raw.subarray(0,120).toString().includes('LATITUDE,LONGITUDE')) {
    throw Error('Invalid cities table.');
  }
  const temp=join(folder,'.'+randomUUID());
  await writeFile(temp,output,{mode:0o600,flag:'wx'});
  await rename(temp,join(folder,name));
  return '/geography/'+name;
}
