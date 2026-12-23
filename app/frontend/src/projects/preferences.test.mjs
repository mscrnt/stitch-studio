import test from 'node:test';
import assert from 'node:assert/strict';
import { primarySection, workshopSection } from './navigationModel.ts';

test('saved routes stay inside their Social, My Library or My Studio group', () => {
  for (const route of ['home','timeline']) assert.equal(primarySection(route),'home');
  // ST-159: the Workshop is My Library (the patterns) and My Studio (the work on them); every saved route keeps its place.
  // ST-164: what is shared with one, saved as 'shared', is in My Library.
  for (const route of ['recipes','sharedPatterns','community','shared']) assert.equal(primarySection(route),'library');
  for (const route of ['projects','inventory','shopping','calculators','yarnDatabase']) assert.equal(primarySection(route),'studio');
  assert.equal(workshopSection('sharedPatterns'),'recipes');
  assert.equal(primarySection('settings'),'account');
  assert.equal(workshopSection('community'),'recipes');
  assert.equal(workshopSection('shopping'),'inventory');
  assert.equal(primarySection('help'),'help');
});

// A browser's storage and network, as far as the preferences use them.
const stored = new Map();
globalThis.localStorage = { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, String(value)), removeItem: key => stored.delete(key) };
globalThis.document = { cookie: '' };
const held = [];
globalThis.fetch = (url, init = {}) => new Promise(resolve => { held.push({ method: init.method ?? 'GET', body: init.body, answer: value => resolve(value) }); });
const answer = (status, body) => ({ ok: status < 300, status, json: async () => body });
const settle = () => new Promise(resolve => { setTimeout(resolve, 0); });

const { beginVisit, changeLibrary, currentVisit } = await import('../offline/visit.ts');
const { followPreferences, preferencesNow, savePreferences, loginStartPage } = await import('./preferences.ts');
const cache = library => JSON.parse(stored.get(`stitch_project_v1:ana:preferences:${library}`));

test('a read that was sent before a save never brings the earlier choice back, here or in the kept copy', async () => {
  stored.set('stitch_project_v1:ana:preferences:lib-1', JSON.stringify({ schema: 1, version: 0, hidden: [], reading_scale: 1 }));
  beginVisit('ana', 'lib-1');
  const visit = currentVisit();
  followPreferences(visit);
  assert.equal(held.length, 1, 'the read is on its way, and the kept copy can be changed meanwhile');
  const saving = savePreferences(visit, { hidden: ['community'], reading_scale: 1.5, start_page: 'projects' });
  await settle();
  assert.equal(held[1].method, 'PUT');
  held[1].answer(answer(200, { schema: 1, version: 1, hidden: ['community'], reading_scale: 1.5, start_page: 'projects' }));
  await saving;
  // Only now does the server's answer to the first read arrive: from before the save.
  held[0].answer(answer(200, { schema: 1, version: 0, hidden: [], reading_scale: 1 }));
  await settle();
  assert.deepEqual([preferencesNow(visit).hidden, preferencesNow(visit).reading_scale, preferencesNow(visit).version], [['community'], 1.5, 1]);
  assert.deepEqual([cache('lib-1').hidden, cache('lib-1').version], [['community'], 1], 'and what is kept for next time, without a connection');
  assert.equal(cache('lib-1').start_page,'projects');
  // A newer answer is still taken, for instance what another window saved since.
  const again = savePreferences(visit, { hidden: [] });
  await settle();
  held[2].answer(answer(409, { detail: { code: 'stale', current: { schema: 1, version: 2, hidden: ['timeline'], reading_scale: 1.5 } } }));
  await assert.rejects(again, { code: 'stale' });
  assert.deepEqual(preferencesNow(visit).hidden, ['timeline']);
});

test('a restored library starts again from what its own server says, even with a lower version', async () => {
  changeLibrary('lib-2');
  const visit = currentVisit();
  followPreferences(visit);
  assert.deepEqual(preferencesNow(visit).hidden, [], 'nothing of the other library is used');
  held.at(-1).answer(answer(200, { schema: 1, version: 0, hidden: ['recipes'], reading_scale: 1 }));
  await settle();
  assert.deepEqual([preferencesNow(visit).hidden, cache('lib-2').hidden, cache('lib-1').hidden], [['recipes'], ['recipes'], ['timeline']]);
});

test('login uses the saved start page and rejects a late choice for a different visit',async()=>{
  beginVisit('login-person','login-library');const visit=currentVisit();
  let at=held.length;const loading=loginStartPage(visit);await settle();
  held[at].answer(answer(200,{schema:1,version:2,hidden:[],reading_scale:1,start_page:'timeline'}));
  assert.equal(await loading,'timeline');
  at=held.length;const late=loginStartPage(visit);await settle();
  beginVisit('another-person','login-library');
  held[at].answer(answer(200,{schema:1,version:2,hidden:[],reading_scale:1,start_page:'projects'}));
  assert.equal(await late,'library');
});
