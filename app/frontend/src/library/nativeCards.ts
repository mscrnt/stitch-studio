/** Source-bound card edits. These change grouping, never generate a working body. */
import { fresh, nodes, sha256, statementOf, withEntry, type Classification, type NativeDocument, type Review } from './nativeReview.ts';
import { sliceCodePoints } from './sourceText.ts';

export class CardError extends Error { code:'original'|'boundary'|'large'|'changed';constructor(code:CardError['code']){super(code);this.code=code;} }
export interface CardChange {review:Review;node:string}
const MAX=8000;
const original=(doc:NativeDocument,rid:string,a:number,b:number)=>{
  const region=doc.source.regions.find(row=>row.id===rid);if(!region)throw new CardError('changed');
  const points=Array.from(region.text),text=sliceCodePoints(region.text,a,b);
  if(!Number.isInteger(a)||!Number.isInteger(b)||a<0||a>=b||b>points.length)throw new CardError('changed');
  if(b-a>MAX)throw new CardError('large');
  if(text.trim()!==text||a>0&&!/\s/u.test(points[a-1]??'')||b<points.length&&!/\s/u.test(points[b]??'')||/^\p{M}/u.test(points[a]??'')||/^\p{M}/u.test(points[b]??''))throw new CardError('boundary');
  return text;
};
function unchanged(review:Review,rid:string,a:number,b:number,allowed:Set<string>){
  if(review.corrections.some(entry=>{const [region,start]=entry.target.split(':');return region===rid&&Number(start)>=a&&Number(start)<b;}))throw new CardError('original');
  if(review.classifications.some(entry=>{const [,region,start]=entry.target.split(':');return region===rid&&Number(start)>=a&&Number(start)<b&&!allowed.has(entry.target);} ))throw new CardError('original');
}
function selected(doc:NativeDocument,review:Review,node:string){
  if(review.profile!=='source-cards/1')throw new CardError('changed');
  const entry=review.classifications.find(row=>row.target===node&&row.span);
  if(!entry?.span||!['card','work'].includes(entry.as))throw new CardError('changed');
  const [,rid]=entry.target.split(':');if(!rid)throw new CardError('changed');
  const [a,b]=entry.span;const text=original(doc,rid,a,b);
  return {entry,rid,a,b,text};
}
function trim(doc:NativeDocument,rid:string,a:number,b:number):[number,number]{
  const points=Array.from(doc.source.regions.find(row=>row.id===rid)?.text??'');
  while(a<b&&/\s/u.test(points[a]??''))a++;while(b>a&&/\s/u.test(points[b-1]??''))b--;
  return [a,b];
}
export async function makeSourceCard(doc:NativeDocument,review:Review,node:string,note:string):Promise<CardChange>{
  if(review.profile!=='source-cards/1'&&review.profile!=='community-en/12')throw new CardError('changed');
  review={...review,profile:'source-cards/1'};
  const statement=statementOf(doc,node);if(!statement)throw new CardError('changed');
  const {region,start,end}=statement;const text=original(doc,region.id,start,end),target=`prose:${region.id}:${start}`;
  unchanged(review,region.id,start,end,new Set([target]));
  const previous=review.classifications.find(entry=>entry.target===target);
  const entry:Classification={id:previous?.id??fresh(review),target,target_sha256:await sha256(text),as:'work',reason:null,
    note:previous?.note??note,span:[start,end],label:previous?.label??null};
  return {review:withEntry(review,{kind:'classifications',entry}),node:target};
}
export async function splitSourceCard(doc:NativeDocument,review:Review,node:string,offset:number):Promise<CardChange>{
  const {entry,rid,a,b,text}=selected(doc,review,node);
  if(entry.target_sha256!==await sha256(text))throw new CardError('changed');
  if(!Number.isInteger(offset)||offset<=0||a+offset>=b)throw new CardError('boundary');
  unchanged(review,rid,a,b,new Set([entry.target]));
  const [firstA,firstB]=trim(doc,rid,a,a+offset),[secondA,secondB]=trim(doc,rid,a+offset,b);
  if(firstA>=firstB||secondA>=secondB)throw new CardError('boundary');
  const first=original(doc,rid,firstA,firstB),second=original(doc,rid,secondA,secondB);
  let next={...review,classifications:review.classifications.filter(row=>row.target!==entry.target)};
  const one:Classification={...entry,target:`prose:${rid}:${firstA}`,target_sha256:await sha256(first),span:[firstA,firstB]};
  next=withEntry(next,{kind:'classifications',entry:one});
  const two:Classification={...entry,id:fresh(next),target:`prose:${rid}:${secondA}`,target_sha256:await sha256(second),span:[secondA,secondB],label:null};
  return {review:withEntry(next,{kind:'classifications',entry:two}),node:two.target};
}
export async function joinSourceCards(doc:NativeDocument,review:Review,node:string):Promise<CardChange>{
  const first=selected(doc,review,node),ordered=review.classifications.filter(row=>row.span&&row.target.split(':')[1]===first.rid).sort((a,b)=>a.span![0]-b.span![0]);
  const other=ordered[ordered.findIndex(row=>row.target===node)+1];if(!other)throw new CardError('boundary');
  const second=selected(doc,review,other.target);
  if(sliceCodePoints(doc.source.regions.find(row=>row.id===first.rid)!.text,first.b,second.a).trim())throw new CardError('boundary');
  unchanged(review,first.rid,first.a,second.b,new Set([node,other.target]));
  if(first.entry.target_sha256!==await sha256(first.text)||second.entry.target_sha256!==await sha256(second.text))throw new CardError('changed');
  const body=original(doc,first.rid,first.a,second.b),labels=[...new Set([first.entry.label,other.label].filter(Boolean))];
  const note=[...new Set([first.entry.note,other.note])].join('\n');const label=labels.join(' / ')||null;
  if(note.length>500||label&&Array.from(label).length>120)throw new CardError('large');
  const entry:Classification={...first.entry,span:[first.a,second.b],target_sha256:await sha256(body),as:first.entry.as==='work'&&other.as==='work'?'work':'card',note,label};
  const kept={...review,classifications:review.classifications.filter(row=>row.target!==node&&row.target!==other.target)};
  return {review:withEntry(kept,{kind:'classifications',entry}),node};
}

