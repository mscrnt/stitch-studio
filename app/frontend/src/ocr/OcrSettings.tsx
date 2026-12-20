/** Optional local OCR, independent of provider accounts or the AI feature switch. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { isCurrent } from '../offline/visit.ts';
import './ocr.css';

interface Status {
  engine_available: boolean;
  languages: {language:string; code:string; size:number; sha256:string; license:string; license_url:string; installed:boolean; ready:boolean}[];
}

export default function OcrSettings() {
  const {t, visit, language} = useApp();
  const [data, setData] = useState<Status | null>(null);
  const [failed, setFailed] = useState(false);
  const sequence = useRef(0);
  const load = useCallback(async () => {
    const ticket = ++sequence.current;
    try {
      const next = await request<Status>('GET', '/admin/ocr');
      if (isCurrent(visit) && ticket === sequence.current) {setData(next); setFailed(false);}
    } catch {
      if (isCurrent(visit) && ticket === sequence.current) setFailed(true);
    }
  }, [visit]);
  useEffect(() => {setData(null); void load(); return () => {sequence.current++;};}, [load]);
  return <section className="settings-section ocr-settings" data-ocr-settings>
    <h3 className="section-heading">{t('ocrTitle')}</h3><p>{t('ocrOperatorHint')}</p>
    {failed && <p role="alert" className="project-error">{t('projectActionFailed')}</p>}
    {!data ? !failed && <p role="status">{t('loading')}</p> : <>
      {!data.engine_available && <p role="note">{t('ocrEngineMissing')}</p>}
      <ul>{data.languages.map(pack => <li key={pack.language}>
        <strong>{new Intl.DisplayNames([language], {type:'language'}).of(pack.language)}</strong>{' · '}
        {(pack.size / 1024 / 1024).toLocaleString(language, {maximumFractionDigits:1})} MiB{' · '}
        <a href={pack.license_url} target="_blank" rel="noopener noreferrer">{pack.license}</a>{' · '}
        <span>{t(pack.ready ? 'ocrReady' : pack.installed ? 'ocrEngineMissing' : 'ocrNotInstalled')}</span>
        {!pack.ready && <p><code>python -m app.cli ocr-install {pack.language} --download</code></p>}
      </li>)}</ul>
      <p className="project-hint">{t('ocrInstallHint')}</p>
    </>}
    <button type="button" className="project-button" onClick={() => void load()}>{t('ocrRefresh')}</button>
  </section>;
}
