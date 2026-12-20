import {useState} from 'react';
import type {NativeFigure} from '../library/nativeReview.ts';
import {fill,type Translate} from './text.ts';

export const figureAddress=(figure:NativeFigure)=>'data:image/png;base64,'+figure.image.base64;

function Figure({figure,t}:{figure:NativeFigure;t:Translate}) {
  const [full,setFull]=useState(false),[failed,setFailed]=useState(false);
  return <figure className="native-reference-figure" data-native-figure>
    <figcaption><strong>{figure.caption}</strong><span>{fill(t('readerSourcePage'),{n:figure.page})}</span></figcaption>
    {failed?<p role="status">{t('nativeFigureMissing')}</p>:<div className="native-figure-pan" tabIndex={0} role="region" aria-label={figure.caption}>
      <img src={figureAddress(figure)} alt={figure.caption} width={figure.image.width} height={figure.image.height} loading="lazy" decoding="async"
        style={full?{width:figure.image.width,maxWidth:'none'}:{width:'100%',height:'auto'}} onError={()=>setFailed(true)}/>
    </div>}
    <div className="extract-actions">
      <button type="button" className="project-button" aria-pressed={full} onClick={()=>setFull(!full)}>{t(full?'nativeFigureFit':'nativeFigureFull')}</button>
      <a className="project-button" href={figureAddress(figure)} download={`diagram-page-${figure.page}.png`}>{t('download')}</a>
    </div>
  </figure>;
}

export default function NativeFigures({figures,t}:{figures:NativeFigure[];t:Translate}) {
  if(!figures.length)return null;
  return <details className="native-reader-more" data-native-figures>
    <summary>{t('nativeFigureTitle')}</summary><p className="project-hint">{t('nativeFigureReaderHelp')}</p>
    {figures.map(figure=><Figure key={figure.id} figure={figure} t={t}/>)}
  </details>;
}
