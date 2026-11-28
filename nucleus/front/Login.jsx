import React,{useEffect,useState} from 'react';
import {Navigate} from 'react-router-dom';
import {useAuth} from '@/lib/AuthContext';
export default function Login(){
  const {user,authChecked}=useAuth();
  const [google,setGoogle]=useState(false);
  useEffect(()=>{fetch('/auth/options').then(r=>r.json()).then(v=>setGoogle(v.google)).catch(()=>{});},[]);
  if(!authChecked)return null;
  if(user)return <Navigate to="/" replace/>;
  return <main className="mx-auto max-w-md space-y-5 px-6 pt-32"><h1 className="text-3xl font-semibold">FHB Nucleus</h1>
    {google&&<a className="inline-block rounded-lg bg-primary px-4 py-3 text-primary-foreground" href="/auth/google">Sign in with Google</a>}
    <p>Use your individual FHB sign-in link. On the operations Mac, open <strong>Open FHB Nucleus</strong> in Operations Studio.</p>
    <p className="text-sm text-muted-foreground">If your link has expired, ask your workspace administrator for a new one.</p></main>;
}
