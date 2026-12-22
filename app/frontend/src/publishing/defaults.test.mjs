import assert from 'node:assert/strict';
import test from 'node:test';
import {publicationDefaults} from './defaults.ts';

const t=key=>({'publishSharedBy':'Shared by {name}','publishDefaultTermsName':'Original terms','publishDefaultTerms':'Follow the original terms','sharingPermissionStatement':'I can share this pattern here'}[key]??key);

test('saved metadata keeps the designer and craft, and never silently gives remix rights',()=>{
  const from=publicationDefaults({title:'A scarf',description:'A short description',details:{designer:'Invented designer'},categories:['Knitting'],language:'de'},'ana','en',t);
  assert.equal(from.credit,'Invented designer');assert.equal(from.craft,'knitting');assert.equal(from.language,'de');
  assert.equal(from.summary,'A short description');assert.deepEqual(from.others_may,{remix:false,publish:false});
});

test('missing details credit the sharer and leave the craft unspecified',()=>{
  const from=publicationDefaults({title:'An_imported_pattern'},'ana','en',t);
  assert.equal(from.credit,'Shared by ana');assert.equal(from.craft,'other');assert.equal(from.summary,'An imported pattern');
  const converted=publicationDefaults({title:'A flower',native_import:{settings:{craft:'crochet'}}},'ana','en',t);
  assert.equal(converted.craft,'crochet');
});
