/** Registers the service worker and tells the app whether it can start without a connection. */
import { Signal } from './session.ts';
import {previewMode} from '../utils/preview.mjs';

/** Why this browser cannot keep the app, or null when it can. */
export type ShellObstacle = 'insecure' | 'unsupported' | null;

export interface ShellState {
  /** `waiting`: a new version is ready. `replaced`: another window has already switched to it. */
  update: 'none' | 'waiting' | 'replaced';
}

export const shell = new Signal<ShellState>({ update: 'none' });

export function shellObstacle(): ShellObstacle {
  if (!window.isSecureContext) return 'insecure';
  return 'serviceWorker' in navigator && 'caches' in window && 'indexedDB' in window && 'locks' in navigator ? null : 'unsupported';
}

let registration: ServiceWorkerRegistration | null = null;
let updating = false;

function follow(found: ServiceWorkerRegistration): void {
  registration = found;
  const look = () => {
    // Without an active worker this is the first visit, not an update.
    if (found.waiting && found.active) shell.set({ update: 'waiting' });
  };
  look();
  found.addEventListener('updatefound', () => {
    const next = found.installing;
    next?.addEventListener('statechange', look);
  });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') found.update().catch(() => undefined);
  });
}

/** The development server has no service worker file; only a build does. */
export function startShell(built: boolean): void {
  if(previewMode)return;
  if (shellObstacle() || !built) return;
  let controlled = Boolean(navigator.serviceWorker.controller);
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (updating) { window.location.reload(); return; }
    // This window goes on with the version it started with, and is never reloaded on its own.
    if (controlled) shell.set({ update: 'replaced' });
    controlled = true;
  });
  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then(follow, () => undefined);
}

/** Only ever called from the person's own click. */
export function updateApp(): void {
  if (!registration?.waiting) { window.location.reload(); return; }
  updating = true;
  registration.waiting.postMessage({ type: 'update' });
}

/** True only when every file needed to start offline is really in place. Fetches missing ones. */
export async function shellReady(timeout = 60_000): Promise<boolean> {
  if(previewMode)return false;
  if (shellObstacle()) return false;
  const late = new Promise<false>(resolve => { setTimeout(() => resolve(false), timeout); });
  const check = navigator.serviceWorker.ready.then(({ active }) => new Promise<boolean>(resolve => {
    const channel = new MessageChannel();
    channel.port1.onmessage = event => resolve(Boolean((event.data as { ready?: boolean }).ready));
    active?.postMessage({ type: 'check' }, [channel.port2]);
  }));
  return Promise.race([check.catch(() => false), late]);
}
