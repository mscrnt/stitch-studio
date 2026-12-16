/**
 * Reads barcodes on this device. Pictures never leave it.
 *
 * Some browsers can do it themselves. The others, among them every browser on an iPhone,
 * load a small reader from this server when it is first needed.
 */
import wasmUrl from 'zxing-wasm/reader/zxing_reader.wasm?url';
import { NATIVE, ZXING_OPTIONS, fromZxing, products, type Barcode } from './barcode.ts';

export type Reader = (image: ImageData) => Promise<Barcode[]>;
interface Detector { detect(image: ImageData): Promise<{ format: string; rawValue: string }[]> }
interface DetectorClass { new(options: { formats: string[] }): Detector; getSupportedFormats(): Promise<string[]> }

async function native(): Promise<Reader | null> {
  const Detector = (globalThis as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
  const formats = Object.keys(NATIVE);
  const supported = await Detector?.getSupportedFormats().catch(() => []) ?? [];
  if (!Detector || !formats.every(format => supported.includes(format))) return null;
  const detector = new Detector({ formats });
  return async image => products((await detector.detect(image)).map(({ format, rawValue }) => ({ type: NATIVE[format], text: rawValue })));
}

async function ours(): Promise<Reader> {
  const { prepareZXingModule, readBarcodes } = await import('zxing-wasm/reader');
  await prepareZXingModule({ overrides: { locateFile: () => wasmUrl }, fireImmediately: true });
  return async image => fromZxing(await readBarcodes(image, ZXING_OPTIONS));
}

let ready: Promise<Reader> | null = null;

/** The reader of this device. A failed start is tried again the next time. */
export function barcodeReader(): Promise<Reader> {
  ready ??= native().catch(() => null).then(async reader => {
    if (!reader) return ours();
    let current: Reader = reader;
    // A browser can offer the function and still fail in it, for example while a system service is missing.
    return async image => {
      try { return await current(image); } catch { current = await ours(); return current(image); }
    };
  }).catch(reason => { ready = null; throw reason; });
  return ready;
}

/** The pixels of a camera picture or a photo, not larger than reading needs. */
export function pixels(source: HTMLVideoElement | ImageBitmap, longest: number): ImageData | null {
  const [width, height] = source instanceof HTMLVideoElement ? [source.videoWidth, source.videoHeight] : [source.width, source.height];
  if (!width || !height) return null;
  const scale = Math.min(1, longest / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext('2d', { willReadFrequently: true });
  context?.drawImage(source, 0, 0, canvas.width, canvas.height);
  return context?.getImageData(0, 0, canvas.width, canvas.height) ?? null;
}

/** Barcodes in a photo. A large photo is also read at a smaller size, where noise and blur matter less. */
export async function readPhoto(file: Blob): Promise<Barcode[]> {
  const [reader, picture] = await Promise.all([barcodeReader(), createImageBitmap(file)]);
  try {
    for (const longest of [2400, 1000]) {
      const image = pixels(picture, longest);
      const found = image ? await reader(image) : [];
      if (found.length) return found;
    }
    return [];
  } finally {
    picture.close();
  }
}
