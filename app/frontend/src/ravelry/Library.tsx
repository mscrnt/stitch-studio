/** ST-169: the PDFs of a member's own Ravelry library, as a collection of My Library. Asked only through the member's
 * own Ravelry connection (app/backend/app/ravelry/library.py); without one the page says where to make it. A card shows
 * the pattern's name, its designer and its cover; Files lists what Ravelry has for it, and Import brings one PDF the
 * member chose into their own library, privately, through the import review every other pattern takes. Importing needs
 * a permission of its own on Ravelry (PDF downloads), asked for here and in My Account, Connections, never by itself.
 * Nothing is shared, posted or turned into a project, and no AI runs. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { BookMarked, Download, FileText, RefreshCw, X } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { ApiError, request } from '../projects/api.ts';
import { duration, fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import { LibraryHeading } from '../projects/WorkshopNav.tsx';
import { waitingImports } from '../library/api.ts';
import { useEndless } from '../social/useEndless.ts';
import type { Step } from '../social/endless.ts';
import { RavelryCover } from './Discovery.tsx';
import { listed, newList, otherConnection } from './discovery.ts';
import { favoritesPaged } from './favoritesAnswer.ts';
import { connectionsWanted } from './returned.ts';
import { filesAnswered, importAgain, importAnswered, importProblem, libraryAnswered, newImport, NO_LIBRARY, sizeOf,
  type Attachment, type Files, type Imported, type Library, type PdfState, type Volume } from './libraryAnswer.ts';
import '../social/social.css';
import './ravelry.css';
import '../library/frame.css';

const LIBRARY = '/integrations/ravelry/library';

/** The member's library, a page at a time, as the favourites are (Favorites.tsx useFavorites). */
function useLibrary(ready: boolean, again: number) {
  const { visit } = useApp();
  const [found, setFound] = useState<Library>(NO_LIBRARY);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const turn = useRef(0);
  const list = useRef(0);
  const via = useRef<string | undefined>(undefined);
  const load = useCallback(async (page: number): Promise<boolean> => {
    const mine = ++turn.current;
    setLoading(true);
    try {
      const came = libraryAnswered(await request<Partial<Library>>('GET', `${LIBRARY}?page=${page}`));
      if (mine !== turn.current || !isCurrent(visit)) return true;
      if (page <= 1) { list.current = newList(); via.current = came.connection; }
      if (page > 1 && otherConnection(via.current, came)) { setFound(NO_LIBRARY); void load(1); return true; }
      const answer = { ...came, items: listed(came.items, list.current, came.connection).map(item => ({ ...item, page })) };   // where the server finds it again
      if (favoritesPaged(NO_LIBRARY, answer, page).again) throw { code: answer.unavailable, detail: { retry_after: answer.retryAfter ?? 0 } };
      setFound(now => ({ ...favoritesPaged(now, answer, page).found, pdf: answer.pdf }));
      setFailed(false);
      return true;
    } catch (problem) {
      if (mine !== turn.current || !isCurrent(visit)) return true;
      if (page > 1) throw problem;
      setFound(NO_LIBRARY);
      setFailed(true);
      return false;
    } finally { if (mine === turn.current) setLoading(false); }
  }, [visit]);
  useEffect(() => { setFound(NO_LIBRARY); setFailed(false); if (ready) void load(1); return () => { turn.current += 1; }; }, [ready, load, again]);
  const next = (found.page ?? 1) < (found.pages ?? 0) ? (found.page ?? 1) + 1 : null;
  return { found, loading, failed, next, more: next ? () => load(next) : null, setPdf: (pdf: PdfState) => setFound(now => ({ ...now, pdf })) };
}

/** Words for a refusal, with Ravelry's own wait where it gave one. */
function problemText(t: (key: string) => string, code: string, wait = 0): string {
  return code === 'ravelry_rate_limited' && wait > 0 ? fill(t('ravelryWaitFor'), { time: duration(wait, t) }) : t(importProblem(code));
}
const codeOf = (problem: unknown): string => (problem instanceof ApiError && problem.status ? problem.code : '');   // status 0: no answer came
const waitOf = (problem: unknown): number => (problem instanceof ApiError ? Number(problem.detail?.retry_after) || 0 : 0);

/** Asks Ravelry for the PDF permission: Ravelry's own page, which sends the browser back to Connections. */
export async function allowPdfDownloads(): Promise<void> {
  const { address } = await request<{ address: string }>('POST', '/integrations/ravelry/connect', { purpose: 'library-pdf' });
  if (!address.startsWith('https://auth.ravelry.com/')) throw new Error('not Ravelry');
  window.location.assign(address);
}

