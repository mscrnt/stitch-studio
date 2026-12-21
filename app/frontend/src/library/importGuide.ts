/** Source-bound presentation/grouping for the guided import. No stitch arithmetic or invented wording. */
import {fresh,nodes,outline,sha256,statementOf,withEntry,type NativeDocument,type Node,type Review} from './nativeReview.ts';
import type {Details} from './api.ts';
import {sliceCodePoints} from './sourceText.ts';

export interface GuideValues {title:string;details:Details;base:string}
export interface ImportGuide extends GuideValues {version:number;stage:number;current:GuideValues}
const WORK=/^(?:(?:\d+(?:st|nd|rd|th)?\s+)?(?:rows?|rounds?|rnds?)\b|(?:rows?|rounds?|rnds?)\s*\d|cast[ -]on\b|(?:ch|chain)\s*\d|(?:work|join|fasten|repeat|rep|turn|knit|purl)\b)/iu;
const CREDIT=/^(?:designed|design|written|pattern)\s+by\s*:?\s*(.*)$|^designer\s*:\s*(.*)$/iu;
const normalized=(s:string)=>s.replace(/[_\s]+/gu,' ').trim();
const titleCase=(s:string)=>s===s.toUpperCase()?s.toLowerCase().replace(/\b\p{L}/gu,c=>c.toUpperCase()):s;

