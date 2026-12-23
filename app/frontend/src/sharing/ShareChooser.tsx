/** ST-164: My Library > Shared > Share. One chooses one of one's own patterns or stash items, and then shares it in the
 * same dialog as anywhere else (ShareDialog), with its own choices of whom, what and which rights. Choosing shares
 * nothing: only that dialog does, after its own preview and confirmation. Online only, like every share. */
import { useEffect, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { isCurrent } from '../offline/visit.ts';
import { FormDialog } from '../stash/parts.tsx';
import { fetchRecipe, fetchRecipes } from '../utils/api.js';
import { listLots } from '../stash/api.ts';
import ShareDialog from './ShareDialog.tsx';
import type { Made } from './api.ts';

type Kind = 'pattern' | 'item';
interface Choice { kind: Kind; id: string; title: string; basis?: 'community' | 'shared_copy' | 'remix' }
const MOST = 200;   // a long library is searched, not scrolled

export default function ShareChooser({ onClose, onShared }: { onClose: () => void; onShared: (made: Made) => void }) {
  const { t, visit } = useApp();
  const [kind, setKind] = useState<Kind>('pattern');
  const [words, setWords] = useState('');
  const [found, setFound] = useState<{ id: string; title: string }[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [chosen, setChosen] = useState<Choice | null>(null);
  const [opening, setOpening] = useState(false);

  useEffect(() => {
    let alive = true;
    setFound(null); setFailed(false);
    const wanted = words.trim();
    const load = () => kind === 'pattern'
      ? fetchRecipes({ search: wanted, per_page: MOST }).then((page: { recipes: { id: string; title: string }[] }) => page.recipes.map(row => ({ id: row.id, title: row.title })))
      : listLots().then(lots => lots.filter(lot => !wanted || lot.name.toLowerCase().includes(wanted.toLowerCase())).slice(0, MOST)
        .map(lot => ({ id: lot.id, title: lot.name })));
    // While somebody types, one request when they pause, not one for every letter.
    const timer = setTimeout(() => {
      load().then(rows => { if (alive && isCurrent(visit)) setFound(rows); }, () => { if (alive && isCurrent(visit)) setFailed(true); });
    }, wanted ? 300 : 0);
    return () => { alive = false; clearTimeout(timer); };
  }, [kind, words, visit]);

  // A pattern that came with recorded terms is shared on those terms, as the pattern's own Share button does.
  const choose = async (row: { id: string; title: string }) => {
    if (kind === 'item') { setChosen({ kind, ...row }); return; }
    setOpening(true);
    try {
      const recipe = await fetchRecipe(row.id);
      if (!isCurrent(visit)) return;
      setChosen({ kind, ...row, basis: recipe.community ? 'community' : recipe.shared_copy ? 'shared_copy' : recipe.remix ? 'remix' : undefined });
    } catch { if (isCurrent(visit)) setFailed(true); }
    if (isCurrent(visit)) setOpening(false);
  };

  if (chosen) return <ShareDialog kind={chosen.kind} id={chosen.id} title={chosen.title} fixedBasis={chosen.basis}
    onClose={onClose} onShared={onShared} />;
  return (
    <FormDialog title={t('shareChooseTitle')} t={t} busy={opening} onClose={onClose} wide>
      <p className="project-hint">{t('shareChooseIntro')}</p>
      <div className="shared-tabs" role="tablist" aria-label={t('shareChooseKind')}>
        {(['pattern', 'item'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={kind === value} data-choose-kind={value}
            className={`project-button ${kind === value ? 'project-button--main' : ''}`}
            onClick={() => { setKind(value); setWords(''); }}>{t(value === 'pattern' ? 'patternsMine' : 'tabInventory')}</button>
        ))}
      </div>
      <label className="stash-field"><span>{t('shareChooseSearch')}</span>
        <input type="search" value={words} onChange={event => setWords(event.target.value)} data-choose-search /></label>
      {failed && <p className="project-error" role="alert">{t('shareLoadFailed')}</p>}
      {!found && !failed && <p role="status">{t('loading')}</p>}
      {found && (found.length
        ? <ul className="shared-list" data-choose-list>{found.map(row => (
          <li key={row.id}><button type="button" className="shared-entry" data-choose={row.id} disabled={opening} onClick={() => void choose(row)}>
            <strong>{row.title}</strong></button></li>))}</ul>
        : <p className="project-hint" data-empty>{t(kind === 'pattern' ? 'shareChooseNoPatterns' : 'shareChooseNoItems')}</p>)}
    </FormDialog>
  );
}
