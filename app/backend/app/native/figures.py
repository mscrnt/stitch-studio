"""Bounded, self-contained source figures. Only the supervised renderer makes pixels.

Stored PNGs are retained, not regenerated on reads or when renderer packages
change. A portable file records the original file hash, displayed page and crop;
it does not claim a schematic was interpreted into stitches.
"""
import base64
import hashlib
import io
import math

from PIL import Image

PROFILE='community-en/10'
MOST_FIGURES=12
MOST_PNG=1536*1024
MOST_TOTAL=12*1024*1024
MOST_SIDE=1800
RENDER={'name':'native-reference-figure','version':1,'coordinates':'normalized_displayed_cropbox_top_left'}
ENTRY={'id','page','crop','caption','file_sha256','note'}
PORTABLE_ENTRY=ENTRY-{'note'}
RECORD={'id','decision','page','crop','caption','file_sha256','render','image'}
PNG={'sha256','size','width','height','base64'}


def crop(value):
    from app.native.document import _need
    _need(isinstance(value,list) and len(value)==4,'schema_invalid','figures.crop')
    _need(all(type(n) in (int,float) and math.isfinite(n) and 0<=n<=1 for n in value),'schema_invalid','figures.crop')
    x0,y0,x1,y1=value
    _need(x1-x0>=0.02 and y1-y0>=0.02,'schema_invalid','figures.crop')
    return list(value)


def check_entries(entries,fresh):
    from app.native.document import _keys,_need,_integer,_text,_SHA
    _need(isinstance(entries,list) and len(entries)<=MOST_FIGURES,'schema_invalid','review.figures')
    for index,entry in enumerate(entries):
        path=f'review.figures[{index}]'
        _keys(entry,ENTRY,set(),path);fresh(entry['id'],path+'.id')
        _need(_integer(entry['page'],1,500),'schema_invalid',path+'.page')
        _need(isinstance(entry['file_sha256'],str) and _SHA.fullmatch(entry['file_sha256']),'schema_invalid',path+'.file_sha256')
        crop(entry['crop']);_text(entry['caption'],200,path+'.caption');_text(entry['note'],500,path+'.note')


def checked_png(image):
    from app.native.document import _keys,_need,_integer,_SHA
    _keys(image,PNG,set(),'figures.image')
    _need(_integer(image['size'],1,MOST_PNG) and _integer(image['width'],1,MOST_SIDE)
          and _integer(image['height'],1,MOST_SIDE),'schema_invalid','figures.image')
    text=image['base64']
    _need(isinstance(text,str) and len(text)<=4*((MOST_PNG+2)//3),'schema_invalid','figures.image.base64')
    try:data=base64.b64decode(text,validate=True)
    except (ValueError,TypeError):
        _need(False,'schema_invalid','figures.image.base64')
    _need(base64.b64encode(data).decode('ascii')==text and len(data)==image['size']
          and isinstance(image['sha256'],str) and _SHA.fullmatch(image['sha256'])
          and hashlib.sha256(data).hexdigest()==image['sha256'],'figure_image_invalid','figures.image')
    try:
        with Image.open(io.BytesIO(data)) as opened:
            _need(opened.format=='PNG' and opened.mode=='RGB' and opened.size==(image['width'],image['height']),
                  'figure_image_invalid','figures.image')
            opened.verify()
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
        _need(False,'figure_image_invalid','figures.image')
    return data


def png_record(data):
    with Image.open(io.BytesIO(data)) as image:
        value={'sha256':hashlib.sha256(data).hexdigest(),'size':len(data),'width':image.width,'height':image.height,
               'base64':base64.b64encode(data).decode('ascii')}
    checked_png(value)
    return value


def record(entry,image):
    return {'id':'figure:'+entry['id'],'decision':entry['id'],
            **{key:entry[key] for key in ('page','crop','caption','file_sha256')},'render':dict(RENDER),'image':image}


def build(source,review,images):
    from app.native.document import _need
    _need(source['kind']=='pdf' or not review['figures'],'figure_source_invalid','figures')
    pages={p['number'] for p in source['pages']};out=[];total=0
    for entry in review['figures']:
        _need(entry['file_sha256']==source['file_sha256'] and entry['page'] in pages,'figure_source_invalid','figures')
        found=images.get(entry['id'])
        _need(isinstance(found,dict) and all(found.get(k)==entry[k] for k in ('file_sha256','page','crop')),
              'figure_source_invalid','figures')
        image=found['image'];checked_png(image);total+=image['size']
        _need(total<=MOST_TOTAL,'too_large','figures')
        out.append(record(entry,image))
    return out


def retained(records):
    """Validate recorded pixels before reusing them; no source file is re-rendered."""
    from app.native.document import _keys,_need,_ID,_integer,_SHA,_text
    _need(isinstance(records,list) and len(records)<=MOST_FIGURES,'schema_invalid','figures')
    found={};total=0
    for item in records:
        _keys(item,RECORD,set(),'figures')
        _need(isinstance(item['decision'],str) and _ID.fullmatch(item['decision'])
              and item['id']=='figure:'+item['decision'] and item['decision'] not in found
              and item['render']==RENDER and type(item['render'].get('version')) is int,'schema_invalid','figures')
        _need(_integer(item['page'],1,500) and isinstance(item['file_sha256'],str) and _SHA.fullmatch(item['file_sha256']),
              'schema_invalid','figures')
        crop(item['crop']);_text(item['caption'],200,'figures.caption')
        checked_png(item['image']);total+=item['image']['size']
        _need(total<=MOST_TOTAL,'too_large','figures');found[item['decision']]=item
    return found


def render(source,entries,old,stop,deadline):
    """Runs inside native's limited child. Metadata and bytes come from the pinned asset."""
    from app.charts import detect
    from app.native.document import _need
    reused=retained(old);made={};file=None
    for entry in entries:
        prior=reused.get(entry['id'])
        if prior and all(prior.get(k)==entry[k] for k in ('file_sha256','page','crop')):
            made[entry['id']]=prior;continue
        _need(source['media_type']=='application/pdf' and source['sha256']==entry['file_sha256'],'figure_source_invalid','figures')
        if file is None:file=detect.checked(source['path'],source['sha256'],source['size'],detect.MOST_PDF_BYTES)
        frame=detect.pdf_page(file,entry['page'],stop,deadline)
        x0,y0,x1,y1=crop(entry['crop'])
        box=[x0*frame['width'],y0*frame['height'],x1*frame['width'],y1*frame['height']]
        dpi=min(200,MOST_SIDE*72/max(box[2]-box[0],box[3]-box[1]))
        image=detect.render(file,entry['page'],dpi,box,stop,deadline)
        if max(image.size)>MOST_SIDE:
            factor=MOST_SIDE/max(image.size)
            image=image.resize((max(1,int(image.width*factor)),max(1,int(image.height*factor))))
        data=detect.png(image)
        # A photo-heavy page can exceed the byte cap even within MOST_SIDE.
        # Keep the whole crop, reducing only its preview resolution. The
        # original file remains unchanged and available beside the preview.
        while len(data)>MOST_PNG:
            factor=min(.9,math.sqrt(MOST_PNG/len(data))*.95)
            image=image.resize((max(1,int(image.width*factor)),max(1,int(image.height*factor))),Image.Resampling.LANCZOS)
            data=detect.png(image)
        made[entry['id']]=record(entry,png_record(data))
    return made
