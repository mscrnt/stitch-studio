import { useEffect, useRef, useState } from 'react';
import { Link2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { copyPagePicture, explain, readPage, type Choice, type Page } from './api.ts';
import { Field, describe, money } from './parts.tsx';

/** "Red / 100 g — 5.25 USD" */
const title = (choice: Choice, language: string) =>
  [choice.variant || choice.name, choice.price && money(choice.price, choice.currency!, language)].filter(Boolean).join(' — ');

/**
 * The link to a shop's page and, when asked, what that page says. It only suggests:
 * the form decides what to do with a choice, and saving is a step of its own.
 */
export default function PageImport({ url, page, choice, onUrl, onPage, onChoice, onPicture, onName, onOpen }: {
  url: string; page: Page | null; choice: number | null; onUrl: (url: string) => void; onPage: (page: Page) => void;
  onChoice: (choice: number) => void; onPicture: (name: string) => void;
  onName: (name: string) => void; onOpen?: (id: string) => void;
}) {
  const { t, language } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const turn = useRef(0);
  useEffect(() => () => { turn.current += 1; }, []);

  const read = async () => {
    const mine = ++turn.current;
    setBusy(true);
    setError('');
    try {
      const next = await readPage(url.trim());
      if (mine === turn.current) onPage(next);
    } catch (reason) {
      if (mine === turn.current) setError(explain(reason, t, 'pageNoAnswer'));
    } finally {
      if (mine === turn.current) setBusy(false);
    }
  };

  const chosen = page && choice !== null ? page.choices[choice] : undefined;
  const wanted = chosen?.image_url ? `${page!.draft_id}:${choice}` : '';
  useEffect(() => {
    if (!wanted) return undefined;
    let current = true;
    // A form without a picture is complete too, so a picture that cannot be had is no error.
    copyPagePicture(page!.draft_id, choice!).then(answer => { if (current) onPicture(answer.picture); }, () => undefined);
    return () => { current = false; };
  }, [wanted]);

  return (
    <section className="page-import stash-wide" aria-label={t('pageTitle')}>
      <div className="page-link">
        <Field label={t('pageLink')} hint={t('pageLinkHint')}>
          <input type="url" inputMode="url" autoComplete="off" maxLength={2000} placeholder="https://" value={url}
            onChange={event => { turn.current += 1; setBusy(false); setError(''); onUrl(event.target.value); }} />
        </Field>
        <button type="button" className="project-button" disabled={busy || !/^https?:\/\/\S+$/i.test(url.trim())} onClick={() => void read()}>
          <Link2 size={16} /> {t(busy ? 'pageReading' : 'pageRead')}
        </button>
      </div>
      {error && <p className="project-error" role="alert">{error}</p>}
      {page && (
        <div className="project-note" data-page={page.outcome}>
          <p role="status">{fill(t(`page_${page.outcome}`), { site: page.site })}</p>
          {page.title && (
            <>
              <p>{fill(t('pageCalled'), { title: page.title })}</p>
              <button type="button" className="project-button" onClick={() => onName(page.title!)}>{t('pageUseName')}</button>
            </>
          )}
          {page.choices.length > 1 && (
            <Field label={t('pageVariant')}>
              <select value={choice ?? ''} onChange={event => onChoice(Number(event.target.value))}>
                {choice === null && <option value="">{t('pageChoose')}</option>}
                {page.choices.map((item, index) => <option key={index} value={index}>{title(item, language)}</option>)}
              </select>
            </Field>
          )}
          {chosen && <p className="project-hint">{chosen.price ? fill(t('pagePrice'), { price: money(chosen.price, chosen.currency!, language) }) : t('pageNoPrice')}</p>}
        </div>
      )}
      {page && onOpen && page.matches.length > 0 && (
        <div className="project-question">
          <p>{t('pageKnown')}</p>
          <div>{page.matches.map(lot => <button type="button" className="project-button" key={lot.id} onClick={() => onOpen(lot.id)}>{describe(lot, t)}</button>)}</div>
        </div>
      )}
    </section>
  );
}
