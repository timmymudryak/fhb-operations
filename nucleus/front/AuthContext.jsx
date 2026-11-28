import React,{createContext,useCallback,useContext,useEffect,useState} from 'react';
import {api,base44} from '@/api/base44Client';
const AuthContext=createContext(null);
export function AuthProvider({children}){
  const [user,setUser]=useState(null);
  const [ready,setReady]=useState(false);
  const checkUserAuth=useCallback(async()=>{try{setUser(await base44.auth.me());}catch{setUser(null);}finally{setReady(true);}},[]);
  useEffect(()=>{(async()=>{
    const hash=new URLSearchParams(window.location.hash.slice(1));
    if(hash.has('fhb_ticket')){const ticket=hash.get('fhb_ticket');history.replaceState({},'',window.location.pathname+window.location.search);
      try{await api('/local/exchange',{ticket});}catch{setReady(true);return;}}
    await checkUserAuth();
  })();},[checkUserAuth]);
  return <AuthContext.Provider value={{user,isAuthenticated:!!user,isLoadingAuth:!ready,isLoadingPublicSettings:false,authError:null,appPublicSettings:{},authChecked:ready,logout:base44.auth.logout,navigateToLogin:base44.auth.redirectToLogin,checkUserAuth,checkAppState:checkUserAuth}}>{children}</AuthContext.Provider>;
}
export const useAuth=()=>useContext(AuthContext);
