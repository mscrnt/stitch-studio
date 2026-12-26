import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, GitFork, LibraryBig, Settings2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { newId } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { adopt, browse, browsePage, communityNative, explain, isUnsure, preview, type CatalogPage, type Entry, type Mine, type Preview } from './api.ts';
import { Catalog, NO_CHOICE, ravelryNarrowing, type Choice } from './Catalog.tsx';
import Curation from './Curation.tsx';
import Pattern from './Pattern.tsx';
import CopyLink from './CopyLink.tsx';
import { forgetPattern, patternWanted } from './link.ts';
import ScrollChrome from '../components/ScrollChrome.tsx';
import { RavelryFrom, useDiscovery } from '../ravelry/Discovery.tsx';
import { OpenRavelryDetails, RavelryPatternDialog, type Opening } from '../ravelry/PatternDetails.tsx';
import { useEndless } from '../social/useEndless.ts';
import { useCatalogPages } from './useCatalogPages.ts';
import type { Step } from '../social/endless.ts';
import '../social/social.css';
import { narrowed } from '../ravelry/discovery.ts';
import { communityCover, communityFile } from '../publishing/api.ts';
import MySubmissions from '../publishing/MySubmissions.tsx';
import Queue from '../publishing/Queue.tsx';
import RemixDialog from '../publishing/RemixDialog.tsx';
import '../components/chrome.css';
import { LibraryHeading } from '../projects/WorkshopNav.tsx';
import './community.css';
import '../library/frame.css';

