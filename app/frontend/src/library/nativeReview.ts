/** The pure part of written-pattern drafts (stitch-native/1): the types and the helpers the review uses. No browser APIs
 *  are needed to load it, so it is tested in node with the same examples as the server. */
import { sliceCodePoints } from './sourceText.ts';

export type DraftStatus = 'queued' | 'running' | 'open' | 'approved' | 'failed' | 'cancelled' | 'interrupted';
export const DRAFT_OPEN: DraftStatus[] = ['queued', 'running'];
export type Craft = 'knitting' | 'crochet';
export type Terms = 'us' | 'uk' | 'unknown';
export const EXCLUSION_REASONS = ['page_furniture', 'decoration', 'photo_caption', 'duplicate_text', 'not_instructions'] as const;
export const PAGE_DECISIONS = ['order_reviewed', 'not_instructions', 'graphics_decorative', 'graphics_photo'] as const;

export interface DraftSettings { craft: Craft; language: string; terminology: Terms }
export interface Draft {
  id: string; recipe_id: string; revision_id: string; revision_number: number; asset_id: string; filename: string; kind: 'pdf' | 'text';
  media_type: string; file_sha256: string; status: DraftStatus; failure_code: string | null; version: number; document_sha256: string | null;
  blocking: number | null; advisory: number | null; approved_revision_id: string | null; approved_number: number | null; created_at: string;
  started_at: string | null; finished_at: string | null; updated_at: string; expires_at: string | null; cancel_requested: boolean;
  settings: DraftSettings; manifest_sha256: string; saved_version?: number; profile?:Review['profile']|null;
}
export interface DraftVersion { version: number; document_sha256: string; document_size: number; blocking: number; advisory: number; origin: 'parsed' | 'edited'; created_at: string }

export type Quantity = { n: number } | { per_size: (number | null)[] } | null;
export interface Correction { id: string; target: string; target_sha256: string; text: string; reason: string }
export interface Classification { id: string; target: string; target_sha256: string; as: 'prose' | 'excluded' | 'work' | 'reference' | 'heading' | 'card'; reason: typeof EXCLUSION_REASONS[number] | null; note: string;span?:[number,number];label?:string|null }
export interface PageDecision { id: string; page: number; decision: typeof PAGE_DECISIONS[number] | 'graphics_schematic'; note: string }
export interface FigureReview { id:string;page:number;crop:[number,number,number,number];caption:string;file_sha256:string;note:string }
export interface NativeFigure { id:string;decision:string;page:number;crop:FigureReview['crop'];caption:string;file_sha256:string;
  render:{name:'native-reference-figure';version:1;coordinates:'normalized_displayed_cropbox_top_left'};
  image:{sha256:string;size:number;width:number;height:number;base64:string} }
export interface Review { profile?: 'community-en/1' | 'community-en/2' | 'community-en/3' | 'community-en/4' | 'community-en/5' | 'community-en/6' | 'community-en/7' | 'community-en/8' | 'community-en/9' | 'community-en/10' | 'community-en/11' | 'community-en/12' | 'source-cards/1'; settings: DraftSettings; corrections: Correction[]; classifications: Classification[]; pages: PageDecision[];figures?:FigureReview[] }
/** size: the index of the size label it is about, when the pattern has several sizes. */
export interface Diagnostic { id: string; code: string; severity: 'blocking' | 'advisory'; node?: string; size?: number; page?: number; values?: Record<string, unknown> }
export interface Region { id: string; kind: string; page: number; text: string; sha256: string; length: number }
export interface SourcePageInfo { number: number; status: string; graphics: boolean; regions: string[] }
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Node = { id: string; type?: string; source?: [number, number][]; text?: string; [key: string]: any };
export interface Section { id: string; title?: string; items: Node[]; source?: [number, number][]; correction?: string }
export interface NativeDocument {
  schema: 'stitch-native'; version: 1 | 2; settings: DraftSettings & { terminology_declared: string[]; terminology_from: string };
  sizes: { declared: boolean; item: string | null; labels: { id: string; label: string | null }[] };
  source: { kind: 'pdf' | 'text'; file_sha256:string;media_type:string;extractor_version: string; regions: Region[]; pages: SourcePageInfo[]; other_files: unknown[] };
  sections: Section[]; diagnostics: Diagnostic[]; review: Review;
  accounting: { region: string; start: number; end: number; disposition: string; node?: string; reason?: string }[];
  summary: { approvable: boolean; blocking: number; advisory: number; characters: Record<string, number> };
  figures?:NativeFigure[];
}
// ── Pure helpers ─────────────────────────────────────────────────────────────