/** What PDF downloads need before the first import: said once, above the cards, with the one button that asks. */
function PdfPermission({ pdf }: { pdf: PdfState }) {
  const { t } = useApp();
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  if (pdf === 'allowed') return null;
  const ask = async () => {
    setBusy(true); setError('');
    try { await allowPdfDownloads(); } catch (problem) { setError(problemText(t, codeOf(problem), waitOf(problem))); setBusy(false); }
  };
  return <div className="ravelry-pdf-permission" data-pdf-permission={pdf}>
    <p className="project-hint">{t(pdf === 'renew' ? 'ravelryPdfRenewIntro' : 'ravelryPdfIntro')}</p>
    <button type="button" className="project-button project-button--main" disabled={busy} onClick={() => void ask()}>
      {t(busy ? 'ravelryOpening' : pdf === 'renew' ? 'ravelryPdfRenew' : 'ravelryPdfAllow')}</button>
    {error && <p role="alert" className="project-error">{error}</p>}
  </div>;
}

/** Where one file's import stands on this device. `attempt` is which deliberate Import it belongs to: an answer for an
 * earlier attempt changes nothing. `op` is the server's own operation it follows, also one the server named as already
 * running. 'stalled': still downloading after the bounded wait, with Check again (a status request, never a new import). */
type Doing = { attempt: number; op: string; state: 'downloading' | 'cancelling' | 'stalled' | 'staged' | 'already' | 'failed'; recipe?: string; code?: string; wait?: number };

/** How long a device follows an import that is still downloading: every 2 seconds for 3 minutes, a little longer than
 * the server's own deadline for one download (library.py SECONDS) and its staging. */
const FOLLOW = { every: 2_000, times: 90 };
/** How many status answers in a row may not know an import yet whose own answer was lost, before that is its end. */
const UNKNOWN = 5;

/** The imports of one card's files: one deliberate POST per Import, then the server's own operation followed by status
 * requests while it downloads (after a lost answer, or one the server says is already running), and its DELETE answer
 * on Cancel. Timers and late answers end with the card, the sign-in and the attempt. */
