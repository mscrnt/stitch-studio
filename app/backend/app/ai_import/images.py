"""Explicit views of an owned source for one consented model request.

Rendering runs in the limited extraction child. The exact PNGs are previewed,
hashed into consent and discarded with it. No URLs, client image bytes or model
downloads. These views are context for source-bound suggestions, not approval.
"""
import hashlib
import json
import math
import re
import time
from pathlib import Path

from app.native import document, figures

MOST_VIEWS = 4
MOST_SIDE = 1600
MOST_EACH_PIXELS = 900_000
MOST_PIXELS = 1_000_000
MOST_PNG = 512 * 1024
MOST_TOTAL = MOST_VIEWS * MOST_PNG
MOST_WIRE = 3 * 1024 * 1024
SECONDS = 45
GUIDANCE = (
    ' This request includes actual source images as well as extracted text. '
    'The attached images are evidence from the same selected file, not examples. '
    'Read the visible stitch legend and instructions in those images to decode symbols in the targeted units. '
    'An unread font character in extracted text does not mean its definition is missing from an attached legend. '
    'Prefer a faithful rewrite into the supplied library\'s supported stitch names and full Row or Round labels. '
    'Keep every visible number, stitch destination, group and repeat; do not replace a starting-chain destination with a ring. '
    'Only change the supplied target unit, not adjacent photo captions or instructions. '
    'If an image is unclear or the library cannot express the instruction faithfully, keep it and explain that limit. '
    'Do not claim you only have text, and do not move undecoded working symbols into reference notes.'
)
_SHA = re.compile('[0-9a-f]{64}')


class Invalid(ValueError):
    pass


def choices(value, pages):
    if value is None:
        return []
    if not isinstance(value, list) or not 1 <= len(value) <= MOST_VIEWS:
        raise Invalid('ai_image_choices')
    found, seen = [], set()
    for item in value:
        if (not isinstance(item, dict) or set(item) != {'page', 'crop'}
                or type(item['page']) is not int or item['page'] not in pages):
            raise Invalid('ai_image_choices')
        try:
            crop = figures.crop(item['crop'])
        except (ValueError, document.Invalid):
            raise Invalid('ai_image_choices') from None
        key = (item['page'], *crop)
        if key in seen:
            raise Invalid('ai_image_choices')
        seen.add(key)
        found.append({'page': item['page'], 'crop': crop})
    return found


def validate(records):
    if not isinstance(records, list) or not 1 <= len(records) <= MOST_VIEWS:
        raise Invalid('ai_image_choices')
    selected = choices([{'page': r.get('page'), 'crop': r.get('crop')} for r in records if isinstance(r, dict)], range(1, 501))
    if len(selected) != len(records):
        raise Invalid('ai_image_choices')
    pixels, total = 0, 0
    for record in records:
        if (set(record) not in ({'page', 'crop', 'source_sha256', 'image'},{'page', 'crop', 'source_sha256', 'image','context'})
                or not isinstance(record['source_sha256'], str) or not _SHA.fullmatch(record['source_sha256'])):
            raise Invalid('ai_image_choices')
        if 'context' in record:
            from app.ai_import import source_context
            try:source_context.validate(record['context'])
            except source_context.Invalid:raise Invalid('ai_image_choices') from None
        try:
            figures.checked_png(record['image'])
        except (ValueError, TypeError, KeyError, document.Invalid):
            raise Invalid('ai_image_choices') from None
        image = record['image']
        pixels += image['width'] * image['height']
        total += image['size']
        if (max(image['width'], image['height']) > MOST_SIDE or image['size'] > MOST_PNG
                or image['width'] * image['height'] > MOST_EACH_PIXELS):
            raise Invalid('ai_image_large')
    if pixels > MOST_PIXELS or total > MOST_TOTAL:
        raise Invalid('ai_image_large')
    return records


def describe(records):
    return [{'page': r['page'], 'crop': r['crop'], 'source_sha256': r['source_sha256'],
             **{key: r['image'][key] for key in ('sha256', 'size', 'width', 'height')},
             **({'context':r['context']} if 'context' in r else {})} for r in records]


def for_payload(payload):
    records = payload.get('images')
    if records is None:
        if payload['input'].get('scope', {}).get('text_only') is False:
            raise Invalid('ai_image_choices')
        return []
    validate(records)
    if (payload['input'].get('scope', {}).get('text_only') is not False
            or payload['input'].get('source_images') != describe(records)):
        raise Invalid('ai_image_choices')
    return records


def input_bound(payload, encode):
    records = for_payload(payload)
    plain = {**payload, 'images': [{**r, 'image': {k: v for k, v in r['image'].items() if k != 'base64'}} for r in records]} if records else payload
    size = len(encode(plain).encode())
    if 'reading_guidance' in payload['input']:
        from app.ai_import import reading_guidance
        # The wire adapter also places these consented rules in the system
        # instructions. Reserve for that second occurrence, not just metadata.
        size+=len(reading_guidance.system(payload).encode())-len(payload['system'].encode())
    if size > 65536:
        raise Invalid('ai_consent_large')
    # A deliberately conservative allowance, separate from PNG wire bytes.
    # Provider-reported usage still determines the recorded token/cost estimate;
    # this reservation is not a provider invoice or a model's context limit.
    bound = size + 4096 + sum((r['image']['width'] * r['image']['height'] + 7) // 8 + 4096 for r in records)
    if records and bound > 200_000:
        raise Invalid('ai_image_large')
    return bound


def main(task, say):
    from app.charts import detect
    from app.extraction.tools import Stopped

    try:
        source = task['source']
        selected = choices(task['views'], range(1, 501))
        path = detect.checked(source['path'], source['sha256'], source['size'], detect.MOST_PDF_BYTES)
        deadline = time.monotonic() + task['seconds']
        records = []
        for view in selected:
            frame = detect.pdf_page(path, view['page'], lambda: False, deadline)
            a, b, c, d = view['crop']
            box = [a * frame['width'], b * frame['height'], c * frame['width'], d * frame['height']]
            width, height = box[2] - box[0], box[3] - box[1]
            dpi = min(200., MOST_SIDE * 72 / max(width, height), math.sqrt(MOST_EACH_PIXELS / (width * height)) * 72) * .995
            image = detect.render(path, view['page'], dpi, box, lambda: False, deadline)
            record = {'page': view['page'], 'crop': view['crop'], 'source_sha256': source['sha256'],
                      'image': figures.png_record(detect.png(image))}
            if task.get('with_context'):
                from app.ai_import import source_context
                record['context']=source_context.read(path,view['page'],frame,view['crop'],deadline)
            records.append(record)
        validate(records)
        data = json.dumps(records, separators=(',', ':')).encode()
        if len(data) > MOST_WIRE:
            raise Invalid('ai_image_large')
        (Path(task['folder']) / 'result.json').write_bytes(data)
        say(result=hashlib.sha256(data).hexdigest(), size=len(data))
    except Invalid as error:
        say(failure=str(error))
    except detect.Refused as error:
        say(failure='ai_image_large' if error.code == 'too_large' else 'ai_image_source')
    except Stopped:
        say(failure='ai_image_failed')
    except (OSError, ValueError, document.Invalid):
        say(failure='ai_image_failed')
