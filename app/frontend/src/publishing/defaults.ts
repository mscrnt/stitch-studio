import type { Translate } from '../projects/text.ts';

/** Reuse saved details without presenting the account holder as the designer. */
export function publicationDefaults(pattern: {title:string;description?:string;details?:Record<string,string>;craft?:string;language?:string;categories?:string[];native_import?:{settings?:{craft?:string}}}, username:string, language:string, t:Translate) {
  const crafts=['crochet','knitting','other'];
  const stated=pattern.craft || pattern.native_import?.settings?.craft;
  const labelled=[...new Set((pattern.categories??[]).map(value=>value.toLowerCase()).filter(value=>crafts.includes(value)))];
  const craft=stated&&crafts.includes(stated)?stated:labelled.length===1?labelled[0]!:'other';
  const languages=['en','no','de','fr','es','hu'];
  return {
    credit:(pattern.details?.designer?.trim() || t('publishSharedBy').replace('{name}',username)).slice(0,300),
    summary:(pattern.description?.trim() || pattern.title.replace(/_/g,' ')).slice(0,500),
    craft, language:pattern.language&&languages.includes(pattern.language)?pattern.language:languages.includes(language)?language:'en',
    terms_name:t('publishDefaultTermsName'), terms:t('publishDefaultTerms'),
    basis:'permitted' as const, statement:t('sharingPermissionStatement'),
    others_may:{remix:false,publish:false},
  };
}
