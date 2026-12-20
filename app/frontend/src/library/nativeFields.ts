/** Unapplied review fields stay with their step while the person compares sources. */
export interface NativeFields { text:string;reason:string;note:string;leaveOut:string;decision:string;label:string }
export type NativeFieldDrafts=Record<string,NativeFields>;
const same=(a:NativeFields,b:NativeFields)=>a.text===b.text&&a.reason===b.reason&&a.note===b.note&&a.leaveOut===b.leaveOut&&a.decision===b.decision&&a.label===b.label;
export function putNativeFields(drafts:NativeFieldDrafts,key:string,fields:NativeFields,base:NativeFields):NativeFieldDrafts {
  const next={...drafts};if(same(fields,base))delete next[key];else next[key]=fields;return next;
}
/** An older async application must not remove text typed after it began. */
export function appliedNativeFields(drafts:NativeFieldDrafts,key:string,fields:NativeFields,base:NativeFields,used:(keyof NativeFields)[]):NativeFieldDrafts {
  const current=drafts[key];if(!current)return drafts;
  const next={...current};for(const field of used)if(current[field]===fields[field])next[field]=base[field];
  return putNativeFields(drafts,key,next,base);
}
