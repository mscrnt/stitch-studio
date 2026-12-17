import test from 'node:test';
import assert from 'node:assert/strict';
import { beginVisit, changeLibrary, currentVisit, endVisit, isCurrent, onVisitEnd, showVisit, visitHeaders, visitIsOver } from './visit.ts';

globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.document = { cookie: 'knitting_csrf=abc', addEventListener() {} };
globalThis.BroadcastChannel = undefined;   // it would keep this process alive
const sent = [];
let answer = async () => Response.json({});
globalThis.window = { fetch: (url, init) => { sent.push({ url, ...init }); return answer(url); }, addEventListener() {} };
const api = await import('../utils/api.js');
const { fetchBranding, fetchNavigationProgress, onRefusal, saveKnittingTools, saveNavigationProgress } = api;
const { fetchFile, isOver, loadForCopy, loadProject, send } = await import('../projects/api.ts');
const { checkConnection, remember, setCurrentUser, status } = await import('./session.ts');

const enter = (user, library) => { beginVisit(user, library); showVisit(currentVisit()); return currentVisit(); };
test.beforeEach(() => { setCurrentUser(null); enter(null, null); sent.length = 0; answer = async () => Response.json({}); });

/** The first lines of the answer are here, and its content is not. */
function slowBody(content, init) {
  let finish, begun;
  const reading = new Promise(resolve => { begun = resolve; });
  answer = async () => new Response(new ReadableStream({
    pull(stream) { begun(); return new Promise(resolve => { finish = () => { stream.enqueue(new TextEncoder().encode(JSON.stringify(content))); stream.close(); resolve(); }; }); },
  }, { highWaterMark: 0 }), init);
  return { reading, finish: () => finish() };
}
/** Every way a visit ends while the page, or somebody else's, is still open. */
const ends = {
  'another person': () => enter('ben', 'one'),
  'another library': () => { changeLibrary('two'); showVisit(currentVisit()); },
  'the sign-in ended': () => endVisit(),
  'the same person signed in again': () => { endVisit(); enter('anna', 'one'); },
};

test('a visit ends with its person or its library, and only then', () => {
  let ends = 0;
  const stop = onVisitEnd(() => { ends += 1; });
  beginVisit(null, 'one');   // nobody is signed in, so it does not matter which library there is
  assert.equal(ends, 0);
  const anna = enter('anna', 'one');
  beginVisit('anna', 'one');
  assert.deepEqual([ends, isCurrent(anna)], [1, true]);
  const restored = enter('anna', 'two');
  assert.deepEqual([ends, isCurrent(anna), restored.person === anna.person], [2, false, true]);
  const ben = enter('ben', 'two');
  assert.notEqual(ben.person, anna.person);
  enter(null, null);
  const again = enter('anna', 'one');
  assert(!isCurrent(anna) && again.person !== anna.person, 'who comes back begins anew');
  stop();
});

test('requests name the person and the library of the page they are from', async () => {
  enter('anna', 'one');
  await fetchNavigationProgress();
  assert.deepEqual([sent[0].headers['X-Stitch-User'], sent[0].headers['X-Stitch-Library'], sent[0].headers['X-CSRF-Token']], ['anna', 'one', 'abc']);
  assert.equal(sent[0].visit, undefined);
  assert.deepEqual(visitHeaders({ user: 'anna', library: null, person: 1 }), { 'X-Stitch-User': 'anna' });
});

test('what an ended visit still wants to save is not sent', async () => {
  const anna = enter('anna', 'one');
  beginVisit('ben', 'one');
  await assert.rejects(fetchNavigationProgress(), { code: 'visit_over' });   // a page of Anna that is still on the screen
  showVisit(currentVisit());
  await assert.rejects(saveNavigationProgress({ activeView: 'home' }, anna), { code: 'visit_over' });
  await assert.rejects(saveKnittingTools('pattern', {}, { keepalive: true, visit: anna }), { code: 'visit_over' });
  assert.equal(sent.length, 0);
  await saveNavigationProgress({ activeView: 'home' }, currentVisit());
  assert.equal(sent[0].headers['X-Stitch-User'], 'ben');
});

test('an answer that comes after the visit reaches nobody', async () => {
  enter('anna', 'one');
  let release;
  answer = () => new Promise(resolve => { release = () => resolve(Response.json({ activeView: 'projects' })); });
  const asked = fetchNavigationProgress();
  enter('anna', 'two');
  release();
  await assert.rejects(asked, { code: 'visit_over' });
});

test('every answer is looked at again when its content has arrived', async () => {
  // The functions that ask nothing: they make addresses or headers, or are told who listens.
  const silent = new Set(['authHeaders', 'onRefusal', 'thumbnailUrl', 'pdfUrl', 'imageUrl', 'pdfPageUrl', 'reviewAssetUrl', 'yarnImageUrl', 'yarnColourImageUrl', 'fetchBranding']);
  const names = Object.keys(api).filter(name => typeof api[name] === 'function' && !silent.has(name));
  assert(names.length > 70, `${names.length}`);
  const others = { send: () => send('/any', new FormData()), loadProject: () => loadProject('p'), fetchFile: () => fetchFile('/any') };
  const all = [...names.map(name => [name, () => api[name](...({ uploadBrandingIcon: [new Blob()], importChatGPTConnection: [new Blob()], addImagesToRecipe: ['r', []], checkDuplicate: [[], 'x'], approveSubscriptionJob: [{ id: 'j' }], createRecipe: [new FormData()] }[name] ?? ['a']))]), ...Object.entries(others)];
  for (const [how, end] of Object.entries(ends)) {
    for (const [name, call] of all) {
      enter('anna', 'one');
      const { reading, finish } = slowBody({ private: 'of Anna', strokes: ['of Anna'] });
      const asked = call();
      let next = false;
      const steps = asked.then(() => { next = true; });   // what a page does after it
      await Promise.race([reading, steps]);
      if (next) { assert.equal(name, 'saveSettings', `${name} does not read its answer`); continue; }
      end();
      finish();
      await assert.rejects(steps, { code: 'visit_over' }, `${name}: ${how}`);
      assert.equal(next, false);
      enter(null, null);
    }
  }
});

