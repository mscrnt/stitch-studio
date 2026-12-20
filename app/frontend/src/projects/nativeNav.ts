/**
 * Reading an approved written pattern (ADR-031): its steps, where a person is in it, and moving through it. Pure.
 *
 * The same rules as app/backend/app/native/places.py: a place is the document's hash, a size, a step (a top-level setup,
 * row, reference or prose node), the row within the step and the turn of each repeat that the row holds. Nothing is
 * expanded into a list: the length of a step and the turns of a repeat are worked out for the chosen size, and where the
 * document does not know them they stay unknown and are bounded. A place is reading progress, never a count of stitches.
 */
import { countFor, type NativeDocument, type Node, type Quantity } from '../library/nativeReview.ts';
import { sliceCodePoints } from '../library/sourceText.ts';
import type { NativePlace } from './types.ts';

export const MOST_PASSES = 999;
export const MOST_TURNS = 999;
export const MOST_DEPTH = 6;
export const MOST_SHOWN = 200;
/** The most clauses one worked-out row visits, whatever its repeats: a row is never worked out beyond this. */
export const MOST_WORK = 2000;
const STEPS = new Set(['setup', 'row', 'ref', 'prose', 'work']);
const SHA = /^[0-9a-f]{64}$/;

export class NativeError extends Error {
  readonly code: 'unsupported' | 'damaged' | 'missing';
  constructor(code: 'unsupported' | 'damaged' | 'missing') { super(`written pattern: ${code}`); this.code = code; }
}

export interface NativeIndex {
  sha256: string;
  doc: NativeDocument;
  sizes: string[];
  steps: Node[];
  at: Map<string, number>;
  /** The section each step is in, by its title as the author wrote it. */
  sections: Map<string, string | null>;
  regions: Map<string, { text: string; page: number }>;
  /** `reason`: the owner's own, only in their approved document. `explanation`: what a sender chose to say with a passed-on one. */
  corrections: Map<string, { text: string; reason: string; explanation: string | null }>;
  /** A written pattern passed on by somebody (stitch-native-transfer/1): reviewed before it was passed on, by them. */
  received: boolean;
}

const regionOf = (id: string) => (id.split('~')[0] ?? '').split(':')[1] ?? '';

/** The schemas a reader reads: one's own approved document, and one passed on, which has decisions instead of a review. */
export const READABLE = new Set(['stitch-native', 'stitch-native-transfer']);

/** The document's steps and what places need, or NativeError('unsupported') where it is not a readable stitch-native/1 or
 *  stitch-native-transfer/1 document. */
