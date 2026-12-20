import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  MOST_PASSES, MOST_TURNS, MOST_WORK, NativeError, check, clauseText, correctionOf, countsOf, countsScope, enter, expand, fitted, inSize, indexOf,
  lengthOf, metaOf, move, nearest, originalOf, readNative, referencesOf, resolve, shownRow, startOf, turn, turnsOf,
} from './nativeNav.ts';

// The documents the server derives from invented patterns (test_reading.py keeps them so).
const examples = new URL('../../../backend/tests/fixtures/native/', import.meta.url);
const read = name => JSON.parse(readFileSync(new URL(`${name}.stitch-native.json`, examples), 'utf8'));
const SHA = 'a'.repeat(64);
const knit = indexOf(SHA, read('knit')), mitt = indexOf(SHA, read('mitt')), coaster = indexOf(SHA, read('coaster-uk'));
const rows = index => index.steps.filter(item => item.type === 'row');
const row = (index, from) => rows(index).find(item => item.from === from);
const refs = index => index.steps.filter(item => item.type === 'ref');
const at = (index, node, more = {}) => ({ v: 1, document: index.sha256, size: 0, node: node.id, range: 0, repeats: [], ...more });

test('as-written work is a navigable sized step, with exact wording and no invented clause counts', () => {
  const index=indexOf(SHA,read('as-written')),work=index.steps.find(item=>item.type==='work'),last=row(index,2);
  assert.ok(work);
  assert.deepEqual(lengthOf(index,work,1),{length:1,known:true});
  assert.equal(move(index,at(index,row(index,1)),1).node,work.id);
  assert.equal(move(index,at(index,work),1).node,last.id);
  assert.match(originalOf(index,work),/20 \(24\) cm/);
  assert.ok(check(index,at(index,work,{size:1,quote:'20 (24) cm'}),'bookmark'));
  assert.equal(check(index,at(index,work,{range:1}),'position'),null);
  const clause=last.clauses.find(item=>item.type==='work');
  assert.equal(clauseText(index,clause),'place the remaining stitches on a holder');
  assert.deepEqual(countsOf(last,1),{stated:8,corrected:null,computed:null});
  assert.equal(expand(index,last,1).pieces.at(-1).unknown,true);
  assert.equal(index.doc.version,2);
  assert.throws(()=>indexOf(SHA,{...read('as-written'),version:1}),{code:'unsupported'});
  const future=structuredClone(read('as-written'));future.review.profile='community-en/13';
  assert.throws(()=>indexOf(SHA,future),{code:'unsupported'});
  const unknown=structuredClone(read('knit'));unknown.sections[0].items.push({id:'new',type:'future-work'});
  assert.throws(()=>indexOf(SHA,unknown),{code:'unsupported'});
  const received=structuredClone(read('as-written'));received.schema='stitch-native-transfer';received.grammar={profile:'community-en/7'};received.decisions=received.review;delete received.review;
  const copy=indexOf(SHA,received);
  assert.equal(copy.steps.find(item=>item.type==='work').text,work.text);
  const cards=structuredClone(read('as-written'));cards.review.profile='source-cards/1';cards.figures=[];
  const card=cards.sections.flatMap(section=>section.items).find(item=>item.type==='work');card.label='Fit the shoulder';
  const arranged=indexOf(SHA,cards);
  assert.equal(arranged.steps.find(item=>item.id===card.id).label,'Fit the shoulder');
  assert.equal(originalOf(arranged,card),originalOf(index,work));assert.deepEqual(lengthOf(arranged,card,1),{length:1,known:true});
});

test('reference notes keep their source wording outside work navigation and bookmarks', () => {
  const raw=read('reference-notes'), index=indexOf(SHA,raw), notes=referencesOf(index);
  assert.equal(notes.length,2);
  assert.deepEqual(index.steps.map(item=>item.type),['setup','row','row']);
  assert.equal(notes[0].title,'Invented Reed Swatch');
  assert.equal(originalOf(index,notes[0].node),'Finished width 80 (90) cm.');
  assert.equal(check(index,at(index,notes[0].node),'bookmark'),null);
  assert.equal(move(index,at(index,row(index,1)),1).node,row(index,2).id);
  assert.equal(countsOf(row(index,2),0).computed,4);
  const old=structuredClone(raw);old.review.profile='community-en/7';
  assert.throws(()=>indexOf(SHA,old),{code:'unsupported'});
});

