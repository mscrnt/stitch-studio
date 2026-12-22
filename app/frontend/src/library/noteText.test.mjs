import assert from 'node:assert/strict';
import test from 'node:test';
import { asNote, combineNotes, draftKey, MAX_NOTES } from './noteText.ts';

test('two versions of the same notes become one text, and nothing written is dropped', () => {
  assert.equal(combineNotes('Errata: round 7', 'Hook 4 mm'), 'Errata: round 7\n\nHook 4 mm');
  assert.equal(combineNotes('', 'Hook 4 mm'), 'Hook 4 mm');
  assert.equal(combineNotes('  \n ', 'Hook 4 mm'), 'Hook 4 mm');
  assert.equal(combineNotes('Errata: round 7', ''), 'Errata: round 7');
  // The same words twice, or one text that already holds the other, stay as they are.
  assert.equal(combineNotes('Errata: round 7', 'Errata: round 7'), 'Errata: round 7');
  assert.equal(combineNotes('Errata: round 7\n\nHook 4 mm', 'Hook 4 mm'), 'Errata: round 7\n\nHook 4 mm');
  assert.equal(combineNotes('Hook 4 mm', 'Errata: round 7\n\nHook 4 mm'), 'Errata: round 7\n\nHook 4 mm');
});

test('a draft is kept under the person, their library and the pattern, where signing out finds it', () => {
  assert.equal(draftKey('ana', 'lib-1', 'whale'), 'stitch_project_v1:ana:pattern-notes:lib-1:whale');
  assert.equal(draftKey('ana', null, 7), 'stitch_project_v1:ana:pattern-notes::7');
  assert.ok(draftKey('a/b', 'lib 1', 'c d').startsWith('stitch_project_v1:a%2Fb:'), 'nothing in a name can reach another key');
  assert.equal(draftKey('a/b', 'lib-1', 'c d'), 'stitch_project_v1:a%2Fb:pattern-notes:lib-1:c%20d');
  assert.notEqual(draftKey('ana', 'lib-1', 'whale'), draftKey('ben', 'lib-1', 'whale'));
  assert.notEqual(draftKey('ana', 'lib-1', 'whale'), draftKey('ana', 'lib-2', 'whale'));
});

test('an answer that is not a saved note reads as nothing written yet', () => {
  assert.deepEqual(asNote({ recipe_id: 'whale', body: 'Hook 4 mm', revision: 3, updated_at: '2026-12-22T10:00:00' }, 'whale'),
    { recipe_id: 'whale', body: 'Hook 4 mm', revision: 3, updated_at: '2026-12-22T10:00:00' });
  assert.deepEqual(asNote(null, 'whale'), { recipe_id: 'whale', body: '', revision: 0, updated_at: '' });
  for (const odd of [{ body: 5, revision: 'x' }, { body: null, revision: -2 }, { revision: 1.5 }, 'nonsense']) {
    assert.deepEqual(asNote(odd, 'whale'), { recipe_id: 'whale', body: '', revision: 0, updated_at: '' }, JSON.stringify(odd));
  }
  assert.equal(asNote({ body: 'x', revision: 2 }, 7).recipe_id, '7');
});

test('the limit is the one the server keeps', () => {
  assert.equal(MAX_NOTES, 100_000);
});
