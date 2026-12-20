"""Bounded text-layer evidence in the exact displayed PDF crop, never OCR guesses.

This runs beside image rendering in the supervised child. It reads the same
hash-checked file with Poppler's CropBox option and refuses spatial alignment
unless both tools report the same displayed frame. Earlier extraction manifests
use a different box convention, so their coordinates are not mixed in here.
"""
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET

SCHEMA = 'stitch-image-text/1'
MOST_LINES, MOST_TEXT, MOST_BYTES, MOST_WORDS = 24, 500, 4000, 20000
_NS = '{http://www.w3.org/1999/xhtml}'
_NOT_XML = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]')
_ID = re.compile(r't[1-9]\d{0,4}')


class Invalid(ValueError):
    pass


def _number(value):
    return type(value) in (int,float) and math.isfinite(value)


def validate(value):
    if not isinstance(value,dict) or set(value)!={'schema','status','frame','lines','truncated'} or value['schema']!=SCHEMA:
        raise Invalid()
    if value['status'] not in ('text','no_text','unaligned','unavailable') or type(value['truncated']) is not bool:
        raise Invalid()
    frame=value['frame']
    if (not isinstance(frame,dict) or set(frame)!={'width','height','rotate'}
            or any(not _number(frame[k]) or not 0<frame[k]<=14400 for k in ('width','height'))
            or type(frame['rotate']) is not int or frame['rotate'] not in (0,90,180,270)):
        raise Invalid()
    if not isinstance(value['lines'],list) or len(value['lines'])>MOST_LINES:
        raise Invalid()
    if value['status']!='text' and value['lines']:raise Invalid()
    if value['status']=='text' and not value['lines']:raise Invalid()
    seen=set()
    for line in value['lines']:
        if (not isinstance(line,dict) or set(line)!={'id','text','box','partial','sha256'}
                or not isinstance(line['id'],str) or not _ID.fullmatch(line['id']) or line['id'] in seen
                or type(line['partial']) is not bool or not isinstance(line['text'],str)
                or not 1<=len(line['text'])<=MOST_TEXT or not line['text'].strip()
                or hashlib.sha256(line['text'].encode()).hexdigest()!=line['sha256']):
            raise Invalid()
        box=line['box']
        if (not isinstance(box,list) or len(box)!=4 or any(not _number(v) for v in box)
                or not 0<=box[0]<box[2]<=1 or not 0<=box[1]<box[3]<=1):raise Invalid()
        seen.add(line['id'])
    if len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode())>MOST_BYTES:raise Invalid()
    return value


def project(data,frame,crop):
    """Only complete words contained in the selected crop; boxes relative to it."""
    value={'schema':SCHEMA,'status':'no_text','frame':{k:frame[k] for k in ('width','height','rotate')},'lines':[],'truncated':False}
    try:
        root=ET.fromstring(_NOT_XML.sub('\ufffd'.encode(),data))
        pages=list(root.iter(_NS+'page'))
        if len(pages)!=1:raise Invalid()
        w,h=float(pages[0].get('width')),float(pages[0].get('height'))
        if not all(_number(v) and v>0 for v in (w,h)):raise Invalid()
        # Poppler reports the unrotated CropBox dimensions, but its word boxes
        # already follow /Rotate. Match that displayed frame; do not rotate the
        # coordinates a second time.
        if frame['rotate'] in (90,270):w,h=h,w
        if abs(w-frame['width'])>.05 or abs(h-frame['height'])>.05:
            value['status']='unaligned';return validate(value)
        left,top,right,bottom=crop
        selected=[];total=0
        for index,line in enumerate(pages[0].iter(_NS+'line'),1):
            words=[];found=0
            for word in line.iter(_NS+'word'):
                text=(word.text or '').strip()
                if not text:continue
                found+=1;total+=1
                if total>MOST_WORDS:raise Invalid()
                box=[float(word.get(key)) for key in ('xMin','yMin','xMax','yMax')]
                if not all(_number(v) for v in box) or not (0<=box[0]<=box[2]<=w and 0<=box[1]<=box[3]<=h):raise Invalid()
                if left*w<=box[0]<box[2]<=right*w and top*h<=box[1]<box[3]<=bottom*h:
                    words.append((text,box))
            if not words:continue
            text=' '.join(item[0] for item in words)
            if len(text)>MOST_TEXT:
                value['truncated']=True;continue
            box=[min(item[1][0] for item in words),min(item[1][1] for item in words),
                 max(item[1][2] for item in words),max(item[1][3] for item in words)]
            relative=[(box[0]-left*w)/((right-left)*w),(box[1]-top*h)/((bottom-top)*h),
                      (box[2]-left*w)/((right-left)*w),(box[3]-top*h)/((bottom-top)*h)]
            selected.append({'id':f't{index}','text':text,'box':[max(0.,min(1.,round(v,6))) for v in relative],
                             'partial':len(words)!=found,'sha256':hashlib.sha256(text.encode()).hexdigest()})
        selected.sort(key=lambda line:(line['box'][1],line['box'][0]))
        for line in selected:
            if len(value['lines'])==MOST_LINES:
                value['truncated']=True;break
            value['lines'].append(line);value['status']='text'
            if len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode())>MOST_BYTES:
                value['lines'].pop();value['truncated']=True;break
        if not value['lines']:value['status']='unavailable' if value['truncated'] else 'no_text'
        return validate(value)
    except (ET.ParseError,TypeError,ValueError,OverflowError):
        value.update(status='unavailable',lines=[],truncated=False)
        return validate(value)


def read(path,page,frame,crop,deadline):
    from app.extraction.tools import run
    data=run(['pdftotext','-cropbox','-bbox-layout','-enc','UTF-8','-f',str(page),'-l',str(page),str(path),'-'],
             lambda:False,deadline)
    return project(data,frame,crop)
