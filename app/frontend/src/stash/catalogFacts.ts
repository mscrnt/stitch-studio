/** The facts that the shared product catalog keeps, and how a lot or a form becomes them. No imports at run time, so that
 *  they can be tested on their own (catalog.test.mjs). */
import type { Translate } from '../projects/text.ts';
import type { BarcodeType } from './barcode.ts';
import type { Lot, LotType } from './api.ts';

/** The facts the catalog keeps, and nothing else. Measurements say their unit in their name. */
export const TEXT_FACTS = ['name', 'brand', 'line', 'colour', 'product_code', 'fibre', 'image_url'] as const;
export const MEASURE_FACTS = ['package_weight_g', 'package_length_m', 'gauge_stitches_10cm', 'gauge_rows_10cm', 'hook_size_mm'] as const;
export const FACTS = ['kind', 'category', 'weight_class', 'hook_type', ...TEXT_FACTS, ...MEASURE_FACTS] as const;
export type Fact = typeof FACTS[number];
export type Facts = Record<Exclude<Fact,'image_url'>, string | null> & { kind: LotType | ''; image_url?:string|null };
export interface Described extends Facts { barcode: string; barcode_type: BarcodeType }

/** Recognise names, never guess units for an ambiguous weight or size column. */
export function catalogColumnSetup(columns: string[]): { mapping: Record<string, number>; units: Record<string, string> } {
  const aliases: Record<string, string> = { title: 'name', color: 'colour', mpn: 'product_code', fiber: 'fibre',
    ean: 'barcode', upc: 'barcode', gtin: 'barcode', product_name: 'name', manufacturer: 'brand', image: 'image_url', main_image: 'image_url', photo: 'image_url', image_link: 'image_url' };
  const allowed = new Set<string>(['barcode', 'barcode_type', ...FACTS]);
  const mapping: Record<string, number> = {}, units: Record<string, string> = {};
  const unitNames: Record<string, string> = { package_weight_g: 'g', package_length_m: 'm', hook_size_mm: 'mm', gauge_stitches_10cm: '10cm', gauge_rows_10cm: '10cm' };
  // Exact template names take priority over aliases, even when they occur later.
  for (const exact of [true, false]) columns.forEach((column, index) => {
    const name = column.trim().toLowerCase().replace(/[ -]+/g, '_');
    const field = exact ? name : aliases[name];
    if (!field || !allowed.has(field) || field in mapping || Object.values(mapping).includes(index)) return;
    mapping[field] = index;
    if (unitNames[field]) units[field] = unitNames[field];
  });
  return { mapping, units };
}

/** Invented example only; barcode stays text so its leading zero is preserved. */
export function catalogCsvTemplate(): string {
  const columns = ['barcode', 'barcode_type', 'kind', 'name', 'brand', 'line', 'colour', 'product_code', 'fibre', 'weight_class',
    'package_weight_g', 'package_length_m', 'hook_size_mm', 'gauge_stitches_10cm', 'gauge_rows_10cm', 'image_url'];
  const example: Record<string, string> = { barcode: '012345678905', barcode_type: 'upca', kind: 'yarn', name: 'Example yarn',
    brand: 'Example mill', line: 'Everyday', colour: 'Ocean', product_code: 'DEMO-01', fibre: '100% wool', weight_class: '4',
    package_weight_g: '100', package_length_m: '200', gauge_stitches_10cm: '20', gauge_rows_10cm: '28' };
  return '\uFEFF' + [columns, columns.map(name => example[name] ?? '')].map(row => row.join(',')).join('\r\n') + '\r\n';
}

// ── Facts and lots ───────────────────────────────────────────────────────────

/** Nothing known yet: every fact empty. */
export const emptyFacts = (kind: LotType | '' = 'yarn'): Facts =>
  Object.fromEntries(FACTS.map(key => [key, key === 'kind' ? kind : MEASURE_FACTS.includes(key as typeof MEASURE_FACTS[number]) ? null : ''])) as Facts;

/** Only the catalog's facts of a description, also when it came with more. */
export const factsOf = (from: Partial<Described>): Facts =>
  Object.fromEntries(FACTS.map(key => [key, from[key] ?? emptyFacts()[key]])) as Facts;

/** What one's own lot says that the catalog also keeps: copied only when the person asks, and editable before anything is sent.
 *  Its amount, dye lot, price, notes, picture, place and the lot itself never go along. */
export const fromLot = (lot: Lot): Facts => ({
  ...emptyFacts(lot.type), category: lot.type === 'yarn' ? '' : lot.category, name: lot.name, brand: lot.brand, colour: lot.colour, fibre: lot.fibre, image_url: '',
  weight_class: lot.type === 'yarn' ? lot.weight_class : '', hook_type: lot.type === 'tool' ? lot.hook_type : '',
  package_weight_g: lot.type === 'yarn' ? lot.skein_weight : null, package_length_m: lot.type === 'yarn' ? lot.skein_length : null,
  gauge_stitches_10cm: lot.type === 'yarn' ? lot.gauge_stitches : null, gauge_rows_10cm: lot.type === 'yarn' ? lot.gauge_rows : null,
  hook_size_mm: lot.type === 'tool' ? lot.hook_size : null,
});

/** The facts as the server takes them: no empty measurement, no fact of another kind. */
export function cleaned(facts: Facts): Facts {
  const yarn = facts.kind === 'yarn', tool = facts.kind === 'tool';
  const keep = (key: Fact) => (['weight_class', 'gauge_stitches_10cm', 'gauge_rows_10cm', 'package_length_m'].includes(key) ? yarn
    : ['hook_type', 'hook_size_mm'].includes(key) ? tool : key === 'category' ? !yarn : true);
  return Object.fromEntries(FACTS.map(key => {
    const value = (facts[key] ?? '').trim().replace(',', '.');
    const kept = keep(key) ? value : '';
    return [key, MEASURE_FACTS.includes(key as typeof MEASURE_FACTS[number]) ? kept || null : kept];
  })) as Facts;
}

/** The words for each fact, and for its value. */
export const FACT_LABELS: Record<Fact | 'barcode', string> = {
  kind: 'stashType', category: 'inventoryCategory', weight_class: 'stashWeightClass', hook_type: 'stashHookType', name: 'inventoryItemName',
  brand: 'stashBrand', line: 'catalogLine', colour: 'stashColour', product_code: 'catalogProductCode', fibre: 'stashFibre',
  package_weight_g: 'catalogPackageWeight', package_length_m: 'catalogPackageLength', gauge_stitches_10cm: 'catalogGaugeStitches',
  gauge_rows_10cm: 'catalogGaugeRows', hook_size_mm: 'catalogHookSize', barcode: 'stashBarcode', image_url: 'catalogImageUrl',
};
const CHOSEN: Partial<Record<Fact, string>> = { kind: 'lotType_', category: 'lotCategory_', weight_class: 'weightClass_', hook_type: 'hookType_' };
export const factText = (key: Fact, value: string | null | undefined, t: Translate) =>
  !value ? '' : CHOSEN[key] ? t(`${CHOSEN[key]}${value}`) : value;

/** The facts that differ between two descriptions: what a reviewer and the author look at. */
export const differences = (before: Partial<Facts> | null | undefined, after: Partial<Facts>) =>
  FACTS.filter(key => (before?.[key] ?? '') !== (after[key] ?? ''));
