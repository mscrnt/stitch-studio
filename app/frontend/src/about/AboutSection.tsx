/** Settings, About: the version of this window and of the server, for everybody. Works without a connection for what is here. */
import { useCallback, useEffect, useState } from 'react';
import { CheckCircle, TriangleAlert, WifiOff } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { askServer, compare, here, isPrerelease, type Identity, type ServerAnswer } from './identity.ts';
import './about.css';

function Facts({ title, identity, name }: { title: string; identity: Identity; name: string }) {
  const { t } = useApp();
  return (
    <section className="about-build" data-about={name}>
      <h4 className="subsection-heading">{title}</h4>
      <dl>
        <div><dt>{t('aboutVersion')}</dt><dd>{identity.version === 'unknown' ? t('aboutUnknown') : identity.version}</dd></div>
        <div><dt>{t('aboutSource')}</dt><dd>{identity.revision ? <code>{identity.revision}</code> : t(`aboutSource_${identity.source}`)}</dd></div>
      </dl>
    </section>
  );
}

export default function AboutSection() {
  const { t } = useApp();
  const app = here();
  const [server, setServer] = useState<ServerAnswer | null>(null);
  const ask = useCallback((signal?: AbortSignal) => { void askServer(signal).then(answer => { if (!signal?.aborted) setServer(answer); }); }, []);
  useEffect(() => {
    const control = new AbortController(), again = () => ask(control.signal);
    again();
    window.addEventListener('online', again);
    window.addEventListener('offline', again);
    return () => { control.abort(); window.removeEventListener('online', again); window.removeEventListener('offline', again); };
  }, [ask]);

  const found = server?.kind === 'known' ? compare(app, server.identity) : null;
  return (
    <div className="settings-section about-section">
      <h3 className="section-heading">{t('settingsAbout')}</h3>
      {isPrerelease(app) && <p className="settings-row-sub">{t('aboutPrerelease')}</p>}
      <Facts name="app" title={t('aboutApp')} identity={app} />
      {server?.kind === 'known' && <Facts name="server" title={t('aboutServer')} identity={server.identity} />}
      <div role="status" data-about="state">
        {!server && <p className="loading-text">{t('loading')}</p>}
        {found === 'same' && <p><CheckCircle size={18} /> <span>{t('aboutSame')}</span></p>}
        {found === 'different' && <p><TriangleAlert size={18} /> <span>{t('aboutDifferent')}</span></p>}
        {found === 'unproven' && <p><TriangleAlert size={18} /> <span>{t('aboutUnproven')}</span></p>}
        {server?.kind === 'silent' && <p><TriangleAlert size={18} /> <span>{t('aboutSilent')}</span></p>}
        {server?.kind === 'unreachable' && <p><WifiOff size={18} /> <span>{t('aboutUnreachable')}</span></p>}
      </div>
    </div>
  );
}