export function indexOf(sha256: string, doc: NativeDocument): NativeIndex {
  const raw = doc as unknown as Record<string, any>;
  if (!raw || !READABLE.has(raw.schema) || !SHA.test(sha256)) throw new NativeError('unsupported');
  const received = raw.schema === 'stitch-native-transfer';
  const profile = (received ? raw.grammar : raw.review)?.profile;
  if (raw.version !== (['community-en/7', 'community-en/8', 'community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1'].includes(profile) ? 2 : 1)
      || (profile !== undefined && profile!=='source-cards/1' && !/^community-en\/(?:[1-9]|1[012])$/.test(profile))) throw new NativeError('unsupported');
  try {
    if(['community-en/10','community-en/11','community-en/12','source-cards/1'].includes(profile)){
      if(!Array.isArray(raw.figures)||raw.figures.length>12)throw new NativeError('unsupported');
      for(const figure of raw.figures){
        const image=figure.image;
        if(typeof figure.caption!=='string'||!figure.caption.trim()||[...figure.caption].length>200||figure.file_sha256!==raw.source.file_sha256
          ||!Number.isInteger(figure.page)||figure.page<1||figure.page>500||!SHA.test(image.sha256)
          ||![image.width,image.height].every(n=>Number.isInteger(n)&&n>0&&n<=1800)||!Number.isInteger(image.size)||image.size<1||image.size>1536*1024
          ||typeof image.base64!=='string'||image.base64.length!==4*Math.ceil(image.size/3)||!/^[A-Za-z0-9+/]*={0,2}$/.test(image.base64))throw new NativeError('unsupported');
      }
    }else if(raw.figures!==undefined)throw new NativeError('unsupported');
    const steps: Node[] = [];
    const sections = new Map<string, string | null>();
    for (const section of raw.sections) {
      for (const item of section.items) {
        if (!STEPS.has(item.type) && !['sizes', 'meta'].includes(item.type) && !(['community-en/8','community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1'].includes(profile) && item.type === 'reference')) throw new NativeError('unsupported');
        if (!STEPS.has(item.type) || (['community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1'].includes(profile) && item.status==='excluded')) continue;
        steps.push(item);
        sections.set(item.id, section.title ?? null);
      }
    }
    return {
      sha256, doc, sizes: raw.sizes.labels.map((label: { label: string }) => String(label.label)), steps,
      at: new Map(steps.map((item, index) => [item.id, index])), sections,
      regions: new Map(raw.source.regions.map((region: { id: string; text: string; page: number }) => [region.id, { text: region.text, page: region.page }])),
      corrections: new Map((received ? raw.decisions : raw.review).corrections.map((entry: { id: string; text: string; reason?: string; explanation?: string | null }) => [
        entry.id, { text: entry.text, reason: received ? '' : String(entry.reason ?? ''), explanation: received ? entry.explanation ?? null : null },
      ])),
      received,
    };
  } catch {
    throw new NativeError('unsupported');
  }
}

/** Reads approved bytes: their size and hash first, then the document. */
export async function readNative(data: ArrayBuffer, sha256: string, size: number): Promise<NativeIndex> {
  if (data.byteLength !== size) throw new NativeError('damaged');
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), byte => byte.toString(16).padStart(2, '0')).join('');
  if (digest !== sha256) throw new NativeError('damaged');
  let doc: NativeDocument;
  try { doc = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(data)); } catch { throw new NativeError('unsupported'); }
  return indexOf(sha256, doc);
}

// ── Lengths ────────────────────────────────────────────────────────────────

export const valueFor = (quantity: Quantity | undefined, size: number): number | null => countFor(quantity, size);

/**
 * How many rows a step has for this size, and whether that is known. 'Rep row 1 0 more times' has none for that size:
 * zero is known, and such a step has no place (see nearest()). Only a number that is not given is unknown, and bounded.
 */
export function lengthOf(item: Node, size: number): { length: number; known: boolean } {
  if (item.type === 'row' || (item.type === 'ref' && item.from !== null)) return { length: item.to - item.from + 1, known: true };
  if (item.type === 'ref') {
    const span = item.rows.to - item.rows.from + 1, passes = valueFor(item.times, size);
    return passes !== null ? { length: span * passes, known: true } : { length: span * MOST_PASSES, known: false };
  }
  return { length: 1, known: true };
}

/** The first step from `from` on, going `direction`, that has rows in this size; null if there is none. */
export function nearest(index: NativeIndex, from: number, size: number, direction: 1 | -1): number | null {
  for (let at = from; at >= 0 && at < index.steps.length; at += direction) if (lengthOf(index.steps[at]!, size).length > 0) return at;
  return null;
}

/** How often a repeat is worked for this size ('3 more times' is 4), and whether that is known ('to end' is not). */
export function turnsOf(clause: Node, size: number): { turns: number; known: boolean } {
  if (clause.mode === 'times' || clause.mode === 'more_times') {
    const count = valueFor(clause.count, size);
    if (count !== null) return { turns: count + (clause.mode === 'more_times' ? 1 : 0), known: true };
  }
  return { turns: MOST_TURNS, known: false };
}

/** The row whose clauses one row of a step shows: itself, or for a reference the row that it works again. */
export function shownRow(index: NativeIndex, item: Node, range: number): Node | null {
  if (item.type !== 'ref') return item.type === 'row' || item.type === 'setup' ? item : null;
  const span = item.rows.to - item.rows.from + 1;
  return resolve(index, index.at.get(item.id)!, item.rows.unit, item.rows.from + (range % span));
}

