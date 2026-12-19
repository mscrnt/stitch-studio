"""Provider wire contracts and source-bound output; no actual model calls."""
import asyncio
import json
import unittest
import queue
from unittest import mock

import httpx

from app.ai_import import proposals,providers


class Protocol(unittest.TestCase):
    def test_prompt_example_is_readable_as_native_instructions_for_each_size(self):
        from test_native import derived
        found,_,_=derived('Sizes: S (M, L)\nCast on 8 (12, 16) sts.\n'+proposals.NORMALIZED_EXAMPLE)
        self.assertEqual(found['summary']['blocking'],0)
        row=next(item for section in found['sections'] for item in section['items'] if item['type']=='row')
        self.assertEqual(row['computed'],[8,12,16]);self.assertIn(proposals.NORMALIZED_EXAMPLE,proposals.SYSTEM)

    def test_cancelled_queued_requests_cannot_create_unbounded_threads(self):
        from app.ai_import.worker import Executor
        executor=Executor()
        with mock.patch('threading.Thread.start') as start:
            for number in range(16):executor.enqueue(str(number))
            with self.assertRaises(queue.Full):executor.enqueue('too-many')
        self.assertEqual(start.call_count,2);self.assertEqual(executor.waiting.qsize(),16)

    def test_four_wire_dialects_have_explicit_limits_and_no_tools(self):
        for name,suffix in (('openai','/responses'),('anthropic','/messages'),('openai_compatible','/chat/completions'),('ollama','/api/chat')):
            with self.subTest(provider=name):
                url,headers,body=providers.request({'provider':name,'base_url':'https://example.test/v1','model':'invented-model','output_limit':512},
                    {'system':'invented policy','input':{'units':[]}},'invented-key')
                self.assertTrue(url.endswith(suffix));self.assertEqual(body['model'],'invented-model');self.assertIs(body['stream'],False)
                self.assertNotIn('tools',body);self.assertNotIn('invented-key',json.dumps(body))
                if name=='openai':self.assertIs(body['store'],False);self.assertEqual(body['max_output_tokens'],512)
                elif name=='ollama':self.assertEqual(body['options']['num_predict'],512)
                else:self.assertEqual(body['max_tokens'],512)
                self.assertEqual(headers.get('x-api-key') if name=='anthropic' else headers.get('Authorization'),'invented-key' if name=='anthropic' else 'Bearer invented-key')
        _,headers,_=providers.request({'provider':'openai_compatible','base_url':'https://example.test','model':'invented','output_limit':512},
            {'system':'policy','input':{}},None)
        self.assertNotIn('Authorization',headers)
        source=proposals.units([{'id':'p1r1','page':1,'text':'Row 1: Knit four stitches (4 sts).\nRow 2: Purl four stitches (4 sts).'}])
        schema=proposals.output_schema(source)
        variants=schema['properties']['entries']['items']['anyOf']
        self.assertEqual([(v['properties']['target']['enum'][0],v['properties']['target_sha256']['enum'][0]) for v in variants],
                         [(u['target'],u['target_sha256']) for u in source])
        self.assertEqual(len(variants),2)
        for name in ('openai','openai_compatible','ollama'):
            with self.subTest(structured=name):
                _,_,body=providers.request({'provider':name,'base_url':'https://example.test/v1','model':'invented-model','output_limit':512,'response_mode':'json_schema'},
                    {'system':'policy','input':{'units':source},'output_schema':schema},None)
                sent=body['text']['format']['schema'] if name=='openai' else body['format'] if name=='ollama' else body['response_format']['json_schema']['schema']
                self.assertEqual(sent,schema)

    def test_completed_text_usage_and_uncertain_units_stay_distinct(self):
        fixtures=[('openai',{'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'{}'}]}],
                             'usage':{'input_tokens':20,'output_tokens':6,'input_tokens_details':{'cached_tokens':4}}}),
                  ('anthropic',{'stop_reason':'end_turn','content':[{'type':'text','text':'{}'}],
                                'usage':{'input_tokens':20,'output_tokens':6,'cache_creation_input_tokens':2}}),
                  ('openai_compatible',{'choices':[{'finish_reason':'stop','message':{'content':'{}'}}],'usage':{'prompt_tokens':20,'completion_tokens':6}}),
                  ('ollama',{'done':True,'message':{'content':'{}'},'prompt_eval_count':20,'eval_count':6,'total_duration':1000000})]
        for name,data in fixtures:
            with self.subTest(provider=name):
                self.assertEqual(providers.output(name,data),'{}');used=providers.usage(name,data)
                self.assertEqual(used['output_tokens'],6);self.assertEqual(used['input_tokens'],22 if name=='anthropic' else 20)
                self.assertEqual(bool(used['unpriced_units']),name!='openai_compatible')
        self.assertIsNone(providers.usage('openai',{'usage':{'input_tokens':True,'output_tokens':0}}))
        self.assertIsNone(providers.usage('anthropic',{'usage':{'input_tokens':2}}))
        nullable=providers.usage('openai_compatible',{'usage':{'prompt_tokens':20,'completion_tokens':6,
            'prompt_tokens_details':None,'completion_tokens_details':{'reasoning_tokens':None}}})
        self.assertIsNotNone(nullable)
        self.assertEqual(nullable['input_tokens'],20);self.assertEqual(nullable['output_tokens'],6)
        self.assertGreater(nullable['unpriced_units']['unknown_details'],0)
        for name,data in [('openai',{'status':'incomplete'}),('anthropic',{'stop_reason':'max_tokens'}),
                          ('ollama',{'done':True,'done_reason':'length'}),('openai_compatible',{'choices':[{'finish_reason':'tool_calls'}]})]:
            with self.assertRaises(providers.Refused):providers.output(name,data)

    def test_exact_source_targets_and_closed_shape_are_required(self):
        source=proposals.units([{'id':'p1r1','page':1,'text':'Row 1: Knit four stitches (4 sts).'}])
        unit=source[0];good={'schema':'stitch-ai-proposal','version':1,'entries':[{'target':unit['target'],'target_sha256':unit['target_sha256'],
            'action':'rewrite','text':'Row 1: k4 (4 sts).','explanation':'Same four stitches.','uncertainty':None}]}
        self.assertEqual(proposals.validate(good,source),good)
        kept={**good,'entries':[{**good['entries'][0],'action':'keep','text':unit['text']}]}
        self.assertEqual(proposals.validate(kept,source),kept)
        with self.assertRaises(proposals.Invalid):proposals.validate({**kept,'entries':[{**kept['entries'][0],'text':'changed wording'}]},source)
        for change in ({'target_sha256':'0'*64},{'target':'somewhere-else'},{'action':'exclude'},{'text':''},{'tools':[]}):
            with self.assertRaises(proposals.Invalid):proposals.validate({**good,'entries':[{**good['entries'][0],**change}]},source)
        with self.assertRaises(proposals.Invalid):proposals.validate({**good,'entries':good['entries']*2},source)
        with self.assertRaises(proposals.Invalid):proposals.validate({**good,'version':True},source)

    def test_transport_pins_public_peer_and_refuses_private_peer_before_auth(self):
        async def check():
            factory=httpx.AsyncClient;seen=[]
            def serve(request):
                seen.append(request)
                self.assertEqual(request.url.host,'93.184.216.34');self.assertEqual(request.headers['host'],'provider.example.test')
                self.assertEqual(request.extensions['sni_hostname'],'provider.example.test')
                return httpx.Response(200,headers={'Content-Type':'application/json'},stream=httpx.ByteStream(b'{"choices":[]}'))
            def client(**kwargs):
                self.assertIs(kwargs['verify'],True);self.assertIs(kwargs['trust_env'],False);self.assertIs(kwargs['follow_redirects'],False)
                return factory(**kwargs,transport=httpx.MockTransport(serve))
            cfg={'provider':'openai_compatible','base_url':'https://provider.example.test','model':'invented','output_limit':512,'billing':'hosted'}
            with mock.patch.object(providers,'resolve',return_value=['93.184.216.34']),mock.patch.object(httpx,'AsyncClient',side_effect=client):
                await providers.send(cfg,{'system':'policy','input':{}},'invented-key',False)
            self.assertEqual(len(seen),1)
            with mock.patch.object(providers,'resolve',return_value=['127.0.0.1']),mock.patch.object(httpx,'AsyncClient') as forbidden:
                with self.assertRaises(providers.Refused):await providers.send(cfg,{'system':'policy','input':{}},'invented-key',False)
                forbidden.assert_not_called()
            redirect=factory(transport=httpx.MockTransport(lambda request:httpx.Response(302,headers={'Location':'https://elsewhere.test'})))
            with mock.patch.object(providers,'resolve',return_value=['93.184.216.34']),mock.patch.object(httpx,'AsyncClient',return_value=redirect):
                with self.assertRaises(providers.Refused):await providers.send(cfg,{'system':'policy','input':{}},'invented-key',False)
        asyncio.run(check())
