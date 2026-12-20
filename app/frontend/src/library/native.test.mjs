import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { countFor, fresh, marked, nodes, outline, rebase, sha256, spansOf, statementOf, withEntry, withoutEntry } from './nativeReview.ts';
import { sliceCodePoints } from './sourceText.ts';
import { acceptsConversion } from './conversionState.ts';
import { withSourceReadings } from './sourceReadings.ts';
import { appliedNativeFields, putNativeFields } from './nativeFields.ts';
import { makeSourceCard, splitSourceCard, joinSourceCards, CardError } from './nativeCards.ts';

const examples = new URL('../../../backend/tests/fixtures/native/', import.meta.url);
const read = name => JSON.parse(readFileSync(new URL(name, examples), 'utf8'));
const rounds = read('rounds.stitch-native.json');

function cardDocument(){
  const doc=structuredClone(rounds),text='👋 Fold the two pieces.\nJoin the side edges.';
  doc.review={profile:'source-cards/1',settings:{craft:'knitting',language:'en',terminology:'unknown'},corrections:[],classifications:[],pages:[],figures:[]};
  doc.source.regions=[{id:'p1r1',page:1,kind:'body',text,length:Array.from(text).length,sha256:''}];
  doc.sections=[{id:'section:0',title:null,source:[],items:[{id:'prose:p1r1:0',type:'prose',text,status:'unresolved',class:null,source:[[0,Array.from(text).length]]}]}];
  return doc;
}

test('source cards split and join original Unicode words without silently discarding edits',async()=>{
  const doc=cardDocument();doc.review.profile='community-en/12';let made=await makeSourceCard(doc,doc.review,'prose:p1r1:0','Please check these steps.');
  assert.equal(made.review.profile,'source-cards/1');assert.equal(doc.review.profile,'community-en/12');
  const original=structuredClone(doc.source),cut=Array.from(doc.source.regions[0].text.split('Join')[0]).length;
  assert.equal(made.review.classifications[0].as,'work');assert.equal(made.review.classifications[0].target_sha256,await sha256(doc.source.regions[0].text));
  made=await splitSourceCard(doc,made.review,made.node,cut);
  assert.equal(made.review.classifications.length,2);
  const [first,second]=made.review.classifications;
  assert.equal(first.span[1],cut-1);assert.equal(second.span[0],cut);assert.equal(second.as,'work');
  assert.equal(second.target,`prose:p1r1:${cut}`);
  assert.equal(second.target_sha256,await sha256('Join the side edges.'));
  const edited={...made.review,corrections:[{id:'mine',target:'p1r1:0',target_sha256:first.target_sha256,text:'My checked seam.',reason:'My note'}]};
  await assert.rejects(()=>joinSourceCards(doc,edited,first.target),error=>error instanceof CardError&&error.code==='original');
  const joined=await joinSourceCards(doc,made.review,first.target);
  assert.equal(joined.review.classifications.length,1);assert.equal(joined.review.classifications[0].target_sha256,await sha256(doc.source.regions[0].text));
  await assert.rejects(()=>splitSourceCard(doc,joined.review,joined.node,4),error=>error instanceof CardError&&error.code==='boundary');
  assert.deepEqual(doc.source,original);
});

test('boundary edits do not rebase over a newer review or resurrect removed cards',async()=>{
  const doc=cardDocument(),base=(await makeSourceCard(doc,doc.review,'prose:p1r1:0','Check the seam.')).review;
  const split=(await splitSourceCard(doc,base,'prose:p1r1:0',Array.from(doc.source.regions[0].text.split('Join')[0]).length)).review;
  assert.deepEqual(rebase(base,base,split).review,split);
  const newer=structuredClone(base);newer.classifications[0].note='Another window checked this whole seam.';
  const result=rebase(newer,base,split);
  assert.deepEqual(result.review,newer);assert(result.dropped>0);
});