/** The row numbered so in the rows written before step `before`, through earlier references; null if there is none. */
export function resolve(index: NativeIndex, before: number, unit: string, number: number): Node | null {
  for (let hop = 0; hop < 64; hop++) {
    let next: { unit: string; number: number; before: number } | null = null;
    for (let at = before - 1; at >= 0; at--) {
      const item = index.steps[at]!;
      if (item.type === 'setup') return null;
      if (item.type === 'row' && item.unit === unit && item.from <= number && number <= item.to) return item;
      if (item.type === 'ref' && item.from !== null && item.unit === unit && item.from <= number && number <= item.to) {
        const span = item.rows.to - item.rows.from + 1;
        next = { unit: item.rows.unit, number: item.rows.from + ((number - item.from) % span), before: at };
        break;
      }
    }
    if (!next) return null;
    ({ unit, number, before } = next);
  }
  return null;
}

/** The row number a step is at, if it numbers its rows. */
export function rowNumber(item: Node, range: number): number | null {
  if (item.type === 'row' || (item.type === 'ref' && item.from !== null)) return item.from + range;
  return null;
}

// ── A place ────────────────────────────────────────────────────────────────

const isInteger = (value: unknown, low: number, high: number): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= low && value <= high;

/** The place if it is one in this document for its size, in canonical form, or null. Never another place instead. */
export function check(index: NativeIndex | null, value: unknown, kind: 'position' | 'cue' | 'bookmark'): NativePlace | null {
  if (!index || !value || typeof value !== 'object') return null;
  const place = value as Record<string, unknown>;
  const allowed = new Set(['v', 'document', 'size', 'node', 'range', 'repeats', kind === 'position' ? 'view' : 'quote']);
  if (Object.keys(place).some(key => !allowed.has(key)) || place.v !== 1 || place.document !== index.sha256) return null;
  if (!isInteger(place.size, 0, Math.max(index.sizes.length - 1, 0)) || typeof place.node !== 'string') return null;
  const at = index.at.get(place.node);
  if (at === undefined) return null;
  const item = index.steps[at]!;
  const { length } = lengthOf(item, place.size);
  if (!isInteger(place.range, 0, length - 1) || !Array.isArray(place.repeats) || place.repeats.length > MOST_DEPTH) return null;
  let clauses: Node[] = place.repeats.length ? (shownRow(index, item, place.range)?.clauses ?? []) : [];
  const repeats: NativePlace['repeats'] = [];
  for (const step of place.repeats as unknown[]) {
    const { node, turn } = (step ?? {}) as { node?: unknown; turn?: unknown };
    if (!step || typeof step !== 'object' || Object.keys(step).length !== 2) return null;
    const clause = clauses.find(item => item.type === 'repeat' && item.id === node);
    if (!clause || !isInteger(turn, 0, turnsOf(clause, place.size).turns - 1)) return null;
    repeats.push({ node: clause.id, turn });
    clauses = clause.body;
  }
  const out: NativePlace = { v: 1, document: index.sha256, size: place.size, node: item.id, range: place.range, repeats };
  if (kind === 'position') {
    if (place.view !== undefined && place.view !== 'native' && place.view !== 'source') return null;
    out.view = (place.view as 'native' | 'source' | undefined) ?? 'native';
  } else if (place.quote) {
    if (typeof place.quote !== 'string' || [...place.quote].length > 120 || !plain(wordsOf(index, item)).includes(plain(place.quote))) return null;
    out.quote = place.quote;
  }
  return out;
}

const plain = (text: string) => text.replace(/\s+/g, ' ').trim().toLowerCase();

/** The first step this size works. */
export function startOf(index: NativeIndex, size: number, view: 'native' | 'source' = 'native'): NativePlace | null {
  const first = nearest(index, 0, size, 1);
  return first === null ? null : { v: 1, document: index.sha256, size, node: index.steps[first]!.id, range: 0, repeats: [], view };
}

