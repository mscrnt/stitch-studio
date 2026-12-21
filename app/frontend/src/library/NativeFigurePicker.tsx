import {useEffect,useRef,useState} from 'react';
import {fill,type Translate} from '../projects/text.ts';
import {explain} from './api.ts';
import {figurePicture,fresh,withEntry,type Review,type FigureReview} from './native.ts';

/** The image and crop use the same displayed CropBox, including page rotation. */
export default function NativeFigurePicker({draft,page,fileSha,review,t,onChange,compact=false}:{draft:string;page:number;fileSha:string;review:Review;t:Translate;onChange:(value:Review)=>void;compact?:boolean}) {
  const [address,setAddress]=useState<string|null>(null),[error,setError]=useState('');
  const [ratio,setRatio]=useState(1);
  const [box,setBox]=useState<FigureReview['crop']>([0,0,1,1]),[caption,setCaption]=useState(''),[note,setNote]=useState(''),[confirmed,setConfirmed]=useState(false);
  useEffect(()=>{if(compact){setCaption(t('guidePictureCaption'));setNote(t('guideChangeNote'));setConfirmed(true);}},[compact,page,t]);
  const image=useRef<HTMLImageElement>(null),start=useRef<[number,number]|null>(null);
  useEffect(()=>{
    let active=true,url='';setAddress(null);setError('');
    figurePicture(draft,page).then(({data})=>{url=URL.createObjectURL(data);if(active)setAddress(url);else URL.revokeObjectURL(url);},reason=>{if(active)setError(explain(reason,t));});
    return()=>{active=false;if(url)URL.revokeObjectURL(url);};
  },[draft,page,t]);
  const point=(event:React.PointerEvent):[number,number]=>{
    const bounds=image.current!.getBoundingClientRect();
    return [Math.max(0,Math.min(1,(event.clientX-bounds.left)/bounds.width)),Math.max(0,Math.min(1,(event.clientY-bounds.top)/bounds.height))];
  };
  const begin=(event:React.PointerEvent)=>{
    if(!image.current)return;
    event.currentTarget.setPointerCapture(event.pointerId);start.current=point(event);
  };
  const move=(event:React.PointerEvent)=>{
    if(!start.current)return;
    const [a,b]=start.current,[x,y]=point(event);setBox([Math.min(a,x),Math.min(b,y),Math.max(a,x),Math.max(b,y)]);
  };
  const valid=box.every(Number.isFinite) && box.every(n=>n>=0&&n<=1) && box[2]-box[0]>=.02 && box[3]-box[1]>=.02;
  const add=()=>{
    if(!valid||!caption.trim()||!note.trim()||!confirmed||!address)return;
    onChange(withEntry(review,{kind:'figures',entry:{id:fresh(review),page,crop:box,caption:caption.trim(),file_sha256:fileSha,note:note.trim()}}));
    if(!compact){setCaption('');setNote('');setConfirmed(false);}
  };
  return <fieldset className="native-figure-picker" data-native-figure-picker>
    <legend>{t('nativeFigureAdd')}</legend>
    <p className="project-hint">{t(compact?'guideCropHint':'nativeFigureHelp')}</p>
    {error&&<p role="alert">{error}</p>}
    {address?<div className="native-figure-crop" style={{width:`min(100%, ${ratio*50}vh)`}} onPointerDown={begin} onPointerMove={move} onPointerUp={()=>{start.current=null;}} onPointerCancel={()=>{start.current=null;}}>
      <img ref={image} src={address} alt={fill(t('readerSourcePage'),{n:page})} draggable={false} onLoad={event=>setRatio(event.currentTarget.naturalWidth/event.currentTarget.naturalHeight)}/>
      <span aria-hidden="true" style={{left:`${box[0]*100}%`,top:`${box[1]*100}%`,width:`${(box[2]-box[0])*100}%`,height:`${(box[3]-box[1])*100}%`}}/>
    </div>:!error&&<p role="status">{t('loading')}</p>}
    {!compact&&<div className="native-figure-coordinates">
      {(['left','top','right','bottom'] as const).map((key,i)=><label className="project-field" key={key}>
        <span>{t(`nativeFigure_${key}`)}</span>
        <input type="number" min="0" max="100" step="0.1" value={Math.round(box[i]!*1000)/10} onChange={event=>{const next=[...box] as FigureReview['crop'];next[i]=Number(event.target.value)/100;setBox(next);}}/>
      </label>)}
    </div>}
    <button type="button" className="project-button" onClick={()=>setBox([0,0,1,1])}>{t('nativeFigureWholePage')}</button>
    <label className="project-field"><span>{t('nativeFigureCaption')}</span><input value={caption} maxLength={200} onChange={event=>setCaption(event.target.value)}/></label>
    <small>{t('nativeFigureCaptionHelp')}</small>
    {!compact&&<><label className="project-field"><span>{t('nativeNote')}</span><input value={note} maxLength={500} onChange={event=>setNote(event.target.value)}/></label>
    <label className="check-row"><input type="checkbox" checked={confirmed} onChange={event=>setConfirmed(event.target.checked)}/>{t('nativeFigureConfirm')}</label></>}
    <button type="button" className="project-button" onClick={add} disabled={!valid||!caption.trim()||!note.trim()||!confirmed||!address||(review.figures?.length??0)>=12} data-native-figure-add>{t('nativeFigureKeep')}</button>
  </fieldset>;
}
