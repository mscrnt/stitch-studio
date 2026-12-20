"""Provider wire contracts and source-bound output; no actual model calls."""
import asyncio
import json
import unittest
import queue
from unittest import mock

import httpx

from app.ai_import import proposals,providers


def image_payload():
    import base64,hashlib,io
    from PIL import Image
    records=[]
    for page,colour in ((1,'red'),(2,'blue')):
        picture=Image.new('RGB',(8,6),colour);out=io.BytesIO();picture.save(out,format='PNG');data=out.getvalue()
        records.append({'page':page,'crop':[0,0,1,1],'source_sha256':'3'*64,'image':{
            'width':8,'height':6,'size':len(data),'sha256':hashlib.sha256(data).hexdigest(),'base64':base64.b64encode(data).decode()}})
    return {'system':'Invented JSON instruction policy','images':records,'input':{'units':[], 'scope':{'text_only':False},
        'source_images':[{**{k:r[k] for k in ('page','crop','source_sha256')},
            **{k:r['image'][k] for k in ('sha256','size','width','height')}} for r in records]}}


class Protocol(unittest.TestCase):
    def test_native_tool_plan_builds_joins_and_groups_without_losing_source_operands(self):
        from app.ai_import import native_tools
        def payload(text,profile='community-en/3'):
            units=proposals.units([{'id':'p1r1','page':1,'text':text}],craft='crochet',profile=profile)
            return native_tools.prepare({'system':'unused','input':{'parser_profile':profile,
                'settings':{'craft':'crochet','terminology':'us','language':'en'},'units':units}})
        def reply(p,**changes):
            unit=p['input']['units'][0]
            step={'operation':'join','source_quote':'the top of the initial ch-2','chains':2,
                  'text':None,'explanation':'Keep the beginning-chain destination.','uncertainty':None,**changes}
            target=step.pop('target',unit['target'])
            args=json.dumps({'format':'stitch-native-plan/1','entries':{target:step}})
            return {'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
                'function':{'name':native_tools.NAME,'arguments':args}}]}}]}
        p=payload('Round 1: 5 hdc in ring, Close this round with a slip stitch into the top of the initial ch-2 (6 sts).')
        original=__import__('copy').deepcopy(p)
        made=native_tools.proposal(reply(p),p)
        self.assertEqual(made['entries'][0]['text'],'join with slst in top of beginning 2 ch')
        self.assertEqual(p,original)
        duplicate=reply(p)
        args=duplicate['choices'][0]['message']['tool_calls'][0]['function']['arguments']
        duplicate['choices'][0]['message']['tool_calls'][0]['function']['arguments']=args.replace('"entries": {','"entries": {}, "entries": {')
        with self.assertRaises(ValueError):native_tools.proposal(duplicate,p)
        for changes in ({'chains':3},{'chains':True},{'source_quote':'another beginning ch-2'},
                        {'target':'unknown'},{'text':'omit the beginning chain'}):
            with self.subTest(refused=changes),self.assertRaises(ValueError):native_tools.proposal(reply(p,**changes),p)
        p=payload('Round 1: [2 dc(tr), ch 2, 3 dc(tr)] in next 2chsp.')
        made=native_tools.proposal(reply(p,operation='shared_space',source_quote=None,chains=None),p)
        self.assertEqual(made['entries'][0]['text'],'2 dc(tr) in next ch-2 space, ch 2, 3 dc(tr) in same ch-2 space')
        each=payload('Round 1: [2 dc(tr), ch 2, 3 dc(tr)] in each 2chsp.')
        with self.assertRaises(ValueError):native_tools.proposal(reply(each,operation='shared_space',source_quote=None,chains=None),each)
        unsupported=native_tools.proposal(reply(p,operation='rewrite',source_quote=None,chains=None,text='do a mysterious stitch'),p)
        self.assertEqual(unsupported['entries'][0]['action'],'keep')
        self.assertEqual(unsupported['entries'][0]['text'],p['input']['units'][0]['text'])
        self.assertIn('Kept the original wording',unsupported['entries'][0]['explanation'])
        self.assertTrue(unsupported['entries'][0]['uncertainty'])
        for original,wording in (('Chain two.','Chain 2.'),('Repeat round one twice.','Rep round 1 2 times.')):
            with self.subTest(valid_instruction=wording):
                p=payload(original)
                made=native_tools.proposal(reply(p,operation='rewrite',source_quote=None,chains=None,text=wording),p)
                self.assertEqual(made['entries'][0]['action'],'rewrite')
                self.assertEqual(made['entries'][0]['text'],wording)
        latest=payload('Round 1: Close with a slip stitch into the top of the initial ch-2.','community-en/4')
        group=latest['input']['library']['examples'][-1]['clauses'][0]
        self.assertEqual(group['type'],'repeat');self.assertEqual(group['mode'],'to_end')
        self.assertEqual([op['target']['where'] for op in group['body'] if op['name']!='ch'],['next','same'])
        self.assertEqual(native_tools.proposal(reply(latest),latest)['entries'][0]['text'],'join with slst in top of beginning 2 ch')
        wrapped=payload('Round 1: [2 dc(tr),\nch 2, 3 dc(tr)]\nin each ch-2 space, Close with a slip stitch into the top of the initial ch-2.','community-en/5')
        unit,=wrapped['input']['units']
        self.assertEqual(unit['text'],'Close with a slip stitch into the top of the initial ch-2')
        self.assertTrue(unit['fragment']['statement_text'].startswith('Round 1: [2 dc(tr),\nch 2'))
        suggestion=native_tools.proposal(reply(wrapped),wrapped)['entries'][0]
        from app.ai_import.fragments import Fragment,patch
        bound=Fragment.model_validate(unit['fragment']).bind(unit)
        changed=patch(bound.statement_text,[(bound,suggestion['text'])])
        self.assertTrue(changed.startswith('Round 1: [2 dc(tr),\nch 2, 3 dc(tr)]\nin each ch-2 space,'))
        from app.native import document
        import native_fixtures as nf
        source=nf.manifest_of('US terms.\nMagic ring.\n'+changed);info=nf.info_of(source)
        converted=document.derive(source,info,document.empty_review('crochet','en','us',profile='community-en/5'))
        document.validate(converted,source,info)
        self.assertTrue(converted['summary']['approvable'],converted['diagnostics'])
        loop_source='Row 1: Please work Sc(dc) through back loops for this whole row.'
        for profile,action in (('community-en/5','keep'),('community-en/6','rewrite')):
            p=payload(loop_source,profile)
            proposed=native_tools.proposal(reply(p,operation='rewrite',source_quote=None,chains=None,text='sc(dc) blo to end'),p)
            self.assertEqual(proposed['entries'][0]['action'],action)
            if action=='rewrite':
                unit,=p['input']['units'];bound=Fragment.model_validate(unit['fragment']).bind(unit)
                changed=patch(bound.statement_text,[(bound,proposed['entries'][0]['text'])])
                source=nf.manifest_of('Chain 8.\n'+changed);info=nf.info_of(source)
                converted=document.derive(source,info,document.empty_review('crochet','en','us',profile=profile))
                document.validate(converted,source,info);self.assertTrue(converted['summary']['approvable'])
                row=next(i for s in converted['sections'] for i in s['items'] if i['type']=='row')
                self.assertEqual(row['clauses'][0]['loop'],'back');self.assertEqual(row['computed'],[8])

    def test_native_tools_are_explicit_strict_single_call_and_thinking_is_optional(self):
        from app.ai_import import native_tools,values
        connection={'name':'Invented tools','provider':'openai_compatible','base_url':'https://provider.example.test/v1',
            'model':'invented','billing':'hosted','currency':'USD','input_rate':'0.1','output_rate':'0.2','rate_date':'2026-12-19',
            'output_limit':512,'enabled':True,'response_mode':'native_tools','thinking':'off'}
        cfg=values.connection(connection)
        source=proposals.units([{'id':'p1r1','page':1,'text':'Row 1: Knit four stitches (4 sts).'}],craft='knitting',profile='community-en/3')
        payload=native_tools.prepare({'system':'unused','input':{'parser_profile':'community-en/3',
            'settings':{'craft':'knitting','language':'en','terminology':'us'},'units':source}})
        _,_,body=providers.request(cfg,payload,None)
        tool,=body['tools'];self.assertIs(tool['function']['strict'],True)
        self.assertEqual(body['tool_choice']['function']['name'],native_tools.NAME)
        self.assertFalse(body['parallel_tool_calls']);self.assertFalse(body['stream'])
        self.assertEqual(body['chat_template_kwargs'],{'enable_thinking':False})
        self.assertNotIn('response_format',body)
        self.assertIn('library',json.loads(body['messages'][1]['content']))
        variants=tool['function']['parameters']['$defs']['Step']['anyOf']
        self.assertEqual([v['properties']['operation']['enum'][0] for v in variants],['join','shared_space','rewrite','keep'])
        slots=tool['function']['parameters']['properties']['entries']
        self.assertEqual(slots['required'],[u['target'] for u in source]);self.assertFalse(slots['additionalProperties'])
        self.assertEqual(list(slots['properties']),[u['target'] for u in source])
        self.assertEqual(variants[1]['properties']['source_quote'],{'type':'null'})
        self.assertEqual(variants[1]['properties']['text'],{'type':'null'})
        _,_,default=providers.request({**cfg,'thinking':'default'},payload,None)
        self.assertNotIn('chat_template_kwargs',default)
        with self.assertRaises(ValueError):values.connection({**connection,'provider':'anthropic'})
        with self.assertRaises(ValueError):values.connection({**connection,'thinking':'guessed'})
        with self.assertRaises(ValueError):providers.request(cfg,{**payload,'tool_schema':{}},None)

    def test_unread_fragments_preserve_known_work_and_only_patch_their_source(self):
        from app.ai_import.fragments import Fragment,Changed,patch
        text='Row 1: k2, Knit two stitches, Purl two stitches, k2 (8 sts).'
        units=proposals.units([{'id':'p1r1','page':1,'text':text}],craft='knitting')
        self.assertEqual([u['text'] for u in units],['Knit two stitches','Purl two stitches'])
        first,second=(Fragment.model_validate(u['fragment']).bind(u) for u in units)
        self.assertEqual(patch(text,[(first,'k2'),(second,'p2')]),'Row 1: k2, k2, p2, k2 (8 sts).')
        manual=text.replace('k2,','knit 2,',1)
        changed=patch(manual,[(first,'k2')]);finished=patch(changed,[(second,'p2')])
        self.assertEqual(finished,'Row 1: knit 2, k2, p2, k2 (8 sts).')
        with self.assertRaises(Changed):patch(finished,[(first,'k3')])
        with self.assertRaises(Changed):patch(text,[(first,'k2'),(first,'k3')])
        with self.assertRaises(Changed):patch(text,[(first,'k'*2000)])
        with self.assertRaises(ValueError):Fragment.model_validate({**units[0]['fragment'],'start':True})
        duplicate=text+' '+units[0]['text']
        ambiguous=Fragment(statement_target=first.statement_target,statement_sha256=__import__('hashlib').sha256(duplicate.encode()).hexdigest(),
                           statement_text=duplicate,start=first.start,end=first.end)
        with self.assertRaises(Changed):patch(duplicate+' human note',[(ambiguous,'k2')])
        proposal={'schema':'stitch-ai-proposal','version':1,'entries':[{'target':units[0]['target'],'target_sha256':units[0]['target_sha256'],
            'action':'keep_prose','text':units[0]['text'],'explanation':'Clear prose','uncertainty':None}]}
        with self.assertRaises(proposals.Invalid):proposals.validate(proposal,units)
        from test_native import derived
        from app.native import document
        wording='Round 1: ch 3 (counts as a st), 2 dc(tr) in ring, ch 1, [2 dc(tr), ch 1] 4 times in ring, sl st to join, turn.'
        review=document.empty_review('crochet','en','us',profile='community-en/2')
        before,manifest,info=derived(wording,review=review)
        selected=next(u for u in proposals.units(before['source']['regions'],craft='crochet') if u['text'].startswith('['))
        binding=Fragment.model_validate(selected['fragment']).bind(selected)
        rewritten=patch(binding.statement_text,[(binding,'[2 dc(tr) in ring, ch 1] 4 times')])
        review['corrections'].append({'id':'chosen-fragment','target':binding.statement_target,'target_sha256':binding.statement_sha256,
                                    'text':rewritten,'reason':'Keep the repeat and its ring destination.'})
        after=document.derive(manifest,info,review);document.validate(after,manifest,info)
        def clauses(doc):
            stack=[c for s in doc['sections'] for n in s['items'] for c in n.get('clauses',[])];out=[]
            while stack:
                c=stack.pop();out.append(c)
                if c['type']=='repeat':stack.extend(c['body'])
            return out
        self.assertEqual([sum(c['type']=='op' for c in clauses(d)) for d in (before,after)],[4,6])
        self.assertEqual([c['text'] for c in clauses(after) if c['type']=='unknown'],['sl st to join'])
        self.assertEqual(before['source'],after['source']);self.assertFalse(after['summary']['approvable'])

    def test_page_furniture_never_removes_unmarked_body_or_detected_work(self):
        from app.ai_import import page_furniture
        cases=[('header_candidate','Invented Studio',False),('footer_candidate','More at example.test',False),
               ('page_number_candidate','Page 3 / 8',False),('page_number_candidate','24',True),
               ('footer_candidate','Repeat row 2 until the piece fits.',True),('header_candidate','Row 3: k4.',True),
               ('header_candidate','Gauge: 20 sts per 10 cm.',True),('body','Page 3 / 8',True),('margin','3',True),
               ('header_candidate','SLEEVES',True),('footer_candidate','32 (36, 40) cm',True)]
        regions=[{'id':str(i),'page':3,'kind':kind,'text':text} for i,(kind,text,_) in enumerate(cases)]
        original=__import__('copy').deepcopy(regions);kept,count=page_furniture.select(regions)
        self.assertEqual([r['id'] for r in kept],[str(i) for i,(_,_,keep) in enumerate(cases) if keep]);self.assertEqual(count,3)
        self.assertEqual(regions,original)

    def test_prompt_example_is_readable_as_native_instructions_for_each_size(self):
        from test_native import derived
        from app.native import document
        found,_,_=derived('Sizes: S (M, L)\nCast on 8 (12, 16) sts.\n'+proposals.NORMALIZED_EXAMPLE)
        self.assertEqual(found['summary']['blocking'],0)
        row=next(item for section in found['sections'] for item in section['items'] if item['type']=='row')
        self.assertEqual(row['computed'],[8,12,16]);self.assertIn(proposals.NORMALIZED_EXAMPLE,proposals.SYSTEM)
        for source,rewritten in proposals.NATIVE_EXAMPLES:
            review=document.empty_review('crochet','en','us',profile='community-en/2')
            before,_,_=derived(source,review=review);after,_,_=derived(rewritten,review=review)
            self.assertGreater(before['summary']['blocking'],0)
            self.assertEqual(after['summary']['blocking'],0,after['diagnostics'])
            self.assertEqual(after['summary']['characters']['unresolved'],0)
            clauses=[c for s in after['sections'] for n in s['items'] for c in n.get('clauses',[])]
            ops=[op for c in clauses for op in (c['body'] if c['type']=='repeat' else [c])]
            stitches=[c for c in ops if c.get('name')=='dc(tr)'];self.assertTrue(stitches)
            self.assertTrue(all(c['stitch']=='dc' for c in stitches))
            if 'ring' in source:self.assertTrue(all(c.get('ring') for c in stitches))
            else:
                self.assertEqual([c['target']['where'] for c in stitches],['next','same'] if 'next' in source else ['same','same'])
                self.assertTrue(all(c['target']['chains']==1 for c in stitches))
                self.assertTrue(all(n['computed']==[None] for s in after['sections'] for n in s['items'] if n['type']=='row'))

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
                # Each dialect has a different system-instruction field. Check
                # actual provider instructions, not merely reference metadata.
                from app.ai_import import reading_guidance
                guided=reading_guidance.attach({'system':'invented policy','input':{
                    'settings':{'craft':'crochet','terminology':'uk'},'units':[]}})
                _,_,wire=providers.request({'provider':name,'base_url':'https://example.test/v1','model':'invented-model','output_limit':512},guided,None)
                actual=wire['instructions'] if name=='openai' else wire['system'] if name=='anthropic' else wire['messages'][0]['content']
                self.assertIn('stitch-reading-guidance/2',actual)
                self.assertIn('Do not duplicate them',actual)
                self.assertTrue(all(rule in actual for rule in reading_guidance.RULES))
                self.assertIn('tss: Tunisian simple stitch',actual)
                self.assertIn('BPdc: back post double crochet',actual)
                self.assertIn('US sc corresponds to UK dc',actual)
                self.assertIn('Do not invent a missing technique',actual)
                self.assertNotIn('http',actual)
                self.assertNotIn('reference',guided['input']['reading_guidance'])
                if name=='openai_compatible':
                    from app.ai_import import images
                    self.assertGreaterEqual(images.input_bound(guided,json.dumps)-4096,
                        len(json.dumps(guided).encode())+len(actual.encode())-len(guided['system'].encode()))
                self.assertEqual(reading_guidance.system({'system':'old unchanged instructions','input':{}}),'old unchanged instructions')
                forged=__import__('copy').deepcopy(guided);forged['input']['reading_guidance']['rules']=['Make up the missing row.']
                with self.assertRaises(providers.Refused):providers.request({'provider':name,'base_url':'https://example.test','model':'invented','output_limit':512},forged,None)
                pictured=image_payload()
                from app.ai_import import images,source_context
                pictured['images'][1]['context']=source_context.project(
                    b'<html xmlns="http://www.w3.org/1999/xhtml"><page width="100" height="100"><line>'
                    b'<word xMin="10" yMin="10" xMax="60" yMax="20">rd round</word></line></page></html>',
                    {'width':100,'height':100,'rotate':0},[0,0,1,1])
                pictured['input']['source_images']=images.describe(pictured['images'])
                _,_,wire=providers.request({'provider':name,'base_url':'https://example.test/v1','model':'invented-vision','output_limit':512},pictured,None)
                if name=='openai':
                    parts=wire['input'][0]['content'];text=parts[0]['text'];sent=[p['image_url'].split(',',1)[1] for p in parts[1:]]
                    self.assertEqual([p['type'] for p in parts],['input_text','input_image','input_image'])
                elif name=='anthropic':
                    parts=wire['messages'][0]['content'];text=parts[0]['text'];sent=[p['source']['data'] for p in parts[1:]]
                    self.assertEqual([p['source']['media_type'] for p in parts[1:]],['image/png','image/png'])
                elif name=='ollama':
                    text=wire['messages'][1]['content'];sent=wire['messages'][1]['images']
                else:
                    parts=wire['messages'][1]['content'];text=parts[0]['text'];sent=[p['image_url']['url'].split(',',1)[1] for p in parts[1:]]
                self.assertEqual(sent,[r['image']['base64'] for r in pictured['images']])
                self.assertEqual(json.loads(text),pictured['input'])
                self.assertNotIn('base64',text)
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

    def test_saved_guidance_keeps_its_version_and_new_glossaries_are_craft_specific(self):
        from copy import deepcopy
        from app.ai_import import reading_guidance
        settings={'craft':'crochet','terminology':'uk'}
        old={'system':'saved instructions','input':{'settings':settings,'reading_guidance':{
            'schema':'stitch-reading-guidance/1','terminology':'uk','rules':list(reading_guidance.RULES)}}}
        before=deepcopy(old)
        self.assertEqual(reading_guidance.attach(old),before)
        self.assertEqual(reading_guidance.system(old),'saved instructions\nCrochet pattern interpretation rules (stitch-reading-guidance/1):\n'+'\n'.join(reading_guidance.RULES))
        # Pinned from the released v1 wording, not rebuilt from today's rules.
        self.assertEqual(__import__('hashlib').sha256(reading_guidance.system(old).encode()).hexdigest(),
            '1bbc359f243f31f72ad96bc010442f65b0aeafffd77c99d22fb3ba5bdeb934bc')
        self.assertEqual(old,before)
        knit=reading_guidance.attach({'system':'knit policy','input':{'settings':{'craft':'knitting','terminology':'not_applicable'}}})
        actual=reading_guidance.system(knit)
        self.assertIn('BO: bind off',actual);self.assertNotIn('bo: bobble',actual)
        self.assertIn('Do not substitute standard body measurements',actual)
        self.assertNotIn('turning chains normally',actual)
        crochet=reading_guidance.attach({'system':'crochet policy','input':{'settings':settings}})
        self.assertIn('bo: bobble',reading_guidance.system(crochet));self.assertNotIn('BO: bind off',reading_guidance.system(crochet))
        for guide in (None,[],{'schema':[]},{'schema':'stitch-reading-guidance/999'},
                {**deepcopy(crochet['input']['reading_guidance']),'glossary':{'crochet_us':{'CL':'always three stitches'}}}):
            forged={**crochet,'input':{**crochet['input'],'reading_guidance':guide}}
            with self.subTest(guide=guide),self.assertRaises(proposals.Invalid):reading_guidance.system(forged)
        crochet['input']['reading_guidance']['glossary']['crochet_us']['bo']='not a bobble'
        self.assertIn('bo: bobble',reading_guidance.system(reading_guidance.attach({'system':'policy','input':{'settings':settings}})))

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
        self.assertEqual(proposals.validate({**good,'entries':[]},source)['entries'],[])
        many=proposals.units([{'id':'p1r2','page':1,'text':'\n'.join(f'Row {n}: k4.' for n in range(1,16))}])
        first,scope=proposals.batch(many);rest,tail=proposals.batch(many,scope['last']+1)
        self.assertEqual(scope,{'first':1,'last':12,'total':15});self.assertEqual(tail,{'first':13,'last':15,'total':15})
        self.assertEqual([(u['target'],u['target_sha256']) for u in first+rest],[(u['target'],u['target_sha256']) for u in many])
        for start,count in ((True,12),(0,12),(16,12),(1,False),(1,33)):
            with self.assertRaises(proposals.Invalid):proposals.batch(many,start,count)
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
