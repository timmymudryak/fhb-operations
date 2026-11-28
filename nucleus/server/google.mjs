import {createHash} from 'node:crypto';
import {createRemoteJWKSet,jwtVerify} from 'jose';
import {digest,opaque} from './sdk.mjs';
import {HttpError} from './data.mjs';

const keys=createRemoteJWKSet(new URL('https://www.googleapis.com/oauth2/v3/certs'));
const issuers=['https://accounts.google.com','accounts.google.com'];
const time=()=>Math.floor(Date.now()/1000);

export function googleLogin(store,origin,options={}){
  const cfg=options.config||process.env;
  const client=cfg.FHB_NUCLEUS_GOOGLE_CLIENT_ID, secret=cfg.FHB_NUCLEUS_GOOGLE_CLIENT_SECRET;
  const callback=origin+'/auth/google/callback';
  const db=store.db;
  db.exec(`CREATE TABLE IF NOT EXISTS oauth_state(digest TEXT PRIMARY KEY,nonce TEXT NOT NULL,verifier TEXT NOT NULL,expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS oauth_binding(subject TEXT PRIMARY KEY,user_id TEXT NOT NULL UNIQUE)`);
  const available=Boolean(client&&secret&&(origin.startsWith('https://')||new URL(origin).hostname==='127.0.0.1'));
  function enabled(){if(!available)throw new HttpError(503,'Google sign-in is not configured on this installation.');}
  function begin(){
    enabled();
    const state=opaque(),nonce=opaque(),verifier=opaque();
    db.prepare('DELETE FROM oauth_state WHERE expires<=?').run(time());
    db.prepare('INSERT INTO oauth_state VALUES(?,?,?,?)').run(digest(state),nonce,verifier,time()+300);
    const query=new URLSearchParams({client_id:client,redirect_uri:callback,response_type:'code',
      scope:'openid email',state,nonce,prompt:'select_account',code_challenge_method:'S256',
      code_challenge:createHash('sha256').update(verifier).digest('base64url')});
    return {state,location:'https://accounts.google.com/o/oauth2/v2/auth?'+query.toString()};
  }
  async function finish(query,browserState){
    enabled();
    const state=query.get('state');
    if(!state||!browserState||state!==browserState||!query.get('code'))throw new HttpError(401,'The Google sign-in request expired.');
    const flow=db.prepare('DELETE FROM oauth_state WHERE digest=? AND expires>? RETURNING nonce,verifier').get(digest(state),time());
    if(!flow)throw new HttpError(401,'The Google sign-in request expired.');
    const exchange=options.exchange||async function(code,verifier){
      const response=await fetch('https://oauth2.googleapis.com/token',{method:'POST',
        body:new URLSearchParams({code,client_id:client,client_secret:secret,redirect_uri:callback,
          grant_type:'authorization_code',code_verifier:verifier}),signal:AbortSignal.timeout(10000)});
      if(!response.ok)throw new HttpError(401,'Google did not approve the sign-in.');
      return (await response.json()).id_token;
    };
    const token=await exchange(query.get('code'),flow.verifier);
    let payload;
    try{
      ({payload}=await jwtVerify(token,options.keySet||keys,{audience:client,issuer:issuers,
        algorithms:['RS256'],requiredClaims:['sub','iat','exp','email','nonce'],maxTokenAge:'10m',clockTolerance:10}));
    }catch{throw new HttpError(401,'Google could not verify this identity.');}
    if(payload.nonce!==flow.nonce||payload.email_verified!==true||(payload.azp&&payload.azp!==client))
      throw new HttpError(401,'Google could not verify this identity.');
    const bound=db.prepare('SELECT user_id FROM oauth_binding WHERE subject=?').get(payload.sub);
    if(bound){
      const user=store.raw('User',bound.user_id);
      if(user&&!user.status_pending_deletion)return user.id;
      throw new HttpError(403,'A joined, active Nucleus account is required.');
    }
    const email=String(payload.email).toLowerCase();
    const domain=email.split('@')[1];
    if(domain!=='gmail.com'&&(!payload.hd||String(payload.hd).toLowerCase()!==domain))
      throw new HttpError(403,'Use an administrator-issued individual link for this account.');
    const rows=db.prepare("SELECT body FROM records WHERE entity='User' AND lower(json_extract(body,'$.email'))=?").all(email);
    const user=rows.length===1?JSON.parse(rows[0].body):null;
    if(!user||user.status_pending_deletion||db.prepare('SELECT 1 FROM oauth_binding WHERE user_id=?').get(user.id))
      throw new HttpError(403,'A joined, active Nucleus account is required.');
    db.prepare('INSERT INTO oauth_binding VALUES(?,?)').run(payload.sub,user.id);
    return user.id;
  }
  return {available,begin,finish};
}