test('reviewed source headings separate parts without becoming extra working steps', () => {
  const doc=read('section-headings'),index=indexOf(SHA,doc),steps=rows(index);
  assert.deepEqual(steps.map(n=>n.from),[1,1]);
  assert.equal(index.steps.length,3);
  assert.equal(index.sections.get(steps[1].id),'SHOULDER STRIP');
  assert.equal(move(index,at(index,steps[0]),1).node,steps[1].id);
  assert.equal(check(index,at(index,doc.sections.at(-1)),'bookmark'),null);
  assert.equal(countsOf(steps[1],0).computed,4);
  const excluded=doc.sections.flatMap(s=>s.items).filter(n=>n.status==='excluded');
  assert.equal(excluded.length,2);
  for(const notice of excluded)assert.equal(check(index,at(index,notice),'bookmark'),null);
  const copy=structuredClone(doc);copy.schema='stitch-native-transfer';copy.grammar={profile:'community-en/9'};copy.decisions=copy.review;delete copy.review;
  assert.equal(indexOf(SHA,copy).sections.get(steps[1].id),'SHOULDER STRIP');
});

test('two retained schematics stay outside working places and survive the received format', () => {
  const doc=read('reference-figures'),index=indexOf(SHA,doc);
  assert.equal(index.steps.length,2);assert.equal(index.doc.figures.length,2);
  assert.notEqual(index.doc.figures[0].image.sha256,index.doc.figures[1].image.sha256);
  for(const figure of doc.figures)assert.equal(check(index,at(index,figure),'bookmark'),null);
  const copy=structuredClone(doc);copy.schema='stitch-native-transfer';copy.grammar={profile:'community-en/10'};copy.decisions=copy.review;delete copy.review;
  assert.deepEqual(indexOf(SHA,copy).doc.figures,doc.figures);
  const captioned=structuredClone(doc);captioned.figures[0].caption='\u{1f9f6}'.repeat(200);
  assert.equal(indexOf(SHA,captioned).doc.figures[0].caption,captioned.figures[0].caption);
  captioned.figures[0].caption+='!';
  assert.throws(()=>indexOf(SHA,captioned),{code:'unsupported'});
  const old=structuredClone(doc);old.review.profile='community-en/9';
  assert.throws(()=>indexOf(SHA,old),{code:'unsupported'});
});

test('source list roles keep glossary notes outside work and a marked bind-off in its own section', () => {
  const doc=read('source-roles'),index=indexOf(SHA,doc);
  assert.deepEqual(index.steps.map(n=>n.type),['setup','row','work']);
  assert.deepEqual(countsOf(row(index,1),0),{stated:4,corrected:null,computed:4});
  assert.equal(index.sections.get(index.steps.at(-1).id),'Bind Off');
  const notes=doc.sections.flatMap(s=>s.items).filter(n=>n.type==='reference');assert.equal(notes.length,3);
  for(const note of notes)assert.equal(check(index,at(index,note),'bookmark'),null);
  const copy=structuredClone(doc);copy.schema='stitch-native-transfer';copy.grammar={profile:'community-en/11'};copy.decisions=copy.review;delete copy.review;
  assert.deepEqual(indexOf(SHA,copy).steps,index.steps);
});

test('corrected loop instructions say their placement, including sizes and received copies', () => {
  const doc=read('loop-work'),index=indexOf(SHA,doc);
  assert.equal(clauseText(index,row(index,2).clauses[0]),'sc(dc) blo to end');
  assert.deepEqual(row(index,3).clauses.map(c=>clauseText(index,c)),['4 (6) sc(dc) flo','4 (6) sc(dc) blo']);
  assert.deepEqual(countsOf(row(index,2),1),{stated:12,corrected:12,computed:12});
  assert.match(originalOf(index,row(index,2)),/back loops only/);
  assert.equal(expand(index,row(index,4),1).pieces.length,4);
  const received=structuredClone(doc);received.schema='stitch-native-transfer';received.grammar={profile:'community-en/6'};received.decisions=received.review;delete received.review;
  const copy=indexOf(SHA,received);
  assert.equal(clauseText(copy,row(copy,2).clauses[0]),'sc(dc) blo to end');
  assert.equal(clauseText(copy,{...row(copy,2).clauses[0],loop:'both'}),null);
});

test('corrected starting-chain and each-stitch work retains multiplicity in the reader and a received copy',()=>{
  const doc=read('foundations'),index=indexOf(SHA,doc),steps=rows(index);
  assert.equal(clauseText(index,steps[0].clauses[0]),'6 (8) sc in 2nd ch from hook');
  assert.equal(clauseText(index,steps[1].clauses[0]),'2 sc in each st');
  assert.equal(countsOf(steps[0],1).computed,8);
  assert.equal(countsOf(steps[1],1).computed,16);
  assert.equal(move(index,at(index,steps[0]),1).node,steps[1].id);
  const copy=structuredClone(doc);copy.schema='stitch-native-transfer';copy.grammar={profile:'community-en/12'};copy.decisions=copy.review;delete copy.review;
  const received=indexOf(SHA,copy);
  assert.equal(clauseText(received,rows(received)[0].clauses[0]),'6 (8) sc in 2nd ch from hook');
  assert.equal(clauseText(received,rows(received)[1].clauses[0]),'2 sc in each st');
});

