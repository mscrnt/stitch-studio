import { useEffect, useRef, useState, type DragEvent } from 'react';
import { ChevronRight, ClipboardPaste, FileText, FolderOpen, Image, Link2, Upload } from 'lucide-react';
import { isCurrent } from '../offline/visit.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field } from '../stash/parts.tsx';
import { ACCEPT, groupFiles, type Group } from './files.ts';
import { explain, pasteText, readLink, uploadGroup, type LinkAnswer } from './api.ts';
import './library.css';
import CreatePattern from './CreatePattern.tsx';

type Way = 'files' | 'text' | 'link' | 'create';

/** The first step of an import: files, pasted text or the address of a page. Everything then waits to be looked through. */
export default function AddPatterns({ waiting, onReady, onWaiting, onTyped, onCreated, initialWay='files',onWay }: { waiting: number; onReady: () => void; onWaiting: () => void; onTyped: (typed: boolean) => void; onCreated:(id:string)=>void;initialWay?:Way;onWay?:(way:Way)=>void }) {
  const { t, visit } = useApp();
  const [way, setWay] = useState<Way>(initialWay);
  const [authorStarted,setAuthorStarted]=useState(initialWay==='create');
  const [authorDirty,setAuthorDirty]=useState(false);
  useEffect(()=>onWay?.(way),[way,onWay]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [left, setLeft] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [failed, setFailed] = useState<{ name: string; reason: string }[]>([]);
  const [text, setText] = useState('');
  const [title, setTitle] = useState('');
  const [markdown, setMarkdown] = useState(false);
  const [url, setUrl] = useState('');
  const [outcome, setOutcome] = useState<Exclude<LinkAnswer['outcome'], 'staged'> | ''>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const folderInput = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  // The window around this asks before something chosen or typed is lost.
  const typed = Boolean(groups.length || progress || text.trim() || title.trim() || url.trim() || authorDirty);
  useEffect(() => { onTyped(typed); return () => onTyped(false); }, [typed]);

  const choose = (files: FileList | null) => {
    if (!files?.length) return;
    const found = groupFiles(Array.from(files), t('importPictures'));
    setGroups(found.groups);
    setLeft(found.left);
    setFailed([]);
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    choose(event.dataTransfer.files);
  };

  const sendFiles = async () => {
    const problems: typeof failed = [];
    setProgress({ done: 0, total: groups.length });
    for (const [index, group] of groups.entries()) {
      try { await uploadGroup(group.name, group.files); } catch (reason) { problems.push({ name: group.name, reason: explain(reason, t) }); }
      if (!isCurrent(visit)) { setProgress(null); setGroups(groups.slice(index)); return; }   // whoever is here now decides about the rest
      setProgress({ done: index + 1, total: groups.length });
    }
    setProgress(null);
    setFailed(problems);
    setGroups([]);
    if (!problems.length) onReady();   // otherwise the person reads first what was left out
  };
  const run = async (action: () => Promise<LinkAnswer['outcome']>) => {
    setBusy(true);
    setError('');
    setOutcome('');
    try {
      const answer = await action();
      if (answer === 'staged') onReady(); else setOutcome(answer);
    } catch (reason) {
      setError(explain(reason, t));
    } finally {
      setBusy(false);
    }
  };
  const go = (next: Way) => { if(next==='create')setAuthorStarted(true);setWay(next); setError(''); setOutcome(''); };

  if (progress) return (
    <div className="iw-uploading" role="status">
      <h3>{t('importUploading')}</h3>
      <p>{progress.done} / {progress.total}</p>
      <div className="iw-upload-track"><div className="iw-upload-fill" style={{ width: `${(progress.done / progress.total) * 100}%` }} /></div>
      <p className="project-hint">{t('importUploadingHint')}</p>
    </div>
  );

  return (
    <div className="add-patterns">
      {waiting > 0 && <p className="project-note">{fill(t('importWaiting'), { n: waiting })} <button type="button" className="project-button" onClick={onWaiting}>{t('importContinue')}</button></p>}
      <div className="projects-filter" role="group" aria-label={t('importWizardTitle')}>
        {([['files', Upload, 'importWayFiles'], ['text', ClipboardPaste, 'importWayText'], ['link', Link2, 'importWayLink'], ['create',FileText,'authorTitle']] as const).map(([key, Icon, label]) => (
          <button type="button" key={key} aria-pressed={way === key} onClick={() => go(key)}><Icon size={16} /> {t(label)}</button>
        ))}
      </div>

      {authorStarted&&<div hidden={way!=='create'}><CreatePattern onCreated={onCreated} onTyped={setAuthorDirty}/></div>}

      {way === 'files' && <>
        {failed.length > 0 && (
          <div className="project-error" role="alert">
            <p>{t('importFailed')}</p>
            <ul>{failed.map((item, index) => <li key={index}><strong>{item.name}</strong>: {item.reason}</li>)}</ul>
            <button type="button" onClick={onReady}>{t('importContinue')}</button>
          </div>
        )}
        <div className={`add-drop ${over ? 'add-drop--over' : ''}`} onDragOver={event => { event.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
          <p>{t('importDropHint')}</p>
          <div className="lot-actions">
            <button type="button" className="project-button project-button--main" onClick={() => fileInput.current?.click()}><Upload size={16} /> {t('importSelectFiles')}</button>
            <button type="button" className="project-button" onClick={() => folderInput.current?.click()}><FolderOpen size={16} /> {t('importSelectFolder')}</button>
          </div>
          <p className="project-hint">{t('importTypes')}</p>
          <input ref={fileInput} type="file" hidden multiple accept={ACCEPT} aria-label={t('importSelectFiles')} onChange={event => { choose(event.target.files); event.target.value = ''; }} />
          <input ref={folderInput} type="file" hidden multiple {...{ webkitdirectory: '' }} aria-label={t('importSelectFolder')} onChange={event => { choose(event.target.files); event.target.value = ''; }} />
        </div>
        {left.length > 0 && <p className="project-error" role="alert">{t('importLeftOut')} {left.slice(0, 10).map(file => file.name).join(', ')}{left.length > 10 && ` +${left.length - 10}`}</p>}
        {groups.length > 0 && (
          <section aria-label={t('importFound')}>
            <h3>{t('importFound')}: {groups.length}</h3>
            <ul className="history-list">
              {groups.map((group, index) => (
                <li key={index}>
                  <strong>{group.kind === 'images' ? <Image size={16} /> : <FileText size={16} />} {group.name}</strong>
                  <span>{group.kind === 'images' ? group.files.map(file => file.name).join(', ') : t(group.kind === 'pdf' ? 'pdfView' : 'readingTextView')}</span>
                </li>
              ))}
            </ul>
            <button type="button" className="project-button project-button--main" onClick={() => void sendFiles()}>{t('importStartWizard')} <ChevronRight size={16} /></button>
          </section>
        )}
      </>}

      {way === 'text' && (
        <form className="add-form" onSubmit={event => { event.preventDefault(); void run(() => pasteText({ text, title, format: markdown ? 'markdown' : 'plain' }).then(() => 'staged')); }}>
          <Field label={t('importNameLabel')}><input value={title} maxLength={300} autoComplete="off" onChange={event => setTitle(event.target.value)} /></Field>
          <Field label={t('importPasteLabel')} hint={t('importPasteHint')}><textarea rows={12} value={text} onChange={event => setText(event.target.value)} /></Field>
          <label className="project-check"><input type="checkbox" checked={markdown} onChange={event => setMarkdown(event.target.checked)} /><span>{t('importMarkdown')}</span></label>
          <button type="submit" className="project-button project-button--main" disabled={busy || !text.trim()}>{t('importLook')} <ChevronRight size={16} /></button>
        </form>
      )}

      {way === 'link' && (
        <form className="add-form" onSubmit={event => { event.preventDefault(); void run(() => readLink(url.trim()).then(answer => answer.outcome)); }}>
          <Field label={t('importLinkLabel')} hint={t('importLinkHint')}>
            <input type="url" inputMode="url" autoComplete="off" maxLength={2000} placeholder="https://" value={url} onChange={event => { setUrl(event.target.value); setOutcome(''); }} />
          </Field>
          <button type="submit" className="project-button project-button--main" disabled={busy || !/^https?:\/\/\S+$/i.test(url.trim())}>{t(busy ? 'pageReading' : 'importLook')} <ChevronRight size={16} /></button>
          {outcome && (
            <div className="project-question" role="alert" data-outcome={outcome}>
              <p>{t(`link_${outcome}`)} {t('linkInstead')}</p>
              <div>
                <button type="button" className="project-button" onClick={() => go('files')}>{t('importWayFiles')}</button>
                <button type="button" className="project-button" onClick={() => go('text')}>{t('importWayText')}</button>
              </div>
            </div>
          )}
        </form>
      )}
      {error && <p className="project-error" role="alert">{error}</p>}
    </div>
  );
}
