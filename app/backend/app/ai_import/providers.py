"""One bounded, stateless consented request. Runs only in the supervised child process."""
import asyncio
import hashlib
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.ai_import import images, native_tools, proposals, reading_guidance, values
from app.core.outbound import is_public,resolve

MOST_RESPONSE=512*1024


class Refused(ValueError):pass


def request(config,payload,key):
    provider=config['provider'];base=config['base_url'].rstrip('/')
    views=images.for_payload(payload)
    try:system=reading_guidance.system(payload)
    except proposals.Invalid:raise Refused('provider_invalid') from None
    text=json.dumps(payload['input'],ensure_ascii=False,separators=(',',':'))
    headers={'Content-Type':'application/json','Accept':'application/json','Accept-Encoding':'identity','User-Agent':'StitchStudio/import-assistance'}
    messages=[{'role':'system','content':system},{'role':'user','content':text}]
    if provider=='openai':
        suffix='/responses';body={'model':config['model'],'instructions':system,'input':text,'max_output_tokens':config['output_limit'],
                                 'stream':False,'store':False,'text':{'format':{'type':'json_object'}}}
    elif provider=='anthropic':
        suffix='/messages';body={'model':config['model'],'system':system,'messages':messages[1:],'max_tokens':config['output_limit'],'stream':False}
        headers.update({'anthropic-version':'2023-06-01','x-api-key':key or ''})
    elif provider=='ollama':
        suffix='/chat' if base.endswith('/api') else '/api/chat'
        body={'model':config['model'],'messages':messages,'format':'json','stream':False,'options':{'num_predict':config['output_limit']}}
    else:
        suffix='/chat/completions';body={'model':config['model'],'messages':messages,'max_tokens':config['output_limit'],'stream':False}
    if views:
        if provider=='openai':
            body['input']=[{'role':'user','content':[{'type':'input_text','text':text},
                *[{'type':'input_image','image_url':'data:image/png;base64,'+r['image']['base64']} for r in views]]}]
        elif provider=='anthropic':
            body['messages'][0]['content']=[{'type':'text','text':text},
                *[{'type':'image','source':{'type':'base64','media_type':'image/png','data':r['image']['base64']}} for r in views]]
        elif provider=='ollama':
            body['messages'][1]['images']=[r['image']['base64'] for r in views]
        else:
            body['messages'][1]['content']=[{'type':'text','text':text},
                *[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+r['image']['base64']}} for r in views]]
    if config.get('response_mode','prompt')=='json_schema':
        schema=payload.get('output_schema')
        if provider=='anthropic' or schema!=proposals.schema_for_payload(payload):raise Refused('provider_invalid')
        format={'type':'json_schema','name':'stitch_ai_proposal','strict':True,'schema':schema}
        if provider=='openai':body['text']['format']=format
        elif provider=='ollama':body['format']=schema
        else:body['response_format']={'type':'json_schema','json_schema':{k:v for k,v in format.items() if k!='type'}}
    elif config.get('response_mode')=='native_tools':
        if provider!='openai_compatible':raise Refused('provider_invalid')
        body.update(tools=[native_tools.tool(payload)],tool_choice={'type':'function','function':{'name':native_tools.NAME}},parallel_tool_calls=False)
    thinking=config.get('thinking','default')
    if thinking!='default':
        if provider!='openai_compatible' or thinking not in ('on','off'):raise Refused('provider_invalid')
        body['chat_template_kwargs']={'enable_thinking':thinking=='on'}
    if key and provider!='anthropic':headers['Authorization']='Bearer '+key
    return base+suffix,headers,body


def _integer(value):return type(value) is int and 0<=value<=2_000_000


def usage(provider,data):
    value=data if provider=='ollama' else data.get('usage')
    if not isinstance(value,dict):return None
    fields=('prompt_eval_count','eval_count') if provider=='ollama' else ('prompt_tokens','completion_tokens') if provider=='openai_compatible' else ('input_tokens','output_tokens')
    before,after=(value.get(k) for k in fields)
    if not _integer(before) or not _integer(after):return None
    extra={}
    if provider=='anthropic':
        for field in ('cache_creation_input_tokens','cache_read_input_tokens'):
            count=value.get(field,0)
            if not _integer(count):return None
            if count:extra[field]=count
        before+=sum(extra.values())
        if any(value.get(k) for k in ('server_tool_use','inference_geo','service_tier')):
            # Nonstandard billing cannot be priced from the two declared rates.
            if value.get('server_tool_use'):extra['server_tools']=1
    elif provider in ('openai','openai_compatible'):
        for field in ('input_tokens_details','prompt_tokens_details','output_tokens_details','completion_tokens_details'):
            detail=value.get(field,{})
            if detail is None:
                extra['unknown_details']=1
                continue
            if not isinstance(detail,dict):return None
            for name,count in detail.items():
                if count is None:
                    extra['unknown_details']=1
                    continue
                if not _integer(count):return None
                if count:
                    normalized={'cached_tokens':'cached_tokens','cache_write_tokens':'cache_write_tokens','reasoning_tokens':'reasoning_tokens',
                                'audio_tokens':'audio_tokens','accepted_prediction_tokens':'accepted_prediction_tokens','rejected_prediction_tokens':'rejected_prediction_tokens'}.get(name)
                    if normalized is None:return None
                    extra[normalized]=count
    else:
        # Local durations are kept as reported units; they never imply an API invoice.
        for field in ('total_duration','load_duration','prompt_eval_duration','eval_duration'):
            count=value.get(field)
            if count is not None:
                if type(count) is not int or not 0<=count<=10**12:return None
                extra[field]=count
    return {'input_tokens':before,'output_tokens':after,'unpriced_units':extra}


