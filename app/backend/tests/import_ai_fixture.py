"""Invented provider replies only. No external requests, models or stored source bodies."""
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
        supplied=json.loads(body['input'] if 'input' in body else body['messages'][-1]['content'])
        if body['model']=='structured':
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
        proposal=json.dumps({'schema':'stitch-ai-proposal','version':1,'entries':entries})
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
        data=json.dumps(answer).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass


if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',8081),Provider).serve_forever()
