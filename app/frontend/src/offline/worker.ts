/**
 * The service worker: keeps the compiled app itself, and nothing else.
 *
 * It answers only for the files listed at build time. Requests to /api are not
 * touched, so no personal data, sign-in state or export can end up in its cache,
 * and a failed request is never answered with the app's page instead.
 * The build puts the SHELL constant in front of this file (see vite.config.js).
 */
interface Shell {
  version: string;
  /** Needed to start without a connection: address and SHA-256. */
  files: Record<string, string>;
  /** Large decorative images, kept once they have been used. */
  extras: string[];
}
interface WorkerEvent extends Event { waitUntil(work: Promise<unknown>): void }
interface FetchEvent extends WorkerEvent { request: Request; respondWith(answer: Promise<Response>): void }
interface MessageEventWithPorts extends WorkerEvent { data: { type?: string } | null; ports: MessagePort[] }
interface WorkerScope {
  location: Location;
  clients: { claim(): Promise<void> };
  skipWaiting(): Promise<void>;
  addEventListener(type: 'install' | 'activate', listener: (event: WorkerEvent) => void): void;
  addEventListener(type: 'fetch', listener: (event: FetchEvent) => void): void;
  addEventListener(type: 'message', listener: (event: MessageEventWithPorts) => void): void;
}

declare const SHELL: Shell;
const worker = self as unknown as WorkerScope;

const PREFIX = 'stitch-shell-';
const NAME = PREFIX + SHELL.version;
const PAGE = '/index.html';

const hex = (bytes: ArrayBuffer) => Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');

/** Only the exact file of this build is kept, so pages and scripts of two versions can never mix. */
async function fetchFile(cache: Cache, url: string, sha256: string): Promise<void> {
  const response = await fetch(url, { cache: 'reload', credentials: 'omit' });
  if (!response.ok || response.redirected) throw new Error(`${url}: ${response.status}`);
  const body = await response.arrayBuffer();
  if (hex(await crypto.subtle.digest('SHA-256', body)) !== sha256) throw new Error(`${url}: belongs to another version`);
  const headers = new Headers(response.headers);
  // The body is already unpacked, whatever a proxy did to it on the way.
  for (const name of ['content-encoding', 'content-length', 'transfer-encoding']) headers.delete(name);
  await cache.put(url, new Response(body, { headers }));
}

/** Fetches what is missing. Fails as a whole, so a half-filled cache is never called complete. */
async function complete(): Promise<void> {
  const cache = await caches.open(NAME);
  const present = new Set((await cache.keys()).map(request => new URL(request.url).pathname));
  const missing = Object.entries(SHELL.files).filter(([url]) => !present.has(url));
  await Promise.all(missing.map(([url, sha256]) => fetchFile(cache, url, sha256)));
}

/** The previous version stays for windows that still run it; anything older goes. */
async function cleanUp(): Promise<void> {
  const others = (await caches.keys()).filter(name => name.startsWith(PREFIX) && name !== NAME);
  await Promise.all(others.slice(0, -1).map(name => caches.delete(name)));
}

async function kept(url: string): Promise<Response | undefined> {
  const own = await (await caches.open(NAME)).match(url);
  if (own) return own;
  for (const name of await caches.keys()) {
    if (!name.startsWith(PREFIX) || name === NAME) continue;
    const older = await (await caches.open(name)).match(url);
    if (older) return older;
  }
  return undefined;
}

async function openPage(request: Request): Promise<Response> {
  return (await (await caches.open(NAME)).match(PAGE)) ?? fetch(request);
}

async function openFile(request: Request, url: string): Promise<Response> {
  const copy = await kept(url);
  if (copy) return copy;
  const response = await fetch(request);
  if (SHELL.extras.includes(url) && response.ok && response.headers.get('content-type')?.startsWith('image/')) {
    const forCache = response.clone();
    // No room for decoration is no reason to fail.
    void caches.open(NAME).then(cache => cache.put(url, forCache)).catch(() => undefined);
  }
  return response;
}

worker.addEventListener('install', event => {
  // Not skipping the wait: open windows keep their version until the person agrees to the new one.
  event.waitUntil(complete().catch(async (error: unknown) => { await caches.delete(NAME); throw error; }));
});

worker.addEventListener('activate', event => { event.waitUntil(cleanUp().then(() => worker.clients.claim())); });

worker.addEventListener('fetch', event => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method !== 'GET' || origin !== worker.location.origin || pathname.startsWith('/api/') || pathname.startsWith('/data/')) return;
  if (request.mode === 'navigate') {
    // Addresses of files are answered by the server, whatever it says.
    if (!pathname.slice(pathname.lastIndexOf('/') + 1).includes('.') || pathname === PAGE) event.respondWith(openPage(request));
  } else if (pathname !== '/sw.js' && (pathname.startsWith('/assets/') || pathname in SHELL.files || SHELL.extras.includes(pathname))) {
    event.respondWith(openFile(request, pathname));
  }
});

worker.addEventListener('message', event => {
  if (event.data?.type === 'update') event.waitUntil(worker.skipWaiting());
  if (event.data?.type === 'check') {
    event.waitUntil(complete().then(() => true, () => false).then(ready => event.ports[0]?.postMessage({ ready, version: SHELL.version })));
  }
});
