"""Selected-image text evidence: geometry and source-owned instruction framing."""
import copy
import io
import json
from pathlib import Path
import tempfile
import time
import unittest

from app.ai_import import images,source_context


def page_xml(lines):
    return ('<html xmlns="http://www.w3.org/1999/xhtml"><page width="100" height="100">'+
            ''.join('<line>'+line+'</line>' for line in lines)+'</page></html>').encode()


FRAME={'width':100,'height':100,'rotate':0}


class SourceContext(unittest.TestCase):
    def test_crop_contains_only_complete_source_words_and_the_exact_evidence_is_bound(self):
        data=page_xml(['<word xMin="5" yMin="30" xMax="20" yMax="40">Outside</word>'
                      '<word xMin="30" yMin="30" xMax="50" yMax="40">Keep</word>'
                      '<word xMin="70" yMin="30" xMax="90" yMax="40">Clipped</word>'])
        context=source_context.project(data,FRAME,[.25,.25,.75,.75])
        self.assertEqual(context['status'],'text')
        self.assertEqual(context['lines'][0]['text'],'Keep')
        self.assertTrue(context['lines'][0]['partial'])
        self.assertEqual(context['lines'][0]['box'],[.1,.1,.5,.3])
        from test_ai_providers import image_payload
        payload=image_payload();payload['images'][0]['context']=context
        payload['input']['source_images']=images.describe(payload['images'])
        payload=json.loads(json.dumps(payload));images.for_payload(payload)
        forged=copy.deepcopy(payload)
        forged['images'][0]['context']['lines'][0]['text']='A different label'
        import hashlib
        forged['images'][0]['context']['lines'][0]['sha256']=hashlib.sha256(b'A different label').hexdigest()
        with self.assertRaises(images.Invalid):images.for_payload(forged)

    def test_unaligned_geometry_and_capped_text_are_explicit_not_plausible_labels(self):
        data=page_xml(['<word xMin="30" yMin="30" xMax="50" yMax="40">Label</word>'])
        answer=source_context.project(data,{**FRAME,'width':90},[0,0,1,1])
        self.assertEqual((answer['status'],answer['lines']),('unaligned',[]))
        long=page_xml(['<word xMin="30" yMin="30" xMax="50" yMax="40">'+'a'*501+'</word>'])
        answer=source_context.project(long,FRAME,[0,0,1,1])
        self.assertTrue(answer['truncated']);self.assertEqual(answer['lines'],[])
        self.assertEqual(answer['status'],'unavailable')
        good=source_context.project(data,FRAME,[0,0,1,1])
        for change in ('nan','bool','hash','shape'):
            bad=copy.deepcopy(good)
            if change=='nan':bad['lines'][0]['box'][0]=float('nan')
            elif change=='bool':bad['frame']['rotate']=True
            elif change=='hash':bad['lines'][0]['sha256']='0'*64
            else:bad['lines'][0]['made_up']=1
            with self.subTest(change=change),self.assertRaises(source_context.Invalid):source_context.validate(bad)

    def test_source_text_and_render_share_cropbox_coordinates_after_rotation(self):
        from reportlab.pdfgen import canvas
        from app.charts import detect
        out=io.BytesIO();page=canvas.Canvas(out,pagesize=(600,600),invariant=1)
        rotations=(0,90,180,270)
        for rotation in rotations:
            page.setFont('Helvetica',14);page.drawString(150,250,'Legend example')
            page.setCropBox((80,120,520,480));page.setPageRotation(rotation);page.showPage()
        page.save()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'invented.pdf';path.write_bytes(out.getvalue());deadline=time.monotonic()+15
            for number,rotation in enumerate(rotations,1):
                with self.subTest(rotation=rotation):
                    frame=detect.pdf_page(path,number,lambda:False,deadline)
                    context=source_context.read(path,number,frame,[0,0,1,1],deadline)
                    self.assertEqual(context['status'],'text',context)
                    self.assertEqual(' '.join(line['text'] for line in context['lines']),'Legend example')
                    rendered=detect.render(path,number,72,[0,0,frame['width'],frame['height']],lambda:False,deadline)
                    ink=rendered.convert('L').point(lambda p:255 if p<160 else 0).getbbox()
                    union=[min(line['box'][0] for line in context['lines'])*rendered.width,
                           min(line['box'][1] for line in context['lines'])*rendered.height,
                           max(line['box'][2] for line in context['lines'])*rendered.width,
                           max(line['box'][3] for line in context['lines'])*rendered.height]
                    for actual,predicted in zip(ink,union):self.assertLess(abs(actual-predicted),3)
                    for line in context['lines']:
                        a,b,c,d=line['box']
                        patch=rendered.crop((int(a*rendered.width),int(b*rendered.height),int(c*rendered.width)+1,int(d*rendered.height)+1))
                        self.assertLess(patch.convert('L').getextrema()[0],160,'text boxes must point to actual ink')