export async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
}

/** Every top-level node with the section it is in: headings, rows, set-up, metadata, sizes and prose. */
export function outline(doc: NativeDocument): { node: Node; section: Section }[] {
  return doc.sections.flatMap(section => section.items.map(node => ({ node, section })));
}

/** Every node by id, nested ones included, with the top-level node it belongs to. */
export function nodes(doc: NativeDocument): Map<string, { node: Node; top: Node | Section }> {
  const found = new Map<string, { node: Node; top: Node | Section }>();
  const walk = (node: Node, top: Node | Section) => {
    found.set(node.id, { node, top });
    for (const child of [...(node.clauses ?? []), ...(node.body ?? [])] as Node[]) walk(child, top);
  };
  for (const section of doc.sections) {
    found.set(section.id, { node: section as unknown as Node, top: section });
    for (const item of section.items) walk(item, item);
  }
  return found;
}

/** The statement a top-level node was read from: its id is kind:region:start, and it ends where the next statement of the
 *  region starts, without the whitespace before it. The server's grammar cuts statements exactly there (tested on both sides). */
export function statementOf(doc: NativeDocument, nodeId: string): { target: string; region: Region; start: number; end: number; text: string } | null {
  const [, regionId, startText] = nodeId.split(':');
  const region = doc.source.regions.find(item => item.id === regionId);
  if (!region || !/^\d+$/.test(startText ?? '')) return null;
  const start = Number(startText);
  const card=doc.review.profile==='source-cards/1'?doc.review.classifications.find(entry=>entry.target===`prose:${regionId}:${start}`&&entry.span):null;
  if(card?.span){const [a,b]=card.span;return {target:`${regionId}:${a}`,region,start:a,end:b,text:sliceCodePoints(region.text,a,b)};}
  const starts = [...doc.sections.map(section => section.id), ...outline(doc).map(entry => entry.node.id)]
    .map(id => id.split(':')).filter(([, r]) => r === regionId).map(([, , s]) => Number(s)).filter(s => s > start);
  const next = starts.length ? Math.min(...starts) : Infinity;
  const text = sliceCodePoints(region.text, start, next).replace(/\s+$/u, '');
  return { target: `${regionId}:${start}`, region, start, end: start + Array.from(text).length, text };
}

/** Show which passage a review note refers to before asking someone to open it. */
export function diagnosticContext(doc: NativeDocument, item: Diagnostic, index = nodes(doc)): { excerpt: string; page?: number; section?: string } {
  const found = item.node ? index.get(item.node) : undefined;
  const statement = found ? statementOf(doc, found.top.id) : null;
  const region = statement?.region ?? (found ? doc.source.regions.find(region => spansOf(found.top).has(region.id)) : undefined);
  const section = found ? doc.sections.find(section => section.id === found.top.id || section.items.some(node => node.id === found.top.id)) : undefined;
  const text = (statement?.text || (found?.top as Node | undefined)?.text || '').replace(/\s+/gu, ' ').trim();
  const points = Array.from(text);
  return { excerpt: points.length > 180 ? points.slice(0, 177).join('') + '…' : text,
    page: item.page ?? region?.page, section: section?.title || undefined };
}

/** A count for one size: a number, or null when it is not known. */
export function countFor(quantity: Quantity | undefined, size: number): number | null {
  if (!quantity) return null;
  if ('n' in quantity) return quantity.n;
  return quantity.per_size[size] ?? null;
}

/** Splits a region's text into marked and unmarked runs; spans count code points. */
export function marked(text: string, spans: [number, number][]): { text: string; marked: boolean }[] {
  const points = Array.from(text);
  const on = new Array<boolean>(points.length).fill(false);
  for (const [a, b] of spans) for (let i = Math.max(0, a); i < Math.min(b, points.length); i++) on[i] = true;
  const runs: { text: string; marked: boolean }[] = [];
  points.forEach((point, index) => {
    const last = runs[runs.length - 1];
    const lit = !!on[index];
    if (last && last.marked === lit) last.text += point; else runs.push({ text: point, marked: lit });
  });
  return runs;
}

