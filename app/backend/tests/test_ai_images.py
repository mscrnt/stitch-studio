"""Source-image bounds and consent payload integrity. No provider traffic."""
import copy
import unittest
from unittest import mock

from app.ai_import import accounting,images,providers
from test_ai_providers import image_payload
from test_projects import BACKEND,PRELUDE,StorageCase


class Images(unittest.TestCase):
    def test_exact_images_and_descriptions_must_match_the_opted_in_payload(self):
        value=image_payload();original=copy.deepcopy(value)
        self.assertEqual(images.for_payload(value),value['images'])
        self.assertGreater(images.input_bound(value,accounting.encode),8192)
        self.assertEqual(value,original)
        for change in ('flag','description','image_hash'):
            broken=copy.deepcopy(value)
            if change=='flag':broken['input']['scope']['text_only']=True
            elif change=='description':broken['input']['source_images'][0]['page']=2
            else:broken['images'][0]['image']['sha256']='0'*64
            with self.subTest(refused=change),self.assertRaises(images.Invalid):images.for_payload(broken)
        with mock.patch.object(images,'MOST_PIXELS',95),self.assertRaises(images.Invalid):images.for_payload(value)
        config={'provider':'openai_compatible','base_url':'https://provider.example.test','model':'invented','output_limit':20}
        with self.assertRaises(images.Invalid):providers.request(config,broken,None)
        from app.ai_import import native_tools,proposals,vision_plan
        value['input'].update(parser_profile='community-en/11',settings={'craft':'knitting','language':'en','terminology':'us'},
            units=proposals.units([{'id':'p1r1','page':1,'text':'Row 1: Knit four stitches (4 sts).'}],craft='knitting',profile='community-en/11'))
        tool=native_tools.prepare(value,version=6);native_tools.tool(tool)
        self.assertIn(images.GUIDANCE,tool['system'])
        self.assertNotIn('images and private figure notes are not part',tool['system'])
        structured=vision_plan.prepare(value,json_mode=True);vision_plan.check(structured)
        self.assertIn(images.GUIDANCE,structured['system'])
        self.assertEqual(tool['input']['library']['schema'],'stitch-import-library/7')
        variants=tool['tool_schema']['$defs']['Step']['anyOf']
        operations=[v['properties']['operation']['enum'][0] for v in variants]
        self.assertEqual(operations,['rewrite','keep'])
        self.assertEqual(variants[0]['properties']['text']['type'],'string')
        self.assertEqual(variants[1]['properties']['text']['type'],'null')
        unit=value['input']['units'][0]
        suggestion={'schema':'stitch-ai-proposal','version':5,'entries':[{'target':unit['target'],'target_sha256':unit['target_sha256'],
            'action':'rewrite','text':'k4','explanation':'Keep the same four stitches.','uncertainty':None}]}
        self.assertEqual(proposals.for_payload(suggestion,structured),suggestion)
        import json
        raw={'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
            'function':{'name':native_tools.NAME,'arguments':json.dumps({'format':'stitch-native-plan/7','entries':{
                unit['target']:{'operation':'rewrite','text':'k4','explanation':'Keep the same four stitches.','uncertainty':None}}})}}]}}]}
        self.assertEqual(native_tools.proposal(raw,tool),suggestion)
        wrong=copy.deepcopy(suggestion);wrong['entries'][0].update(action='keep_reference',text=unit['text'])
        with self.assertRaises(ValueError):proposals.for_payload(wrong,structured)
        text=copy.deepcopy(value);text.pop('images');text['input']['scope']['text_only']=True;text['input'].pop('source_images')
        self.assertNotIn(images.GUIDANCE,native_tools.prepare(text,version=6)['system'])
        # A decoded round must keep its destination numbers and printed total.
        value['input'].update(settings={'craft':'crochet','language':'en','terminology':'us'},
            units=proposals.units([{'id':'p2r1','page':2,'text':'7. rd:\n5\u2605 in the third chain from the hook (= 5 sts)'}],craft='crochet',profile='community-en/11'))
        scoped=vision_plan.prepare(value,json_mode=True);unit=scoped['input']['units'][0]
        reading={'schema':'stitch-ai-proposal','version':5,'entries':[{'target':unit['target'],'target_sha256':unit['target_sha256'],
            'action':'rewrite','text':'Round 7: 5 sc','explanation':'Decode the stitch symbol.','uncertainty':None}]}
        self.assertEqual(vision_plan.normalize(reading,scoped)['entries'][0]['action'],'keep')
        value['input']['units']=proposals.units([{'id':'p2r2','page':2,'text':'8. rd:\n5\u2605 (= 5 sts)'}],craft='crochet',profile='community-en/11')
        scoped=vision_plan.prepare(value,json_mode=True);unit=scoped['input']['units'][0]
        reading['entries'][0].update(target=unit['target'],target_sha256=unit['target_sha256'],text='Round 8: 5 sc (= 5 sts)')
        normalized=vision_plan.normalize(reading,scoped)['entries'][0]
        self.assertEqual((normalized['action'],normalized['text']),('rewrite','Round 8: 5 sc (5 sts)'))
        # A new pinned profile can now keep multiplicity at an ordinal chain;
        # the original profile-11 refusal above must remain covered as well.
        value['input']['parser_profile']='community-en/12'
        value['input']['units']=proposals.units([{'id':'p2r1','page':2,'text':'7. rd:\n5\u2605 in the third chain from the hook (= 5 sts)'}],craft='crochet',profile='community-en/12')
        scoped=vision_plan.prepare(value,json_mode=True);unit=scoped['input']['units'][0]
        reading['version']=6
        reading['entries'][0].update(target=unit['target'],target_sha256=unit['target_sha256'],text='Round 7: 5 sc in third ch from hook (5 sts)')
        self.assertEqual(vision_plan.normalize(reading,scoped)['entries'][0]['action'],'rewrite')
        self.assertEqual(scoped['input']['library']['schema'],'stitch-import-library/9')
        image_tool=vision_plan.prepare(value)
        raw['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps({'format':'stitch-native-plan/9','entries':{
            unit['target']:{'operation':'rewrite','text':reading['entries'][0]['text'],'explanation':'Keep the starting chain and all five stitches.','uncertainty':None}}})
        self.assertEqual(native_tools.proposal(raw,image_tool)['entries'][0]['action'],'rewrite')

    def test_views_are_bounded_areas_of_declared_pages_not_uploaded_images_or_urls(self):
        good={'page':2,'crop':[.1,.2,.7,.9]}
        self.assertEqual(images.choices([good],{1,2}),[good])
        for bad in ({**good,'page':True},{**good,'page':3},{**good,'crop':[0,0,float('nan'),1]},
                    {**good,'url':'https://image.example.test'}, {**good,'crop':[0,0,1.1,1]}):
            with self.subTest(view=bad),self.assertRaises(images.Invalid):images.choices([bad],{1,2})
        with self.assertRaises(images.Invalid):images.choices([good,good],{1,2})
        with self.assertRaises(images.Invalid):images.choices([good]*5,{1,2})