test('unfinished edits survive switching steps and applying one field keeps other and newer typing',()=>{
  const base={text:'Original row',reason:'',note:'',leaveOut:'',decision:'',label:''};
  const first={...base,text:'My row',reason:'Checked the source',note:'Keep this note too'};
  let drafts=putNativeFields({},'first',first,base);
  const second={...base,text:'Another row',label:'My other step'};drafts=putNativeFields(drafts,'second',second,base);
  assert.equal(drafts.first.text,'My row');assert.equal(drafts.second.text,'Another row');
  const appliedBase={...base,text:first.text,reason:first.reason};
  drafts=appliedNativeFields(drafts,'first',first,appliedBase,['text','reason']);
  assert.equal(drafts.first.note,'Keep this note too');assert.equal(drafts.second.text,'Another row');assert.equal(drafts.second.label,'My other step');
  const old=drafts.first,newer={...old,note:'A newer note'};drafts=putNativeFields(drafts,'first',newer,appliedBase);
  drafts=appliedNativeFields(drafts,'first',old,appliedBase,['note','leaveOut']);
  assert.equal(drafts.first.note,'A newer note');
  drafts=appliedNativeFields(drafts,'first',newer,appliedBase,['note','leaveOut']);
  assert.equal(drafts.first,undefined);assert.deepEqual(drafts.second,second);
  drafts=putNativeFields(drafts,'second',base,base);assert.deepEqual(drafts,{});
});

test('a chosen source reading saves its work bindings and preserves other review decisions',()=>{
  const base={settings:{craft:'crochet',language:'en',terminology:'us'},corrections:[{id:'mine',target:'r1:0',text:'my words'}],
    classifications:[{id:'my-note',target:'prose:r2:0',target_sha256:'a',as:'reference',reason:null,note:'Keep this explanation.'}],pages:[]};
  const chosen={correction:{id:'source',target:'r3:0',text:'4 sc, continue below, 2 sc'},
    classifications:[{id:'source-work',target:'row:r3:0~1',target_sha256:'b',as:'work',reason:null,note:'Unchecked counts.'}]};
  const before=JSON.stringify(base);const after=withSourceReadings(base,[chosen]);
  assert.equal(JSON.stringify(base),before);assert.deepEqual(after.corrections,[base.corrections[0],chosen.correction]);
  assert.deepEqual(after.classifications,[base.classifications[0],chosen.classifications[0]]);
  const checked={...base,classifications:[...base.classifications,{...chosen.classifications[0],id:'my-work',note:'My checked note.'}]};
  assert.equal(withSourceReadings(checked,[chosen]).classifications.at(-1).note,'My checked note.');
  assert.throws(()=>withSourceReadings({...base,classifications:[{...chosen.classifications[0],as:'excluded'}]},[chosen]));
});

test('a delayed import reply cannot replace a newer approval or a later conversion', () => {
  const approved = { id: 'a', version: 5, created_at: '2026-12-18T12:00:00+00:00' };
  assert.equal(acceptsConversion(approved, { ...approved, version: 4 }), false);
  assert.equal(acceptsConversion(approved, { ...approved, version: 5 }), true);
  assert.equal(acceptsConversion(approved, { ...approved, version: 6 }), true);
  const later = { id: 'b', version: 1, created_at: '2026-12-18T12:01:00+00:00' };
  assert.equal(acceptsConversion(approved, later), true);
  assert.equal(acceptsConversion(later, approved), false);
});

test('spans count code points like the server', () => {
  for (const item of read('offsets.json')) {
    assert.equal(Array.from(item.text).slice(item.start, item.end).join(''), item.expected);
    assert.equal(sliceCodePoints(item.text, item.start, item.end), item.expected);
  }
  assert.deepEqual(marked('a🧶b c', [[1, 3]]), [{ text: 'a', marked: false }, { text: '🧶b', marked: true }, { text: ' c', marked: false }]);
});

test('hashes of region text match the server', async () => {
  for (const region of rounds.source.regions) assert.equal(await sha256(region.text), region.sha256, region.id);
});

