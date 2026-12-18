import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { codePoints, ordered, sliceCodePoints } from './sourceText.ts';

// The same cases as the server's tests: offsets count code points, also for emoji, joined emoji and combining marks.
const vectors = JSON.parse(readFileSync(new URL('../../../backend/tests/fixtures/source-offsets.json', import.meta.url), 'utf8'));

test('offsets and lengths count code points like the server', () => {
  for (const item of vectors) {
    assert.equal(codePoints(item.text), item.code_points, item.name);
    assert.equal(item.text.length, item.utf16_units, item.name);
    assert.equal(sliceCodePoints(item.text, item.start, item.end), item.slice, item.name);
  }
});

test('a page reads in the proposed order or in the order of the tool', () => {
  const page = {
    lines: [{ id: 'l1', text: 'left' }, { id: 'l2', text: 'right' }, { id: 'l3', text: 'left 2' }],
    regions: [{ id: 'r1', kind: 'body', lines: ['l1', 'l3'], text: 'left\nleft 2' }, { id: 'r2', kind: 'body', lines: ['l2'], text: 'right' }],
    original_order: ['l1', 'l2', 'l3'], proposed_order: ['r1', 'r2'],
  };
  assert.deepEqual(ordered(page, false).map(item => item.text), ['left\nleft 2', 'right']);
  assert.deepEqual(ordered(page, true).map(item => item.text), ['left', 'right', 'left 2']);
});
