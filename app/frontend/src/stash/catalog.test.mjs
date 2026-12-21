import test from 'node:test';
import assert from 'node:assert/strict';
import { FACTS, catalogColumnSetup, catalogCsvTemplate, cleaned, differences, emptyFacts, factsOf, fromLot } from './catalogFacts.ts';

// An invented lot with everything a lot can have: most of it is the person's own and never goes to the catalog.
const LOT = {
  id: 'lot-secret-id', type: 'yarn', category: '', name: 'Sea Wool', unit: 'skein', brand: 'Invented Mill', colour: 'Teal', dye_lot: 'DL-77',
  fibre: 'wool', weight_class: '4', hook_type: '', location: 'Shelf 3', barcode: '2000000000015', barcode_type: 'ean13', notes: 'For the blue scarf',
  purchase_date: '2026-11-01', purchase_price: '12', purchase_note: 'Gift', skein_weight: '50', skein_length: '100', gauge_stitches: '22', gauge_rows: '30',
  hook_size: '4', price: '12.00', currency: 'EUR', on_hand: '3', reserved: '1', available: '2', reusable: false, yarn_id: 'y1', yarn_colour_id: 'c1',
  yarn_name: '', colour_name: '', yarn_image: false, colour_image_path: '', picture: 'p.jpg', product: { url: 'https://shop.test/x' }, archived_at: null,
  version: 4, review: null,
};

test('only the catalog facts of a lot are copied, and only when asked', () => {
  const facts = fromLot(LOT);
  assert.deepEqual(Object.keys(facts).sort(), [...FACTS].sort());
  assert.deepEqual([facts.name, facts.brand, facts.colour, facts.fibre, facts.weight_class, facts.package_weight_g, facts.package_length_m],
    ['Sea Wool', 'Invented Mill', 'Teal', 'wool', '4', '50', '100']);
  assert.equal(facts.hook_size_mm, null);   // a yarn has no hook size, whatever the lot kept
  const sent = JSON.stringify(cleaned(facts));
  for (const own of ['lot-secret-id', 'DL-77', 'Shelf 3', 'For the blue scarf', 'Gift', 'p.jpg', 'shop.test', 'EUR', 'y1', '2026-11-01']) {
    assert.ok(!sent.includes(own), own);
  }
});

test('the form is sent as the server takes it', () => {
  const facts = { ...emptyFacts('tool'), name: ' Hook ', hook_size_mm: '4,5', weight_class: '4', package_length_m: '100', gauge_rows_10cm: '' };
  const sent = cleaned(facts);
  assert.equal(sent.name, 'Hook');
  assert.equal(sent.hook_size_mm, '4.5');
  assert.equal(sent.weight_class, '');          // only for yarn
  assert.equal(sent.package_length_m, null);    // only for yarn, and an empty measurement is unknown
  assert.equal(sent.gauge_rows_10cm, null);
  assert.equal(cleaned({ ...emptyFacts('yarn'), category: 'hook' }).category, '');
});

test('a description from the server keeps only the catalog facts', () => {
  const facts = factsOf({ name: 'X', barcode: '2000000000015', entry_id: 'e', revision: 2, lot: { name: 'X' } });
  assert.deepEqual(Object.keys(facts).sort(), [...FACTS].sort());
  assert.equal(facts.name, 'X');
});

test('differences name exactly the facts that changed', () => {
  const before = { ...emptyFacts('yarn'), name: 'Sea Wool', colour: 'Teal' };
  assert.deepEqual(differences(before, { ...before }), []);
  assert.deepEqual(differences(before, { ...before, colour: 'Moss', line: 'Coast' }), ['line', 'colour']);
  assert.ok(differences(null, before).includes('name'));
});

test('CSV suggestions use known aliases and template units without guessing an ambiguous size or weight',()=>{
  assert.deepEqual(catalogColumnSetup(['barcode','brand','title','color','size','weight','mpn','image_url','more_images']),
    {mapping:{barcode:0,brand:1,name:2,colour:3,product_code:6,image_url:7},units:{}});
  const csv=catalogCsvTemplate();assert(csv.startsWith('\uFEFF'));assert(csv.includes('012345678905'));
  const [header,row]=csv.replace(/^\uFEFF/,'').trimEnd().split('\r\n').map(line=>line.split(','));
  const setup=catalogColumnSetup(header);assert.equal(row[setup.mapping.barcode],'012345678905');
  assert.equal(row[setup.mapping.kind],'yarn');assert.equal(setup.units.package_weight_g,'g');assert.equal(setup.units.package_length_m,'m');
  assert.equal(row[setup.mapping.image_url],'');
  assert.deepEqual(catalogColumnSetup(['barcode','main_image']).mapping,{barcode:0,image_url:1});
  assert.deepEqual(catalogColumnSetup(['title','name']).mapping,{name:1},'an exact column takes priority over an alias');
});
