/**
 * The owner's bundled Stitch Studio artwork, read into plain shapes.
 *
 * The app draws these shapes inline, so their colours follow the theme the person
 * chose in the app. A picture loaded from a file cannot do that. Only the viewBox
 * and the path outlines are kept: the title, description, ids and style of the file
 * would repeat wherever the brand appears, and the page names the app itself.
 * This reads the two files that ship with the app, never an uploaded icon.
 */
export const BRAND_PARTS = ['hook', 'yarn', 'wordmark'] as const;
export type BrandPart = typeof BRAND_PARTS[number];
export interface BrandShape { part: BrandPart; fill: string; fillRule?: 'evenodd' | 'nonzero'; d: string }
export interface BrandArt { viewBox: string; width: number; height: number; shapes: BrandShape[] }

const value = (tag: string, name: string) => tag.match(new RegExp(`\\s${name}="([^"]*)"`))?.[1];
const OUTLINE = /^[MmLlHhVvCcSsQqTtAaZz\d\s.,eE+-]+$/;
const COLOUR = /^#[\da-f]{6}$/i;

export function readBrandArt(source: string): BrandArt {
  const svg = source.match(/<svg\b[^>]*>/)?.[0] ?? '';
  const box = (value(svg, 'viewBox') ?? '').trim().split(/[\s,]+/).map(Number);
  const [, , width = 0, height = 0] = box;
  if (box.length !== 4 || !box.every(Number.isFinite) || width <= 0 || height <= 0) throw new Error('The brand artwork has no usable viewBox');
  const shapes = [...source.matchAll(/<path\b[^>]*>/g)].map(([tag]): BrandShape => {
    const part = value(tag, 'class')?.replace(/^logo-/, '') as BrandPart;
    const fill = value(tag, 'fill') ?? '';
    const fillRule = value(tag, 'fill-rule');
    const d = value(tag, 'd') ?? '';
    if (!BRAND_PARTS.includes(part)) throw new Error(`The brand artwork has an unknown part: ${part}`);
    if (!COLOUR.test(fill) || !OUTLINE.test(d) || (fillRule && fillRule !== 'evenodd' && fillRule !== 'nonzero')) {
      throw new Error(`The brand artwork has an unusable ${part}`);
    }
    return { part, fill, ...(fillRule ? { fillRule: fillRule as BrandShape['fillRule'] } : {}), d };
  });
  if (!shapes.length || new Set(shapes.map(shape => shape.part)).size !== shapes.length) throw new Error('The brand artwork needs each part once');
  return { viewBox: box.join(' '), width, height, shapes };
}