/**
 * The next or previous row: within the step, then the step after or before that this size works. Null at either end.
 * Repeats start again.
 */
export function move(index: NativeIndex, place: NativePlace, direction: 1 | -1): NativePlace | null {
  const at = index.at.get(place.node);
  if (at === undefined) return null;
  const { length } = lengthOf(index.steps[at]!, place.size);
  const range = place.range + direction;
  if (range >= 0 && range < length) return { ...place, range, repeats: [] };
  const other = nearest(index, at + direction, place.size, direction);
  if (other === null) return null;
  const next = index.steps[other]!, last = lengthOf(next, place.size);
  return { ...place, node: next.id, range: direction > 0 || !last.known ? 0 : last.length - 1, repeats: [] };
}

/** Into a repeat of the row shown, from its first turn: `depth` is how many repeats it is inside. */
export function enter(index: NativeIndex, place: NativePlace, depth: number, clauseId: string): NativePlace | null {
  return check(index, { ...place, repeats: [...place.repeats.slice(0, depth), { node: clauseId, turn: 0 }] }, 'position');
}

/** The next or previous turn of the repeat at `depth`, within the turns this size knows (or the bound where it does not). */
export function turn(index: NativeIndex, place: NativePlace, depth: number, direction: 1 | -1): NativePlace | null {
  const current = place.repeats[depth];
  if (!current) return null;
  return check(index, { ...place, repeats: [...place.repeats.slice(0, depth), { node: current.node, turn: current.turn + direction }] }, 'position');
}

/**
 * The same place in another size, or `fits: false` when it is not there: a step can have fewer rows, a repeat fewer turns.
 * Then the person decides between the last row of the step and its start; nothing moves by itself.
 */
export function inSize(index: NativeIndex, place: NativePlace, size: number): { place: NativePlace; fits: boolean } {
  const moved = { ...place, size };
  if (check(index, moved, 'position')) return { place: moved, fits: true };
  return { place: moved, fits: false };
}

/**
 * 'last': the last row there is, at or before the place; 'start': the start of the step. A step that this size does not
 * work at all ('0 more times') has neither: then the last row of the step before, or the start of the step after.
 */
export function fitted(index: NativeIndex, place: NativePlace, size: number, choice: 'last' | 'start'): NativePlace {
  const at = index.at.get(place.node) ?? 0;
  const { length } = lengthOf(index.steps[at]!, size);
  if (length > 0) return { ...place, size, range: choice === 'last' ? Math.min(place.range, length - 1) : 0, repeats: [] };
  const other = choice === 'last' ? nearest(index, at - 1, size, -1) ?? nearest(index, at + 1, size, 1)
    : nearest(index, at + 1, size, 1) ?? nearest(index, at - 1, size, -1);
  const item = index.steps[other ?? 0]!, rows = lengthOf(item, size);
  const range = choice === 'last' && other !== null && other < at && rows.known ? rows.length - 1 : 0;
  return { ...place, size, node: item.id, range, repeats: [] };
}

// ── What is shown ──────────────────────────────────────────────────────────

function spans(node: Node): [number, number][] {
  const out: [number, number][] = [...(node.source ?? []).filter(Boolean)];
  for (const child of [...(node.clauses ?? []), ...(node.body ?? [])] as Node[]) out.push(...spans(child));
  return out;
}

/** The words of a node as the author wrote them: the source text from its first span to its last. Corrected text is in correctionOf(). */
export function originalOf(index: NativeIndex, node: Node): string {
  const region = index.regions.get(regionOf(node.id));
  const found = spans(node);
  if (!region || !found.length) return '';
  return sliceCodePoints(region.text, Math.min(...found.map(([a]) => a)), Math.max(...found.map(([, b]) => b)));
}

export const correctionOf = (index: NativeIndex, node: Node) => (node.correction ? index.corrections.get(node.correction) ?? null : null);

/** The words that a place's chosen words may be from: the original and any correction of the step. */
export const wordsOf = (index: NativeIndex, node: Node) => `${originalOf(index, node)} ${correctionOf(index, node)?.text ?? ''}`;

