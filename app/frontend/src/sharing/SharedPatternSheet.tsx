/** ST-188: a pattern someone shared with this person, opened. The pattern itself first: its cover and pages, who shared
 * it, what one may do with it as small pictures, and one clear button. What the owner said about it, and the rarer
 * actions (report, block, remove), are a click away instead of in the way. */
import { useId, useRef, useState, type FormEvent } from 'react';
import { BookOpen, Check, Copy, Eye, FileText, Folder, Globe, Info, MoreHorizontal, PenLine, Share2, X } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { Dialog, useDialog } from '../components/dialog.tsx';
import type { PatternFolder } from '../library/folders.ts';
import { fileAddress, RIGHTS, type Received, type Shown, type ShownPattern } from './api.ts';
import { PatternAbout, PatternBody, patternPictures } from './Shown.tsx';
import './sharing.css';

const RIGHT_ICONS = { view: Eye, copy: Copy, derive: PenLine, republish: Share2, publish: Globe } as const;

export interface SheetState {
  busy: boolean; unsure: boolean; error: string; added: boolean; withNative: boolean;
  folders: PatternFolder[] | null; folder: string;
}

export default function SharedPatternSheet({ item, shown, pattern, state, onAdd, onOpenCopy, onFile, onReport, onBlock, onRemove, onClose }: {
  item: Received; shown: Shown | null; pattern: ShownPattern | null; state: SheetState;
  onAdd: () => void; onOpenCopy: (recipe: string) => void; onFile: (folder: string) => void;
  onReport: () => void; onBlock: () => void; onRemove: () => void; onClose: () => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const id = useId();
  const [more, setMore] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  // A small menu: Escape, a click elsewhere or leaving it closes the menu, not the window.
  useDialog(menu, { open: more, onClose: () => setMore(false), modal: false });
  const { busy, unsure, error, added, withNative, folders, folder } = state;
  const pictures = pattern ? patternPictures(pattern) : [];
  const cover = pictures[0] ?? pattern?.files.find(file => file.role === 'thumbnail');
  const pdf = pattern?.files.find(file => file.role === 'pdf');
  const rights = shown?.rights ?? { view: true, copy: false, derive: false, republish: false, publish: false };
  const allowed = (['view', ...RIGHTS.filter(right => rights[right])] as (keyof typeof RIGHT_ICONS)[]);
  const copied = shown?.copy ?? null;
  const canCopy = Boolean(rights.copy);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (busy || !online) return;
    if (copied) onOpenCopy(copied); else if (canCopy) onAdd();
  };
  const initial = (item.from || '?').trim().charAt(0).toUpperCase();
  return (
    <Dialog className="project-dialog shared-sheet" labelledBy={`${id}-title`} onClose={onClose} busy={busy}>
      {close => (
        <form className="shared-sheet-form" onSubmit={submit}>
          {/* The way out first, as in every dialog here; the More menu beside it. */}
          <header className="shared-sheet-tools">
            <button type="button" className="project-icon-button" onClick={close} disabled={busy} aria-label={t('close')}><X size={20} /></button>
            <div className="shared-sheet-more" data-share-more>
              <button type="button" className="project-icon-button" aria-expanded={more} aria-label={t('sharedMore')}
                onClick={() => setMore(now => !now)} data-share-more-button><MoreHorizontal size={20} /></button>
              {more && <div className="shared-sheet-menu" ref={menu} role="group" aria-label={t('sharedMore')} tabIndex={-1} onClick={() => setMore(false)}>
                <button type="button" onClick={onReport} data-report>{t('reportDo')}</button>
                <button type="button" onClick={onBlock} data-block>{t('blockDo')}</button>
                <button type="button" className="shared-sheet-menu-danger" onClick={onRemove} disabled={busy} data-remove>{t('shareRemove')}</button>
              </div>}
            </div>
          </header>

          <div className={`shared-sheet-top${shown ? ' shared-thing' : ''}`}>
            <figure className="shared-sheet-cover">
              {cover && shown ? <a href={fileAddress(shown.id, cover.id)} target="_blank" rel="noopener noreferrer" aria-label={fill(t('sharePageAlt'), { number: 1, title: item.title })}>
                <img src={fileAddress(shown.id, cover.id)} alt="" />
              </a> : <div className="shared-sheet-cover-empty" aria-hidden="true"><BookOpen size={44} /></div>}
            </figure>

            <div className="shared-sheet-side">
              <h2 id={`${id}-title`} className="shared-title">{item.title}</h2>
              <p className="shared-sheet-from"><span className="shared-sheet-initial" aria-hidden="true">{initial}</span>{fill(t('sharedFromLine'), { name: item.from })}</p>

              {shown && <ul className="shared-sheet-rights" data-rights aria-label={t('shareAllowed')}>
                {allowed.map(right => {
                  const Icon = RIGHT_ICONS[right];
                  return <li key={right} data-right={right}><Icon size={15} aria-hidden="true" />{t(`sharedMay_${right}`)}</li>;
                })}
              </ul>}

              {copied && <p className="shared-sheet-note" role="status" data-copied><Check size={17} aria-hidden="true" /> {t(added ? 'shareCopyDone' : 'shareCopyHave')}</p>}
              {copied && withNative && <p className="project-hint" data-copied-native>{t('passCopyHasIt')}</p>}
              {shown && !canCopy && <p className="shared-sheet-quiet" data-view-only>{fill(t('sharedReadHere'), { name: item.from })}</p>}

              <footer className="shared-sheet-actions">
                {(canCopy || copied) && <button type="submit" className="project-button project-button--main" disabled={busy || !online}>
                  {unsure && !copied ? t('saveRetryNow') : t(copied ? 'shareOpenCopy' : 'shareAddCopy')}</button>}
                {pdf && shown && <a className="project-button" href={fileAddress(shown.id, pdf.id)} target="_blank" rel="noopener noreferrer" data-share-pdf>
                  <FileText size={16} aria-hidden="true" /> {t('shareOpenPdf')}</a>}
              </footer>

              {folders && folders.length > 0 && (
                <label className="shared-sheet-folder" data-shared-folder>
                  <Folder size={16} aria-hidden="true" />
                  <span className="visually-hidden">{t('folderChoose')}</span>
                  <select value={folder} disabled={busy || !online} onChange={event => onFile(event.target.value)}>
                    <option value="">{t('folderUnfiled')}</option>
                    {folders.map(choice => <option key={choice.id} value={choice.id}>{choice.name}</option>)}
                  </select>
                </label>
              )}

              {(error || !online) && <p className="project-error" role="alert">{online ? error : t('shareNeedsConnection')}</p>}
              {!shown && !error && <p role="status" className="shared-sheet-quiet">{t('loading')}</p>}
            </div>
          </div>

          {shown && pattern && pictures.length > 1 && (
            <section className="shared-sheet-pages" aria-label={fill(t('sharedPages'), { n: pictures.length })}>
              <h3>{fill(t('sharedPages'), { n: pictures.length })}</h3>
              <div className="shared-sheet-page-grid">{pictures.map((file, index) => (
                <a key={file.id} href={fileAddress(shown.id, file.id)} target="_blank" rel="noopener noreferrer">
                  <img src={fileAddress(shown.id, file.id)} alt={fill(t('sharePageAlt'), { number: index + 1, title: pattern.title })} loading="lazy" />
                  <span aria-hidden="true">{index + 1}</span>
                </a>
              ))}</div>
            </section>
          )}

          {shown && pattern && <div className="shared-sheet-body"><PatternBody shown={shown} pattern={pattern} share={shown.id} /></div>}

          {shown && pattern && (
            <details className="shared-sheet-about" data-share-about>
              <summary><Info size={15} aria-hidden="true" /> {t('sharedAbout')}</summary>
              <div className="shared-sheet-about-body">
                <PatternAbout shown={shown} pattern={pattern} />
                <p className="project-hint">{t('shareOnlineOnly')}</p>
              </div>
            </details>
          )}
        </form>
      )}
    </Dialog>
  );
}
