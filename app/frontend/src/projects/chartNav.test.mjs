import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import { atCell, chartIndex, checkChart, firstChartPlace, moveChart, readChart, turns } from './chartNav.ts';
import { createHash } from 'node:crypto';

const data = fs.readFileSync(new URL('../../../backend/tests/fixtures/charts/reader.json', import.meta.url));
const doc = JSON.parse(data), sha = 'b'.repeat(64), index = chartIndex(sha, doc);
const place = { v: 1, document: sha, size: 1, row: 1, column: 2, repeats: [{ id: 'r1', turn: 1 }, { id: 'r2', turn: 2 }] };

test('server-derived chart fixture: exact repeat path, zero and unknown remain distinct', () => {
  assert.deepEqual(checkChart(index, place), place);
  assert.equal(atCell(index, 0, 1, 2), null);
  assert.ok(atCell(index, 0, 3, 2));
  assert.equal(turns(index, index.repeats[0], 2).known, false);
  const unknown = structuredClone(place); unknown.size = 2; unknown.repeats[0].turn = 998;
  assert.ok(checkChart(index, unknown));
  unknown.repeats[0].turn = 999;
  assert.equal(checkChart(index, unknown), null);
  for (const patch of [{ size: 0 }, { v: true }, { column: 0 }, { row: 7 }, { size: 3 }, { repeats: [] }, { document: 'a'.repeat(64) }])
    assert.equal(checkChart(index, { ...place, ...patch }), null);
});

test('reading follows the reviewed row numbers and directions, skipping unworked cells', () => {
  const first = firstChartPlace(index, 0);
  assert.equal(first.row, 6); // printed row 1, bottom as drawn
  assert.equal(first.column, 8); // RS reads right to left
  const next = moveChart(index, first, 1);
  assert.equal(next.column, 7);
  assert.equal(moveChart(index, first, -1), null);
  const row = moveChart(index, first, 1, true);
  assert.deepEqual([row.row, row.column], [5, 1]); // WS reads left to right
  const inRepeat = atCell(index, 1, 1, 2, place);
  assert.equal(inRepeat.repeats[0].turn, 1);
  assert.equal(atCell(index, 2, 1, 2, place).repeats[0].turn, 0); // changing size resets turns
});

test('approved bytes require their declared size and hash', async () => {
  const bytes = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
  const digest = createHash('sha256').update(data).digest('hex');
  assert.equal((await readChart(bytes, digest, data.length)).sha256, digest);
  await assert.rejects(readChart(bytes, digest, data.length + 1));
  await assert.rejects(readChart(bytes, sha, data.length));
});

test('the server-projected received chart uses the same native navigation and hash checks', async () => {
  const received = fs.readFileSync(new URL('../../../backend/tests/fixtures/charts/transfer.json', import.meta.url));
  const digest = createHash('sha256').update(received).digest('hex');
  const bytes = received.buffer.slice(received.byteOffset, received.byteOffset + received.byteLength);
  const found = await readChart(bytes, digest, received.length);
  assert.equal(found.doc.schema, 'stitch-chart-transfer');
  assert.deepEqual(found.doc.provenance, { conversion: 'reviewed_before_transfer' });
  assert.deepEqual(firstChartPlace(found, 1), { ...firstChartPlace(index, 1), document: digest });
  assert.deepEqual(moveChart(found, { ...place, document: digest }, 1), { ...moveChart(index, place, 1), document: digest });
});
