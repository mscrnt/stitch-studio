import {useEffect,useState,type ReactNode} from 'react';
import {useApp} from '../projects/app.ts';
import {fill} from '../projects/text.ts';
import {deviceStore} from '../offline/store.ts';
import {previewMode,previewToken,clearPreview,previewUrl} from '../utils/preview.mjs';
import './preview.css';

/** A preview is a separate tab; it never replaces the real admin sign-in. */
export default function PreviewBoundary({children}:{children:ReactNode}){
 const {t,user,loading}=useApp();const [expired,setExpired]=useState(false);
 useEffect(()=>{
  if(!previewMode)return;
  const forget=()=>void deviceStore.discardPreview();window.addEventListener('pagehide',forget);
  return()=>window.removeEventListener('pagehide',forget);
 },[]);
 useEffect(()=>{
  if(!previewMode||!user?.preview)return;
  const left=Date.parse(user.preview.expires_at)-Date.now();
  const timer=setTimeout(()=>setExpired(true),Math.max(0,left));return()=>clearTimeout(timer);
 },[user?.preview?.expires_at]);
 if(!previewMode)return children;
 const exit=async()=>{
  try{await fetch('/api/auth/end-preview',{method:'POST',headers:{'X-Session-Token':previewToken()},signal:AbortSignal.timeout(3000)});}catch{/* It expires on the server as well. */}
  clearPreview();await deviceStore.discardPreview();location.replace('/');
 };
 const protectLink=(event:React.MouseEvent)=>{
  const link=(event.target as Element).closest<HTMLAnchorElement>('a[href]');
  if(link&&new URL(link.href).origin===location.origin&&new URL(link.href).pathname.startsWith('/api/'))link.href=previewUrl(link.href);
 };
 return <div className="admin-preview-shell" data-admin-preview>
  <aside className="admin-preview-banner" aria-label={t('previewTitle')}>
   <div><strong>{user?.preview?fill(t('previewViewing'),{name:user.username}):t('previewTitle')}</strong><p>{t('previewReadOnly')}</p></div>
   <button className="project-button" type="button" onClick={()=>void exit()}>{t('previewReturn')}</button>
  </aside>
  {/* The frame holds the app's fixed bars below the banner and never moves; only the part inside it scrolls. */}
  <div className="admin-preview-content">
   <div className="admin-preview-scroll" data-admin-preview-scroll onClickCapture={protectLink}>
    {loading?<p role="status">{t('loading')}</p>:!user?.preview||expired?<p role="alert">{t('previewEnded')}</p>:children}
   </div>
  </div>
 </div>;
}
