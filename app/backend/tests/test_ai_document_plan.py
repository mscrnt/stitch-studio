"""Whole-source organization is source-bound and does not replace unread stitch work."""
import copy
import json
import unittest

from app.ai_import import document_plan, native_tools, proposals
from app.native import document
import native_fixtures as nf


class DocumentPlan(unittest.TestCase):
    def payload(self, texts, version=2):
        regions=[{'id':f'p1r{i}','page':1,'text':text} for i,text in enumerate(texts,1)]
        units=proposals.units(regions,craft='crochet',profile='community-en/6')
        return native_tools.prepare({'system':'unused','input':{'parser_profile':'community-en/6',
            'settings':{'craft':'crochet','language':'en','terminology':'us'},'units':units}},version=version)

    def reply(self,payload,choices,version=2):
        entries={u['target']:None for u in payload['input']['units']}
        for index,operation,field in choices:
            entries[payload['input']['units'][index]['target']]={'operation':operation,'field':field,'text':None,
              'source_quote':None,'chains':None,'explanation':'Keep the source facts and instructions intact.','uncertainty':None}
        return {'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
            'function':{'name':native_tools.NAME,'arguments':json.dumps({'format':f'stitch-native-plan/{version}','entries':entries})}}]}}]}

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

    def test_known_work_wrong_arguments_and_versions_cannot_be_reclassified(self):
        payload=self.payload(['Round 1: 4 sc in ring.','15 sc and 18 rows to 10 cm.','2 balls of wool.'])
        result=native_tools.proposal(self.reply(payload,[(0,'manual_step',None),(1,'details','gauge'),(2,'details','hook')]),payload)
        self.assertEqual([e['action'] for e in result['entries']],['keep','rewrite','keep'])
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