// ── Saying a clause again ──────────────────────────────────────────────────

const isCount = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value >= 0;

/** '3', or for sizes '3 (4, -)' as a pattern writes them; null when it is not a quantity of this format. */
function quantityText(quantity: unknown): string | null {
  if (!quantity || typeof quantity !== 'object') return null;
  const value = quantity as { n?: unknown; per_size?: unknown };
  if ('n' in value) return isCount(value.n) ? String(value.n) : null;
  if (!Array.isArray(value.per_size) || !value.per_size.length || value.per_size.some(v => v !== null && !isCount(v))) return null;
  const [first, ...rest] = value.per_size.map(v => (v === null ? '-' : String(v)));
  return rest.length ? `${first} (${rest.join(', ')})` : first!;
}

const isOne = (quantity: unknown) => quantityText(quantity) === '1';
const KNIT_SINGLE = new Set(['k', 'p', 'ktbl', 'ptbl', 'sl']);   // these take a count of stitches: k2, sl 1
const FROM_HOOK: Record<number, string> = { 1: '2nd', 2: '3rd', 3: '4th' };

function knitOp(op: Node): string | null {
  const name = String(op.name), n = op.n;
  if (KNIT_SINGLE.has(String(op.stitch))) {
    if (n === 'to_end') return `${name} to end`;
    if (n && typeof n === 'object' && 'to_last' in n) { const last = quantityText(n.to_last); return last === null ? null : `${name} to last ${last} sts`; }
    const count = quantityText(n);
    if (count === null) return null;
    return /\d/.test(name) || name === 'knit' || name === 'purl' ? `${name} ${count}` : `${name}${count}`;
  }
  if (n === 'to_end') return `${name} to end`;
  const count = quantityText(n);
  if (count === null) return null;
  return count === '1' ? name : `${name} ${count} times`;
}

/**
 * A crochet clause, only where what was read keeps every word that says where it is worked: chains, skips, a ring and the
 * chain from the hook. Other stitches are read without where they go ('in next st' and 'in same st', 'in next 2 ch' and
 * 'in next 2 sts', 'in each st' and 'in each ch' are one reading each), so they are not said again: null, and the
 * corrected words above say it.
 */
