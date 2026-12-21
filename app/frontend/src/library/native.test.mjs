import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { countFor, diagnosticContext, fresh, marked, nodes, outline, rebase, sha256, spansOf, statementOf, withEntry, withoutEntry } from './nativeReview.ts';
import { sliceCodePoints } from './sourceText.ts';
import { acceptsConversion } from './conversionState.ts';
import { withSourceReadings } from './sourceReadings.ts';
import { appliedNativeFields, putNativeFields } from './nativeFields.ts';
import { makeSourceCard, splitSourceCard, joinSourceCards, keepOriginalWording, CardError } from './nativeCards.ts';
import {receiptKey,readReceipt,readReceiptDraft,saveReceipt} from '../ai-import/receipt.ts';
import {guideSuggestions,instructionBlocks,organiseGuide} from './importGuide.ts';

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

test('guided import separates suggested details from instructions and preserves source wording and saved choices',async()=>{
  const doc=cardDocument();doc.review.profile='community-en/12';
  const texts=['COLOURFUL MITTENS','DESIGNED BY','CASSIE','WARD','Round 1: Ch 3.\nRound 2: Dc in each st.'];
  doc.source.regions=texts.map((text,i)=>({id:`p1r${i+1}`,page:1,kind:'body',text,length:Array.from(text).length,sha256:''}));
  doc.sections[0].items=texts.map((text,i)=>({id:`prose:p1r${i+1}:0`,type:'prose',text,status:'unresolved',class:null,source:[[0,Array.from(text).length]]}));
  doc.diagnostics=doc.sections[0].items.map(node=>({node:node.id,severity:'blocking',code:'unresolved_prose'}));
  const facts={designer:'',materials:'',hook_sizes:'',gauge:'',dimensions:'',terminology:'',source_name:'',source_url:'',difficulty:''};
  const before=structuredClone(doc.source),suggestions=guideSuggestions(doc,'COLOURFUL_MITTENS.pdf',facts);
  assert.equal(suggestions.title,'Colourful Mittens');assert.equal(suggestions.details.designer,'Cassie Ward');
  assert.deepEqual([...suggestions.about],doc.sections[0].items.slice(0,4).map(node=>node.id));
  assert.equal(guideSuggestions(doc,'My favourite mittens',{...facts,designer:'My chosen credit'}).details.designer,'My chosen credit');
  const organised=await organiseGuide(doc,doc.review,suggestions.about,'Organised from the original.');
  assert.equal(organised.profile,'source-cards/1');assert.equal(organised.classifications.filter(item=>item.as==='excluded').length,4);
  const work=organised.classifications.filter(item=>item.as==='work');assert.equal(work.length,2);
  assert.deepEqual(work.map(item=>texts[4].slice(...item.span)),['Round 1: Ch 3.','Round 2: Dc in each st.']);
  assert.deepEqual(work.map(item=>item.label),['Round 1','Round 2']);
  doc.review.corrections=[{id:'mine',target:'p1r5:0',target_sha256:await sha256(texts[4]),text:'Round 1: Ch 4.\nRound 2: Dc in each st.',reason:'My edit'}];
  const kept=await organiseGuide(doc,doc.review,suggestions.about,'Organised from the original.');
  assert.equal(kept.classifications.filter(item=>item.as==='work').length,1);assert.deepEqual(kept.corrections,doc.review.corrections);
  assert.deepEqual(doc.source,before);assert.deepEqual(facts,{designer:'',materials:'',hook_sizes:'',gauge:'',dimensions:'',terminology:'',source_name:'',source_url:'',difficulty:''});
  const imperative=cardDocument();
  assert.equal(guideSuggestions(imperative,'My_instructions.pdf',facts).about.size,0,'a first-line instruction is never treated as a title');
});

test('instruction presentation splits explicit rounds while preserving Unicode, repeats, counts and exact original bytes',()=>{
  const text='👋 Start here.\n1st round Ch 3 (counts as 1 dc).\n[3 dc, ch 2] 5 times.\n2nd round Dc in each st. (18 sts)';
  const pieces=instructionBlocks(text);
  assert.equal(pieces.length,3);assert.equal(pieces.join(''),text);assert(pieces[1].includes('[3 dc, ch 2] 5 times.'));
  assert.deepEqual(instructionBlocks('Sizes S (M, L): 4 (6, 8). Work [k2, p2] 3 times.'),['Sizes S (M, L): 4 (6, 8). Work [k2, p2] 3 times.']);
});

test('review notes identify their own original passage, page and section instead of repeating only a generic message',()=>{
  const doc=cardDocument();doc.sections[0].title='Assembly';
  doc.source.regions.push({id:'p2r1',page:2,kind:'body',text:'Fasten the shoulder seam.',length:25,sha256:''});
  doc.sections[0].items.push({id:'prose:p2r1:0',type:'prose',text:'Fasten the shoulder seam.',source:[[0,25]]});
  const first=diagnosticContext(doc,{id:'a',code:'unresolved_text',severity:'blocking',node:'prose:p1r1:0'});
  const second=diagnosticContext(doc,{id:'b',code:'unresolved_text',severity:'blocking',node:'prose:p2r1:0'});
  assert.match(first.excerpt,/Fold the two pieces/);assert.equal(first.page,1);
  assert.equal(second.excerpt,'Fasten the shoulder seam.');assert.equal(second.page,2);assert.equal(second.section,'Assembly');
  assert.notEqual(first.excerpt,second.excerpt);
  assert.deepEqual(diagnosticContext(doc,{id:'c',code:'graphics_not_interpreted',severity:'blocking',page:2}),{excerpt:'',page:2,section:undefined});
});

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