test('each-space groups keep ordered working destinations and an unknown repeat count', () => {
  const index=indexOf(SHA,read('each-space')),first=row(index,1),group=first.clauses[0];
  assert.deepEqual(turnsOf(group,0),{turns:MOST_TURNS,known:false});
  assert.deepEqual(group.body.map(c=>clauseText(index,c)),['2 dc(tr) in next ch-2 space','ch 2','3 dc(tr) in same ch-2 space']);
  assert.equal(originalOf(index,group),'[2 dc(tr), ch 2, 3 dc(tr)] in each 2chsp around');
  assert.equal(expand(index,first,0).pieces.length,1,'an unknown number of spaces is never expanded into invented work');
  assert.equal(expand(index,first,0).pieces[0].unknown,true);
  assert.ok(check(index,at(index,first,{repeats:[{node:group.id,turn:MOST_TURNS-1}]}),'position'));
  assert.equal(check(index,at(index,first,{repeats:[{node:group.id,turn:MOST_TURNS}]}),'position'),null);
  const received=structuredClone(index.doc);received.schema='stitch-native-transfer';received.grammar={profile:'community-en/4'};received.decisions=received.review;delete received.review;
  const copy=indexOf(SHA,received);
  assert.equal(clauseText(copy,row(copy,1).clauses[0].body[0]),'2 dc(tr) in next ch-2 space');
});

test('a document that is not stitch-native/1 is refused, as are bytes that are not the approved ones', async () => {
  assert.throws(() => indexOf(SHA, { ...read('knit'), version: 2 }), NativeError);
  assert.throws(() => indexOf('short', read('knit')), NativeError);
  const bytes = new TextEncoder().encode(JSON.stringify(read('knit'))).buffer;
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('');
  assert.equal((await readNative(bytes, digest, bytes.byteLength)).steps.length, knit.steps.length);
  await assert.rejects(readNative(bytes, SHA, bytes.byteLength), { code: 'damaged' });
  await assert.rejects(readNative(bytes, digest, bytes.byteLength + 1), { code: 'damaged' });
});

test('steps are set-up, rows, references and prose, in order; all sizes stay', () => {
  assert.deepEqual(knit.sizes, ['XS', 'S', 'M', 'L', 'XL', '2XL']);
  assert.deepEqual(knit.steps.map(item => item.type), ['setup', 'row', 'row', 'ref', 'row', 'row', 'ref', 'prose']);
  assert.deepEqual(metaOf(knit).map(item => item.field), ['terminology', 'yarn', 'needles', 'gauge']);
  assert.equal(originalOf(knit, row(knit, 7)), 'Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 100, 109) sts).');
  assert.deepEqual(countsOf(row(knit, 7), 4), { stated: 100, corrected: null, computed: 101 });
  assert.deepEqual(countsOf(row(knit, 8), 0), { stated: null, corrected: null, computed: 69 });
});

test('next and previous go through ranges and references without writing them out', () => {
  let place = startOf(knit, 2);
  const seen = [];
  for (let guard = 0; place && guard < 50; guard++) {
    const item = knit.steps[knit.at.get(place.node)];
    seen.push(`${item.type}:${item.from ?? '-'}+${place.range}`);
    place = move(knit, place, 1);
  }
  // Rows 3-6 are four rows; 'rep rows 7-8 1 more times' is two more.
  assert.deepEqual(seen, ['setup:-+0', 'row:1+0', 'row:2+0', 'ref:3+0', 'ref:3+1', 'ref:3+2', 'ref:3+3', 'row:7+0', 'row:8+0', 'ref:-+0', 'ref:-+1', 'prose:-+0']);
  const [labelled, more] = refs(knit);
  assert.equal(shownRow(knit, labelled, 1).from, 2);
  assert.equal(shownRow(knit, more, 1).from, 8);
  assert.equal(move(knit, at(knit, labelled), -1).node, row(knit, 2).id);
  assert.equal(move(knit, at(knit, row(knit, 7)), -1).range, 3, 'back into the last row of rows 3-6');
  assert.equal(move(knit, startOf(knit, 0), -1), null);
  assert.equal(resolve(knit, knit.at.get(more.id), 'row', 5).from, 1, 'row 5 is row 1 worked again');
});

