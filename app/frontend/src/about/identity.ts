/** Which Stitch Studio runs in this window, and which one the server is. After an update the two can differ for a while. */
export interface Identity {
  version: string;
  /** The full commit it was built from, when nothing differed from it. */
  revision: string | null;
  source: 'commit' | 'modified' | 'unknown';
}

/** Written into the app by its build, see vite.config.js. The server got the same text. */
declare const __STITCH_IDENTITY__: string;
export const here = (): Identity => JSON.parse(__STITCH_IDENTITY__) as Identity;

/** `silent`: a server answers and does not say which version it is, like those from before there was one. */
export type ServerAnswer = { kind: 'known'; identity: Identity } | { kind: 'silent' } | { kind: 'unreachable' };

const isIdentity = (data: unknown): data is Identity & { product: string } => {
  const said = data as Partial<Identity & { product: string }> | null;
  return said?.product === 'stitch-studio' && typeof said.version === 'string' && (said.revision === null || typeof said.revision === 'string')
    && ['commit', 'modified', 'unknown'].includes(said.source ?? '');
};

export async function askServer(signal?: AbortSignal): Promise<ServerAnswer> {
  try {
    const response = await fetch('/api/version', { cache: 'no-store', credentials: 'omit', signal });
    if (response.status >= 500) return { kind: 'unreachable' };   // a proxy in front of a stopped server
    const data: unknown = response.ok ? await response.json().catch(() => null) : null;
    return isIdentity(data) ? { kind: 'known', identity: { version: data.version, revision: data.revision, source: data.source } } : { kind: 'silent' };
  } catch {
    return { kind: 'unreachable' };
  }
}

/** `same` needs a commit: two builds from changed files can have the same number and still be different. */
export function compare(app: Identity, server: Identity): 'same' | 'different' | 'unproven' {
  if (app.version !== server.version || app.revision !== server.revision || app.source !== server.source) return 'different';
  return app.source === 'commit' ? 'same' : 'unproven';
}

export const isPrerelease = ({ version }: Identity): boolean => version.includes('-');
