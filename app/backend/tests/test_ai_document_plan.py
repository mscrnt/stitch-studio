"""Whole-source organization is source-bound and does not replace unread stitch work."""
import copy
import json
import unittest

from app.ai_import import document_plan, native_tools, proposals, providers, work_plan
from app.native import document
import native_fixtures as nf


class DocumentPlan(unittest.TestCase):
    def payload(self, texts, version=2):
        regions=[{'id':f'p1r{i}','page':1,'text':text} for i,text in enumerate(texts,1)]
        profile='community-en/12' if version==8 else 'community-en/9' if version==5 else 'community-en/8' if version==4 else 'community-en/7' if version==3 else 'community-en/6'
        units=proposals.units(regions,craft='crochet',profile=profile)
        return native_tools.prepare({'system':'unused','input':{'parser_profile':profile,
            'settings':{'craft':'crochet','language':'en','terminology':'us'},'units':units}},version=version)

    def reply(self,payload,choices,version=2):
        entries={u['target']:None for u in payload['input']['units']}
        for index,operation,field in choices:
            entries[payload['input']['units'][index]['target']]={'operation':operation,'field':field,'text':None,
              'source_quote':None,'chains':None,'explanation':'Keep the source facts and instructions intact.','uncertainty':None}
        return {'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
            'function':{'name':native_tools.NAME,'arguments':json.dumps({'format':f'stitch-native-plan/{version}','entries':entries})}}]}}]}

    def test_placement_builders_keep_multiple_stitches_in_their_original_chain_or_each_stitch(self):
        from app.ai_import import placement_plan
        payload=self.payload(['Round 7: put five sc in third ch from hook (5 sts).',
            'Round 8: put two sc in each st around (10 sts).','2 balls of Invented Cotton in Moss.'],version=8)
        raw=self.reply(payload,[(2,'details','materials')],version=8)
        arguments=json.loads(raw['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
        for unit,text in zip(payload['input']['units'][:2],('5 sc in third ch from hook','2 sc in each st around')):
            arguments['entries'][unit['target']]={'operation':'rewrite','text':text,'source_quote':None,'chains':None,'field':None,
                'explanation':'Keep the original stitch quantity and destination.','uncertainty':None}
        raw['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps(arguments)
        result=native_tools.proposal(raw,payload)
        self.assertEqual(result['version'],6)
        self.assertEqual([e['action'] for e in result['entries']],['rewrite']*3)
        self.assertEqual(result['entries'][0]['text'],'5 sc in third ch from hook')
        self.assertEqual(result['entries'][2]['text'],'Materials: 2 balls of Invented Cotton in Moss.')
        request=placement_plan.prepare_json({**payload,'input':{k:v for k,v in payload['input'].items() if k!='library'}})
        self.assertEqual(proposals.for_payload(result,request),result)
        self.assertEqual(proposals.schema_for_payload(request)['properties']['version']['enum'],[6])
        for wrong in ('5 sc','Hook: 5 sc in third ch from hook'):
            changed=copy.deepcopy(result);changed['entries'][0]['text']=wrong
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):proposals.for_payload(changed,request)
        changed=copy.deepcopy(result);changed['entries'][2].update(action='keep_prose',text=payload['input']['units'][2]['text'])
        with self.assertRaises(ValueError):proposals.for_payload(changed,request)

    def test_facts_and_manual_steps_keep_the_source_while_stitch_work_stays_unread(self):
        texts=['2 balls of Invented Cotton in Moss.','13 sts and 8 rows to 10 cm square.',
               'Sew the side seams and weave in the ends.','Round 1: 4 sc in ring, do a mysterious stitch.',
               'Using red yarn, ch 4, join with slst.','Repeat the last two rows until the edge fits.']
        payload=self.payload(texts);before=copy.deepcopy(payload)
        self.assertEqual(payload['input']['library']['schema'],'stitch-import-library/2')
        native_tools.tool(payload)
        result=native_tools.proposal(self.reply(payload,[(0,'details','materials'),(1,'details','gauge'),(2,'manual_step',None),
            (3,'details','materials'),(4,'details','yarn'),(5,'manual_step',None)]),payload)
        self.assertEqual(payload,before)
        self.assertEqual([e['action'] for e in result['entries']],['rewrite','rewrite','keep_prose','keep','keep','keep'])
        self.assertEqual([e['text'] for e in result['entries']],['Materials: '+texts[0],'Gauge: '+texts[1],*[u['text'] for u in payload['input']['units'][2:]]])
        source=nf.manifest_of('\n'.join(e['text'] for e in result['entries'][:2])+'\nUS terms.\nMagic ring.\nRound 1: 4 sc in ring (4 sts).')
        review=document.empty_review('crochet','en','us',profile='community-en/6')
        converted=document.derive(source,nf.info_of(source),review);document.validate(converted,source,nf.info_of(source))
        self.assertTrue(converted['summary']['approvable'])
        self.assertEqual([n['field'] for s in converted['sections'] for n in s['items'] if n['type']=='meta'],['materials','gauge','terminology'])

    def test_section_suggestions_are_exact_reviewed_labels_not_commands_or_count_overrides(self):
        from app.ai_import import section_plan
        payload=self.payload(['SHOULDER STRIP\nWork until the edge fits.','Round 1: 4 sc in ring.'],version=5)
        self.assertEqual([u['text'] for u in payload['input']['units']],['SHOULDER STRIP','Work until the edge fits.','Round 1: 4 sc in ring.'])
        raw=self.reply(payload,[(0,'heading',None),(1,'as_written',None),(2,'heading',None)],version=5)
        made=native_tools.proposal(raw,payload)
        self.assertEqual(made['version'],4)
        self.assertEqual([e['action'] for e in made['entries']],['keep_heading','keep_work','keep'])
        self.assertEqual(proposals.for_payload(made,payload),made)
        base=copy.deepcopy(payload);base.pop('tool_schema');base['input'].pop('library')
        request=section_plan.prepare_json(base)
        self.assertEqual(proposals.for_payload(made,request),made)
        variants=proposals.schema_for_payload(request)['properties']['entries']['items']['anyOf']
        self.assertIn('keep_heading',variants[0]['properties']['action']['enum'])
        self.assertNotIn('keep_heading',variants[1]['properties']['action']['enum'])
        forged=copy.deepcopy(made);forged['entries'][1]['action']='keep_heading'
        with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        forged=copy.deepcopy(made);forged['entries'][0]['text']='AN INVENTED PART'
        with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        retained=copy.deepcopy(payload);retained['input']['library']['placement_options'][payload['input']['units'][0]['target']]['heading']=False
        native_tools.tool(retained)
        self.assertEqual(native_tools.proposal(raw,retained)['entries'][0]['action'],'keep')
        retained=copy.deepcopy(request);retained['input']['heading_options'][payload['input']['units'][0]['target']]=False
        section_plan.check_json(retained)
        with self.assertRaises(ValueError):proposals.for_payload(made,retained)
        with self.assertRaises(ValueError):proposals.validate(made,payload['input']['units'],allow_reference=True)

    def test_reference_suggestions_stay_verbatim_separate_from_work_and_bound_in_tools_and_json(self):
        from app.ai_import import reference_plan
        payload=self.payload(['Finished width 80 (90) cm.','Keep all loops on the hook.',
                              'Round 1: 4 sc in ring.','YO Yarn Over Hook','Chain a length that fits.','Create a slip knot.',
                              '3rd to 6th (8th) rounds Ch 1, sc to end.',
                              'EXTENDING STRIP\nWorking from the top corner, join yarn at the marker.',
                              'This is made in two pieces. Make two pieces before joining.',
                              '\u2022 \uFFFDWork the unlabelled sequence until the edge fits.',
                              '7. rd:\n3\u2605 (= 3 sts)'],version=4)
        before=copy.deepcopy(payload)
        raw=self.reply(payload,[(0,'reference',None),(1,'as_written',None),
            (2,'reference',None),(3,'reference',None),(4,'rewrite',None),(5,'reference',None),
            (6,'reference',None),(7,'reference',None),(8,'reference',None),(9,'reference',None),(10,'reference',None)],version=4)
        arguments=json.loads(raw['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
        arguments['entries'][payload['input']['units'][4]['target']]['text']='Ch 4.'
        raw['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps(arguments)
        result=native_tools.proposal(raw,payload)
        self.assertEqual([e['action'] for e in result['entries']],['keep_reference','keep_work','keep','keep_reference','keep','keep','keep','keep','keep','keep','keep'])
        self.assertEqual([e['text'] for e in result['entries']],[u['text'] for u in payload['input']['units']])
        self.assertEqual(proposals.for_payload(result,payload),result)
        self.assertEqual(payload,before)
        base=copy.deepcopy(payload);base.pop('tool_schema');base['input'].pop('library')
        request=reference_plan.prepare_json(base)
        self.assertEqual(proposals.for_payload(result,request),result)
        variants=proposals.schema_for_payload(request)['properties']['entries']['items']['anyOf']
        self.assertIn('keep_reference',variants[0]['properties']['action']['enum'])
        self.assertNotIn('keep_reference',variants[1]['properties']['action']['enum'])
        self.assertNotIn('keep_reference',variants[2]['properties']['action']['enum'])
        forged=copy.deepcopy(result);forged['entries'][1]['action']='keep_reference'
        with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        forged=copy.deepcopy(result);forged['entries'][0]['text']='Finished width 100 cm.'
        with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        forged=copy.deepcopy(result);forged['entries'][4].update(action='rewrite',text='Ch 4.')
        with self.assertRaises(ValueError):proposals.for_payload(forged,request)
        with self.assertRaises(ValueError):proposals.validate(result,payload['input']['units'],allow_work=True)
        forged=copy.deepcopy(request);forged['input']['reference_options'][payload['input']['units'][0]['target']]=1
        with self.assertRaises(ValueError):proposals.for_payload(result,forged)
        retained=copy.deepcopy(payload);retained['input']['library']['placement_options'][payload['input']['units'][0]['target']]['reference']=False
        native_tools.tool(retained)
        self.assertEqual(native_tools.proposal(raw,retained)['entries'][0]['action'],'keep')
        retained=copy.deepcopy(request);retained['input']['reference_options'][payload['input']['units'][0]['target']]=False
        reference_plan.check_json(retained)
        with self.assertRaises(ValueError):proposals.for_payload(result,retained)
        glossary=self.payload(['## Abbreviations','ch chain\ndc(tr) double crochet (treble crochet)\nsc2tog work two single crochet stitches together\nrep repeat\nfoll follows\ng grams\nin inches\noz ounces\nsl st slip stitch\nst/s stitches',
            '## Sleeve','Edging round [1 sc(dc), sc(dc)2tog] around, sl st to join.',
            'Edging row Work 1 sc(dc) in each stitch.', 'Rejoin yarn to work the body.'],version=4)
        offered=glossary['input']['library']['placement_options']
        unit=glossary['input']['units'][1]
        self.assertEqual(unit['section_title'],'Abbreviations')
        self.assertTrue(offered[unit['target']]['reference']);self.assertFalse(offered[unit['target']]['as_written'])
        checked=native_tools.proposal(self.reply(glossary,[(1,'reference',None),(3,'reference',None),(4,'reference',None),(5,'reference',None)],version=4),glossary)
        self.assertEqual([e['action'] for e in checked['entries']],['keep_reference','keep','keep','keep'])

    def test_known_work_wrong_arguments_and_versions_cannot_be_reclassified(self):
        payload=self.payload(['Round 1: 4 sc in ring.','15 sc and 18 rows to 10 cm.','2 balls of wool.',
                              '7. rd:\n3\u2605 in the second chain from the hook.'])
        result=native_tools.proposal(self.reply(payload,[(0,'manual_step',None),(1,'details','gauge'),(2,'details','hook'),(3,'details','hook')]),payload)
        self.assertEqual([e['action'] for e in result['entries']],['keep','rewrite','keep','keep'])
        self.assertEqual(result['entries'][1]['text'],'Gauge: 15 sc and 18 rows to 10 cm.')
        raw=self.reply(payload,[(2,'details','materials')],version=1)
        with self.assertRaises(ValueError):native_tools.proposal(raw,payload)
        large=self.payload(['2 balls of wool. '+('x'*2000)])
        self.assertEqual(native_tools.proposal(self.reply(large,[(0,'details','materials')]),large)['entries'],[])
        forged=copy.deepcopy(payload);forged['input']['library']['placement_options']={}
        with self.assertRaises(ValueError):native_tools.tool(forged)
        raw=self.reply(payload,[(2,'details','materials')])
        args=json.loads(raw['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
        args['entries'][payload['input']['units'][2]['target']]['text']='invent different facts'
        raw['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps(args)
        with self.assertRaises(ValueError):native_tools.proposal(raw,payload)

    def test_retained_v1_requests_keep_their_original_wire_contract(self):
        old=self.payload(['Round 1: Close with a slip stitch into the top of the initial ch-2.'],version=1)
        self.assertEqual(old['input']['library']['schema'],'stitch-import-library/1')
        native_tools.tool(old)
        unit=old['input']['units'][0]
        step={'operation':'join','source_quote':'the top of the initial ch-2','chains':2,'text':None,
              'explanation':'Keep the destination.','uncertainty':None}
        raw={'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
            'function':{'name':native_tools.NAME,'arguments':json.dumps({'format':'stitch-native-plan/1','entries':{unit['target']:step}})}}]}}]}
        self.assertEqual(native_tools.proposal(raw,old)['entries'][0]['text'],'join with slst in top of beginning 2 ch')

    def test_as_written_plan_keeps_exact_work_but_cannot_reclassify_known_rows(self):
        payload=self.payload(['Work in pattern until the piece measures 20 (24) cm.',
            'Row 1: sc in next 8 sts, place the remaining stitches on a holder.',
            'Row 2: sc in next 99 sts (99 sts).'],version=3)
        native_tools.tool(payload)
        before=copy.deepcopy(payload)
        answer=native_tools.proposal(self.reply(payload,[(0,'as_written',None),(1,'as_written',None),(2,'as_written',None)],version=3),payload)
        self.assertEqual(answer['version'],2)
        self.assertEqual([e['action'] for e in answer['entries']],['keep_work','keep_work','keep'])
        self.assertEqual([e['text'] for e in answer['entries']],[u['text'] for u in payload['input']['units']])
        self.assertEqual(payload,before)
        self.assertTrue(answer['entries'][0]['uncertainty'])
        partial=self.reply(payload,[(0,'as_written',None),(1,'as_written',None),(2,'join',None)],version=3)
        args=json.loads(partial['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
        args['entries'][payload['input']['units'][2]['target']].update(source_quote='a chain not present in the source',chains=2)
        partial['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps(args)
        checked=native_tools.proposal(partial,payload)
        self.assertEqual([e['action'] for e in checked['entries']],['keep_work','keep_work','keep'])
        self.assertIn('could not be checked',checked['entries'][-1]['explanation'])
        # A model cannot replace the source under an as-written label, or use it with an older request contract.
        forged=copy.deepcopy(answer);forged['entries'][0]['text']='Work to 99 cm.'
        with self.assertRaises(ValueError):proposals.validate(forged,payload['input']['units'],allow_work=True)
        with self.assertRaises(ValueError):proposals.validate(answer,payload['input']['units'])
        old=self.payload(['Work to 20 cm.'])
        with self.assertRaises(ValueError):native_tools.proposal(self.reply(old,[(0,'as_written',None)],version=3),old)
        labels=self.payload(['INVENTED ALDER VEST','DESIGNED BY','FINISHED MEASUREMENT\nChest','105\n115\n125\ncm'],version=3)
        declined=native_tools.proposal(self.reply(labels,[(i,'as_written',None) for i in range(len(labels['input']['units']))],version=3),labels)
        self.assertTrue(all(e['action']=='keep' for e in declined['entries']))
        self.assertTrue(all(not o['as_written'] for o in labels['input']['library']['placement_options'].values()))
        # The new profile inherits the earlier builders too, including their parser helpers.
        group=self.payload(['Round 1: [2 dc(tr), ch 2, 3 dc(tr)] in next 2chsp.'],version=3)
        kept=native_tools.proposal(self.reply(group,[(0,'shared_space',None)],version=3),group)
        self.assertEqual(kept['entries'][0]['action'],'rewrite')
        self.assertEqual(kept['entries'][0]['text'],'2 dc(tr) in next ch-2 space, ch 2, 3 dc(tr) in same ch-2 space')
        assembly=self.payload(['Sew the side seams and weave in the ends.'],version=3)
        self.assertEqual(native_tools.proposal(self.reply(assembly,[(0,'manual_step',None)],version=3),assembly)['entries'][0]['action'],'keep_work')
        cues=self.payload(['1. Insert the hook through the next bar.','YO and pull through two loops.','Shape the neck as for the front.','• YO Yarn Over Hook'],version=3)
        self.assertEqual([o['as_written'] for o in cues['input']['library']['placement_options'].values()],[True,True,True,False])
        # Older previews keep exactly their offered choices when a new cue is added.
        yo=cues['input']['units'][1]['target'];cues['input']['library']['placement_options'][yo]['as_written']=False
        native_tools.tool(cues)
        self.assertEqual(native_tools.proposal(self.reply(cues,[(1,'as_written',None)],version=3),cues)['entries'][0]['action'],'keep')

    def test_json_providers_get_the_same_source_bound_work_choice_without_tools(self):
        base=self.payload(['Work to 20 cm.','Row 1: 8 sc (8 sts).'],version=3)
        base.pop('tool_schema');base['input'].pop('library')
        payload=work_plan.prepare_json(base)
        payload['output_schema']=proposals.schema_for_payload(payload)
        schema=payload['output_schema'];self.assertEqual(schema['properties']['version']['enum'],[2])
        variants=schema['properties']['entries']['items']['anyOf']
        self.assertIn('keep_work',variants[0]['properties']['action']['enum'])
        self.assertNotIn('keep_work',variants[1]['properties']['action']['enum'])
        unit=payload['input']['units'][0]
        result={'schema':'stitch-ai-proposal','version':2,'entries':[{'target':unit['target'],'target_sha256':unit['target_sha256'],
            'action':'keep_work','text':unit['text'],'explanation':'Keep the measurement as a native work step.','uncertainty':'Stitch counts are not checked.'}]}
        self.assertEqual(proposals.for_payload(result,payload),result)
        cfg={'provider':'openai','base_url':'https://api.openai.com/v1','model':'invented','response_mode':'json_schema','output_limit':1024}
        _,_,body=providers.request(cfg,payload,None)
        self.assertNotIn('tools',body);self.assertEqual(body['text']['format']['schema'],schema)
        forged=copy.deepcopy(payload);forged['input']['work_options'][payload['input']['units'][1]['target']]=True
        with self.assertRaises(ValueError):proposals.for_payload(result,forged)
        result['entries'][0].update(target=payload['input']['units'][1]['target'],target_sha256=payload['input']['units'][1]['target_sha256'],text=payload['input']['units'][1]['text'])
        with self.assertRaises(ValueError):proposals.for_payload(result,payload)
