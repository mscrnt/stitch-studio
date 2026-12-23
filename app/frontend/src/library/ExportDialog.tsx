import { useEffect, useId, useState } from 'react';
import { deliver, unsentWork, type UnsentReport } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { FormDialog } from '../stash/parts.tsx';
import { explain, saveExport, type Format, type Subject } from './api.ts';

/**
 * Takes a pattern, one of its versions or one's own project along. A project's progress is exported as the server has it,
 * so changes that wait on this device are sent first, and named if they cannot be.
 */
export default function ExportDialog({ subject, title, kind, hasText, terms = false, added = 0, onClose }: {
  /** The pattern has terms of use that the server adds to every file. */
  terms?: boolean;
  /** ST-160: how many patterns were added to the project. A package has them all; one file is of its own pattern only. */
  added?: number; subject: Subject; title: string; kind: 'pdf' | 'images' | 'text'; hasText: boolean; onClose: () => void;
}) {
  const { t, user } = useApp();
  const id = useId();
  const { project } = subject;
  const [format, setFormat] = useState<Format>(project ? 'zip' : 'original');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const [unsent, setUnsent] = useState<UnsentReport | null>(null);

  useEffect(() => {
    if (!project) return undefined;
    let current = true;
    // Keeps looking, because a change may be made or arrive while this is open.
    const look = async (ask: typeof deliver) => {
      const left = await ask(user.id, project).catch((): UnsentReport => ({ items: [], unknown: true }));
      if (!current) return;
      setUnsent(left);
      setTimeout(() => { if (current) void look(unsentWork); }, 1000);
    };
    void look(deliver);
    return () => { current = false; };
  }, [project, user.id]);

  const formats: [Format, string, boolean][] = [
    ['original', t(`export_original_${kind}`), true],
    ['pdf', t(`export_pdf_${kind}`), true],
    ...(kind === 'text' ? [] : [['textpdf', t('export_textpdf'), hasText]] as [Format, string, boolean][]),
    ['text', t('export_text'), hasText],
    ['markdown', t('export_markdown'), hasText],
    ['zip', t(project ? 'export_zip_project' : 'export_zip'), true],
    ['json', t('export_json'), true],
  ];
  const save = async () => {
    setBusy(true);
    setError('');
    setDone(false);
    try {
      await saveExport(subject, format);
      setDone(true);
    } catch (reason) {
      setError(explain(reason, t));
    } finally {
      setBusy(false);
    }
  };
  const left = unsent?.items.reduce((sum, item) => sum + item.count, 0) ?? 0;
  return (
    <FormDialog title={t('exportAction')} action={t(busy ? 'exportWorking' : 'exportSave')} t={t} busy={busy} error={error} disabled={Boolean(project) && !unsent}
      onSubmit={() => void save()} onClose={onClose}>
      <p className="project-dialog-pattern">{title}</p>
      <div className="export-formats" role="radiogroup" aria-label={t('exportAction')}>
        {formats.map(([key, label, possible]) => (
          <label key={key} data-format={key}>
            <input type="radio" name={`${id}-format`} checked={format === key} disabled={!possible} onChange={() => { setFormat(key); setDone(false); setError(''); }} />
            <span>{label}{!possible && <small>{t('exportNoText')}</small>}</span>
          </label>
        ))}
      </div>
      {project && (format === 'zip' || format === 'json') && (
        !unsent ? <p className="project-hint" role="status">{t('exportSending')}</p>
          : left > 0 || unsent.unknown ? <p className="project-error" role="alert" data-unsent={left}>{unsent.unknown ? t('exportUnsentUnknown') : fill(t('exportUnsent'), { n: left })}</p>
            : <p className="project-hint">{t('exportProjectHint')}</p>
      )}
      {project && added > 0 && format !== 'zip' && format !== 'json' && <p className="project-hint" data-export-own-only>{t('exportOwnPatternOnly')}</p>}
      {!project && <p className="project-hint">{t('exportHint')}{terms && ` ${t('copyExport')}`}</p>}
      {done && <p className="project-note" role="status">{t('exportDone')}</p>}
    </FormDialog>
  );
}