/** `waiting`: the requests of this page that nobody has answered. They outlive the dialog, so that a second try is the same request. */
function PreviewDialog({ entry, mine, waiting, onMine, onStale, onOpen, onRemix, onClose }: {
  entry: Entry; mine: Mine | null; waiting: Map<string, string>; onMine: (mine: Mine) => void; onStale: () => void; onOpen: (recipe: string) => void;
  onRemix: (shown: Preview) => void; onClose: () => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const [shown, setShown] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(waiting.has(entry.id));
  const [error, setError] = useState('');
  const [added, setAdded] = useState(false);
  const [withNative, setWithNative] = useState(false);
  const message = useRef<HTMLParagraphElement>(null);

  const load = useCallback(() => preview(entry.id).then(found => { setShown(found); return true; }, reason => { setError(explain(reason, t, 'communityLoadFailed')); return false; }), [entry.id]);
  useEffect(() => { if (online && !shown) { setError(''); void load(); } }, [online, shown, load]);
  useEffect(() => { if (added) message.current?.focus(); }, [added]);

  const add = async () => {
    if (!shown) return;
    const operation = waiting.get(entry.id) ?? newId();
    waiting.set(entry.id, operation);
    setBusy(true);
    setError('');
    try {
      const copy = await adopt(operation, entry.id, shown.version);
      waiting.delete(entry.id);
      setUnsure(false);
      onMine({ recipe_id: copy.recipe_id, version: copy.version });
      setAdded(true);
      setWithNative(Boolean(copy.content_revision_id || copy.native_revision_id));
    } catch (reason) {
      const unknown = isUnsure(reason);
      setUnsure(unknown);
      if (!unknown) {
        waiting.delete(entry.id);
        onStale();
        await load();   // a newer version is shown before anybody agrees to it
      }
      setError(explain(reason, t));
    }
    setBusy(false);
  };
  return (
    <FormDialog title={shown?.title ?? entry.title} action={t(mine ? 'communityOpen' : busy ? 'communityAdding' : 'communityAdd')} t={t} wide busy={busy}
      done={Boolean(mine)} unsure={unsure && !mine} error={online ? (mine ? '' : error) : t('communityNeedsConnection')} disabled={!shown && !mine}
      onSubmit={() => { if (mine) onOpen(mine.recipe_id); else void add(); }} onClose={onClose}
      footer={shown && <>
        <CopyLink id={entry.id} />
        {shown.allows?.remix && <button type="button" className="project-button" data-remix disabled={busy || !online} onClick={() => onRemix(shown)}><GitFork size={16} aria-hidden="true" /> {t('remixAction')}</button>}
      </>}>
      {mine && <p ref={message} tabIndex={-1} className="project-note" role="status"><Check size={18} aria-hidden="true" /> {t(added ? 'communityDone' : 'communityHave')}
        {shown && mine.version !== shown.version && <> {fill(t('communityNewer'), { mine: mine.version, now: shown.version })}</>}</p>}
      {mine && withNative && <p className="project-hint" data-copied-native>{t('passCopyHasIt')}</p>}
      {shown ? <Pattern entry={shown} file={position => communityFile(entry.id, position)} native={communityNative(entry.id)} cover={communityCover(entry.id, false, shown.cover_tag ?? entry.cover_tag)} /> : !error && <p role="status">{t('loading')}</p>}
    </FormDialog>
  );
}

export default function CommunityPage({ onOpenRecipe }: { onOpenRecipe: (recipe: string) => void }) {
  const { t, user, language } = useApp();
  const { online } = useStatus();
  const [listed, setListed] = useState<Entry[] | null>(null);   // the whole list, for an administrator's preview
  const [listFailed, setListFailed] = useState('');
  const [open, setOpen] = useState<Entry | null>(null);
  // A Ravelry pattern under the Community ones opens its details here, as it does on Social.
  const [ravelryOpen, setRavelryOpen] = useState<Opening | null>(null);
  // ST-181: a shared link to a pattern opens it here once; the address forgets it, so a reload does not open it again.
  useEffect(() => { const id = patternWanted(window.location.hash); if (id) { forgetPattern(); setOpen({ id, title: '' } as Entry); } }, []);
  const [managing, setManaging] = useState(false);
  const [tab, setTab] = useState<'browse' | 'mine' | 'catalog' | 'queue'>('browse');
  const [remixing, setRemixing] = useState<Preview | null>(null);
  // ST-158: one choice for both lists: what narrows the Community patterns narrows the Ravelry ones too, at once.
  const [choice, setChoice] = useState<Choice>(NO_CHOICE);
  const waiting = useRef(new Map<string, string>()).current;
  // ST-167: a page at a time, narrowed by the server as the choice changes. An administrator's read-only preview keeps
  // the whole list (GET), narrowed here: the preview takes no POST, not even one that only reads.
  const paged = !user.preview;
  const choiceKey = JSON.stringify(choice);
  const settled = useCallback((found: Entry[]) => { found.forEach(entry => { if (entry.mine) waiting.delete(entry.id); }); }, [waiting]);

  const load = useCallback(() => {
    if (paged) return;
    browse().then(found => {
      settled(found);
      setListed(found);
      setListFailed('');
    }, reason => setListFailed(explain(reason, t, 'communityLoadFailed')));
  }, [settled, language, paged]);
  useEffect(() => { if (online && !managing) load(); }, [online, managing, load]);
  // A filter applies as soon as it is chosen; words wait for a short pause in typing (useCatalogPages). What is shown
  // meanwhile is narrowed here at once (Catalog), so nothing of an earlier choice stays in view.
  const pages = useCatalogPages(browsePage, choice, online && !managing && paged, settled);
  const entries = paged ? pages.entries : listed;
  const setEntries = paged ? pages.setEntries : setListed;
  const failed = paged ? (pages.failed ? explain(pages.failed, t, 'communityLoadFailed') : '') : listFailed;
  const facets: CatalogPage['facets'] = paged ? pages.facets : {};
  const reload = paged ? pages.reload : load;

  const mine = open && (entries?.find(entry => entry.id === open.id)?.mine ?? null);
  // Patterns on Ravelry, under the Community patterns and clearly apart from them: metadata and a link, nothing else.
  const found = useDiscovery(online && !managing && tab !== 'mine');
  // ST-167: the catalog's own pages first, then Ravelry's, while the choice can show any of them.
  const steps: Step[] = [];
  const browsing = online && !managing && tab === 'browse' && entries !== null;
  if (browsing && paged && pages.step) steps.push(pages.step);
  else if (browsing && found.more && found.next && !ravelryNarrowing(choice).unknownToRavelry) steps.push({ key: `ravelry:${found.next}`, run: found.more });
  const going = useEndless(steps, `${choiceKey}:${tab}:${managing}:${user.id}`);
  const busy = going.state === 'loading' || going.state === 'waiting';

  const tabs = (
    <div className="segmented community-tabs" role="group" aria-label={t('communityTitle')}>
      {(managing ? ['catalog', 'queue'] as const : ['browse', 'mine'] as const).map(value => {
        const current = tab === value || (managing ? value === 'catalog' && !['catalog', 'queue'].includes(tab) : value === 'browse' && !['browse', 'mine'].includes(tab));
        return <button key={value} type="button" aria-pressed={current} data-tab={value}
          onClick={() => setTab(value)}><span>{t(`communityTab_${value}`)}</span></button>;
      })}
    </div>
  );

  return (
    <OpenRavelryDetails.Provider value={setRavelryOpen}>
    <div className="projects-page community-page library-frame">
      {/* The name of the page, with looking after the catalog beside it as an icon; the sentence under it is for
        * screens with room to spare. */}
      <header className="projects-head community-head">
        <div className="community-title">
          <LibraryHeading>{t('communityTitle')}</LibraryHeading>
          {user.is_admin && (
            <button type="button" className="project-icon-button community-manage" data-manage aria-pressed={managing}
              aria-label={t(managing ? 'communityBack' : 'communityManage')} title={t(managing ? 'communityBack' : 'communityManage')}
              onClick={() => setManaging(!managing)}>
              {managing ? <LibraryBig size={20} aria-hidden="true" /> : <Settings2 size={20} aria-hidden="true" />}
            </button>
          )}
        </div>
        <p className="community-intro">{t(managing ? 'communityManageText' : 'communityIntro')}</p>
      </header>
      {/* The places of the page lead the bar that slides away, as on Home; when browsing, search shares the bar. */}
      {(managing || tab === 'mine') && <ScrollChrome className="community-chrome" label={t('communityTitle')}>{tabs}</ScrollChrome>}
      {managing ? (tab === 'queue' ? <Queue /> : <Curation />) : tab === 'mine' ? <MySubmissions /> : (
        <>
          <Catalog entries={entries} failed={failed} online={online} onRetry={reload} onOpen={setOpen} leading={tabs} choice={choice} onChoice={setChoice} cover={entry => communityCover(entry.id, false, entry.cover_tag)}
            offered={{ ...facets, craft: [...(facets.craft ?? []), ...found.items.map(item => item.craft).filter(Boolean)] }}
            beside={found.loading || !found.enabled ? 0 : narrowed(found.items, ravelryNarrowing(choice)).length}
            mark={entry => entry.mine && <span className="project-badge project-badge--active community-mine"><Check size={14} aria-hidden="true" /> {t('communityMine')}</span>} />
          <RavelryFrom found={found} by={ravelryNarrowing(choice)} />
          {entries !== null && (entries.length > 0 || steps.length > 0) && <div className="social-end" data-feed-end={steps.length ? going.state : 'end'}>
            <div ref={going.end} className="social-end-watch" aria-hidden="true" />
            <p className="project-hint social-end-note" role="status" aria-live="polite">
              {busy ? t('socialMoreLoading') : going.state === 'failed' ? t('socialMoreFailed') : !steps.length ? t('socialEnd') : ''}</p>
            {steps.length > 0 && !busy && <button type="button" className="project-button" onClick={going.ask} data-more>
              {t(going.state === 'failed' ? 'saveRetryNow' : 'socialMore')}</button>}
          </div>}
        </>
      )}
      {remixing && <RemixDialog source={{ community: remixing.id, version: remixing.version }} title={remixing.title} onClose={() => setRemixing(null)}
        onOpen={recipe => { setRemixing(null); onOpenRecipe(recipe); }} />}
      {open && !managing && !remixing && tab !== 'mine' && (
        <PreviewDialog key={open.id} entry={open} mine={mine} waiting={waiting} onStale={reload} onOpen={onOpenRecipe} onRemix={setRemixing} onClose={() => setOpen(null)}
          onMine={copy => setEntries(all => all?.map(entry => (entry.id === open.id ? { ...entry, mine: copy } : entry)) ?? null)} />
      )}
      {ravelryOpen && !managing && tab !== 'mine' && <RavelryPatternDialog key={ravelryOpen.id} pattern={ravelryOpen} onClose={() => setRavelryOpen(null)} />}
    </div>
    </OpenRavelryDetails.Provider>
  );
}
