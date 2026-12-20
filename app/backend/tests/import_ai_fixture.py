"""Invented provider replies only. No external requests, models or stored source bodies."""
import base64
import hashlib
import json
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer


class Provider(BaseHTTPRequestHandler):
    seen=[]
    def log_message(self,*args):pass
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.seen.append({'path':self.path,'model':body['model']})
        if body['model']=='stall':time.sleep(8)
        if body['model']=='reject':self.send_error(429);return
        content=body['input'] if 'input' in body else body['messages'][-1]['content']
        if isinstance(content,list) and content and 'role' in content[0]:content=content[0]['content']
        if isinstance(content,list):
            text=next(p['text'] for p in content if p['type'] in ('text','input_text'))
            encoded=[p['image_url']['url'].split(',',1)[1] if p['type']=='image_url' else p['image_url'].split(',',1)[1]
                     if p['type']=='input_image' else p['source']['data'] for p in content if p['type'] in ('image_url','input_image','image')]
            self.seen[-1]['image_hashes']=[hashlib.sha256(base64.b64decode(p,validate=True)).hexdigest() for p in encoded]
            supplied=json.loads(text)
        else:supplied=json.loads(content)
        if supplied.get('reading_guidance'):
            system=body.get('instructions',body.get('system',body.get('messages',[{}])[0].get('content','')))
            assert supplied['reading_guidance']['schema'] in system
            assert all(rule in system for rule in supplied['reading_guidance']['rules'])
            self.seen[-1]['reading_guidance']=supplied['reading_guidance']['schema']
        if supplied.get('source_images'):
            self.seen[-1]['context_hashes']=[hashlib.sha256(json.dumps(r['context'],sort_keys=True).encode()).hexdigest()
                if 'context' in r else None for r in supplied['source_images']]
        slots=supplied.get('library',{}).get('schema')=='stitch-import-library/14'
        sequence=supplied.get('library',{}).get('schema') in ('stitch-import-library/13','stitch-import-library/14')
        interpreted=supplied.get('library',{}).get('schema') in ('stitch-import-library/12','stitch-import-library/13','stitch-import-library/14')
        symbols=supplied.get('library',{}).get('schema') in ('stitch-import-library/11','stitch-import-library/12','stitch-import-library/13','stitch-import-library/14')
        grounded=supplied.get('library',{}).get('schema') in ('stitch-import-library/10','stitch-import-library/11','stitch-import-library/12','stitch-import-library/13','stitch-import-library/14')
        if grounded and 'response_format' in body:
            expected=body['response_format']['json_schema']['schema']['properties']['entries']
            assert expected['required']==[u['target'] for u in supplied['units']]
            assert set(expected['properties'])==set(expected['required'])
        elif body['model']=='structured':
            expected=body['response_format']['json_schema']['schema']['properties']['entries']['items']['anyOf']
            assert [(v['properties']['target']['enum'][0],v['properties']['target_sha256']['enum'][0]) for v in expected]==[(u['target'],u['target_sha256']) for u in supplied['units']]
        entries=[{'target':u['target'],'target_sha256':u['target_sha256'],'action':'rewrite',
                  'text':u['text'].replace('Knit four stitches','k4'),'explanation':'Spell the same four stitches in standard notation.','uncertainty':None} for u in supplied['units']]
        if body['model']=='forged':entries[0]['target_sha256']='0'*64
        if body['model']=='keep-all':
            for entry,unit in zip(entries,supplied['units']):entry.update(action='keep_prose',text=unit['text'])
        if body['model']=='no-changes':entries=[]
        if body['model']=='fragments':
            for entry in entries:entry['text']=entry['text'].replace('Knit two stitches','k2').replace('Purl two stitches','p2')
        if body['model']=='joins':
            entries=[{**entry,'text':'join with slst in top of beginning 2 ch'} for entry in entries if entry['text'].startswith('Close this round')]
        proposal=json.dumps({'schema':'stitch-ai-proposal','version':supplied.get('proposal_version',1),'entries':entries})
        if grounded:
            selected={}
            for unit in supplied['units']:
                framed=supplied['library']['source_frames'][unit['target']]
                text=unit['text'].replace('Knit four stitches','k4')
                construction=symbols and supplied['library']['source_constructions'][unit['target']]
                if construction:text=None
                elif framed:
                    text='5 sc in third ch from hook' if body['model']=='source-frame' else 'k4'
                selected[unit['target']]={'operation':'symbols' if construction else 'body' if framed else 'rewrite','text':text,
                    'explanation':'Keep the working instruction; source framing is retained by the app.','uncertainty':None}
                if interpreted and body['model']=='custom-work':
                    if framed and 'Z' in unit['text']:
                        selected[unit['target']].update(operation='manual_body',text='sc 2, make 1 petal stitch, sc 2')
                    elif 'fragment' in unit:
                        selected[unit['target']].update(operation='manual_rewrite',text=unit['text'].replace('add 1','make 1'))
                if sequence and body['model']=='qualified-sequence' and framed:
                    selected[unit['target']].update(operation='body',text=framed['body'].replace('4X','4 sc'))
            form='stitch-native-plan/14' if slots else 'stitch-native-plan/13' if sequence else 'stitch-native-plan/12' if interpreted else 'stitch-native-plan/11' if symbols else 'stitch-native-plan/10'
            if slots and body['model']=='source-slots':
                definitions={e['text']:e['id'] for e in supplied['library']['source_techniques']}
                for unit in supplied['units']:
                    template=supplied['library']['operator_templates'][unit['target']]
                    if template:
                        bindings={s['id']:definitions['slip stitch' if s['quantity'] else 'crochet 1 slip stitch into the previous slip stitch']
                            for s in template['slots'] if s['text'] is None}
                        selected[unit['target']]={'operation':'source_slots','bindings':bindings,
                            'explanation':'Keep known source work in order; bind distinct source definitions only.','uncertainty':None}
                    elif not supplied['library']['source_constructions'][unit['target']]:
                        selected[unit['target']]={'operation':'keep','text':None,'explanation':'Keep the remaining source for review.','uncertainty':None}
            proposal=json.dumps({'format':form,'entries':selected})
            if symbols and body['model']=='no-source-wording':
                entries=dict.fromkeys(selected)
                if interpreted:
                    schema=body['response_format']['json_schema']['schema'] if 'response_format' in body else body['tools'][0]['function']['parameters']
                    for target in entries:
                        if {'type':'null'} not in schema['properties']['entries']['properties'][target]['anyOf']:
                            entries[target]={'operation':'keep','text':None,'explanation':'No new wording; keep this source for review.','uncertainty':None}
                proposal=json.dumps({'format':form,'entries':entries})
        if self.path.endswith('/responses'):
            answer={'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':proposal}]}],
                    'usage':{'input_tokens':20,'output_tokens':6}}
        elif self.path.endswith('/messages'):
            answer={'stop_reason':'end_turn','content':[{'type':'text','text':proposal}],'usage':{'input_tokens':20,'output_tokens':6}}
        elif self.path.endswith('/api/chat'):
            answer={'done':True,'done_reason':'stop','message':{'content':proposal},'prompt_eval_count':20,'eval_count':6,'total_duration':1000000}
        else:
            answer={'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':proposal}}],
                    'usage':{'prompt_tokens':20,'completion_tokens':6}}
        if body['model']=='native-tools' and grounded:
            tool,=body['tools'];assert tool['function']['strict'] is True
            assert body['tool_choice']['function']['name']=='plan_native_import'
            answer['choices']=[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function',
                'function':{'name':'plan_native_import','arguments':proposal}}]}}]
        if body['model']=='native-tools' and not grounded:
            tool,=body['tools'];assert tool['function']['strict'] is True
            assert body['tool_choice']['function']['name']=='plan_native_import'
            assert body['chat_template_kwargs']=={'enable_thinking':False}
            assert supplied['library']['parser_profile']==supplied['parser_profile'] and supplied['parser_profile'] in ('community-en/3','community-en/4','community-en/5','community-en/6','community-en/7','community-en/8','community-en/9','community-en/10','community-en/11','community-en/12')
            steps={u['target']:None for u in supplied['units']}
            placements=supplied['library']['schema']=='stitch-import-library/8'
            role_plan=supplied['library']['schema']=='stitch-import-library/6' or placements
            section_plan=supplied['library']['schema'] in ('stitch-import-library/5','stitch-import-library/6') or placements
            reference_plan=supplied['library']['schema'] in ('stitch-import-library/4','stitch-import-library/5','stitch-import-library/6') or placements
            work_plan=supplied['library']['schema'] in ('stitch-import-library/3','stitch-import-library/4','stitch-import-library/5','stitch-import-library/6') or placements
            document_plan=supplied['library']['schema'] in ('stitch-import-library/2','stitch-import-library/3','stitch-import-library/4','stitch-import-library/5','stitch-import-library/6') or placements
            for unit in supplied['units']:
                field=None
                if unit['text'].startswith('Close this round'):
                    operation='join';quote='the top of the initial ch-2';chains=2
                elif unit['text'].startswith('['):operation='shared_space';quote=None;chains=None
                elif document_plan and unit['text'].startswith('2 balls'):operation='details';field='materials';quote=None;chains=None
                elif document_plan and unit['text'].startswith('13 sts'):operation='details';field='gauge';quote=None;chains=None
                elif document_plan and unit['text'].startswith('Sew '):operation='manual_step';quote=None;chains=None
                elif work_plan and (unit['text'].startswith('Work in pattern') or unit['text'].startswith('place the remaining')):
                    operation='as_written';quote=None;chains=None
                elif reference_plan and unit['text'].startswith(('Finished width','This sample uses')):
                    operation='reference';quote=None;chains=None
                elif section_plan and unit['text']=='SHOULDER STRIP':operation='heading';quote=None;chains=None
                elif role_plan and supplied['library']['placement_options'][unit['target']]['reference']:
                    operation='reference';quote=None;chains=None
                elif role_plan and supplied['library']['placement_options'][unit['target']]['heading']:
                    operation='heading';quote=None;chains=None
                else:continue
                steps[unit['target']]={'operation':operation,'source_quote':quote,'chains':chains,'text':None,
                                      'explanation':'Keep the exact work and its destination.','uncertainty':None,**({'field':field} if document_plan else {})}
            arguments=json.dumps({'format':'stitch-native-plan/8' if placements else 'stitch-native-plan/6' if role_plan else 'stitch-native-plan/5' if section_plan else 'stitch-native-plan/4' if reference_plan else 'stitch-native-plan/3' if work_plan else 'stitch-native-plan/2' if document_plan else 'stitch-native-plan/1','entries':steps})
            answer['choices']=[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,'tool_calls':[
                {'type':'function','function':{'name':'plan_native_import','arguments':arguments}}]}}]
        data=json.dumps(answer).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass


if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',8081),Provider).serve_forever()