test('the statement of each top-level node starts at its id and holds all its spans', () => {
  assert.equal(statementOf(rounds, 'row:p1r3:22').text, 'Rnd 1: 6 sc in magic ring (6 sts).');
  assert.equal(statementOf(rounds, 'row:p1r3:22').target, 'p1r3:22');
  for (const { node } of outline(rounds)) {
    const found = statementOf(rounds, node.id);
    assert.ok(found, node.id);
    for (const [region, spans] of spansOf(node)) {
      assert.equal(region, found.region.id);
      for (const [a, b] of spans) assert.ok(a >= found.start && b <= found.end, `${node.id} ${a}-${b}`);
    }
  }
  assert.equal(statementOf(rounds, 'section:0'), null);
});

test('nested nodes are found with the top-level node they belong to', () => {
  const index = nodes(rounds);
  assert.equal(index.get('op:p1r3:104').top.id, 'row:p1r3:96');
  assert.equal(countFor({ n: 6 }, 3), 6);
  assert.equal(countFor({ per_size: [1, null] }, 1), null);
  assert.equal(countFor(null, 0), null);
});

test('figure review keeps a distinct added diagram when another window changes the same crop', () => {
  const figure={id:'diagram-a',page:1,crop:[0,0,1,1],caption:'First drawing',file_sha256:'a'.repeat(64),note:'Checked'};
  const base={profile:'community-en/10',settings:rounds.review.settings,corrections:[],classifications:[],pages:[],figures:[figure]};
  const mine=withEntry(withEntry(base,{kind:'figures',entry:{...figure,caption:'My caption'}}),{kind:'figures',entry:{...figure,id:'diagram-b',caption:'Second drawing'}});
  const theirs=withEntry(base,{kind:'figures',entry:{...figure,crop:[.1,.1,.9,.9]}});
  const {review,dropped}=rebase(theirs,base,mine);
  assert.equal(dropped,1);
  assert.deepEqual(review.figures,[theirs.figures[0],mine.figures[1]]);
  assert.equal(withoutEntry(review,'figures','diagram-b').figures.length,1);
  assert.notEqual(fresh(review,'diagram-b'),'diagram-b');
  assert.deepEqual(base.figures,[figure]);
});

test('decisions replace earlier ones about the same thing, and survive a conflict where nobody else decided', () => {
  const base = { settings: rounds.review.settings, corrections: [], classifications: [], pages: [] };
  const mine = withEntry(withEntry(base, { kind: 'pages', entry: { id: 'e1', page: 1, decision: 'order_reviewed', note: 'a' } }),
    { kind: 'classifications', entry: { id: 'e2', target: 'prose:p1r2:0', target_sha256: '0'.repeat(64), as: 'prose', reason: null, note: 'kept' } });
  assert.equal(withEntry(mine, { kind: 'pages', entry: { id: 'e3', page: 1, decision: 'order_reviewed', note: 'b' } }).pages.length, 1);
  assert.equal(withoutEntry(mine, 'pages', 'e1').pages.length, 0);
  const theirs = withEntry(base, { kind: 'classifications', entry: { id: 'e1', target: 'prose:p1r2:0', target_sha256: '0'.repeat(64), as: 'excluded', reason: 'decoration', note: 'x' } });
  const { review, dropped } = rebase(theirs, base, mine);
  assert.equal(dropped, 1);   // both windows decided about the same passage: the newer one stays
  assert.deepEqual(review.classifications, theirs.classifications);
  assert.equal(review.pages.length, 1);
  assert.notEqual(review.pages[0].id, 'e1');   // ids stay unique
  assert.equal(fresh(review, 'e9'), 'e9');
  const profiled = value => ({ ...value, profile: 'community-en/1' });
  const again = rebase(profiled(theirs), profiled(base), profiled(mine));
  assert.equal(again.review.profile, 'community-en/1', 'a conflict must keep the draft’s pinned parser');
  assert.equal(again.dropped, dropped);
  assert.deepEqual(again.review.classifications, review.classifications);
});
