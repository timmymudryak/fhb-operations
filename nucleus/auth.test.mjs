import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {generateKeyPair, SignJWT} from 'jose';
import {googleLogin} from './server/google.mjs';

const origin='http://127.0.0.1:5797';
const owner='operations@example.org';
async function fixture(profile={}){
  const db=new DatabaseSync(':memory:');
  db.exec('CREATE TABLE records(entity TEXT,id TEXT,body TEXT)');
  db.prepare('INSERT INTO records VALUES(?,?,?)').run('User','test-user',JSON.stringify({id:'test-user',email:owner}));
  const store={db,raw:(type,id)=>JSON.parse(db.prepare('SELECT body FROM records WHERE entity=? AND id=?').get(type,id).body)};
  const {privateKey,publicKey}=await generateKeyPair('RS256');
  let tokenNonce;
  const adapter=googleLogin(store,origin,{config:{FHB_NUCLEUS_GOOGLE_CLIENT_ID:'fixture',FHB_NUCLEUS_GOOGLE_CLIENT_SECRET:'example'},
    keySet:publicKey,exchange:async()=>new SignJWT({email:owner,email_verified:true,hd:'example.org',nonce:tokenNonce,...profile})
      .setProtectedHeader({alg:'RS256'}).setIssuedAt().setExpirationTime('5m').setIssuer('https://accounts.google.com')
      .setAudience('fixture').setSubject('sample-subject').sign(privateKey)});
  const ticket=adapter.begin();
  const url=new URL(ticket.location);
  tokenNonce=url.searchParams.get('nonce');
  const callback=new URLSearchParams({state:ticket.state,code:'fixture-code'});
  return {db,adapter,callback,state:ticket.state};
}
test('A verified company account is bound once to the joined profile',async()=>{
  const {db,adapter,callback,state}=await fixture();
  assert.equal(await adapter.finish(callback,state),'test-user');
  assert.equal(db.prepare('SELECT count(*) AS n FROM oauth_binding').get().n,1);
  await assert.rejects(adapter.finish(callback,state),/expired/);
  db.close();
});
test('Invited-only, unverified, expired-state and unbound consumer identities cannot join',async()=>{
  for(const profile of [{email:'elsewhere@example.org'},{email_verified:false},{hd:'other.example'},{nonce:'stale'}]){
    const {db,adapter,callback,state}=await fixture(profile);
    await assert.rejects(adapter.finish(callback,state),err=>[401,403].includes(err.status));
    assert.equal(db.prepare('SELECT count(*) AS n FROM oauth_binding').get().n,0);
    db.close();
  }
  const {db,adapter,callback}=await fixture();
  await assert.rejects(adapter.finish(callback,'wrong-state'),/expired/);
  db.close();
});
