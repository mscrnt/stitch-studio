import {useEffect,useRef,useState} from 'react';
import {Field} from '../stash/parts.tsx';
import {fill,type Translate} from '../projects/text.ts';
import {errorText} from '../ai-import/errors.ts';

export interface SourceArea {page:number;crop:[number,number,number,number]}

/** Same displayed CropBox as the server render. The final request shows exact PNGs. */
export default function SourceAreaPicker({sourceKey,loadPage,value,pages,index,t,onChange,onRemove}:{
  sourceKey:string;loadPage:(page:number)=>Promise<{data:Blob}>;value:SourceArea;pages:number;index:number;t:Translate;onChange:(view:SourceArea)=>void;onRemove:()=>void;
}) {
  const [url,setUrl]=useState(''),[error,setError]=useState(''),[ratio,setRatio]=useState(1);
  const image=useRef<HTMLImageElement>(null),start=useRef<[number,number]|null>(null);
  useEffect(()=>{
    let active=true,address='';setUrl('');setError('');
    const timer=setTimeout(()=>{
      if(!Number.isInteger(value.page)||value.page<1||value.page>pages)return;
      loadPage(value.page).then(({data})=>{
        address=URL.createObjectURL(data);if(active)setUrl(address);else URL.revokeObjectURL(address);
      },problem=>{if(active)setError(errorText(t,problem));});
    },250);
    return()=>{active=false;clearTimeout(timer);if(address)URL.revokeObjectURL(address);};
  },[sourceKey,loadPage,value.page,pages,t]);
  const point=(event:React.PointerEvent):[number,number]=>{
    const bounds=image.current!.getBoundingClientRect();
    return [Math.max(0,Math.min(1,(event.clientX-bounds.left)/bounds.width)),Math.max(0,Math.min(1,(event.clientY-bounds.top)/bounds.height))];
  };
  const begin=(event:React.PointerEvent)=>{
    if(!image.current)return;event.currentTarget.setPointerCapture(event.pointerId);start.current=point(event);
  };
  const move=(event:React.PointerEvent)=>{
    if(!start.current||!image.current)return;
    const [a,b]=start.current,[x,y]=point(event);onChange({...value,crop:[Math.min(a,x),Math.min(b,y),Math.max(a,x),Math.max(b,y)]});
  };
  const box=value.crop;
  return <fieldset className="import-ai-image-choice" data-ai-image-choice>
    <legend>{fill(t('importAiImageNumber'),{n:index+1})}</legend>
    <Field label={t('importAiImagePage')}><input name={`ai-image-page-${index}`} type="number" min={1} max={pages} value={value.page} onChange={e=>onChange({...value,page:Number(e.target.value)})}/></Field>
    {error&&<p role="alert">{error}</p>}
    {url?<div className="import-ai-crop" style={{width:`min(100%, ${ratio*50}vh)`}} onPointerDown={begin} onPointerMove={move} onPointerUp={()=>{start.current=null;}} onPointerCancel={()=>{start.current=null;}}>
      <img ref={image} src={url} alt={fill(t('readerSourcePage'),{n:value.page})} draggable={false} onLoad={e=>setRatio(e.currentTarget.naturalWidth/e.currentTarget.naturalHeight)}/>
      <span aria-hidden="true" style={{left:`${box[0]*100}%`,top:`${box[1]*100}%`,width:`${(box[2]-box[0])*100}%`,height:`${(box[3]-box[1])*100}%`}}/>
    </div>:!error&&<p role="status">{t('loading')}</p>}
    <div className="import-ai-coordinates">
      {(['left','top','right','bottom'] as const).map((key,i)=><Field key={key} label={t(`nativeFigure_${key}`)}>
        <input type="number" min={0} max={100} step="0.1" name={`ai-image-${index}-${key}`} value={Math.round(box[i]!*1000)/10} onChange={e=>{
          const crop=[...box] as SourceArea['crop'];crop[i]=Number(e.target.value)/100;onChange({...value,crop});
        }}/>
      </Field>)}
    </div>
    <div className="import-ai-actions">
      <button className="project-button" type="button" onClick={()=>onChange({...value,crop:[0,0,1,1]})}>{t('nativeFigureWholePage')}</button>
      <button className="project-button" type="button" onClick={onRemove}>{t('importAiRemoveImage')}</button>
    </div>
  </fieldset>;
}