test('keeping remaining wording groups adjacent passages and preserves edits, facts and picture choices',async()=>{
  const doc=cardDocument();doc.review.profile='community-en/12';
  const region=doc.source.regions[0],cut=Array.from(region.text.split('Join')[0]).length;
  doc.source.kind='pdf';
  doc.source.regions.push({id:'p1r2',page:1,kind:'body',text:'Yarn: 2 balls.',length:14,sha256:''},
    {id:'p1r3',page:1,kind:'body',text:'Row 1: k4.\nRow 2: rep row 1.',length:27,sha256:''},
    {id:'p2r1',page:2,kind:'body',text:'Fold this edge.',length:15,sha256:''});
  doc.source.pages=[{number:1,status:'ordered',graphics:false,regions:['p1r1','p1r2']},
    {number:2,status:'uncertain',graphics:true,regions:['p2r1']}];
  doc.sections[0].items=[
    {id:'prose:p1r1:0',type:'prose',text:region.text.split('\n')[0],status:'unresolved',source:[[0,cut-1]]},
    {id:'prose:p1r1:'+cut,type:'prose',text:'Join the side edges.',status:'unresolved',source:[[cut,region.length]]},
    {id:'meta:p1r2:0',type:'meta',field:'yarn',text:'Yarn: 2 balls.',source:[[0,14]]},
    {id:'row:p1r3:0',type:'row',text:'Row 1: k4.',source:[[0,10]]},
    {id:'ref:p1r3:11',type:'ref',text:'Row 2: rep row 1.',source:[[11,27]]},
    {id:'prose:p2r1:0',type:'prose',text:'Fold this edge.',status:'unresolved',source:[[0,15]]}];
  doc.diagnostics=doc.sections[0].items.filter(n=>n.type==='prose').map((node,i)=>({id:'d'+i,code:'unresolved_text',severity:'blocking',node:node.id}));
  doc.diagnostics.push({...doc.diagnostics[0],id:'duplicate-reason'});
  doc.diagnostics.push({id:'numbered-work',code:'count_mismatch',severity:'blocking',node:'row:p1r3:0'});
  const review=structuredClone(doc.review);
  review.corrections=[{id:'mine',target:'p2r1:0',target_sha256:'x',text:'My final seam.',reason:'Checked beside the source.'}];
  review.figures=[{id:'kept',page:1,crop:[.1,.2,.8,.9],caption:'My cropped drawing',file_sha256:doc.source.file_sha256,note:'My note'}];
  const before=structuredClone({doc,review});
  const kept=await keepOriginalWording(doc,review,'Kept in original order.',true,n=>'Page '+n);
  assert.equal(kept.review.profile,'source-cards/1');
  assert.equal(kept.review.classifications.length,2,'adjacent passages become steps without leaving a dangling row reference');
  assert.equal(kept.review.classifications[1].target_sha256,await sha256(doc.source.regions.find(r=>r.id==='p1r3').text));
  assert.equal(kept.review.classifications[0].target_sha256,await sha256(region.text));
  assert.deepEqual(kept.review.classifications[0].span,[0,region.length]);assert.equal(kept.review.classifications[0].as,'work');
  assert.deepEqual(kept.review.corrections,review.corrections,'saved/pending wording is never replaced');
  assert.deepEqual(kept.review.figures[0],review.figures[0]);
  assert.equal(kept.review.figures[1].caption,'Page 2');assert.deepEqual(kept.review.figures[1].crop,[0,0,1,1]);
  assert.deepEqual(kept.review.pages.map(p=>p.decision),['graphics_schematic','order_reviewed']);
  const wordsOnly=await keepOriginalWording(doc,review,'Keep wording.',false);
  assert.deepEqual(wordsOnly.review.figures,review.figures);
  assert(!wordsOnly.review.pages.some(p=>p.decision==='graphics_schematic'),'pictures are an explicit choice');
  assert.deepEqual({doc,review},before);
});

test('a background-help receipt is separate for every person, library and source and blocked storage does not stop imports',()=>{
  const rows=new Map(),store={getItem:k=>rows.get(k)??null,setItem:(k,v)=>rows.set(k,v),removeItem:k=>rows.delete(k)};
  const visit={user:'ana',library:'home',person:1},key=receiptKey(visit,'pattern','source');
  saveReceipt(store,key,'attempt-one',1000,'working-copy');assert.equal(readReceipt(store,key,1001),'attempt-one');
  assert.equal(readReceiptDraft(store,key,1001),'working-copy','returning to another batch keeps its editable working copy');
  assert.equal(readReceipt(store,receiptKey({...visit,user:'ben'},'pattern','source'),1001),null);
  assert.equal(readReceipt(store,receiptKey({...visit,library:'restored'},'pattern','source'),1001),null);
  assert.equal(readReceipt(store,receiptKey(visit,'pattern','new-source'),1001),null);
  assert.equal(receiptKey({...visit,user:null},'pattern','source'),null);
  saveReceipt(store,'another','attempt-two',1000);assert.equal(readReceipt(store,key,8*24*60*60*1000),null);
  assert.equal(rows.has(key),false);assert.equal(rows.has('another'),true);
  const blocked={getItem(){throw Error('blocked')},setItem(){throw Error('full')},removeItem(){throw Error('blocked')}};
  assert.equal(readReceipt(blocked,key),null);assert.doesNotThrow(()=>saveReceipt(blocked,key,'attempt'));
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
