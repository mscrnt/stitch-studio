import test from 'node:test';
import assert from 'node:assert/strict';
import { keyAction, pageCovered } from './keys.ts';
import { WakeLease } from './wake.ts';
import { plainWords, textPlace } from './anchors.ts';

test('a text place is only here when its part exists and holds its words', () => {
  const parts = ['Round 1: 6 sc in a ring.', 'Round 2: 2 sc in each st (12).', '**Round 3**: *sc, inc* around'].map(plainWords);
  assert.equal(textPlace({ page: 1, quote: '2 sc in each' }, parts), 'here');
  assert.equal(textPlace({ page: 1, quote: '' }, parts), 'here');
  // Markdown marks and spacing differ between the screen and the source, so they do not count.
  assert.equal(textPlace({ page: 2, quote: 'Round 3: sc, inc around' }, parts), 'here');
  assert.equal(textPlace({ page: 2, quote: 'ROUND  3:\n*sc' }, parts), 'here');
  // The same words in another part, or a part that is not there, are not this place.
  assert.equal(textPlace({ page: 0, quote: '2 sc in each' }, parts), 'unavailable');
  assert.equal(textPlace({ page: 3, quote: '' }, parts), 'unavailable');
  assert.equal(textPlace({ page: 9999, quote: '' }, parts), 'unavailable');
  assert.equal(textPlace({ page: 1, quote: 'Round 2: 2 sc in each st (12). Round 3' }, parts), 'unavailable');
  // Still reading the text, or no way to read it here.
  assert.equal(textPlace({ page: 0, quote: '' }, undefined), 'checking');
  assert.equal(textPlace({ page: 0, quote: '' }, null), 'unavailable');
});

// ── Keys ──

const on = { enabled: true, current: true, covered: false };
const press = (key, more = {}) => ({ key, repeat: false, isComposing: false, keyCode: 0, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: { tagName: 'DIV' }, ...more });

test('a closed panel that stays in the page covers nothing; an open dialog or menu does', () => {
  const element = ({ closed = false, drawn = true } = {}) => ({ closest: () => (closed ? {} : null), getClientRects: () => (drawn ? [{}] : []) });
  const page = (...elements) => ({ querySelectorAll: () => elements });
  assert.equal(pageCovered(page()), false);
  assert.equal(pageCovered(page(element({ closed: true }), element({ drawn: false }))), false);
  assert.equal(pageCovered(page(element({ closed: true }), element())), true);
});

test('the documented keys do what Help says', () => {
  const said = key => keyAction(press(key), on);
  assert.deepEqual([' ', 'ArrowUp', '+', '='].map(said), Array(4).fill({ kind: 'count', delta: 1 }));
  assert.deepEqual(['ArrowDown', '-'].map(said), Array(2).fill({ kind: 'count', delta: -1 }));
  assert.deepEqual(['PageDown', 'ArrowRight'].map(said), Array(2).fill({ kind: 'step', direction: 1 }));
  assert.deepEqual(['PageUp', 'ArrowLeft'].map(said), Array(2).fill({ kind: 'step', direction: -1 }));
  assert.deepEqual(['[', ']', 'f'].map(said), [{ kind: 'counter', direction: -1 }, { kind: 'counter', direction: 1 }, { kind: 'focus' }]);
  assert.deepEqual(keyAction(press('z', { ctrlKey: true }), on), { kind: 'undo' });
  assert.deepEqual(keyAction(press('Z', { metaKey: true, shiftKey: true }), on), { kind: 'redo' });
  assert.deepEqual(keyAction(press('y', { ctrlKey: true }), on), { kind: 'redo' });
  assert.equal(said('a'), null);
  assert.equal(said('Enter'), null);
});

test('a key does nothing unless keys are on, the page is in front and nothing covers it', () => {
  for (const context of [{ ...on, enabled: false }, { ...on, current: false }, { ...on, covered: true }]) {
    assert.equal(keyAction(press(' '), context), null);
    assert.equal(keyAction(press('PageDown'), context), null);
  }
});

test('held keys, composition and other modifiers do nothing', () => {
  assert.equal(keyAction(press(' ', { repeat: true }), on), null);
  assert.equal(keyAction(press('ArrowUp', { isComposing: true }), on), null);
  assert.equal(keyAction(press('Process', { keyCode: 229 }), on), null);
  assert.equal(keyAction(press('ArrowUp', { altKey: true }), on), null);
  assert.equal(keyAction(press('c', { ctrlKey: true }), on), null);
});