test('sizes change lengths and turns; a place that is not there in another size is said so, not moved', () => {
  const more = refs(mitt)[1], cuff = row(mitt, 2);
  assert.deepEqual([lengthOf(more, 0), lengthOf(more, 1)], [{ length: 4, known: true }, { length: 6, known: true }]);
  const late = at(mitt, more, { size: 1, range: 5, view: 'native' });
  assert.ok(check(mitt, late, 'position'));
  const smaller = inSize(mitt, late, 0);
  assert.equal(smaller.fits, false);
  assert.deepEqual(fitted(mitt, late, 0, 'last'), { ...late, size: 0, range: 3, repeats: [] });
  assert.deepEqual(fitted(mitt, late, 0, 'start'), { ...late, size: 0, range: 0, repeats: [] });
  const [group] = cuff.clauses.filter(clause => clause.type === 'repeat');
  assert.deepEqual([turnsOf(group, 0), turnsOf(group, 1)], [{ turns: 2, known: true }, { turns: 3, known: true }]);
  const third = check(mitt, at(mitt, cuff, { size: 1, repeats: [{ node: group.id, turn: 2 }] }), 'position');
  assert.ok(third);
  assert.equal(inSize(mitt, third, 0).fits, false);
  const unknown = { ...more, times: { per_size: [2, null] } };
  assert.deepEqual(lengthOf(unknown, 1), { length: 2 * MOST_PASSES, known: false });
});

test('repeat turns are reading progress, bounded where the size does not say', () => {
  const seventh = row(knit, 7), first = row(knit, 1);
  const [group] = seventh.clauses.filter(clause => clause.type === 'repeat');
  let place = enter(knit, at(knit, seventh, { size: 3, view: 'native' }), 0, group.id);
  assert.deepEqual(place.repeats, [{ node: group.id, turn: 0 }]);
  place = turn(knit, turn(knit, place, 0, 1), 0, 1);
  assert.equal(place.repeats[0].turn, 2);
  assert.equal(turn(knit, place, 0, 1), null, '3 times: no fourth');
  const [toEnd] = first.clauses.filter(clause => clause.type === 'repeat');
  assert.deepEqual(turnsOf(toEnd, 0), { turns: MOST_TURNS, known: false });
  assert.ok(check(knit, at(knit, first, { repeats: [{ node: toEnd.id, turn: MOST_TURNS - 1 }] }), 'position'));
  assert.equal(check(knit, at(knit, first, { repeats: [{ node: toEnd.id, turn: MOST_TURNS }] }), 'position'), null);
  assert.equal(check(knit, at(knit, first, { repeats: [{ node: group.id, turn: 0 }] }), 'position'), null, 'not a repeat of this row');
});

test('a place is checked against its own document only', () => {
  const seventh = row(knit, 7);
  assert.equal(check(knit, at(knit, seventh, { document: 'b'.repeat(64) }), 'position'), null);
  assert.equal(check(knit, at(knit, seventh, { size: 6 }), 'position'), null);
  assert.equal(check(knit, at(knit, seventh, { extra: 1 }), 'position'), null);
  assert.equal(check(knit, { ...at(knit, seventh), node: metaOf(knit)[0].id }, 'position'), null, 'materials are not a step');
  assert.equal(check(null, at(knit, seventh), 'position'), null);
  assert.deepEqual(check(knit, at(knit, seventh, { quote: '[k2tog, k2] 3 times' }), 'cue').quote, '[k2tog, k2] 3 times');
  assert.equal(check(knit, at(knit, seventh, { quote: 'sew the seams' }), 'bookmark'), null);
});

test('worked out for one size: repeats written out up to a limit, unknown ones labelled, not made up', () => {
  const seventh = row(knit, 7);
  const out = expand(knit, seventh, 0);
  assert.deepEqual(out.pieces.map(piece => piece.text), ['k1', 'k2tog', 'k2', 'k2tog', 'k2', 'k2tog', 'k2', 'k to end']);
  assert.equal(out.more, false);
  const toEnd = expand(knit, row(knit, 1), 0);
  assert.deepEqual(toEnd.pieces, [{ text: '*k2, p2; rep from * to end', unknown: true }]);
  const short = expand(knit, seventh, 0, 3);
  assert.equal(short.pieces.length, 3);
  assert.equal(short.more, true);
});

test('UK terms are shown as the author wrote them, never as US names', () => {
  const first = rows(coaster)[0];
  assert.equal(coaster.doc.settings.terminology, 'uk');
  assert.ok(first.clauses.some(clause => clause.name === 'dc' && clause.stitch === 'sc'));
  const shown = first.clauses.map(clause => clauseText(coaster, clause)).join(' ');
  assert.match(shown, /\bdc\b/);
  assert.doesNotMatch(shown, /\bsc\b/);
});