/** The spans of a node and everything in it, by region. Corrected text has no spans of its own. */
export function spansOf(node: Node | Section): Map<string, [number, number][]> {
  const regionOf = (id: string) => (id.split('~')[0] ?? '').split(':')[1];
  const out = new Map<string, [number, number][]>();
  const walk = (item: Node) => {
    const region = regionOf(item.id);
    if (region && item.source) out.set(region, [...(out.get(region) ?? []), ...item.source.filter(Boolean)]);
    for (const child of [...(item.clauses ?? []), ...(item.body ?? [])] as Node[]) walk(child);
  };
  walk(node as Node);
  return out;
}

type Entry = { kind: 'corrections'; entry: Correction } | { kind: 'classifications'; entry: Classification } | { kind: 'pages'; entry: PageDecision } | {kind:'figures';entry:FigureReview};
const keyOf = (item: Entry) => item.kind === 'pages' ? `pages:${item.entry.page}:${item.entry.decision}` : item.kind==='figures' ? `figures:${item.entry.id}` : `${item.kind}:${item.entry.target}`;

/** The review with one decision added, replacing an earlier one about the same thing. */
export function withEntry(review: Review, item: Entry): Review {
  const list = (review[item.kind] ?? []) as Entry['entry'][];
  const kept = list.filter(entry => keyOf({ kind: item.kind, entry } as Entry) !== keyOf(item));
  return { ...review, [item.kind]: [...kept, item.entry] };
}

export function withoutEntry(review: Review, kind: Entry['kind'], id: string): Review {
  return { ...review, [kind]: ((review[kind] ?? []) as { id: string }[]).filter(entry => entry.id !== id) };
}

/** After a conflict: the newer review, with this window's own decisions put back where the newer one has none of its own. */
export function rebase(newer: Review, base: Review, mine: Review): { review: Review; dropped: number } {
  let review = newer, dropped = 0;
  if(mine.profile==='source-cards/1'){
    const shape=(value:Review)=>JSON.stringify(value.classifications.filter(entry=>entry.span).map(entry=>[entry.target,entry.span]).sort());
    if(shape(mine)!==shape(base)){
      if(sameReview(newer,base))return {review:mine,dropped:0};
      // Boundary changes are one source-layout decision. Recheck it against a
      // newer review rather than restoring deleted/overlapping cards.
      dropped=Math.max(1,mine.classifications.filter(entry=>entry.span).length);
      mine={...mine,classifications:mine.classifications.filter(entry=>!entry.span)};
      base={...base,classifications:base.classifications.filter(entry=>!entry.span)};
    }
  }
  for (const kind of ['corrections', 'classifications', 'pages','figures'] as const) {
    if(kind==='figures' && !['community-en/10','community-en/11','community-en/12','source-cards/1'].includes(newer.profile??''))continue;
    const before = new Set(((base[kind] ?? []) as { id: string }[]).map(entry => JSON.stringify(entry)));
    for (const entry of (mine[kind] ?? []) as Entry['entry'][]) {
      if (before.has(JSON.stringify(entry))) continue;   // not this window's change
      const item = { kind, entry } as Entry;
      const taken = ((newer[kind] ?? []) as Entry['entry'][]).some(other => keyOf({ kind, entry: other } as Entry) === keyOf(item)
        && !((base[kind] ?? []) as Entry['entry'][]).some(old => JSON.stringify(old) === JSON.stringify(other)));
      if (taken) dropped++;
      else review = withEntry(review, { kind, entry: { ...entry, id: fresh(review, entry.id) } } as Entry);
    }
  }
  return { review, dropped };
}

/** An id not used by any decision of the review. */
export function fresh(review: Review, wanted = ''): string {
  const used = new Set([...review.corrections, ...review.classifications, ...review.pages,...review.figures??[]].map(entry => entry.id));
  if (wanted && !used.has(wanted)) return wanted;
  let number = used.size + 1;
  while (used.has(`e${number}`)) number++;
  return `e${number}`;
}

export const sameReview = (a: Review, b: Review) => JSON.stringify(a) === JSON.stringify(b);
