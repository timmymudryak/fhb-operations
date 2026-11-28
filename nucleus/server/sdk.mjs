import { randomBytes, createHash } from 'node:crypto';
import { HttpError } from './data.mjs';

const requests = new WeakMap();
export function bindRequest(request, store, user, mediaUrl, integrations) {
  const entities = privileged => new Proxy({}, {
    get(_, name) {
      const entity = store.entity(String(name), user, privileged);
      return new Proxy(entity, {
        get(target, method) {
          if (typeof target[method] !== 'function') return undefined;
          return async (...args) => target[method](...args);
        }
      });
    }
  });
  const core={
    CreateFileSignedUrl:async ({file_uri})=>({signed_url:mediaUrl(file_uri,user)}),
    UploadFile:async ({file})=>{
      if (!integrations?.saveMap) throw new HttpError(503,'Map storage is unavailable.');
      return {file_url: await integrations.saveMap(file)};
    },
  };
  const client = {auth:{me:async()=>user},entities:entities(false)};
  client.asServiceRole = {entities:entities(true), integrations:{Core:core},
    connectors:{getConnection:async name=>{const provider=integrations?.[name];if(!provider)throw new HttpError(503,'Connect '+name+' to this installation.');return provider();}}};
  requests.set(request,client);
}
export function createClientFromRequest(request) {
  const client=requests.get(request);
  if (!client) throw new HttpError(403,'A verified session is required.');
  return client;
}
export const secrets={get:name=>process.env['FHB_NUCLEUS_'+name]};
export const waitUntil=promise=>{Promise.resolve(promise).catch(()=>console.error('A background integration needs attention.'));};
export const digest = token => createHash('sha256').update(token).digest('hex');
export function opaque() {return randomBytes(32).toString('base64url');}
