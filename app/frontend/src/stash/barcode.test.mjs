/** Reads real picture files with the shipped decoder, and checks the rules for the digits. */
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import test from 'node:test';
import { prepareZXingModule, readBarcodes } from 'zxing-wasm/reader';
import { prepareZXingModule as prepareWriter, writeBarcode } from 'zxing-wasm/writer';
import { ZXING_OPTIONS, fromZxing, productNumber, products, readings } from './barcode.ts';

const wasm = name => readFileSync(new URL(`../../node_modules/zxing-wasm/dist/${name}`, import.meta.url)).buffer;
prepareZXingModule({ overrides: { wasmBinary: wasm('reader/zxing_reader.wasm') } });
prepareWriter({ overrides: { wasmBinary: wasm('writer/zxing_writer.wasm') } });
const folder = new URL('../../tests/barcodes/', import.meta.url);
const read = async data => fromZxing(await readBarcodes(data, ZXING_OPTIONS));
const digits = found => found.map(item => item.digits).sort();

test('every fixture gives exactly the digits in its name, with leading zeroes', async () => {
  const names = readdirSync(folder);
  assert.equal(names.length, 12);
  for (const name of names) {
    const found = await read(readFileSync(new URL(name, folder)));
    const expected = name.match(/\d{8,}/g) ?? [];
    // An EAN-13 that begins with 0 has the bars of a UPC-A, so it is read as the 12 digits that are printed below them.
    assert.deepEqual(digits(found), expected.map(text => text.replace(/^0(?=\d{12}$)/, '')).sort(), name);
    if (/^(upca|ean8|upce)/.test(name)) assert.equal(found[0].type, name.split('-')[0], name);
  }
});

test('other codes are not read at all', async () => {
  for (const [text, format] of [['https://shop.test/pay?now=1', 'QRCode'], ['036000291452', 'Code128'], ['javascript:alert(1)', 'DataMatrix']]) {
    const { image } = await writeBarcode(text, { format, scale: 4 });
    assert.ok((await readBarcodes(await image.arrayBuffer(), { formats: [format] })).length, `${format} is a good picture`);
    assert.deepEqual(await read(await image.arrayBuffer()), [], format);
  }
});

test('digits are checked, and unclear ones are not decided', () => {
  assert.deepEqual(readings('0 36000-29145 2'), [{ type: 'upca', digits: '036000291452' }]);
  for (const text of ['036000291453', '4006381333932', '123', '', '٠٣٦٠٠٠٢٩١٤٥٢', 'https://shop.test', '036000291452x']) assert.deepEqual(readings(text), [], text);
  for (const [short, long] of [['04252614', '042100005264'], ['01234531', '012300000451'], ['01234543', '012340000053'], ['01234565', '012345000065']]) {
    assert.equal(productNumber({ type: 'upce', digits: short }), `0${long}`);
    assert.deepEqual(readings(short, 'upce').length, 1);
  }
  const double = Array.from({ length: 1000 }, (_, value) => `0${String(value * 7919 % 1e7).padStart(7, '0')}`).find(text => readings(text).length === 2);
  assert.deepEqual(readings(double).map(item => item.type), ['ean8', 'upce']);
});

test('one product in two spellings is one answer', () => {
  assert.deepEqual(products([{ type: 'ean13', text: '0036000291452' }]), [{ type: 'upca', digits: '036000291452' }]);
  assert.deepEqual(products([{ type: 'upce', text: '0042100005264' }]), [{ type: 'upca', digits: '042100005264' }]);
  assert.equal(products([{ type: 'upca', text: '036000291452' }, { type: 'ean13', text: '0036000291452' }, { type: undefined, text: 'x' }, { type: 'ean13', text: '4006381333932' }]).length, 1);
});