test('what has the focus keeps its own keys', () => {
  for (const target of [{ tagName: 'INPUT' }, { tagName: 'TEXTAREA' }, { tagName: 'SELECT' }, { tagName: 'DIV', isContentEditable: true },
    { tagName: 'DIV', role: 'slider' }, { tagName: 'DIV', role: 'listbox' }, { tagName: 'BUTTON', inDialog: true }, { tagName: 'DIV', role: 'menuitem' }]) {
    for (const key of [' ', 'ArrowUp', 'PageDown', '[', 'f']) assert.equal(keyAction(press(key, { target }), on), null, `${target.tagName} ${target.role} ${key}`);
    assert.equal(keyAction(press('z', { ctrlKey: true, target }), on), null);
  }
  // A focused button gets its Space once, from the browser, and the key adds nothing. Its arrows are free.
  for (const target of [{ tagName: 'BUTTON' }, { tagName: 'A' }, { tagName: 'DIV', role: 'button' }, { tagName: 'SUMMARY' }]) {
    assert.equal(keyAction(press(' ', { target }), on), null);
    assert.deepEqual(keyAction(press('ArrowUp', { target }), on), { kind: 'count', delta: 1 });
  }
});

// ── Screen wake lock ──

function browser({ supported = true, refuse = false } = {}) {
  const fake = { visible: true, requests: [], held: new Set() };
  fake.ports = {
    visible: () => fake.visible,
    request: supported ? () => new Promise((resolve, reject) => {
      fake.requests.push({
        grant() {
          const listeners = [];
          const sentinel = { released: false, release: async () => { if (!sentinel.released) { sentinel.released = true; fake.held.delete(sentinel); listeners.forEach(item => item()); } },
            addEventListener: (_type, listener) => listeners.push(listener) };
          fake.held.add(sentinel);
          resolve(sentinel);
        },
        refuse: () => reject(Object.assign(new Error('NotAllowedError'), { name: 'NotAllowedError' })),
      });
      if (refuse) fake.requests.at(-1).refuse();
    }) : null,
  };
  return fake;
}
const settle = async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); };

test('without the API nothing is asked and nothing claims a lock', async () => {
  const lease = new WakeLease(browser({ supported: false }).ports);
  assert.equal(lease.state, 'unsupported');
  await lease.want(true);
  assert.equal(lease.state, 'unsupported');
});

test('a lock is pending until it is granted, and refused when the browser says no', async () => {
  const fake = browser(), lease = new WakeLease(fake.ports);
  assert.equal(lease.state, 'off');
  const asked = lease.want(true);
  assert.equal(lease.state, 'pending');
  fake.requests[0].grant();
  await asked;
  assert.equal(lease.state, 'active');
  assert.equal(fake.held.size, 1);
  await lease.want(false);
  assert.equal(lease.state, 'off');
  assert.equal(fake.held.size, 0);
  const refused = new WakeLease(browser({ refuse: true }).ports);
  await refused.want(true);
  assert.equal(refused.state, 'refused');
});

test('hidden gives the lock back, and coming back asks again only while it is still wanted', async () => {
  const fake = browser(), lease = new WakeLease(fake.ports);
  const asked = lease.want(true);
  fake.requests[0].grant();
  await asked;
  fake.visible = false;
  lease.visibility();
  await settle();
  assert.equal(lease.state, 'paused');
  assert.equal(fake.held.size, 0);
  fake.visible = true;
  lease.visibility();
  assert.equal(lease.state, 'pending');
  fake.requests[1].grant();
  await settle();
  assert.equal(lease.state, 'active');
  await lease.want(false);
  fake.visible = false;
  lease.visibility();
  fake.visible = true;
  lease.visibility();
  assert.equal(fake.requests.length, 2);
  assert.equal(lease.state, 'off');
});

test('a late answer after the workbench closed, or after a newer request, is given straight back', async () => {
  const fake = browser(), lease = new WakeLease(fake.ports);
  const asked = lease.want(true);
  lease.close();   // another project, another person, or the sign-in ended
  fake.requests[0].grant();
  await asked;
  await settle();
  assert.equal(fake.held.size, 0);
  assert.equal(lease.state, 'off');
  await lease.want(true);
  assert.equal(fake.requests.length, 1, 'a closed lease asks for nothing');

  const second = browser(), again = new WakeLease(second.ports);
  const first = again.want(true);
  await again.want(false);
  const third = again.want(true);
  second.requests[0].grant();   // the answer to the first request comes last
  second.requests[1].grant();
  await Promise.all([first, third]);
  await settle();
  assert.equal(second.held.size, 1);
  assert.equal(again.state, 'active');
});