function useImports(page: number, volumeId: number, onPdf: (pdf: PdfState) => void) {
  const { visit } = useApp();
  const [doing, setDoing] = useState<Record<number, Doing>>({});
  const now = useRef<Record<number, Doing>>({});
  const attempts = useRef<Record<number, number>>({});
  const timers = useRef(new Set<number>());
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    const pending = timers.current;
    return () => { alive.current = false; pending.forEach(timer => clearTimeout(timer)); pending.clear(); };
  }, [visit]);
  const current = (file: number, attempt: number) => alive.current && isCurrent(visit) && attempts.current[file] === attempt;
  const put = (file: number, next: Doing) => {
    if (!current(file, next.attempt)) return;
    now.current = { ...now.current, [file]: next };
    setDoing(now.current);
  };
  const later = (file: number, attempt: number, op: string, tries: number) => {
    if (!current(file, attempt)) return;
    if (tries >= FOLLOW.times) return put(file, { attempt, op, state: 'stalled' });
    const timer = window.setTimeout(() => { timers.current.delete(timer); void follow(file, attempt, op, tries + 1); }, FOLLOW.every);
    timers.current.add(timer);
  };
  /** One answer of the server about this import: where it ended, or on with following while it downloads. */
  const settle = (file: number, attempt: number, op: string, answer: Imported | null, tries = 0) => {
    if (!current(file, attempt)) return;
    if (!answer) return put(file, { attempt, op, state: 'failed', code: 'ravelry_unavailable' });
    if (answer.status === 'staged' || answer.status === 'already') return put(file, { attempt, op, state: answer.status, recipe: answer.recipe_id });
    if (answer.status === 'downloading') return later(file, attempt, op, tries);
    put(file, { attempt, op, state: 'failed', code: answer.code || (answer.status === 'cancelled' ? 'ravelry_import_cancelled' : 'ravelry_unavailable') });
  };
  /** Asks where the server's own operation stands; trouble of the moment is asked again within the same bound. */
  const follow = async (file: number, attempt: number, op: string, tries = 0): Promise<void> => {
    if (!current(file, attempt)) return;
    try {
      settle(file, attempt, op, importAnswered(await request('GET', `${LIBRARY}/imports/${op}`)), tries);
    } catch (problem) {
      if (!current(file, attempt)) return;
      const code = codeOf(problem);
      // A request whose answer was lost may not have reached the server's record yet: unknown for a few seconds is not an end.
      const early = code === 'ravelry_import_missing' && tries < UNKNOWN;
      if (code && code !== 'ravelry_unavailable' && !early) return put(file, { attempt, op, state: 'failed', code: code === 'ravelry_import_missing' ? 'ravelry_unavailable' : code });
      later(file, attempt, op, tries);
    }
  };
  /** A deliberate Import: a fresh operation, so a late answer of an earlier one is never taken for it. */
  const start = async (file: Attachment) => {
    const attempt = (attempts.current[file.id] ?? 0) + 1;
    attempts.current[file.id] = attempt;
    const op = newImport();
    put(file.id, { attempt, op, state: 'downloading' });
    try {
      settle(file.id, attempt, op, importAnswered(await request('POST', `${LIBRARY}/imports`, { op_id: op, page, volume_id: volumeId, attachment_id: file.id }, 180_000)));
    } catch (problem) {
      if (!current(file.id, attempt)) return;
      const code = codeOf(problem);
      if (!code) return void follow(file.id, attempt, op);   // no answer came: what the server made of it
      const running = problem instanceof ApiError ? problem.detail?.op_id : undefined;
      if (code === 'ravelry_import_running' && typeof running === 'string' && running) {   // the server's own import of this file
        put(file.id, { attempt, op: running, state: 'downloading' });
        return void follow(file.id, attempt, running);
      }
      if (['ravelry_pdf_needed', 'ravelry_pdf_reconnect'].includes(code)) onPdf(code === 'ravelry_pdf_needed' ? 'none' : 'renew');
      put(file.id, { attempt, op, state: 'failed', code, wait: waitOf(problem) });
    }
  };
  /** Cancel: the DELETE answer says where the import is now (cancelled, or already waiting after a race, or still on).
   * An import whose own answer was lost may not be known to the server for a moment: Cancel is asked again meanwhile,
   * within the same few seconds, so it is not lost while the download goes on. */
  const cancel = async (file: Attachment) => {
    const known = now.current[file.id];
    if (!known || !['downloading', 'stalled'].includes(known.state)) return;
    const { attempt, op } = known;
    put(file.id, { ...known, state: 'cancelling' });
    const ask = async (tries: number): Promise<void> => {
      if (!current(file.id, attempt)) return;
      try {
        settle(file.id, attempt, op, importAnswered(await request('DELETE', `${LIBRARY}/imports/${op}`)));
      } catch (problem) {
        if (!current(file.id, attempt)) return;
        const code = codeOf(problem);
        if (code === 'ravelry_import_missing' && tries < UNKNOWN) {
          const timer = window.setTimeout(() => { timers.current.delete(timer); void ask(tries + 1); }, FOLLOW.every);
          timers.current.add(timer);
          return;
        }
        if (code && code !== 'ravelry_unavailable') return put(file.id, { attempt, op, state: 'failed', code: code === 'ravelry_import_missing' ? 'ravelry_unavailable' : code });
        void follow(file.id, attempt, op);
      }
    };
    await ask(0);
  };
  /** Check again, after the bounded wait: a status request for the same operation, never a new import. */
  const check = (file: Attachment) => {
    const known = now.current[file.id];
    if (!known || known.state !== 'stalled') return;
    put(file.id, { ...known, state: 'downloading' });
    void follow(file.id, known.attempt, known.op);
  };
  return { doing, start, cancel, check };
}

