import {useState} from 'react';
import {ArrowLeft,ZoomIn,ZoomOut} from 'lucide-react';
import {pdfPageUrl,imageUrl} from '../utils/api.js';
import {fill,type Translate} from '../projects/text.ts';

/** The original stays separate from the editable copy, including every pictured page. */
export default function OriginalPreview({recipe,pages,images,t,onClose}:{recipe:string;pages:string[];images:string[];t:Translate;onClose:()=>void}){
  const [page,setPage]=useState(0),[zoom,setZoom]=useState(1);
  const files=pages.length?pages:images;
  const index=Math.min(page,Math.max(0,files.length-1));
  return <section className="copy-original-preview" data-copy-original-preview>
    <div className="copy-original-controls">
      <button type="button" className="project-button" onClick={onClose}><ArrowLeft size={18}/>{t('guideBackToPattern')}</button>
      <select aria-label={t('extractGoTo')} value={index} onChange={event=>{setPage(Number(event.target.value));setZoom(1);}}>
        {files.map((file,i)=><option key={file} value={i}>{fill(t('guidePage'),{n:i+1,total:files.length})}</option>)}
      </select>
    </div>
    <div className="copy-original-zoom">
      <button type="button" className="project-button" aria-label={t('projectZoomOut')} disabled={zoom<=1} onClick={()=>setZoom(value=>Math.max(1,value-.5))}><ZoomOut size={18}/></button>
      <button type="button" className="project-button" onClick={()=>setZoom(1)}>{t('nativeFigureFit')}</button>
      <button type="button" className="project-button" aria-label={t('projectZoomIn')} disabled={zoom>=4} onClick={()=>setZoom(value=>Math.min(4,value+.5))}><ZoomIn size={18}/></button>
    </div>
    <div className="copy-original-scroll">
      {files[index]?<img key={files[index]} src={pages.length?pdfPageUrl(recipe,files[index]):imageUrl(recipe,files[index])}
        alt={fill(t('guidePage'),{n:index+1,total:files.length})} style={{width:`${zoom*100}%`,maxWidth:'none'}}/>:
        <p role="status">{t('projectPreparing')}</p>}
    </div>
  </section>;
}
