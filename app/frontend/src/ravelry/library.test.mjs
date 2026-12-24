import test from 'node:test';
import assert from 'node:assert/strict';
import { filesAnswered, importAgain, importAnswered, importProblem, libraryAnswered, newImport, NO_LIBRARY, sizeOf } from './libraryAnswer.ts';
import { coverOf } from './discovery.ts';
import { outcomeGood, outcomeKey, problemOf } from './connection.ts';

const volume = (id, more = {}) => ({ id, name: `Invented volume ${id}`, credit: 'Invented designer', pattern_id: id + 100, files: true, ...more });

test('only volumes of the shape the server sends are shown, once each, with nothing else of theirs', () => {
  const found = libraryAnswered({ enabled: true, page: 2, pages: 3, total: 50, unavailable: '', pdf: 'allowed', connection: 'invented-connection-1',
    items: [volume(1), volume(1), volume(2, { pattern_id: 'x', files: 'yes', notes: 'Invented notes' }), { id: 0, name: 'x' }, { id: 3, name: '' },
      volume(4, { cover: { id: 9, credit: 'Invented', ratio: 1.2, from: 'library', page: 2 } }), volume(5, { cover: { id: 9, from: 'favorites', page: 1 } }), null] });
  assert.deepEqual(found.items.map(item => item.id), [1, 2, 4, 5]);
  assert.deepEqual([found.items[1].pattern_id, found.items[1].files], [null, null]);
  assert.ok(!('notes' in found.items[1]), 'only the known fields cross');
  assert.equal(found.items[2].cover.from, 'library');
  assert.ok(!('cover' in found.items[3]), "a cover of another list is not this list's");
  assert.deepEqual([found.page, found.pages, found.total, found.pdf, found.enabled], [2, 3, 50, 'allowed', true]);
  assert.deepEqual(libraryAnswered(null), { ...NO_LIBRARY, page: 1, pages: 0, total: 0 });
  for (const pdf of ['renew', 'none']) assert.equal(libraryAnswered({ pdf }).pdf, pdf);
  assert.equal(libraryAnswered({ pdf: 'yes' }).pdf, 'none', 'anything else is no permission');
  assert.equal(libraryAnswered({ enabled: true, items: [], unavailable: 'ravelry_rate_limited', retry_after: 30 }).retryAfter, 30);
  assert.equal(coverOf({ id: 1, from: 'library', page: 1 }).from, 'library');
});

test('a volume answers its own files only', () => {
  const answer = { pdf: 'renew', volume: { id: 7, name: 'Invented', credit: 'Invented designer', attachments: [
    { id: 71, name: 'hat.pdf', bytes: 2_400_000, pdf: true, language: 'en', importable: true, download_url: 'https://x.invented/zz' },
    { id: 71, name: 'again.pdf' }, { id: 72, name: '', bytes: 'big', pdf: 'yes', importable: 1 }, { id: -1 }, null] } };
  const files = filesAnswered(answer, 7);
  assert.equal(files.pdf, 'renew');
  assert.deepEqual(files.volume.attachments, [
    { id: 71, name: 'hat.pdf', bytes: 2_400_000, pdf: true, language: 'en', importable: true },
    { id: 72, name: 'pattern.pdf', bytes: null, pdf: false, language: '', importable: false }]);
  assert.equal(filesAnswered(answer, 8), null, 'another volume than asked is no answer');
  assert.equal(filesAnswered({ volume: { id: 7 } }, 7), null);
  assert.equal(filesAnswered(null, 7), null);
});

test('an import answers its state, and only what it says', () => {
  assert.deepEqual(importAnswered({ op_id: 'lib-1', status: 'staged', recipe_id: 'r1', url: 'https://x.invented/zz' }),
    { op_id: 'lib-1', status: 'staged', recipe_id: 'r1' });
  assert.deepEqual(importAnswered({ op_id: 'lib-1', status: 'failed', code: 'ravelry_download_invalid' }),
    { op_id: 'lib-1', status: 'failed', code: 'ravelry_download_invalid' });
  for (const odd of [null, {}, { op_id: 1, status: 'staged' }, { op_id: 'lib-1', status: 'done' }]) assert.equal(importAnswered(odd), null);
});

test('each import has a fresh name the server takes', () => {
  const names = new Set(Array.from({ length: 50 }, () => newImport()));
  assert.equal(names.size, 50);
  for (const name of names) assert.match(name, /^[A-Za-z0-9_-]{8,64}$/);
  assert.equal(newImport(bytes => bytes.fill(255)), 'lib-' + 'ff'.repeat(12));
});

test('every refusal has words, and only some may be tried again', () => {
  for (const code of ['ravelry_pdf_needed', 'ravelry_pdf_reconnect', 'ravelry_download_host_unreviewed', 'ravelry_import_cancelled', 'ravelry_busy'])
    assert.notEqual(importProblem(code), 'ravelryImportFailed', code);
  assert.equal(importProblem('something_new'), 'ravelryImportFailed');
  assert.equal(importProblem('hasOwnProperty'), 'ravelryImportFailed');
  for (const code of ['ravelry_unavailable', 'ravelry_busy', 'ravelry_import_cancelled', 'ravelry_rate_limited', 'ravelry_import_interrupted'])
    assert.ok(importAgain(code), code);
  for (const code of ['ravelry_download_too_large', 'ravelry_download_invalid', 'ravelry_download_host_unreviewed', 'ravelry_pdf_needed', 'ravelry_file_unsupported'])
    assert.ok(!importAgain(code), code);
});

test('a size reads in the reader language, and an unknown size is not shown', () => {
  assert.equal(sizeOf(null, 'en'), '');
  assert.match(sizeOf(2_400_000, 'en'), /2\.4\s?MB/);
  assert.match(sizeOf(400, 'en'), /1\s?kB/);
});

test('the PDF permission has its own outcomes and refusals', () => {
  assert.equal(outcomeKey('pdf_allowed'), 'ravelryOutcomePdfAllowed');
  assert.ok(outcomeGood('pdf_allowed'));
  for (const outcome of ['pdf_not_granted', 'other_account']) { assert.ok(outcomeKey(outcome)); assert.ok(!outcomeGood(outcome)); }
  assert.equal(problemOf({ code: 'ravelry_pdf_needed' }).key, 'ravelryPdfNeeded');
  assert.equal(problemOf({ code: 'ravelry_pdf_reconnect' }).key, 'ravelryPdfRenewNeeded');
});