/** One file of a volume: its name, size and language, and Import while it can be imported. */
function FileRow({ file, doing, allowed, onImport, onCancel, onCheck, onReview, onOpen }: {
  file: Attachment; doing?: Doing; allowed: boolean; onImport: () => void; onCancel: () => void; onCheck: () => void; onReview: () => void; onOpen: () => void;
}) {
  const { t, language } = useApp();
  const facts = [sizeOf(file.bytes, language), file.language.toUpperCase()].filter(Boolean).join(' · ');
  const running = doing?.state === 'downloading' || doing?.state === 'cancelling';
  return <li className="ravelry-file" data-ravelry-file={file.id} data-import-state={doing?.state ?? 'none'}>
    <p className="ravelry-file-name"><FileText size={16} aria-hidden="true" /> <span>{file.name}</span>{facts && <small> {facts}</small>}</p>
    {!file.importable ? <p className="project-hint">{t(file.pdf ? 'ravelryDownloadTooLarge' : 'ravelryFileUnsupported')}</p>
      : running ? <div className="ravelry-file-actions">
          <p role="status" className="project-hint" aria-live="polite">{t(doing.state === 'cancelling' ? 'ravelryImportCancelling' : 'ravelryImporting')}</p>
          <button type="button" className="project-button" disabled={doing.state === 'cancelling'} onClick={onCancel} data-import-cancel>
            <X size={16} aria-hidden="true" /> {t('cancel')}</button>
        </div>
      : doing?.state === 'stalled' ? <div className="ravelry-file-actions">
          <p role="status" className="project-hint">{t('ravelryImportSlow')}</p>
          <button type="button" className="project-button" onClick={onCheck} data-import-check><RefreshCw size={16} aria-hidden="true" /> {t('ravelryImportCheck')}</button>
          <button type="button" className="project-button" onClick={onCancel} data-import-cancel><X size={16} aria-hidden="true" /> {t('cancel')}</button>
        </div>
      : doing?.state === 'staged' || doing?.state === 'already' ? <div className="ravelry-file-actions">
          <p role="status" className="status-success">{t(doing.state === 'staged' ? 'ravelryImportWaiting' : 'ravelryImportAlready')}</p>
          <button type="button" className="project-button project-button--main" onClick={doing.state === 'staged' ? onReview : onOpen} data-import-next>
            {t(doing.state === 'staged' ? 'ravelryImportReview' : 'ravelryImportOpen')}</button>
        </div>
      : <div className="ravelry-file-actions">
          {doing?.state === 'failed' && <p role="alert" className="project-error">{problemText(t, doing.code ?? '', doing.wait)}</p>}
          {allowed && (doing?.state !== 'failed' || importAgain(doing.code ?? '')) && <button type="button" className="project-button" onClick={onImport} data-import>
            <Download size={16} aria-hidden="true" /> {t(doing?.state === 'failed' ? 'saveRetryNow' : 'ravelryImport')}</button>}
        </div>}
  </li>;
}

/** One volume of the library: a card, and its files once asked for. */
function VolumeCard({ item, page, pdf, onPdf, onReview, onOpenRecipe }: {
  item: Volume; page: number; pdf: PdfState; onPdf: (pdf: PdfState) => void; onReview: () => void; onOpenRecipe: (id: string) => void;
}) {
  const { t, visit } = useApp();
  const [files, setFiles] = useState<Files | null>(null);
  const [open, setOpen] = useState(false), [asking, setAsking] = useState(false), [error, setError] = useState('');
  const { doing, start, cancel, check } = useImports(page, item.id, onPdf);
  const show = async () => {
    if (open) { setOpen(false); return; }
    setOpen(true); setAsking(true); setError('');
    try {
      const found = filesAnswered(await request('GET', `${LIBRARY}/${page}/${item.id}`), item.id);
      if (!isCurrent(visit)) return;
      if (!found) throw new Error('unreadable');
      setFiles(found); onPdf(found.pdf);
    } catch (problem) { if (isCurrent(visit)) setError(problemText(t, codeOf(problem) || 'ravelry_unavailable', waitOf(problem))); }
    if (isCurrent(visit)) setAsking(false);
  };
  const review = async (recipe?: string) => {
    if (!recipe) return onReview();
    try {
      const waiting = await waitingImports();
      if (waiting.some(entry => entry.recipe_id === recipe)) onReview(); else onOpenRecipe(recipe);
    } catch { onReview(); }
  };
  const allowed = pdf === 'allowed';
  return <article className={`ravelry-item ravelry-volume${item.cover ? ' ravelry-item--cover' : ''}`} data-ravelry-volume={item.id} data-source="ravelry">
    {item.cover && <RavelryCover cover={item.cover} item={item.id} name={item.name} />}
    <p className="ravelry-source"><span className="ravelry-chip"><BookMarked size={14} aria-hidden="true" /> {t('ravelryLibrarySource')}</span></p>
    <h3>{item.name}</h3>
    {item.credit && <p className="ravelry-credit">{fill(t('ravelryDesignedBy'), { name: item.credit })}</p>}
    {item.files === false ? <p className="project-hint">{t('ravelryLibraryNoFiles')}</p>
      : <button type="button" className="project-button ravelry-files-toggle" aria-expanded={open} onClick={() => void show()} data-files-of={item.id}>
        {t(open ? 'ravelryLibraryHideFiles' : 'ravelryLibraryFiles')}</button>}
    {open && <div className="ravelry-files" data-files>
      {asking ? <p className="loading-line" role="status">{t('loading')}</p>
        : error ? <p role="alert" className="project-error">{error}</p>
        : files && !files.volume.attachments.length ? <p className="project-hint">{t('ravelryLibraryNoFiles')}</p>
        : files && <ul>{files.volume.attachments.map(file => <FileRow key={file.id} file={file} doing={doing[file.id]} allowed={allowed}
            onImport={() => void start(file)} onCancel={() => void cancel(file)} onCheck={() => check(file)} onReview={() => void review(doing[file.id]?.recipe)}
            onOpen={() => void review(doing[file.id]?.recipe)} />)}</ul>}
    </div>}
  </article>;
}

