import type {Classification,Correction,Review} from './nativeReview.ts';

/** Chosen source wording and its checked native-work bindings travel together. */
export function withSourceReadings(review:Review,chosen:{correction:Correction;classifications?:Classification[]}[]):Review{
  const targets=new Set(chosen.map(r=>r.correction.target));
  const classifications=[...review.classifications];
  for(const reading of chosen)for(const entry of reading.classifications??[]){
    const prior=classifications.find(c=>c.target===entry.target);
    if(prior){
      if(prior.as!==entry.as||prior.target_sha256!==entry.target_sha256||prior.reason!==entry.reason)throw new Error('source reading overlaps a review choice');
    }else classifications.push(entry);
  }
  return {...review,corrections:[...review.corrections.filter(c=>!targets.has(c.target)),...chosen.map(r=>r.correction)],classifications};
}