/** Keep unhandled source in batches, without replacing somebody's saved wording. */
export async function keepOriginalWording(doc:NativeDocument,review:Review,note:string,pictures=false,caption:(page:number)=>string=String):Promise<CardChange>{
  if(!['community-en/12','source-cards/1'].includes(review.profile??''))throw new CardError('changed');
  const index=nodes(doc),wanted=new Set<string>();
  for(const diagnostic of doc.diagnostics){
    if(diagnostic.severity!=='blocking'||!diagnostic.node)continue;
    const node=index.get(diagnostic.node)?.top;
    if(node&&'type' in node&&typeof node.type==='string'&&!['meta','sizes'].includes(node.type))wanted.add(node.id);
  }
  // Keeping a numbered instruction as words also removes its computed row
  // definition. Keep the remaining unedited numbered sequence together, so a
  // later reference cannot be left pointing at a definition we just replaced.
  if([...wanted].some(id=>['setup','row','ref'].includes(String(index.get(id)?.node.type)))){
    for(const section of doc.sections)for(const node of section.items){
      if(['setup','row','ref'].includes(String(node.type))&&!review.classifications.some(entry=>entry.target===node.id))wanted.add(node.id);
    }
  }
  const spans=[...wanted].map(id=>statementOf(doc,id)).filter((span):span is NonNullable<typeof span>=>Boolean(span))
    .filter(span=>!review.corrections.some(entry=>entry.target.split(':')[0]===span.region.id&&Number(entry.target.split(':')[1])>=span.start&&Number(entry.target.split(':')[1])<span.end))
    .sort((a,b)=>doc.source.regions.indexOf(a.region)-doc.source.regions.indexOf(b.region)||a.start-b.start);
  const groups:typeof spans=[];
  for(const span of spans){
    const last=groups.at(-1);
    if(last&&last.region.id===span.region.id&&last.end<=span.start&&span.end-last.start<=MAX
      &&!sliceCodePoints(span.region.text,last.end,span.start).trim()){
      last.end=span.end;last.text=sliceCodePoints(span.region.text,last.start,last.end);
    }else groups.push({...span});
  }
  let next={...review,profile:'source-cards/1' as const};let first='';
  for(const span of groups){
    const text=original(doc,span.region.id,span.start,span.end),target=`prose:${span.region.id}:${span.start}`;
    const allowed=new Set([...wanted].filter(id=>id.split(':')[1]===span.region.id));
    unchanged(next,span.region.id,span.start,span.end,allowed);
    const entries=next.classifications.filter(entry=>{const [,rid,at]=entry.target.split(':');return !(rid===span.region.id&&Number(at)>=span.start&&Number(at)<span.end);});
    next={...next,classifications:entries};
    next=withEntry(next,{kind:'classifications',entry:{id:fresh(next),target,target_sha256:await sha256(text),as:'work',reason:null,note,span:[span.start,span.end],label:null}}) as typeof next;
    first||=target;
  }
  if(pictures){
    const missing=doc.source.pages.filter(page=>page.graphics&&!(next.figures??[]).some(figure=>figure.page===page.number));
    if((next.figures?.length??0)+missing.length>12)throw new CardError('large');
    for(const page of missing){
      next=withEntry(next,{kind:'figures',entry:{id:fresh(next),page:page.number,crop:[0,0,1,1],caption:caption(page.number),file_sha256:doc.source.file_sha256,note}}) as typeof next;
    }
    for(const page of doc.source.pages.filter(page=>page.graphics)){
      if(!next.pages.some(entry=>entry.page===page.number&&['graphics_schematic','graphics_photo','graphics_decorative','not_instructions'].includes(entry.decision)))
        next=withEntry(next,{kind:'pages',entry:{id:fresh(next),page:page.number,decision:'graphics_schematic',note}}) as typeof next;
    }
  }
  for(const page of doc.source.pages.filter(page=>page.status==='uncertain')){
    if(!next.pages.some(entry=>entry.page===page.number&&['order_reviewed','not_instructions'].includes(entry.decision)))
      next=withEntry(next,{kind:'pages',entry:{id:fresh(next),page:page.number,decision:'order_reviewed',note}}) as typeof next;
  }
  return {review:next,node:first};
}