/** What stands where the cards would: nothing yet, a connection to make (again), trouble, or an empty library. */
function Quiet({ found, loading, failed, onAgain }: { found: Library; loading: boolean; failed: boolean; onAgain: () => void }) {
  const { t, visit } = useApp();
  if (found.items.length || (found.page ?? 1) < (found.pages ?? 0)) return null;
  if (loading) return <p className="loading-line" role="status" data-library-loading>{t('ravelryLoadingMore')}</p>;
  const connect = (words: string, action: string) => (
    <div className="ravelry-reconnect" data-library-quiet={found.unavailable || 'none'}>
      <p className="project-hint">{t(words)}</p>
      <button type="button" className="project-button" onClick={() => connectionsWanted.set({ at: Date.now(), visit })}>{t(action)}</button>
    </div>
  );
  if (found.unavailable === 'ravelry_reconnect') return connect('ravelryReconnectNeeded', 'ravelryReconnect');
  if (!failed && !found.enabled) return connect('ravelryLibraryConnect', 'ravelrySavedConnectAction');
  if (failed || found.unavailable) return <div className="ravelry-reconnect" data-library-quiet={found.unavailable || 'failed'}>
    <p className="project-hint">{t('ravelryLibraryFailed')}</p>
    <button type="button" className="project-button" onClick={onAgain}><RefreshCw size={16} aria-hidden="true" /> {t('saveRetryNow')}</button>
  </div>;
  return <p className="project-hint" data-library-quiet="none">{t('ravelryLibraryNone')}</p>;
}

export default function LibraryPage({ onReview, onOpenRecipe }: { onReview: () => void; onOpenRecipe: (id: string) => void }) {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const [again, setAgain] = useState(0);
  const library = useLibrary(online, again);
  const { found } = library;
  const steps: Step[] = library.more && library.next ? [{ key: `library:${library.next}`, run: library.more }] : [];
  const going = useEndless(steps, `library:${again}:${visit.user ?? ''}:${visit.person}:${found.connection ?? ''}`);   // a new source starts its own
  const busy = going.state === 'loading' || going.state === 'waiting';
  return (
    <div className="projects-page ravelry-favorites ravelry-library library-frame" data-ravelry-library>
      <header className="projects-head">
        <div><LibraryHeading>{t('ravelryLibraryTitle')}</LibraryHeading><p>{t('ravelryLibraryIntro')}</p></div>
      </header>
      {!online ? <p className="project-hint" data-library-quiet="offline">{t('ravelrySavedOffline')}</p> : <>
        {found.enabled && !found.unavailable && <PdfPermission pdf={found.pdf} />}
        {found.total ? <p className="project-hint" data-library-total={found.total}>{fill(t('ravelryLibraryCount'), { count: String(found.total) })}</p> : null}
        {found.items.length > 0 && <div className="ravelry-items" data-library-list>
          {found.items.map(item => <VolumeCard key={item.id} item={item} page={item.page ?? 1} pdf={found.pdf} onPdf={library.setPdf}
            onReview={onReview} onOpenRecipe={onOpenRecipe} />)}
        </div>}
        <Quiet found={found} loading={library.loading} failed={library.failed} onAgain={() => setAgain(value => value + 1)} />
        {(found.items.length > 0 || steps.length > 0) && <div className="social-end" data-feed-end={steps.length ? going.state : 'end'}>
          <div ref={going.end} className="social-end-watch" aria-hidden="true" />
          <p className="project-hint social-end-note" role="status" aria-live="polite">
            {busy ? t('socialMoreLoading') : going.state === 'failed' ? t('socialMoreFailed') : !steps.length && found.items.length ? t('ravelryLibraryEnd') : ''}</p>
          {steps.length > 0 && !busy && <button type="button" className="project-button" onClick={going.ask} data-more>
            {t(going.state === 'failed' ? 'saveRetryNow' : 'socialMore')}</button>}
        </div>}
        {found.items.length > 0 && <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryLibraryPrivate')}</p>}
      </>}
    </div>
  );
}