test('a clause read from a correction has no place in the source, and is said again from what was read', () => {
  const doc = read('knit');
  const seventh = doc.sections.flatMap(s => s.items).find(item => item.type === 'row' && item.from === 7);
  const strip = node => { node.source = []; for (const child of [...(node.clauses ?? []), ...(node.body ?? [])]) strip(child); };
  seventh.clauses.forEach(strip);
  const index = indexOf(SHA, doc), row = index.steps.find(item => item.id === seventh.id);
  assert.deepEqual(row.clauses.map(clause => clauseText(index, clause)), ['k1', '[k2tog, k2] 3 times', 'k to end']);
  assert.deepEqual(expand(index, row, 0).pieces.map(piece => piece.text), ['k1', 'k2tog', 'k2', 'k2tog', 'k2', 'k2tog', 'k2', 'k to end']);
});

test('a correction keeps its original beside it', () => {
  const doc = read('knit');
  const seventh = doc.sections.flatMap(s => s.items).find(item => item.type === 'row' && item.from === 7);
  seventh.correction = 'c1';
  doc.review.corrections = [{ id: 'c1', target: 'x', target_sha256: 'y', text: 'Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 101, 109) sts).', reason: 'XL by arithmetic' }];
  const index = indexOf(SHA, doc);
  assert.equal(correctionOf(index, seventh).reason, 'XL by arithmetic');
  assert.match(originalOf(index, seventh), /100, 109/);
});

test('a written pattern passed on reads the same, with the sender\'s explanation and never a reason of the owner', () => {
  const { review, ...doc } = read('knit');
  const seventh = doc.sections.flatMap(s => s.items).find(item => item.type === 'row' && item.from === 7);
  seventh.correction = 'c1';
  const sent = { ...doc, schema: 'stitch-native-transfer', decisions: { settings: review.settings, corrections: [
    { id: 'c1', target: 'x', target_sha256: 'y', text: 'Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 101, 109) sts).', explanation: 'The XL count was off.' }] } };
  const index = indexOf(SHA, sent);
  assert.equal(index.received, true);
  assert.equal(knit.received, false);
  assert.deepEqual(index.steps.map(item => item.id), knit.steps.map(item => item.id));
  assert.deepEqual(correctionOf(index, seventh), { text: sent.decisions.corrections[0].text, reason: '', explanation: 'The XL count was off.' });
  assert.throws(() => indexOf(SHA, { ...sent, schema: 'stitch-native-transfer-2' }), NativeError);
});

// ── Steps and repeats that a size works no times (zero.stitch-native.json) ──

const zero = indexOf(SHA, read('zero'));
const node = (index, id) => index.steps[index.at.get(id)];
const repeatsOf = clauses => clauses.flatMap(clause => (clause.type === 'repeat' ? [clause, ...repeatsOf(clause.body)] : []));

test('zero times is known: the same lengths, turns and places as the server (zero-places.json)', () => {
  const cases = JSON.parse(readFileSync(new URL('zero-places.json', examples), 'utf8'));
  for (const [id, size, length, known] of cases.lengths) assert.deepEqual(lengthOf(node(zero, id), size), { length, known }, `${id} ${size}`);
  const repeats = new Map(zero.steps.flatMap(item => repeatsOf(item.clauses ?? [])).map(clause => [clause.id, clause]));
  for (const [id, size, turns, known] of cases.turns) assert.deepEqual(turnsOf(repeats.get(id), size), { turns, known }, `${id} ${size}`);
  for (const [id, size, range, path, valid] of cases.places) {
    assert.equal(Boolean(check(zero, { v: 1, document: SHA, size, node: id, range, repeats: path }, 'position')), valid, `${id} ${size} ${range} ${JSON.stringify(path)}`);
  }
  assert.deepEqual(lengthOf({ ...node(zero, 'ref:p1r6:34'), times: null }, 0), { length: MOST_PASSES, known: false }, 'not given is unknown');
});

