/** A person's stash, project materials and shopping list. Online only: none of this is kept on the device or sent later. */
import { useCallback, useEffect, useRef, useState } from 'react';
import {previewUrl} from '../utils/preview.mjs';
import { ApiError, isOver, isUnreachable, newId, request, upload } from '../projects/api.ts';
import type { Translate } from '../projects/text.ts';
import type { Barcode, BarcodeType } from './barcode.ts';
import type { Reference, Suggestion } from './catalog.ts';

export type Unit = 'g' | 'm' | 'skein' | 'each';
export type LotType = 'yarn' | 'tool' | 'supply';
export type Basis = 'estimated' | 'measured' | 'unknown';
export const CURRENCIES = ['NOK', 'USD', 'GBP', 'HUF', 'EUR'] as const;
/** Quantities are decimal strings all the way, so that nothing is rounded on the way. */
export type Amount = string;

export interface Lot {
  id: string; type: LotType; category: string; name: string; unit: Unit;
  brand: string; colour: string; dye_lot: string; fibre: string; weight_class: string; hook_type: string;
  location: string; barcode: string; barcode_type: BarcodeType | ''; notes: string; purchase_date: string; purchase_price: string; purchase_note: string;
  skein_weight: Amount | null; skein_length: Amount | null; gauge_stitches: Amount | null; gauge_rows: Amount | null; hook_size: Amount | null;
  price: string | null; currency: string;
  on_hand: Amount; reserved: Amount; available: Amount; reusable: boolean;
  yarn_id: string | null; yarn_colour_id: string | null; yarn_name: string; colour_name: string; yarn_image: boolean; colour_image_path: string;
  /** A picture of this lot itself: the name of a copy on this server. */
  picture: string;
  product: { url: string; read_at: string | null; page: Partial<Choice> & { site?: string } } | null;
  archived_at: string | null; version: number;
  review: { issue: 'negative_quantity' | 'invalid_quantity' | 'log_differs'; recorded: string; log_total: string } | null;
}
/** One product or variant, as a shop's page describes it. What the page does not say is missing here. */
export interface Choice {
  name: string; variant?: string; brand?: string; colour?: string; fibre?: string; size?: string; sku?: string; url?: string; image_url?: string;
  weight_class?: string; skein_weight?: Amount; skein_length?: Amount; hook_size?: Amount;
  barcode?: string; barcode_type?: BarcodeType; price?: string; currency?: string;
}
export interface Page {
  outcome: 'found' | 'nothing' | 'blocked' | 'missing' | 'unavailable'; site: string; read_at: string; asked: string; draft_id: string;
  choices: Choice[]; chosen: number | null; matches: Lot[];
  title?: string;   // only of a page without product data
}
export interface Movement {
  id: string; kind: 'opening' | 'purchase' | 'adjustment' | 'consumption' | 'return' | 'reversal' | 'legacy';
  change: Amount; unit?: Unit; on_hand_after?: Amount; created_at: string; reason: string; note: string;
  actor?: string | null; price?: string | null; currency?: string;
  project_use: boolean;
  /** Entered by somebody else, from the time when the stash was shared. */
  earlier: boolean;
  project?: { id: string; name: string } | null; reversed?: boolean; can_reverse: boolean;
}
export interface Match { item: Lot; checks: Record<string, 'same' | 'different' | 'missing'> }
export interface Need {
  id: string; name: string; quantity: Amount | null; unit: Unit; basis: Basis; item_id: string | null; note: string; version: number;
  shortage: Amount | null; to_buy: { quantity: Amount; unit: Unit } | null; problem: 'no_lot' | 'unknown_quantity' | 'no_measurements' | null;
}
export interface Materials {
  project_id: string; ended: boolean; lots: { item: Lot; reserved: Amount; used: Amount }[]; needs: Need[];
  /** Amounts of lots that are not the person's, from the time when the stash was shared. */
  earlier: { unit: Unit; reserved: Amount; used: Amount }[];
}
export interface Entry {
  id: string; name: string; quantity: Amount | null; unit: Unit; basis: Basis; note: string; checked: boolean; version: number;
  item: { id: string; name: string; colour: string; dye_lot: string; unit: Unit; archived_at: string | null } | null;
  project: { id: string; name: string } | null;
  received: { movement_id: string; quantity: Amount; unit: Unit; at: string } | null;
}
export interface Filter { type?: string; search?: string; state?: string; category?: string }
type Body = Record<string, unknown>;

const part = encodeURIComponent;
const lotAt = (id: string) => `/inventory/${part(id)}`;
const projectAt = (id: string) => `/projects/${part(id)}`;

export const listLots = (filter: Filter = {}) => request<Lot[]>('GET', `/inventory?${new URLSearchParams({ ...filter })}`);
export const loadLot = (id: string) => request<Lot>('GET', lotAt(id));
/** One's own lots first; then what the shared catalog says of the product, never another person's lot (catalog.ts). */
export const findBarcode = ({ digits, type }: Barcode) =>
  request<{ matches: Lot[]; references: Reference[]; mine: Suggestion[] }>('GET', `/inventory/barcode?${new URLSearchParams({ barcode: digits, type })}`);
