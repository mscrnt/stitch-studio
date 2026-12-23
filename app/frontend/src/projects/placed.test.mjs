import assert from 'node:assert/strict';
import test from 'node:test';
import { forgetPlacedInTab, markPlacedInTab, placedInTab } from './placed.ts';

function store() {
  const map = new Map();
  return {
    getItem: key => (map.has(key) ? map.get(key) : null), setItem: (key, value) => { map.set(key, String(value)); },
    removeItem: key => { map.delete(key); }, key: at => [...map.keys()][at] ?? null, get length() { return map.size; }, map,
  };
}

test('ST-164: a reload in a tab that placed somebody goes back; signing in opens the start page again', () => {
  const tab = store();
  assert.equal(placedInTab('ana', tab, 'navigate'), false, 'a new tab opens the start page');
  markPlacedInTab('ana', tab);
  assert.equal(placedInTab('ana', tab, 'reload'), true, 'a reload in the same tab goes back to where she was');
  assert.equal(placedInTab('ana', tab, 'back_forward'), true, 'so does the tab coming back');
  assert.equal(placedInTab('ben', tab, 'reload'), false, 'nobody else');
  tab.setItem('other_thing', 'kept');
  forgetPlacedInTab(tab);
  assert.equal(placedInTab('ana', tab, 'reload'), false, 'after signing in, the start page decides');
  assert.equal(tab.getItem('other_thing'), 'kept', 'only its own marks are forgotten');
});

test('without a user or a store, nothing is marked and nothing breaks', () => {
  const tab = store();
  markPlacedInTab(null, tab);
  assert.equal(tab.length, 0);
  assert.equal(placedInTab('', tab), false);
  const refusing = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }, removeItem() {}, key() { throw new Error('denied'); }, length: 1 };
  assert.equal(placedInTab('ana', refusing), false);
  markPlacedInTab('ana', refusing);
  forgetPlacedInTab(refusing);
  assert.equal(placedInTab('ana', null), false);
});

test('R2: a mark copied into a window opened from the app is not a reload there', () => {
  const opener = store();
  markPlacedInTab('ana', opener);
  const opened = store();
  for (const [key, value] of opener.map) opened.setItem(key, value);   // what window.open copies
  assert.equal(placedInTab('ana', opened, 'navigate'), false, 'the new window opens the start page');
  assert.equal(placedInTab('ana', opened, null), false, 'and so does a browser that does not say how it opened');
  assert.equal(placedInTab('ana', opener, 'reload'), true, 'the window it came from still goes back on a reload');
});