test('moving, starting, changing size and the outline skip a step that the size does not work, and never invent rows', () => {
  const walk = size => {
    const seen = [];
    for (let place = startOf(zero, size); place; place = move(zero, place, 1)) seen.push(`${place.node}+${place.range}`);
    return seen;
  };
  assert.deepEqual(walk(0), ['setup:p1r6:0+0', 'row:p1r6:19+0', 'row:p1r6:58+0', 'row:p1r6:104+0', 'row:p1r6:147+0', 'row:p1r6:202+0']);
  assert.deepEqual(walk(1), ['setup:p1r6:0+0', 'row:p1r6:19+0', 'row:p1r6:58+0', ...[0, 1, 2, 3].map(n => `ref:p1r6:73+${n}`),
    'row:p1r6:104+0', 'row:p1r6:147+0', 'row:p1r6:202+0']);
  const back = size => {
    const seen = [];
    let place = { v: 1, document: SHA, size, node: 'row:p1r6:202', range: 0, repeats: [], view: 'native' };
    for (; place; place = move(zero, place, -1)) seen.push(`${place.node}+${place.range}`);
    return seen;
  };
  assert.deepEqual(back(0), walk(0).toReversed());
  assert.deepEqual(back(1), walk(1).toReversed());
  for (const size of [0, 1]) for (const step of walk(size)) assert.ok(check(zero, { v: 1, document: SHA, size, node: step.split('+')[0], range: Number(step.split('+')[1]), repeats: [] }, 'position'), step);
  assert.equal(nearest(zero, zero.at.get('ref:p1r6:73'), 0, 1), zero.at.get('row:p1r6:104'));

  // In M, on the second pass of 'rep rows 1-2 0 (2) more times'; S does not work it at all.
  const late = { v: 1, document: SHA, size: 1, node: 'ref:p1r6:73', range: 3, repeats: [], view: 'native' };
  assert.equal(inSize(zero, late, 0).fits, false);
  assert.deepEqual(fitted(zero, late, 0, 'last'), { ...late, size: 0, node: 'row:p1r6:58', range: 0 }, 'the last row there is, before it');
  assert.deepEqual(fitted(zero, late, 0, 'start'), { ...late, size: 0, node: 'row:p1r6:104', range: 0 }, 'the start of what comes next');
  for (const choice of ['last', 'start']) assert.ok(check(zero, fitted(zero, late, 0, choice), 'position'));
});

test('a repeat worked no times cannot be entered, and one inside a long repeat is never gone through', () => {
  const third = node(zero, 'row:p1r6:104'), [pair] = third.clauses.filter(clause => clause.type === 'repeat');
  const here = { v: 1, document: SHA, size: 0, node: third.id, range: 0, repeats: [], view: 'native' };
  assert.equal(enter(zero, here, 0, pair.id), null);
  assert.deepEqual(enter(zero, { ...here, size: 1 }, 0, pair.id).repeats, [{ node: pair.id, turn: 0 }]);
  assert.deepEqual(expand(zero, third, 0).pieces.map(piece => piece.text), ['k1', 'k to end']);
  assert.deepEqual(expand(zero, third, 1).pieces.map(piece => piece.text), ['k1', 'k1', 'p1', 'k1', 'p1', 'k to end']);

  // '[[[k1] 0 times] 100 times] 100 times, k to end': no 10,000 passes through repeats that make nothing.
  const fourth = structuredClone(node(zero, 'row:p1r6:147'));
  let reads = 0;
  const watch = clauses => {
    for (const clause of clauses) {
      if (clause.type !== 'repeat') continue;
      const body = clause.body;
      watch(body);
      Object.defineProperty(clause, 'body', { get() { reads += 1; return body; } });
    }
  };
  watch(fourth.clauses);
  const out = expand(zero, fourth, 0);
  assert.deepEqual([out.pieces.map(piece => piece.text), out.more, out.stopped], [['k to end'], false, null]);
  assert.ok(reads <= 4, `bodies read ${reads} times`);
});

test('working out a row has a budget of clause visits as well as of pieces', () => {
  // A repeat 100 times of thirty repeats that make nothing and one stitch: bounded by visits, not only by what is shown.
  const nothing = { type: 'repeat', id: 'repeat:p1r9:1', mode: 'times', count: { n: 0 }, last: null, body: [{ type: 'op', id: 'op:p1r9:2', name: 'k', stitch: 'k', n: { n: 1 }, source: [] }], source: [] };
  const body = [...Array.from({ length: 30 }, (_, k) => ({ ...nothing, id: `repeat:p1r9:${10 + k}` })), { type: 'op', id: 'op:p1r9:3', name: 'k', stitch: 'k', n: { n: 1 }, source: [] }];
  const row = { type: 'row', id: 'row:p1r9:0', unit: 'row', from: 9, to: 9, clauses: [{ type: 'repeat', id: 'repeat:p1r9:4', mode: 'times', count: { n: 100 }, last: null, body, source: [] }] };
  let visits = 0;
  for (const clause of body) Object.defineProperty(clause, 'type', { get() { visits += 1; return clause.id.startsWith('op') ? 'op' : 'repeat'; } });
  const out = expand(zero, row, 0);
  assert.equal(out.stopped, 'work');
  assert.equal(out.more, true);
  assert.ok(out.pieces.length > 0 && out.pieces.length < 100, `${out.pieces.length} pieces`);
  assert.ok(visits < 4 * MOST_WORK, `${visits} reads of clause kinds`);
  assert.equal(expand(zero, row, 0, 5).stopped, 'pieces');
});