test('a refusal whose content comes too late says nothing about the visit before', async () => {
  for (const [how, end] of Object.entries(ends)) for (const call of [() => api.deleteYarn('y'), () => saveNavigationProgress({}), () => loadProject('p')]) {
    enter('anna', 'one');
    const { reading, finish } = slowBody({ detail: { code: 'stale', current: 'of Anna' } }, { status: 422 });
    const asked = call();
    asked.catch(() => undefined);
    await reading;
    end();
    finish();
    await assert.rejects(asked, error => error.code === 'visit_over' && !error.current, how);
    enter(null, null);
  }
});

test('waiting work goes on after the same person signed in again, but not for somebody else', async () => {
  setCurrentUser('anna');
  showVisit(currentVisit());
  let slow = slowBody({ id: 'p' });
  let asked = loadForCopy('p');
  await slow.reading;
  endVisit();
  setCurrentUser('anna');
  slow.finish();
  assert.deepEqual(await asked, { id: 'p' });
  slow = slowBody({ id: 'p' });
  asked = loadForCopy('p');
  asked.catch(() => undefined);
  await slow.reading;
  setCurrentUser('ben');
  slow.finish();
  await assert.rejects(asked, isOver);
});

test('only the server or a new sign-in ends the visit of the same person', async () => {
  const anna = { id: 'anna', username: 'anna' };
  const signedIn = () => { setCurrentUser('anna'); showVisit(currentVisit()); return currentVisit(); };
  const first = signedIn();
  let cancelled = 0;
  const stop = onVisitEnd(() => { cancelled += 1; });

  answer = async () => { throw new TypeError('no connection'); };
  await checkConnection();
  assert.deepEqual([status.get().online, isCurrent(first), cancelled], [false, true, 0], 'losing the connection ends nothing');
  answer = async () => Response.json(anna);
  await checkConnection();
  signedIn();
  assert.deepEqual([status.get().online, isCurrent(first), cancelled], [true, true, 0], 'neither does its return');

  for (const refusal of [() => Response.json({ detail: 'Not logged in' }, { status: 401 }), () => Response.json({ ...anna, must_change_password: true })]) {
    const before = signedIn();
    answer = async () => refusal();
    await checkConnection();
    assert.deepEqual([status.get().ended, visitIsOver(), isCurrent(before)], [true, true, false]);
    sent.length = 0;
    await assert.rejects(saveNavigationProgress({}, before), { code: 'visit_over' });
    changeLibrary('two');   // told by another window
    assert.equal(visitIsOver(), true, 'a restored library signs nobody in');
    changeLibrary(null);
    assert.equal(sent.length, 0);

    await remember(anna);   // signed in again on top of the page
    const after = signedIn();
    assert.deepEqual([status.get().ended, isCurrent(after), isCurrent(before), after.person === before.person], [false, true, false, true], 'a visit of its own, on the same page');
    await assert.rejects(saveNavigationProgress({}, before), { code: 'visit_over' }, 'what was delayed before that stays away');
    answer = async () => Response.json({});
    await saveNavigationProgress({}, after);
  }

  // The answer to an older question arrives after the new sign-in.
  signedIn();
  let refuse;
  answer = url => (url === '/api/auth/me' && !refuse ? new Promise(resolve => { refuse = () => resolve(Response.json({}, { status: 401 })); }) : Promise.resolve(Response.json(anna)));
  const asking = checkConnection();
  while (!refuse) await new Promise(setImmediate);
  await remember(anna);
  const newest = signedIn();
  refuse();
  await asking;
  assert.deepEqual([status.get().ended, isCurrent(newest)], [false, true]);
  stop();
});

test('what is the same for everybody belongs to no visit', async () => {
  let release;
  answer = () => new Promise(resolve => { release = () => resolve(Response.json({ title: 'Ours' })); });
  const asked = fetchBranding();
  enter('anna', 'one');
  release();
  assert.equal((await asked).title, 'Ours');
  assert.equal(sent[0].headers['X-Stitch-User'], undefined);
});

test('a refusal of the sign-in or of the library is followed up, an ordinary one is not', async () => {
  let asked = 0;
  onRefusal(() => { asked += 1; });
  enter('anna', 'one');
  for (const [status, code, expected] of [[401, 'different_user', 1], [401, undefined, 2], [409, 'library_restored', 3], [403, 'password_change_required', 4], [403, 'admin_only', 4], [409, 'stale', 4]]) {
    answer = async () => Response.json({ detail: code ? { code } : 'Not logged in' }, { status });
    await assert.rejects(fetchNavigationProgress());
    assert.equal(asked, expected, `${status} ${code}`);
  }
});