function crochetOp(op: Node, foundations = false): string | null {
  const name = String(op.name), n = op.n;
  if (op.loop !== undefined) {
    if (!['front', 'back'].includes(op.loop) || ['ch', 'sk', 'turn'].includes(name)
      || ['target', 'into', 'ring', 'skip', 'turning'].some(key => op[key] !== undefined)) return null;
    const loop = op.loop === 'back' ? 'blo' : 'flo';
    if (n === 'to_end') return `${name} ${loop} to end`;
    const count = quantityText(n);
    return count === null ? null : `${count} ${name} ${loop}`;
  }
  if (op.target !== undefined) {
    const target = op.target as Record<string, unknown> | null;
    if (target?.kind === 'join') {
      if (Object.keys(target).sort().join(',') !== 'chains,kind,where' || name !== 'slst' || op.stitch !== 'slst' || !isOne(n)
        || op.into !== undefined || op.ring !== undefined || op.skip !== undefined || op.turning !== undefined) return null;
      if (target.where === 'as_written' && target.chains === null) return 'slst to join';
      return target.where === 'beginning_chain' && Number.isInteger(target.chains) && Number(target.chains) >= 1 && Number(target.chains) <= 100_000
        ? `join with slst in top of beginning ${target.chains} ch` : null;
    }
    if (!target || Object.keys(target).sort().join(',') !== 'chains,kind,where' || target.kind !== 'space'
      || !['next', 'same', 'each', 'as_written'].includes(String(target.where))
      || (target.chains !== null && (!Number.isInteger(target.chains) || Number(target.chains) < 1 || Number(target.chains) > 100_000))
      || op.ring !== undefined || op.skip !== undefined || op.turning !== undefined) return null;
    const where = String(target.where), count = quantityText(n), amount = op.into === undefined ? '' : quantityText(op.into);
    if (amount === null || (where === 'each' ? n !== 'to_end' : count === null)
      || (where === 'same' && !isOne(n))) return null;
    const spaces = `${target.chains === null ? '' : `ch-${target.chains} `}space${where !== 'each' && count !== '1' ? 's' : ''}`;
    const place = where === 'each' ? `each ${spaces}` : `${where === 'as_written' ? '' : `${where} `}${count === '1' ? '' : `${count} `}${spaces}`;
    return `${amount === '' ? '' : `${amount} `}${name} in ${place}`;
  }
  if (name === 'ch' || name === 'sk') {
    const count = quantityText(n);
    if (count === null) return null;
    const note = op.turning === 'counts' ? ' (counts as a st)' : op.turning === 'does_not_count' ? ' (does not count as a st)' : '';
    return `${name} ${count}${note}`;
  }
  if (op.skip !== undefined) {
    const from = FROM_HOOK[op.skip as number];
    if (!from || (n !== 'to_end' && !isOne(n))) return null;
    if (op.into !== undefined) {
      const amount = quantityText(op.into);
      return foundations && isOne(n) && amount !== null ? `${amount} ${name} in ${from} ch from hook` : null;
    }
    return `${name} in ${from} ch from hook${n === 'to_end' ? ' and in each ch across' : ''}`;
  }
  if (foundations && op.into !== undefined && n === 'to_end' && op.ring === undefined && op.turning === undefined) {
    const amount = quantityText(op.into);
    return amount === null ? null : `${amount} ${name} in each st`;
  }
  if (op.ring && op.into === undefined) { const count = quantityText(n); return count === null ? null : `${count} ${name} in ring`; }
  return null;
}

/**
 * The words of one clause: as the author wrote them, or the clause's own text where it was not read ('unknown'). A clause
 * read from a correction has no place in the source, so it is said again from everything that was read, in the
 * pattern's own names ('dc' in UK terms stays 'dc'): its number for every size, 'to end', 'to last 2 sts', the ring,
 * the chain from the hook, a turning chain's count and every kind of repeat. Null where what was read does not keep the
 * words the clause needs (a crochet stitch's placement: see crochetOp) or has a shape this version cannot say: it is then
 * shown as such, under the corrected words, never shortened and never guessed. A repeat with such a clause is null too.
 */
export function clauseText(index: NativeIndex, clause: Node, unit = 'row'): string | null {
  try {
    if (clause.type === 'unknown' || clause.type === 'work') return typeof clause.text === 'string' ? clause.text : null;
    const written = originalOf(index, clause);
    const profile = index.received ? (index.doc as unknown as { grammar?: { profile?: string } }).grammar?.profile : index.doc.review?.profile;
    // A group's destination is written on its parent. Show it on the working
    // stitch too, so stepping into a repeat does not lose that context.
    if (['community-en/4', 'community-en/5', 'community-en/6', 'community-en/7', 'community-en/8', 'community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1'].includes(profile ?? '') && clause.type === 'op' && clause.target?.kind === 'space') return crochetOp(clause);
    if (written) return written;
    if (clause.type === 'repeat') {
      const body = (Array.isArray(clause.body) ? clause.body : []).map((item: Node) => clauseText(index, item, unit));
      if (!body.length || body.some(text => text === null)) return null;
      const count = quantityText(clause.count), last = quantityText(clause.last);
      const tail = clause.mode === 'times' && count !== null ? `${count} times` : clause.mode === 'more_times' && count !== null ? `${count} more times`
        : clause.mode === 'to_end' ? 'to end' : clause.mode === 'to_last' && last !== null ? `to last ${last} sts` : null;
      return tail === null ? null : `[${body.join(', ')}] ${tail}`;
    }
    if (clause.type !== 'op' || typeof clause.name !== 'string' || !clause.name) return null;
    if (clause.name === 'turn') return 'turn';
    return index.doc.settings?.craft === 'crochet' ? crochetOp(clause,profile==='community-en/12'||profile==='source-cards/1') : knitOp(clause);
  } catch {
    return null;
  }
}