// ── Corrected clauses (corrected*.stitch-native.json, corrected-clauses.json) ──

const said = JSON.parse(readFileSync(new URL('corrected-clauses.json', examples), 'utf8'));
const corrected = Object.fromEntries(Object.keys(said).map(name => [name, indexOf(SHA, read(name))]));

test('every corrected clause is said again in full, in the pattern own names; test_reading.py reads the words back', () => {
  for (const [name, words] of Object.entries(said)) {
    const index = corrected[name];
    for (const item of index.steps.filter(step => step.correction)) {
      for (const clause of item.clauses) assert.equal(clauseText(index, clause, item.unit), words[clause.id], `${name} ${clause.id}`);
    }
  }
  const knitted = Object.values(said.corrected), us = Object.values(said['corrected-us']), uk = Object.values(said['corrected-uk']);
  for (const words of ['k to last 2 sts', '[k1, p1] to end', '[k2tog, yo] 8 (10) times', '[p2, k2] 3 (4) more times', '[p1, sl1] to last 4 sts', 'k2tog 2 times', 'purl to end']) assert.ok(knitted.includes(words), words);
  for (const words of ['sc in 3rd ch from hook and in each ch across', 'ch 1 (does not count as a st)', 'ch 2 (counts as a st)', 'ch 2', 'turn', 'sk 1']) assert.ok(us.includes(words), words);
  assert.ok(uk.includes('8 dc in ring'));
  assert.ok(!uk.some(words => words && /\b(sc|hdc)\b/.test(words)), 'UK names stay UK names');
});

test('where a crochet stitch goes is said only when it was kept: next and same stitch are never guessed', () => {
  // The same pattern corrected with 'in next st' and with 'in same st', in a row of several clauses and in a repeat.
  const next = corrected['placement-next'], same = corrected['placement-same'];
  const shown = index => index.steps.filter(step => step.correction).map(row => ({
    words: row.clauses.map(clause => clauseText(index, clause, row.unit)),
    pieces: expand(index, row, 0).pieces.map(piece => piece.text),
    correction: correctionOf(index, row).text,
  }));
  const [a, b] = [shown(next), shown(same)];
  assert.deepEqual(a.map(row => row.words), b.map(row => row.words), 'what is read is the same, so what is said is the same');
  assert.deepEqual(a.map(row => row.words), [['ch 1 (does not count as a st)', 'turn', null, null], ['ch 1 (does not count as a st)', 'turn', null, null]]);
  assert.deepEqual(b.map(row => row.correction), ['Row 2: ch 1, turn, 3 sc in same st, sc in next 2 sts (5 sts).',
    'Row 3: ch 1, turn, [sc in next st, 2 sc in same st] 2 times, sc in next st (7 sts).'], 'the corrected words are shown as they were approved');
  for (const row of [...a, ...b]) {
    assert.ok(row.pieces.every(text => text === null || !/\b(next|same)\b/.test(text)), JSON.stringify(row.pieces));
    assert.ok(row.pieces.includes(null), 'worked out, too, it defers to the corrected words');
  }
  for (const words of Object.values(said)) assert.ok(Object.values(words).every(text => text === null || !/\b(next|same|each)\b/.test(text) || /ch from hook/.test(text)));
  // Ring, foundation chain, turning chains, skips and every knitting shape are still said.
  const us = corrected['corrected-us'], first = us.steps.find(item => item.type === 'row' && item.from === 1);
  assert.equal(clauseText(us, first.clauses[0], first.unit), 'sc in 3rd ch from hook and in each ch across');
  const sc = { type: 'op', id: 'row:p1r3:16~9', name: 'sc', stitch: 'sc', source: [] };
  for (const more of [{ n: { n: 3 }, into: { n: 1 } }, { n: 'to_end' }, { n: { n: 2 } }, { n: { n: 1 } }, { n: { n: 3 }, ring: true, into: { n: 2 } }]) {
    assert.equal(clauseText(us, { ...sc, ...more }), null, JSON.stringify(more));
  }
  assert.equal(clauseText(us, { ...sc, n: { n: 6 }, ring: true }), '6 sc in ring');
});