class GroundedInstructions(unittest.TestCase):
    def test_source_labels_and_totals_are_kept_by_the_host_without_repairing_a_count_error(self):
        from app.ai_import import grounded_plan,native_tools,proposals,vision_plan
        from app.native import document
        import native_fixtures as nf
        from test_ai_providers import image_payload
        source='1. rd:\n5 stars in third ch from hook (= 4 sts)'
        manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        regions=[{'page':p['number'],**r} for p in manifest['pages'] for r in p['regions']]
        value=image_payload();value['input'].update(parser_profile='community-en/12',settings={'craft':'crochet','language':'en','terminology':'us'},
            units=proposals.units(regions,craft='crochet',profile='community-en/12'))
        # The selected source legend explicitly declares rd as round. It does
        # not declare shortened rows to be ordinary complete rounds.
        xml=page_xml(['<word xMin="30" yMin="30" xMax="65" yMax="40">rd round</word>',
                      '<word xMin="30" yMin="50" xMax="65" yMax="60">sr shortened row</word>'])
        for record in value['images']:record['context']=source_context.project(xml,FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        prepared=grounded_plan.prepare(value);unit=prepared['input']['units'][0]
        raw={'format':'stitch-native-plan/10','entries':{unit['target']:{'operation':'body','text':'5 sc in third ch from hook',
             'explanation':'Decode the stitch while keeping its destination.','uncertainty':None}}}
        made=grounded_plan.normalize(raw,prepared)
        self.assertEqual(made['entries'][0]['text'],'Round 1: 5 sc in third ch from hook (4 sts)')
        self.assertEqual(made['entries'][0]['action'],'rewrite')
        self.assertEqual(grounded_plan.reference(prepared)['source_frames'][unit['target']]['origin']['unit'],'round')
        old=copy.deepcopy(value)
        for record in old['images']:record.pop('context')
        old['input']['source_images']=images.describe(old['images'])
        old=vision_plan.prepare(old,json_mode=True)
        reply={'schema':'stitch-ai-proposal','version':6,'entries':[{**made['entries'][0],'text':'Round 1: 5 sc in third ch from hook'}]}
        self.assertEqual(vision_plan.normalize(reply,old)['entries'][0]['action'],'keep')
        review=document.empty_review('crochet','en','us',profile='community-en/12')
        review['corrections'].append({'id':'source-work','target':unit['target'],'target_sha256':unit['target_sha256'],
            'text':made['entries'][0]['text'],'reason':'Keep the printed total even though it is wrong.'})
        after=document.derive(manifest,info,review);document.validate(after,manifest,info)
        self.assertIn('count_mismatch',[d['code'] for d in after['diagnostics']])
        row=next(n for s in after['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual(row['computed'],[5]);self.assertEqual(row['corrected_stated'],{'n':4})
        for text in ('5 sc','Round 1: 5 sc in third ch from hook','5 sc in third ch from hook (5 sts)'):
            wrong=copy.deepcopy(raw);wrong['entries'][unit['target']]['text']=text
            with self.subTest(text=text):self.assertEqual(grounded_plan.normalize(wrong,prepared)['entries'][0]['action'],'keep')
        scoped=grounded_plan.prepare(value,json_mode=True)
        self.assertEqual(grounded_plan.normalize(raw,scoped),made)
        self.assertEqual(grounded_plan.normalize(raw,json.loads(json.dumps(scoped))),made)
        self.assertEqual(grounded_plan.normalize(raw,json.loads(json.dumps(prepared))),made)
        wire={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{
            'name':native_tools.NAME,'arguments':json.dumps(raw)}}]}}]}
        self.assertEqual(native_tools.proposal(wire,prepared),made)
        props=grounded_plan.schema(prepared)['properties']['entries']['properties'][unit['target']]['anyOf']
        self.assertEqual(props[0],{'$ref':'#/$defs/body'})

    def test_ambiguous_or_short_row_definitions_never_create_a_full_round_frame(self):
        from app.ai_import import grounded_plan,proposals
        from test_ai_providers import image_payload
        value=image_payload();value['input'].update(parser_profile='community-en/12',settings={'craft':'crochet','language':'en','terminology':'us'},
            units=proposals.units([{'id':'r1','page':1,'text':'1. sr: 5 stars'},{'id':'r2','page':1,'text':'1. rd: 5 stars'}],craft='crochet',profile='community-en/12'))
        texts=['sr shortened row','rd round','rd row']
        xml=page_xml([f'<word xMin="10" yMin="{10+i*20}" xMax="80" yMax="{20+i*20}">{text}</word>' for i,text in enumerate(texts)])
        for record in value['images']:record['context']=source_context.project(xml,FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        self.assertTrue(all(frame is None for frame in grounded_plan.reference(value)['source_frames'].values()))

    def test_source_totals_cannot_hide_a_lost_working_quantity_or_changed_destination(self):
        from app.ai_import import grounded_plan,proposals
        from test_ai_providers import image_payload
        value=image_payload()
        value['input'].update(parser_profile='community-en/12',settings={'craft':'crochet','language':'en','terminology':'us'})
        for record in value['images']:
            record['context']=source_context.project(page_xml([
                '<word xMin="10" yMin="10" xMax="60" yMax="20">rd round</word>']),FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        for source,wrong,right in (
            ('2. rd: in every stitch of the round before 2 stars (12 sts)', '2 sc in each ch', '2 sc in each st'),
            ('4. rd: 16 stars (16 sts)', 'sc in each st', 'sc 16')):
            with self.subTest(source=source):
                value['input']['units']=proposals.units([{'id':'r1','page':1,'text':source}],craft='crochet',profile='community-en/12')
                prepared=grounded_plan.prepare(value);unit,=value['input']['units']
                def choice(text):
                    return {'format':'stitch-native-plan/10','entries':{unit['target']:{'operation':'body','text':text,
                        'explanation':'Read the source work.','uncertainty':None}}}
                self.assertEqual(grounded_plan.normalize(choice(wrong),prepared)['entries'][0]['action'],'keep')
                self.assertEqual(grounded_plan.normalize(choice(right),prepared)['entries'][0]['action'],'rewrite')