export interface Piece { text: string | null; unknown?: boolean; asWritten?: boolean }

/**
 * A row worked out for one size: its clauses with each repeat written out as many times as it is worked. At most `limit`
 * pieces and `budget` clause visits, so no row is ever worked out without end: `stopped` says which ended it. A repeat
 * whose turns this size does not know stays one labelled piece; one that makes nothing in this size ('0 times', or only
 * such repeats inside) is not gone through at all. Nothing is made up.
 */
export function expand(index: NativeIndex, row: Node, size: number, limit = MOST_SHOWN, budget = MOST_WORK):
  { pieces: Piece[]; more: boolean; stopped: 'pieces' | 'work' | null } {
  const pieces: Piece[] = [];
  const unit = String(row.unit ?? 'row');
  let stopped: 'pieces' | 'work' | null = null, work = 0;
  const makes = new Map<Node, boolean>();
  const making = (clauses: Node[]): boolean => clauses.some(clause => {
    if (clause.type !== 'repeat') return true;
    const known = makes.get(clause);
    if (known !== undefined) return known;
    const turns = turnsOf(clause, size);
    const result = !turns.known || (turns.turns > 0 && making(clause.body ?? []));
    makes.set(clause, result);
    return result;
  });
  const walk = (clauses: Node[]) => {
    for (const clause of clauses) {
      if (stopped) return;
      if ((work += 1) > budget) { stopped = 'work'; return; }
      if (clause.type === 'repeat' && !making([clause])) continue;
      if (pieces.length >= limit) { stopped = 'pieces'; return; }
      if (clause.type !== 'repeat') { pieces.push({ text: clauseText(index, clause, unit), unknown: clause.type === 'unknown' || clause.type === 'work', ...(clause.type === 'work' ? { asWritten: true } : {}) }); continue; }
      const { turns, known } = turnsOf(clause, size);
      if (!known) { pieces.push({ text: clauseText(index, clause, unit), unknown: true }); continue; }
      const body = clause.body ?? [];
      for (let k = 0; k < turns && !stopped; k++) walk(body);
    }
  };
  walk(row.clauses ?? []);
  return { pieces, more: stopped !== null, stopped };
}

/** Whether the counts stored with a step are for the selected row: a range or a reference stores them after its whole block. */
export function countsScope(item: Node, range: number, size: number): 'row' | 'block' {
  const block = item.type === 'ref' || (item.type === 'row' && item.to > item.from);
  if (!block) return 'row';
  const { length, known } = lengthOf(item, size);
  return known && range === length - 1 ? 'row' : 'block';
}

/** Counts for one size: what the author stated (and a correction stated) and what the checks computed; null is unknown, never 0. */
export function countsOf(item: Node, size: number): { stated: number | null; corrected: number | null; computed: number | null } {
  return {
    stated: valueFor(item.stated, size), corrected: item.corrected_stated ? valueFor(item.corrected_stated, size) : null,
    computed: Array.isArray(item.computed) ? item.computed[size] ?? null : null,
  };
}

/** The advisory notes of a node for this size (those for all sizes too). Blocking ones cannot be in an approved document. */
export function notesOf(index: NativeIndex, node: Node, size: number) {
  return (index.doc.diagnostics ?? []).filter(item => item.node === node.id && (item.size === undefined || item.size === size));
}

/** The metadata of the pattern as written: materials, yarn, needles, hook, gauge, notions and terms, never turned into measurements. */
export function metaOf(index: NativeIndex): Node[] {
  return index.doc.sections.flatMap(section => section.items.filter(item => item.type === 'meta'));
}

/** Exact non-working source notes, grouped by the author's section headings. */
export function referencesOf(index: NativeIndex): { node: Node; title: string | null }[] {
  return index.doc.sections.flatMap(section => section.items.filter(node => node.type === 'reference').map(node => ({ node, title: section.title ?? null })));
}