test('a corrected row works out for each size, and a reference to it shows its corrected clauses', () => {
  const index = corrected.corrected, fifth = index.steps.find(item => item.type === 'row' && item.from === 5);
  assert.deepEqual(expand(index, fifth, 0).pieces.length, 2 + 16);
  assert.deepEqual(expand(index, fifth, 1).pieces.length, 2 + 20);
  const [again] = refs(index);
  const first = shownRow(index, again, 0);
  assert.equal(first.correction, 'c1');
  assert.deepEqual(first.clauses.map(clause => clauseText(index, clause, first.unit)), ['k to last 2 sts', 'p2']);
  assert.equal(correctionOf(index, first).text, 'Row 1: k to last 2 sts, p2.');
});

test('a clause in a shape this version cannot say is null, never shortened and never an error', () => {
  const index = corrected.corrected, op = { type: 'op', id: 'row:p1r6:21~9', name: 'k', stitch: 'k', source: [] };
  for (const n of [{ to_last: { per_size: 'x' } }, { per_size: [] }, { n: -1 }, { n: 1.5 }, { later: 1 }, null, 'sometimes']) assert.equal(clauseText(index, { ...op, n }), null, JSON.stringify(n));
  assert.equal(clauseText(index, { ...op, n: { per_size: [3, null] } }), 'k3 (-)');
  assert.equal(clauseText(index, { type: 'repeat', id: 'x', mode: 'sometimes', count: null, last: null, body: [{ ...op, n: { n: 1 } }], source: [] }), null);
  assert.equal(clauseText(index, { type: 'repeat', id: 'x', mode: 'times', count: { n: 2 }, last: null, body: [{ ...op, n: { later: 1 } }], source: [] }), null);
  const us = corrected['corrected-us'], sc = { type: 'op', id: 'row:p1r3:16~9', name: 'sc', stitch: 'sc', n: { n: 1 }, source: [] };
  assert.equal(clauseText(us, { ...sc, skip: 7 }), null);
  assert.equal(clauseText(us, { ...sc, into: { n: 2 }, n: { n: 3 } }), null, 'into one stitch only');
  assert.equal(expand(corrected.corrected, { type: 'row', id: 'row:p1r6:21', unit: 'row', clauses: [{ ...op, n: null }] }, 0).pieces[0].text, null);
});

test('counts stored after a range or a reference are said to be for the whole block, except on its last row', () => {
  const index = corrected.corrected, range = index.steps.find(item => item.type === 'row' && item.from === 9);
  assert.deepEqual([range.from, range.to, countsOf(range, 0).computed], [9, 11, 21]);
  assert.deepEqual([0, 1, 2].map(n => countsScope(range, n, 0)), ['block', 'block', 'row']);
  const [labelled, more] = refs(index);
  assert.deepEqual([0, 1].map(n => countsScope(labelled, n, 0)), ['block', 'row']);
  assert.deepEqual([0, 1].map(n => countsScope(more, n, 0)), ['block', 'row']);
  assert.equal(countsScope(index.steps.find(item => item.type === 'row' && item.from === 8), 0, 0), 'row');
  assert.equal(countsScope({ ...more, times: null }, 2 * MOST_PASSES - 1, 0), 'block', 'an unknown length has no known last row');
});

test('corrected crochet spaces retain next, same, each and chain length using the server contract vectors', () => {
  const cases = JSON.parse(readFileSync(new URL('space-clauses.json', examples), 'utf8'));
  const index = indexOf(SHA, read('coaster-uk'));
  for (const { op, said } of cases) {
    const clause = { ...op, id: 'space-op', source: [] };
    assert.equal(clauseText(index, clause), said);
    assert.equal(clauseText(index, { ...clause, target: { ...op.target, where: 'somewhere' } }), null);
  }
  const op = { ...cases[0].op, id: 'space-op', source: [] };
  assert.equal(clauseText(index, { ...op, target: { ...op.target, chains: true } }), null);
  assert.equal(clauseText(index, { ...op, target: { ...op.target, where: 'same' }, n: { n: 3 } }), null);
});

test('corrected round joins retain a named beginning chain and never invent an unstated destination', () => {
  const cases = JSON.parse(readFileSync(new URL('join-clauses.json', examples), 'utf8'));
  for (const { op, said } of cases) {
    const clause = { ...op, id: 'join-op', source: [] };
    assert.equal(clauseText(coaster, clause), said);
    assert.equal(clauseText(coaster, { ...clause, target: { ...op.target, where: 'first_stitch' } }), null);
    assert.equal(clauseText(coaster, { ...clause, target: { ...op.target, chains: true } }), null);
    assert.equal(clauseText(coaster, { ...clause, into: { n: 1 } }), null);
  }
});