export const readPage = (url: string) => request<Page>('POST', '/inventory/pages', { url });
export const copyPagePicture = (draft: string, choice: number) => request<{ picture: string }>('POST', `/inventory/pages/${part(draft)}/picture`, { choice });
export const sendPicture = (file: Blob) => upload<{ picture: string }>('/inventory/pictures', file);
export const pictureUrl = (name: string) => previewUrl(`/api/inventory/pictures/${part(name)}`);
export const createLot = (body: Body) => request<Lot>('POST', '/inventory', body);
export const updateLot = (id: string, body: Body) => request<Lot>('PUT', lotAt(id), body);
export const deleteLot = (id: string) => request<unknown>('DELETE', lotAt(id));
export const buy = (id: string, body: Body) => request<Lot>('POST', `${lotAt(id)}/purchases`, body);
export const correct = (id: string, body: Body) => request<Lot>('POST', `${lotAt(id)}/adjust`, body);
export const archive = (id: string, archived: boolean) => request<Lot>('POST', `${lotAt(id)}/archive`, { archived });
export const review = (id: string) => request<Lot>('POST', `${lotAt(id)}/review`);
export const history = (id: string) => request<Movement[]>('GET', `${lotAt(id)}/log`);
export const matches = (id: string) => request<{ matches: Match[] }>('GET', `${lotAt(id)}/matches`).then(answer => answer.matches);
export const undo = (movement: string, body: Body) => request<Lot>('POST', `/inventory/movements/${part(movement)}/reverse`, body);

export const loadMaterials = (project: string) => request<Materials>('GET', `${projectAt(project)}/materials`);
export const reserve = (project: string, lot: string, body: Body) => request<Materials>('PUT', `${projectAt(project)}/materials/${part(lot)}`, body);
export const recordUse = (project: string, lot: string, body: Body) => request<Materials>('POST', `${projectAt(project)}/materials/${part(lot)}/use`, body);
export const giveBack = (project: string, lot: string, body: Body) => request<Materials>('POST', `${projectAt(project)}/materials/${part(lot)}/return`, body);
export const addNeed = (project: string, body: Body) => request<Materials>('POST', `${projectAt(project)}/needs`, body);
export const updateNeed = (project: string, need: string, body: Body) => request<Materials>('PUT', `${projectAt(project)}/needs/${part(need)}`, body);
export const deleteNeed = (project: string, need: string) => request<Materials>('DELETE', `${projectAt(project)}/needs/${part(need)}`);

type Entries = { entries: Entry[] };
export const listShopping = () => request<Entries>('GET', '/shopping').then(answer => answer.entries);
export const addEntry = (body: Body) => request<Entries>('POST', '/shopping', body).then(answer => answer.entries);
export const updateEntry = (id: string, body: Body) => request<Entries>('PUT', `/shopping/${part(id)}`, body).then(answer => answer.entries);
export const deleteEntry = (id: string) => request<Entries>('DELETE', `/shopping/${part(id)}`).then(answer => answer.entries);
export const receive = (id: string, body: Body) => request<Entries>('POST', `/shopping/${part(id)}/receipts`, body).then(answer => answer.entries);

export const exportUrl = {
  stock: '/api/inventory/export.csv', shopping: '/api/shopping/export.csv',
  materials: (project: string) => `/api${projectAt(project)}/materials.csv`,
};

// ── Saving once ──────────────────────────────────────────────────────────────

const REFUSED = new Set([
  'not_enough_stock', 'too_much_stock', 'more_than_used', 'confirm_beyond_reservation', 'project_ended', 'item_archived', 'stock_remaining',
  'item_has_history', 'unit_in_use', 'already_reversed', 'already_returned', 'already_received', 'stale', 'invalid_quantity', 'whole_pieces', 'invalid_price',
  'invalid_barcode', 'invalid_url', 'not_allowed', 'too_many', 'draft_expired', 'invalid_picture', 'picture_too_large',
]);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unreachable = 'stockUnsure'): string {
  if (isUnreachable(error) || isOver(error)) return t(unreachable);
  if (error instanceof ApiError && error.code === 'operation_reused') return t('stockError_stale');
  if (error instanceof ApiError && REFUSED.has(error.code)) return t(`stockError_${error.code}`);
  return t('projectActionFailed');
}

/**
 * Sends one change. While nobody knows whether the server got it, `unsure` is true: a form stays as it was sent, and
 * sending it again uses the same operation ID, so it counts once. A refused request was never carried out.
 * A page with several buttons gives each change its own `key`, so that a lost answer to one does not affect another.
 */
export function useSaving(t: Translate) {
  const operations = useRef(new Map<string, string>());
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  const save = useCallback(async <T,>(send: (operationId: string) => Promise<T>, { key = '', onRefused }: {
    key?: string; onRefused?: (error: ApiError) => boolean;
  } = {}): Promise<T | null> => {
    const operation = operations.current.get(key) ?? newId();
    operations.current.set(key, operation);
    setBusy(true);
    setError('');
    try {
      const answer = await send(operation);
      operations.current.delete(key);
      if (mounted.current) setUnsure(false);
      return answer;
    } catch (reason) {
      const unknown = isUnreachable(reason) || isOver(reason);   // an answer that came after the sign-in ended is no answer either
      if (!unknown) operations.current.delete(key);
      if (!mounted.current) return null;
      setUnsure(unknown);
      if (!(reason instanceof ApiError && onRefused?.(reason))) setError(explain(reason, t));
      return null;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, [t]);
  return { save, busy, unsure, error, setError };
}