def output(provider,data):
    if provider=='openai':
        if data.get('status')!='completed':raise Refused('provider_incomplete')
        parts=[]
        for item in data.get('output',[]):
            if item.get('type')=='reasoning':continue
            if item.get('type')!='message' or item.get('role')!='assistant':raise Refused('provider_invalid')
            for part in item.get('content',[]):
                if part.get('type')!='output_text' or not isinstance(part.get('text'),str):raise Refused('provider_invalid')
                parts.append(part['text'])
        return ''.join(parts)
    if provider=='anthropic':
        if data.get('stop_reason')!='end_turn':raise Refused('provider_incomplete')
        if not isinstance(data.get('content'),list) or any(x.get('type')!='text' or not isinstance(x.get('text'),str) for x in data['content']):raise Refused('provider_invalid')
        return ''.join(x['text'] for x in data['content'])
    if provider=='ollama':
        message=data.get('message',{})
        if data.get('done') is not True or data.get('done_reason','stop')!='stop':raise Refused('provider_incomplete')
    else:
        choices=data.get('choices')
        if not isinstance(choices,list) or len(choices)!=1 or choices[0].get('finish_reason')!='stop':raise Refused('provider_incomplete')
        message=choices[0].get('message',{})
    if message.get('tool_calls') or message.get('function_call') or not isinstance(message.get('content'),str):raise Refused('provider_invalid')
    return message['content']


async def send(config,payload,key,local_allowed):
    url,headers,body=request(config,payload,key);target=httpx.URL(url)
    if config['billing']=='local' and not local_allowed:raise Refused('provider_destination')
    addresses=await asyncio.to_thread(resolve,target.host,target.port or (443 if target.scheme=='https' else 80))
    def permitted(address):
        if is_public(address):return True
        if not local_allowed:return False
        ip=ipaddress.ip_address(address)
        return (ip.is_loopback or ip.is_private) and not (ip.is_unspecified or ip.is_multicast or ip.is_link_local or ip.is_reserved)
    if not addresses or not all(permitted(ip) for ip in addresses):raise Refused('provider_destination')
    if target.scheme!='https' and not local_allowed:raise Refused('provider_destination')
    # Resolve once, connect to that exact address, keep original TLS hostname and Host.
    pinned=target.copy_with(host=addresses[0])
    headers['Host']=target.netloc.decode()
    async with httpx.AsyncClient(verify=True,trust_env=False,follow_redirects=False,timeout=httpx.Timeout(160,connect=10)) as client:
        async with client.stream('POST',pinned,headers=headers,json=body,extensions={'sni_hostname':target.host}) as response:
            if response.status_code!=200:raise Refused('provider_refused')
            if response.headers.get('content-type','').split(';')[0].strip().lower()!='application/json' or response.headers.get('content-encoding','identity').lower() not in ('','identity'):
                raise Refused('provider_invalid')
            data=bytearray()
            async for chunk in response.aiter_raw():
                data.extend(chunk)
                if len(data)>MOST_RESPONSE:raise Refused('provider_large')
    return json.loads(data)


def main(task,say):
    result={'code':None,'usage':None,'proposal':None}
    try:
        with asyncio.Runner() as runner:
            raw=runner.run(send(task['config'],task['payload'],task['api_key'],task['local_allowed']))
        if not isinstance(raw,dict):raise Refused('provider_invalid')
        result['usage']=usage(task['config']['provider'],raw)
        if task['config'].get('response_mode')=='native_tools':
            result['proposal']=native_tools.proposal(raw,task['payload'])
        else:
            text=output(task['config']['provider'],raw)
            if len(text.encode())>proposals.MOST_REPLY:raise Refused('provider_large')
            if task['payload']['input'].get('vision_mode')=='source-images/7':
                from app.ai_import import slot_plan
                result['proposal']=slot_plan.normalize(json.loads(text),task['payload'])
            elif task['payload']['input'].get('vision_mode')=='source-images/6':
                from app.ai_import import sequence_plan
                result['proposal']=sequence_plan.normalize(json.loads(text),task['payload'])
            elif task['payload']['input'].get('vision_mode')=='source-images/5':
                from app.ai_import import interpret_plan
                result['proposal']=interpret_plan.normalize(json.loads(text),task['payload'])
            elif task['payload']['input'].get('vision_mode')=='source-images/4':
                from app.ai_import import symbol_plan
                result['proposal']=symbol_plan.normalize(json.loads(text),task['payload'])
            elif task['payload']['input'].get('vision_mode')=='source-images/3':
                from app.ai_import import grounded_plan
                result['proposal']=grounded_plan.normalize(json.loads(text),task['payload'])
            elif task['payload']['input'].get('vision_mode') in ('source-images/1','source-images/2'):
                from app.ai_import import vision_plan
                result['proposal']=vision_plan.normalize(json.loads(text),task['payload'])
            else:
                result['proposal']=proposals.for_payload(json.loads(text),task['payload'])
    except Refused as error:result['code']=str(error)
    except (ValueError,KeyError,TypeError,AttributeError,RecursionError):result['code']='provider_invalid'
    except (OSError,httpx.HTTPError,TimeoutError):result['code']='provider_unavailable'
    data=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()
    (Path(task['folder'])/'result.json').write_bytes(data)
    say(result=hashlib.sha256(data).hexdigest(),size=len(data))