class ImageUpgrade(StorageCase):
    def test_v30_rows_files_and_project_pins_survive_and_images_start_empty(self):
        import hashlib
        prior=BACKEND/'app/db/versions/v0030_native_formats'
        self.assertEqual(hashlib.sha256(prior.with_suffix('.sql').read_bytes()+b'\0'+prior.with_suffix('.py').read_bytes()).hexdigest(),
                         '1075b97aa59c92df731e73d60fb15e34a3a7f0c6489e2e8f7abd1ec919884639')
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:30]\n'+PRELUDE+'''
owner=setup()
from ai_import_scenarios import config
from app.core.database import database
made=owner.post('/api/import-ai/connections',json={'operation_id':'earlier-image-config','scope':'personal','config':config(),'api_key':'invented-old-key'})
assert made.status_code==200,made.text
staged=owner.post('/api/import/text',json={'title':'Earlier source','text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','format':'plain'}).json()
recipe=owner.post('/api/import/confirm/'+staged['recipe_id'],json={'title':'Earlier source'}).json()['recipe_id']
assert owner.post('/api/projects',json={'recipe_id':recipe,'creation_key':'earlier-pinned-project'}).status_code==200
with database(write=True) as conn:conn.execute('DELETE FROM sessions')
''',STITCH_AI_ENABLED='1')
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0031_ai_source_images')
            self.assertEqual(self.everything(),before)
            self.assertEqual(self.library_files(),files)
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['schema_migrations'][:30],before[1]['schema_migrations'])
        self.assertEqual(after['ai_import_consent_images'],[])
        self.assertEqual(self.library_files(),files)
