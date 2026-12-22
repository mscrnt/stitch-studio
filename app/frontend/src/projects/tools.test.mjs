import test from 'node:test';
import assert from 'node:assert/strict';

// The browser's storage, as far as the tool choices use it.
const stored = new Map();
globalThis.localStorage = { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, String(value)), removeItem: key => stored.delete(key) };

const { TOOLS, toolsKey, readTools, saveTools, defaultTools } = await import('./tools.ts');
const none = Object.fromEntries(TOOLS.map(tool => [tool, false]));

test('a wide screen starts with every tool; a narrow one with the notes and what the project already uses', () => {
  assert.deepEqual(defaultTools(true, {}), Object.fromEntries(TOOLS.map(tool => [tool, true])));
  assert.deepEqual(defaultTools(false, {}), { ...none, notes: true });
  assert.deepEqual(defaultTools(false, { counters: true, steps: false, progress: true }), { ...none, notes: true, counters: true, progress: true });
});

test('the choice is kept per person and library, under the keys that signing out forgets', () => {
  assert.equal(readTools('ana', 'lib-1'), null);
  saveTools('ana', 'lib-1', { ...none, counters: true });
  assert.deepEqual(readTools('ana', 'lib-1'), { ...none, counters: true });
  assert.equal(readTools('ana', 'lib-2'), null);
  assert.equal(readTools('ben', 'lib-1'), null);
  assert.equal(readTools('ana', null), null);
  // offline/session.ts forgets every key that starts with the person's encoded name.
  assert.ok(toolsKey('ana maria', 'lib-1').startsWith(`stitch_project_v1:${encodeURIComponent('ana maria')}:`));
  assert.equal(toolsKey('ana', undefined), 'stitch_project_v1:ana:tools:');
});

test('a damaged or strange kept value gives no choice, or only what is clearly on', () => {
  stored.set(toolsKey('ana', 'lib-3'), '{not json');
  assert.equal(readTools('ana', 'lib-3'), null);
  stored.set(toolsKey('ana', 'lib-3'), '"counters"');
  assert.equal(readTools('ana', 'lib-3'), null);
  stored.set(toolsKey('ana', 'lib-3'), JSON.stringify({ counters: 'yes', steps: true, extra: true }));
  assert.deepEqual(readTools('ana', 'lib-3'), { ...none, steps: true });
});
