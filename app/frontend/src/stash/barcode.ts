/** Retail barcodes. The rules are those of barcodes.py on the server, which checks every number again. */
export type BarcodeType = 'ean13' | 'ean8' | 'upca' | 'upce';
export interface Barcode { type: BarcodeType; digits: string }

export const TYPE_NAMES: Record<BarcodeType, string> = { ean13: 'EAN-13', ean8: 'EAN-8', upca: 'UPC-A', upce: 'UPC-E' };
const LENGTHS: Record<BarcodeType, number> = { ean13: 13, ean8: 8, upca: 12, upce: 8 };

/** The last digit proves the others. */
const checked = (digits: string) =>
  [...digits].reverse().reduce((sum, digit, place) => sum + Number(digit) * (place % 2 ? 3 : 1), 0) % 10 === 0;

/** UPC-E with the zeros that it leaves out. */
function unpacked(upce: string): string {
  const body = upce.slice(1, 7);
  const last = body[5]!;
  const middle = '012'.includes(last) ? `${body.slice(0, 2)}${last}0000${body.slice(2, 5)}`
    : last === '3' ? `${body.slice(0, 3)}00000${body.slice(3, 5)}`
      : last === '4' ? `${body.slice(0, 4)}00000${body[4]}` : `${body.slice(0, 5)}0000${last}`;
  return `${upce[0]}${middle}${upce[7]}`;
}

/** The 13 digits behind every spelling: UPC-A 036000291452 and EAN-13 0036000291452 are one product. */
export const productNumber = ({ type, digits }: Barcode) => (type === 'upce' ? unpacked(digits) : digits).padStart(13, '0');

/** What these digits can be. Eight digits can be valid as EAN-8 and as UPC-E: then a person has to say which. */
export function readings(text: string, type?: BarcodeType): Barcode[] {
  const digits = text.replace(/[ -]/g, '');
  if (!/^\d{8}$|^\d{12,13}$/.test(digits)) return [];
  return (Object.keys(LENGTHS) as BarcodeType[])
    .filter(kind => LENGTHS[kind] === digits.length && (!type || type === kind) && (kind !== 'upce' || /^[01]/.test(digits))
      && checked(productNumber({ type: kind, digits })))
    .map(kind => ({ type: kind, digits }));
}

/** An EAN-13 that begins with 0 is a UPC-A: the same bars, printed with 12 digits. Readers disagree on the name, so it is settled here. */
const asPrinted = ({ type, digits }: Barcode): Barcode =>
  (type === 'ean13' && digits.startsWith('0') ? { type: 'upca', digits: digits.slice(1) } : { type, digits });

/** Different products among what was read, without those whose check digit is wrong. */
export function products(found: { type: BarcodeType | undefined; text: string }[]): Barcode[] {
  const unique = new Map<string, Barcode>();
  for (const { type, text } of found) {
    // Some readers answer a UPC-E with the full number that it stands for.
    const [barcode] = type ? [...readings(text, type), ...(type === 'upce' && text.length > 8 ? readings(text) : [])] : [];
    if (barcode && !unique.has(productNumber(barcode))) unique.set(productNumber(barcode), asPrinted(barcode));
  }
  return [...unique.values()];
}

// ── The names that the two readers use ─────────────────────────────────────
export const NATIVE: Record<string, BarcodeType> = { ean_13: 'ean13', ean_8: 'ean8', upc_a: 'upca', upc_e: 'upce' };
export const ZXING = { EAN13: 'ean13', EAN8: 'ean8', UPCA: 'upca', UPCE: 'upce' } as const satisfies Record<string, BarcodeType>;
/** Only retail barcodes: a QR code or any other code is never even looked for, so its content cannot do anything. */
export const ZXING_OPTIONS = { formats: Object.keys(ZXING) as (keyof typeof ZXING)[], tryHarder: true, tryRotate: true, maxNumberOfSymbols: 8 };

/** What zxing found, in our words. It puts the eight printed digits of a UPC-E into "extra". */
export const fromZxing = (found: { format: string; text: string; extra: string }[]) => products(found.map(({ format, text, extra }) =>
  ({ type: ZXING[format as keyof typeof ZXING], text: /"UPCE":"(\d{8})"/.exec(extra)?.[1] ?? text })));