export function guideSuggestions(doc:NativeDocument,title:string,details:Details):{title:string;details:Details;about:Set<string>} {
  const items=outline(doc),about=new Set<string>();let credit=false,designer:string[]=[];
  let suggestedTitle='';
  for(const {node} of items){
    const source=statementOf(doc,node.id),text=normalized(node.text??source?.text??'');
    if(!text)continue;
    if(WORK.test(text)||['setup','row','ref','work'].includes(node.type??''))break;
    if(source?.region.page!==1||text.length>200||['meta','sizes'].includes(node.type??''))continue;
    const by=CREDIT.exec(text);
    if(by){about.add(node.id);credit=true;if(by[1]||by[2])designer.push(by[1]||by[2]!);continue;}
    if(credit){
      if(/^[\p{L} .’'\-]{2,80}$/u.test(text)&&designer.length<2&&!/^(?:materials?|sizes?|yarn|gauge|hook|abbreviations|notes)\b/i.test(text)){
        designer.push(text);about.add(node.id);continue;
      }credit=false;
    }
    if(!suggestedTitle&&text.length>=4&&!/^(?:materials?|sizes?|yarn|gauge|hook|abbreviations|notes|copyright|www\.)\b/i.test(text)){
      suggestedTitle=text;about.add(node.id);
    }
  }
  const proposed={...details};
  if(!proposed.designer&&designer.length)proposed.designer=titleCase(designer.join(' '));
  for(const {node} of items){
    if(node.type!=='meta')continue;
    const key=({materials:'materials',yarn:'materials',notions:'materials',hook:'hook_sizes',needles:'hook_sizes',gauge:'gauge'} as const)[node.field as 'materials'];
    if(key&&!proposed[key])proposed[key]=String(node.text??'').replace(/^[^:\n]{1,30}:\s*/u,'').slice(0,key==='materials'?2000:key==='gauge'?500:200);
  }
  if(!proposed.dimensions&&doc.sizes.declared)proposed.dimensions=doc.sizes.labels.map(item=>item.label).filter(Boolean).join(', ').slice(0,500);
  return {title:title.includes('_')||!title.trim()?titleCase(suggestedTitle||normalized(title).replace(/\.pdf$/i,'')):title,details:proposed,about};
}

/** Break at explicit row/round labels; offsets and punctuation are retained exactly. */
export function instructionBlocks(text:string):string[] {
  const boundaries=[0];
  const labels=/(?:^|\n|(?<=[.!?])\s+)(?=(?:\d+(?:st|nd|rd|th)?\s+(?:round|row)\b|(?:round|row|rnd)s?\s+\d))/giu;
  for(const match of text.matchAll(labels)){const at=match.index!+match[0].length;if(at>0)boundaries.push(at);}
  boundaries.push(text.length);
  const ordered=[...new Set(boundaries)].sort((a,b)=>a-b);
  return ordered.slice(0,-1).map((at,i)=>text.slice(at,ordered[i+1])).filter(Boolean);
}

export function guideSteps(doc:NativeDocument):{node:Node;section:string|null}[] {
  return doc.sections.flatMap(section=>section.items.filter(node=>['setup','row','ref','work','prose'].includes(node.type??'')&&node.status!=='excluded')
    .map(node=>({node,section:section.title??null})));
}

export async function organiseGuide(doc:NativeDocument,review:Review,about:Set<string>,note:string):Promise<Review> {
  if(!['community-en/12','source-cards/1'].includes(review.profile??''))return review;
  let next:Review={...review,profile:'source-cards/1'};
  const index=nodes(doc),wanted=new Set<string>();
  for(const diagnostic of doc.diagnostics){
    if(diagnostic.severity==='blocking'&&diagnostic.node){const top=index.get(diagnostic.node)?.top;if(top&&'type' in top&&!['meta','sizes'].includes(String(top.type)))wanted.add(top.id);}
  }
  if([...wanted].some(id=>['setup','row','ref'].includes(String(index.get(id)?.node.type)))){
    for(const {node} of outline(doc))if(['setup','row','ref'].includes(node.type??''))wanted.add(node.id);
  }
  for(const {node} of outline(doc)){
    if(!wanted.has(node.id)&&!about.has(node.id))continue;
    const source=statementOf(doc,node.id);if(!source)continue;
    const target=`prose:${source.region.id}:${source.start}`;
    if(next.classifications.some(entry=>entry.target===target||entry.span&&entry.target.split(':')[1]===source.region.id&&entry.span[0]<=source.start&&entry.span[1]>source.start))continue;
    const correction=next.corrections.find(entry=>entry.target===source.target);
    if(about.has(node.id)&&node.type==='prose'&&!correction){
      next=withEntry(next,{kind:'classifications',entry:{id:fresh(next),target,target_sha256:await sha256(source.text),as:'excluded',reason:'not_instructions',note}});continue;
    }
    // A saved correction keeps its complete original anchor, with no changed boundaries.
    const pieces=correction?[source.text]:instructionBlocks(source.text);let offset=source.start;
    for(const piece of pieces){
      const lead=Array.from(piece).length-Array.from(piece.trimStart()).length;
      const text=piece.trim(),a=offset+lead,b=a+Array.from(text).length;offset+=Array.from(piece).length;
      if(!text||b-a>8000)continue;
      const heading=/^((?:\d+(?:st|nd|rd|th)?\s+)?(?:round|row|rnd)s?\s*\d*(?:\s*(?:to|[-–])\s*\d+)?)/iu.exec(text)?.[1]?.trim();
      next=withEntry(next,{kind:'classifications',entry:{id:fresh(next),target:`prose:${source.region.id}:${a}`,target_sha256:await sha256(sliceCodePoints(source.region.text,a,b)),
        as:'work',reason:null,note,span:[a,b],label:heading?.slice(0,120)||null}});
    }
  }
  if(doc.source.kind==='pdf'){
    for(const page of doc.source.pages.filter(page=>page.graphics)){
      if(!(next.figures??[]).some(figure=>figure.page===page.number)&&(next.figures?.length??0)<12)
        next=withEntry(next,{kind:'figures',entry:{id:fresh(next),page:page.number,crop:[0,0,1,1],caption:`${page.number}`,file_sha256:doc.source.file_sha256,note}});
      if((next.figures??[]).some(figure=>figure.page===page.number)&&!next.pages.some(entry=>entry.page===page.number&&['graphics_schematic','graphics_photo','graphics_decorative','not_instructions'].includes(entry.decision)))
        next=withEntry(next,{kind:'pages',entry:{id:fresh(next),page:page.number,decision:'graphics_schematic',note}});
    }
  }
  for(const page of doc.source.pages.filter(page=>page.status==='uncertain')){
    if(!next.pages.some(entry=>entry.page===page.number&&['order_reviewed','not_instructions'].includes(entry.decision)))
      next=withEntry(next,{kind:'pages',entry:{id:fresh(next),page:page.number,decision:'order_reviewed',note}});
  }
  return next;
}
