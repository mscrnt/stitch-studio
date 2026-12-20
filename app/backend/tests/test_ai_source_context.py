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


class _SourcePayload(unittest.TestCase):
    def payload(self,text,legend=('rd round','X single crochet','V 2 stitches into 1 stitch'),craft='crochet'):
        from app.ai_import import proposals
        from test_ai_providers import image_payload
        import native_fixtures as nf
        value=image_payload()
        manifest=nf.manifest_of(text)
        regions=[{'page':page['number'],**region} for page in manifest['pages'] for region in page['regions']]
        value['input'].update(parser_profile='community-en/12',settings={'craft':craft,'language':'en','terminology':'us'},
            units=proposals.units(regions,craft=craft,profile='community-en/12'))
        for record in value['images']:
            record['context']=source_context.project(page_xml([
                f'<word xMin="10" yMin="{10+i*18}" xMax="90" yMax="{20+i*18}">{line}</word>'
                for i,line in enumerate(legend)]),FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        return value


class SourceSlots(unittest.TestCase):
    payload=_SourcePayload.payload

    def test_ordered_source_work_keeps_conditions_and_refuses_added_or_moved_operations(self):
        from app.ai_import import slot_plan,proposals
        from app.native import document,interpreted
        import native_fixtures as nf
        source='6. rd: 7X \u00b7 (continue into the stitches below) 2X (= 9 sts)'
        payload=slot_plan.prepare(self.payload(source))
        target=payload['input']['units'][0]['target']
        raw={'format':'stitch-native-plan/14','entries':{target:None}}
        made=slot_plan.normalize(raw,payload);entry=made['entries'][0]
        self.assertEqual(entry['text'],'Round 6: 7 sc, (continue into the stitches below) 2 sc (9 sts)')
        self.assertEqual((entry['action'],entry['source_slots'],entry['origin']),('rewrite_work',{},'source_legend'))
        self.assertIn('AI did not review',entry['uncertainty'])
        for wrong in (entry['text']+', slip stitch',entry['text'].replace('7 sc','8 sc'),
                      entry['text'].replace('7 sc, (continue into the stitches below) 2 sc','(continue into the stitches below) 7 sc, 2 sc')):
            forged=copy.deepcopy(made);forged['entries'][0]['text']=wrong
            with self.subTest(text=wrong),self.assertRaises(proposals.Invalid):slot_plan.for_payload(forged,payload)
        manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        review=document.empty_review('crochet','en','us',profile='community-en/12')
        review['corrections']=[{'id':'ordered-source','target':target,'target_sha256':entry['target_sha256'],
            'text':entry['text'],'reason':'Keep source order and conditions.'}]
        after=document.derive(manifest,info,review)
        review=interpreted.review_of(after,[{'correction':'ordered-source','ranges':[[0,len(entry['text'])]],'note':'Check the source; counts are unknown.'}])
        after=document.derive(manifest,info,review);document.validate(after,manifest,info)
        row=next(n for s in after['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual(row['computed'],[None]);self.assertTrue(any(n['type']=='work' and 'below' in n['text'] for n in row['clauses']))
        self.assertEqual(after['source']['regions'][0]['text'],source)

    def test_only_opaque_slots_accept_source_definition_ids_without_reordering_known_work(self):
        from app.ai_import import slot_plan,proposals
        source='7. rd: \u00b7 7X \u00b7 1 \u00b7 1O \u00b7 turn (= 9 sts)'
        payload=slot_plan.prepare(self.payload(source,('rd round','X single crochet','O chain',
            'slip stitch','crochet 1 slip stitch into the previous slip stitch')))
        target=payload['input']['units'][0]['target'];lib=payload['input']['library']
        definitions={e['text']:e['id'] for e in lib['source_techniques']}
        bindings={'s1':definitions['crochet 1 slip stitch into the previous slip stitch'],'s3':definitions['slip stitch']}
        raw={'format':'stitch-native-plan/14','entries':{target:{'operation':'source_slots','bindings':bindings,
            'explanation':'The leading compound mark and later single mark have different source definitions.','uncertainty':None}}}
        made=slot_plan.normalize(raw,payload);entry=made['entries'][0]
        self.assertEqual(entry['text'],'Round 7: crochet 1 slip stitch into the previous slip stitch, 7 sc, 1 slip stitch, ch 1, turn (9 sts)')
        self.assertEqual((entry['source_slots'],entry['origin']),(bindings,'model'))
        for change in ({'s1':bindings['s1']},{**bindings,'s2':bindings['s3']},
                       {**bindings,'s3':bindings['s1']},{**bindings,'s1':'not-a-source-definition'}):
            forged=copy.deepcopy(raw);forged['entries'][target]['bindings']=change
            with self.subTest(bindings=change),self.assertRaises(proposals.Invalid):slot_plan.normalize(forged,payload)
        wrong=copy.deepcopy(raw);wrong['entries'][target]={'operation':'body','text':'slip stitch, 7 sc, slip stitch, slip stitch, ch 1, turn',
            'explanation':'Guess the whole row.','uncertainty':None}
        with self.assertRaises(proposals.Invalid):slot_plan.normalize(wrong,payload)
        # A missing mark is not an absent operation and cannot use null.
        with self.assertRaises(proposals.Invalid):slot_plan.normalize({'format':'stitch-native-plan/14','entries':{target:None}},payload)
        clipped=copy.deepcopy(payload)
        for record in clipped['images']:
            for line in record['context']['lines']:
                if line['text']=='slip stitch':line['partial']=True
        clipped['input']['source_images']=images.describe(clipped['images'])
        self.assertNotIn('slip stitch',[e['text'] for e in slot_plan.reference(clipped)['source_techniques']])

    def test_full_compound_definitions_and_old_wire_contracts_remain_distinct(self):
        from app.ai_import import native_tools,operator_slots,proposals,reading_guidance,sequence_plan,slot_plan
        source='8. rd: 3X \u00b7 \ue1014\ue101 \u00b7 2X \u00b7 turn'
        value=self.payload(source,('rd round','X single crochet',
            '\ue1014\ue101 1 chain \u00b7 4-double-crochet-popcorn \u00b7 1 chain'))
        payload=slot_plan.prepare(value);target=payload['input']['units'][0]['target']
        raw={'format':'stitch-native-plan/14','entries':{target:{'operation':'source_slots','bindings':{},'explanation':'Retain the whole source technique.','uncertainty':None}}}
        made=slot_plan.normalize(raw,payload)
        self.assertEqual(made['entries'][0]['text'],'Round 8: 3 sc, 1 chain \u00b7 4-double-crochet-popcorn \u00b7 1 chain, 2 sc, turn')
        plain=slot_plan.prepare(value,json_mode=True)
        self.assertEqual(slot_plan.normalize(raw,json.loads(json.dumps(plain))),made)
        wire={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function',
            'function':{'name':native_tools.NAME,'arguments':json.dumps(raw)}}]}}]}
        self.assertEqual(slot_plan.proposal(wire,json.loads(json.dumps(payload))),made)
        self.assertEqual(slot_plan.tool(payload)['function']['parameters'],slot_plan.schema(payload))
        # Saved plan14 requests keep v1; pre-glossary knitting had no guidance.
        legacy=__import__('copy').deepcopy(payload)
        legacy['input']['reading_guidance']={'schema':'stitch-reading-guidance/1','terminology':'us','rules':list(reading_guidance.RULES)}
        self.assertEqual(slot_plan.normalize(raw,legacy),made)
        knitting=slot_plan.prepare(self.payload('Row 1: k4.',craft='knitting'))
        self.assertEqual(knitting['input']['reading_guidance']['schema'],'stitch-reading-guidance/2')
        knitting['input'].pop('reading_guidance');slot_plan.check(knitting)
        old=sequence_plan.prepare(self.payload('8. sr: 4X, turn',('rd round','sr shortened row','X single crochet')))
        target=old['input']['units'][0]['target']
        reply={'format':'stitch-native-plan/13','entries':{target:{'operation':'body','text':'4 sc, turn','explanation':'Keep the source.','uncertainty':None}}}
        self.assertEqual(sequence_plan.normalize(reply,old)['version'],10)
        wrapped=self.payload(source,('rd round','X single crochet','slip stitch (keep loops','loose)'))
        names=operator_slots.techniques(wrapped)
        self.assertTrue(any(e['text']=='slip stitch (keep loops loose)' and len(e['lines'])==2 for e in names))
        for record in wrapped['images']:record['context']['lines'][-1]['partial']=True
        wrapped['input']['source_images']=images.describe(wrapped['images'])
        self.assertFalse(any(e['text'].startswith('slip stitch') for e in operator_slots.techniques(wrapped)))


class SourceOperations(_SourcePayload):

    def test_single_mark_special_work_keeps_the_whole_method_and_never_invents_decrease_math(self):
        import hashlib
        from app.native import document,source_readings
        import native_fixtures as nf
        def sha(text):return hashlib.sha256(text.encode()).hexdigest()
        source='3. rd: 2X \u00b7 \uf0b4 \u00b7 2X (= 5 sts)'
        legend=('rd round','X single crochet','\uf0b4 decrease (Skip a stitch,','pull the yarn through both loops.)')
        value=self.payload(source,legend);manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        before=document.derive(manifest,info,document.empty_review('crochet','en','us',profile='community-en/12'))
        self.assertEqual(source_readings.corrections(before,value['input']['units'],value)[0],[])
        found,_=source_readings.corrections(before,value['input']['units'],value,include_work=True,manifest=manifest,info=info)
        reading,=found
        self.assertEqual(reading['text'],'Round 3: 2 sc, decrease (Skip a stitch, pull the yarn through both loops.), 2 sc (5 sts)')
        self.assertTrue(reading['unchecked']);self.assertTrue(reading['classifications'])
        self.assertTrue(any('t3+t4' in e for e in reading['evidence']))
        review=copy.deepcopy(before['review']);review['corrections']=[reading['correction']];review['classifications']=reading['classifications']
        after=document.derive(manifest,info,review);document.validate(after,manifest,info)
        row,=[n for s in after['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual(row['computed'],[None]);self.assertEqual(after['source'],before['source'])
        self.assertTrue(any(n['type']=='work' and 'Skip a stitch' in n['text'] for n in row['clauses']))
        self.assertNotIn('sc2tog',reading['text'])
        for change in ('partial','unclosed','conflict','incomplete_conflict','shifted','gap','multiplicity'):
            bad=copy.deepcopy(value)
            for record in bad['images']:
                lines=record['context']['lines']
                if change=='partial':lines[-1]['partial']=True
                elif change=='unclosed':
                    lines[-1]['text']=lines[-1]['text'].replace(')','');lines[-1]['sha256']=sha(lines[-1]['text'])
                elif change=='conflict':
                    extra=copy.deepcopy(lines[2]);extra.update(id='t5',text='\uf0b4 decrease (Make a chain with the hook.)',box=[.1,.85,.9,.95]);extra['sha256']=sha(extra['text']);lines.append(extra)
                elif change=='incomplete_conflict':
                    extra=copy.deepcopy(lines[2]);extra.update(id='t5',text='\uf0b4 decrease (Skip two stitches,',box=[.1,.85,.9,.95]);extra['sha256']=sha(extra['text']);lines.append(extra)
                elif change=='shifted':lines[-1]['box']=[.4,.64,.9,.74]
                elif change=='gap':lines[-1]['box']=[.1,.85,.9,.95]
            bad['input']['source_images']=images.describe(bad['images'])
            if change=='multiplicity':
                from app.ai_import import proposals
                changed=source.replace('\uf0b4','2\uf0b4');m=nf.manifest_of(changed);i=nf.info_of(m)
                d=document.derive(m,i,before['review']);bad['input']['units']=proposals.units(d['source']['regions'],craft='crochet',profile='community-en/12')
            else:m,i,d=manifest,info,before
            with self.subTest(change=change):
                self.assertEqual(source_readings.corrections(d,bad['input']['units'],bad,include_work=True,manifest=m,info=i)[0],[])

    def test_source_only_ranges_keep_both_boundaries_operands_and_wrong_printed_totals(self):
        from app.native import document,source_readings
        import native_fixtures as nf
        source='7. \u2014 9. rd: 4X (= 5 sts)'
        payload=self.payload(source);manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        before=document.derive(manifest,info,document.empty_review('crochet','en','us',profile='community-en/12'))
        found,blocked=source_readings.corrections(before,payload['input']['units'],payload)
        self.assertEqual(blocked,0);self.assertEqual(len(found),1)
        self.assertEqual(found[0]['original'],source)
        self.assertEqual(found[0]['text'],'Rounds 7-9: 4 sc (5 sts)')
        review=copy.deepcopy(before['review']);review['corrections']=[found[0]['correction']]
        after=document.derive(manifest,info,review);document.validate(after,manifest,info)
        row,=[n for s in after['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual((row['from'],row['to'],row['computed']),(7,9,[4]))
        self.assertIn('count_mismatch',[d['code'] for d in after['diagnostics']])
        self.assertEqual(after['source'],before['source'])
        # A pair names exactly two rows. Only adjacent pairs are a continuous range.
        for text,expected in (('10.+11 rd: 4X','Rounds 10-11: 4 sc'),
                              ('12 to 14. r: 4X','Rows 12-14: 4 sc'),
                              ('Rows 15-17: 4X','Rows 15-17: 4 sc'),
                              ('18-20. rd: 4 sc (= 4 sts)','Rounds 18-20: 4 sc (4 sts)')):
            with self.subTest(source=text):
                value=self.payload(text,('rd round','r row','X single crochet'))
                m=nf.manifest_of(text);d=document.derive(m,nf.info_of(m),before['review'])
                made,_=source_readings.corrections(d,value['input']['units'],value)
                self.assertEqual([r['text'] for r in made],[expected])

    def test_source_only_ranges_refuse_nonadjacent_pairs_qualifiers_and_incomplete_aliases(self):
        from app.native import document,source_readings
        import native_fixtures as nf
        for text,legend in (
            ('7.+9 rd: 4X',('rd round','X single crochet')),
            ('9-7. rd: 4X',('rd round','X single crochet')),
            ('7-9. sr: 4X',('sr shortened row','X single crochet')),
            ('7-9. rd*: 4X',('rd round','X single crochet')),
            ('7-9. rd: 4X',('rd round','rd shortened row','X single crochet')),
            ('7-9. rd: 4X',('X single crochet',)),
        ):
            with self.subTest(source=text,legend=legend):
                value=self.payload(text,legend);m=nf.manifest_of(text)
                d=document.derive(m,nf.info_of(m),document.empty_review('crochet','en','us',profile='community-en/12'))
                found,_=source_readings.corrections(d,value['input']['units'],value)
                self.assertEqual(found,[])
        for incomplete in ('partial','truncated'):
            value=self.payload('7-9. rd: 4X')
            for record in value['images']:
                if incomplete=='truncated':record['context']['truncated']=True
                else:record['context']['lines'][0]['partial']=True
            value['input']['source_images']=images.describe(value['images'])
            m=nf.manifest_of('7-9. rd: 4X')
            d=document.derive(m,nf.info_of(m),document.empty_review('crochet','en','us',profile='community-en/12'))
            with self.subTest(incomplete=incomplete):
                self.assertEqual(source_readings.corrections(d,value['input']['units'],value)[0],[])

    def test_source_built_operations_keep_counts_nested_repeats_sizes_and_english_words(self):
        from app.ai_import import symbol_plan
        from app.native import document
        import native_fixtures as nf
        source=('Ch 8.\n1. rd: (3X, V) 2 times (= 10 sts)\n2. rd: 10X (= 10 sts)\n'
                '3. rd: in every stitch of the round before 2X (= 20 sts)')
        payload=symbol_plan.prepare(self.payload(source));made=payload['input']['library']['source_constructions']
        raw={'format':'stitch-native-plan/11','entries':{u['target']:{'operation':'symbols','text':None,
             'explanation':'Use the source quantities and legend.','uncertainty':None} if made[u['target']] else None
             for u in payload['input']['units']}}
        result=symbol_plan.normalize(raw,payload)
        self.assertEqual([e['text'] for e in result['entries']],[
            'Round 1: [3 sc, inc] 2 times (10 sts)','Round 2: 10 sc (10 sts)',
            'Round 3: 2 sc in each st (20 sts)'])
        manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        review=document.empty_review('crochet','en','us',profile='community-en/12')
        for i,entry in enumerate(result['entries']):
            review['corrections'].append({'id':f'choice-{i}','target':entry['target'],'target_sha256':entry['target_sha256'],
                'text':entry['text'],'reason':'Compare the source legend and working quantities.'})
        after=document.derive(manifest,info,review)
        document.validate(after,manifest,info)
        self.assertTrue(after['summary']['approvable'],after['diagnostics'])
        self.assertEqual([node['computed'] for section in after['sections'] for node in section['items']
                          if node['type']=='row'],[[10],[10],[20]])
        self.assertTrue(all(entry['action']=='rewrite' for entry in result['entries']))
        for text,expected in (
            ('4. rd: ((X, V) 2 times, 2X) 3 times (= 24 sts)',
             'Round 4: [[sc, inc] 2 times, 2 sc] 3 times (24 sts)'),
            ('5. rd: 2 (3)X (= 2 (3) sts)','Round 5: 2 (3) sc (2 (3) sts)')):
            with self.subTest(text=text):
                p=symbol_plan.prepare(self.payload(text));built=next(iter(p['input']['library']['source_constructions'].values()))
                self.assertIsNotNone(built);self.assertEqual(built['text'],expected)
        p=symbol_plan.prepare(self.payload('1. rd: 1x in second o from hook (= 1 sts)',
            ('rd round','x single crochet','o chain')))
        built=next(iter(p['input']['library']['source_constructions'].values()))
        self.assertEqual(built['text'],'Round 1: 1 sc in second ch from hook (1 sts)')
        for source,expected in (
            ('1. rd: into the 3. o counted by the hook from 5x (= 5 sts)',
             'Round 1: 5 sc in third ch from hook (5 sts)'),
            ('1. rd: crochet 6 (8)x into fourth o from hook (= 6 (8) sts)',
             'Round 1: 6 (8) sc in fourth ch from hook (6 (8) sts)')):
            with self.subTest(foundation=source):
                p=symbol_plan.prepare(self.payload(source,('rd round','x single crochet','o chain')))
                built=next(iter(p['input']['library']['source_constructions'].values()))
                self.assertIsNotNone(built);self.assertEqual(built['text'],expected)
        p=symbol_plan.prepare(self.payload('1. r: 3 (4)\u25a1, 2 (3)\u25cb (= 5 (7) sts)',
            ('r row','\u25a1 knit','\u25cb purl'),craft='knitting'))
        built=next(iter(p['input']['library']['source_constructions'].values()))
        self.assertEqual(built['text'],'Row 1: k 3 (4), p 2 (3) (5 (7) sts)')

    def test_separate_glyph_lines_bind_to_their_own_definition_not_the_next_stitch_height(self):
        from app.ai_import import source_operations
        value=self.payload('1. rd: 2\uf001 (4 sts)')
        data=page_xml(['<word xMin="10" yMin="5" xMax="70" yMax="15">rd round</word>',
            '<word xMin="10" yMin="30" xMax="20" yMax="40">\uf001</word>',
            '<word xMin="30" yMin="30" xMax="90" yMax="40">2 stitches into 1 stitch</word>',
            '<word xMin="30" yMin="55" xMax="90" yMax="65">half double crochet</word>'])
        for record in value['images']:record['context']=source_context.project(data,FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        options=source_operations.options(value)
        self.assertTrue(options);self.assertEqual({option['native'] for option in options},{'inc'})
        self.assertEqual({option['definition'] for option in options},{'t3'})
        self.assertEqual({option['mark'] for option in options},{'t2'})
        far=page_xml(['<word xMin="10" yMin="30" xMax="20" yMax="40">\uf001</word>',
            '<word xMin="65" yMin="30" xMax="90" yMax="40">half double crochet</word>'])
        for record in value['images']:record['context']=source_context.project(far,FRAME,[0,0,1,1])
        value['input']['source_images']=images.describe(value['images'])
        self.assertEqual(source_operations.options(value),[])

    def test_bad_or_incomplete_legend_and_unread_work_cannot_be_constructed(self):
        from app.ai_import import symbol_plan,source_operations
        ambiguous=self.payload('1. rd: 3X (3 sts)',('rd round','X single crochet','X double crochet'))
        self.assertEqual(source_operations.options(ambiguous),[])
        for kind in ('partial','truncated'):
            bad=self.payload('1. rd: 3X (3 sts)')
            for record in bad['images']:
                if kind=='partial':
                    for line in record['context']['lines']:line['partial']=True
                else:record['context']['truncated']=True
            bad['input']['source_images']=images.describe(bad['images'])
            with self.subTest(kind=kind):self.assertEqual(source_operations.options(bad),[])
        p=symbol_plan.prepare(self.payload('1. rd: 3X, unknown mark (3 sts)'))
        self.assertIsNone(next(iter(p['input']['library']['source_constructions'].values())))
        u,=p['input']['units']
        raw={'format':'stitch-native-plan/11','entries':{u['target']:{'operation':'symbols','text':None,
             'explanation':'Do not omit the remaining work.','uncertainty':None}}}
        self.assertEqual(symbol_plan.normalize(raw,p)['entries'][0]['action'],'keep')
        long=self.payload('1. rd: '+','.join(['1X']*600)+' (600 sts)')
        self.assertLess(len(long['input']['units'][0]['text']),2000)
        p=symbol_plan.prepare(long)
        self.assertIsNone(next(iter(p['input']['library']['source_constructions'].values())))
        self.assertFalse(symbol_plan.available(long))

    def test_plan_serialization_and_built_text_are_source_bound_in_json_and_tool_modes(self):
        from app.ai_import import symbol_plan,proposals,native_tools
        value=self.payload('1. rd: 7X (= 7 sts)');p=symbol_plan.prepare(value)
        u,=p['input']['units'];raw={'format':'stitch-native-plan/11','entries':{u['target']:{
            'operation':'symbols','text':None,'explanation':'Keep all seven stitches.','uncertainty':None}}}
        made=symbol_plan.normalize(raw,json.loads(json.dumps(p)))
        self.assertEqual(made['entries'][0]['text'],'Round 1: 7 sc (7 sts)')
        self.assertEqual(symbol_plan.normalize(raw,json.loads(json.dumps(symbol_plan.prepare(value,json_mode=True)))),made)
        wire={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{
            'name':native_tools.NAME,'arguments':json.dumps(raw)}}]}}]}
        self.assertEqual(symbol_plan.proposal(wire,p),made)
        self.assertEqual(native_tools.proposal(wire,p),made)
        self.assertEqual(proposals.for_payload(made,p),made)
        self.assertEqual(native_tools.tool(p)['function']['parameters'],symbol_plan.schema(p))
        empty=copy.deepcopy(raw);empty['entries'][u['target']]=None
        available=symbol_plan.normalize(empty,p)['entries'][0]
        self.assertEqual(available['origin'],'source_legend')
        self.assertEqual(available['text'],made['entries'][0]['text'])
        self.assertIn('AI did not review',available['uncertainty'])
        kept=copy.deepcopy(raw);kept['entries'][u['target']].update(operation='keep',uncertainty='The legend needs checking.')
        retained=symbol_plan.normalize(kept,p)['entries'][0]
        self.assertEqual((retained['action'],retained['origin'],retained['text']),('keep','model',u['text']))
        wrong=copy.deepcopy(made);wrong['entries'][0]['text']='Round 1: 4 sc (7 sts)'
        with self.assertRaises(proposals.Invalid):symbol_plan.for_payload(wrong,p)
        wrong=copy.deepcopy(raw);wrong['entries'][u['target']]['text']='4 sc'
        with self.assertRaises(proposals.Invalid):symbol_plan.normalize(wrong,p)


class SequenceInstructions(unittest.TestCase):
    payload=SourceOperations.payload

    def request(self,source,legend=('rd round','sr shortened row','X single crochet','* Keep the stitch marker at the displaced end.')):
        from app.ai_import import native_tools
        payload=self.payload(source,legend)
        record=payload['images'][0]
        notes=[line for line in record['context']['lines'] if line['text'].startswith('*')]
        payload['input']['source_notes']=[{'image':1,'page':record['page'],'region':'source-note','sha256':line['sha256'],
            'text':line['text'],'lines':[line['id']]} for line in notes]
        return native_tools.prepare(payload)

    def choice(self,payload,text,operation='body'):
        target=payload['input']['units'][0]['target']
        version=payload['input']['library']['schema'].rsplit('/',1)[1]
        return {'format':'stitch-native-plan/'+version,'entries':{target:{'operation':operation,'text':text,
            'explanation':'Keep the source label, working conditions and every quantity.','uncertainty':None}}}

    def test_shortened_and_marked_steps_keep_their_qualifier_and_turn_without_full_round_counts(self):
        from app.ai_import import native_tools
        from app.native import document,interpreted
        import native_fixtures as nf
        for source,body,expected in (
            ('38. sr: 4X, turn (= 4 sts)','4 sc, turn','Shortened row 38: 4 sc, turn (4 sts)'),
            ('39. sr*: 4X, turn (= 4 sts)','4 sc, turn','Shortened row 39*: 4 sc, turn (4 sts)'),
            ('15. rd*: 4X (= 4 sts)','4 sc','Round 15*: 4 sc (4 sts)'),
        ):
            with self.subTest(source=source):
                payload=self.request(source);raw=self.choice(payload,body)
                if '*' in source:expected+='\n* Keep the stitch marker at the displaced end.'
                wire={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{
                    'name':native_tools.NAME,'arguments':json.dumps(raw)}}]}}]}
                result=native_tools.proposal(wire,payload);entry,=result['entries']
                self.assertEqual((entry['action'],entry['text']),('rewrite_work',expected))
                m=nf.manifest_of(source);info=nf.info_of(m);review=document.empty_review('crochet','en','us',profile='community-en/12')
                review['corrections']=[{'id':'qualified','target':entry['target'],'target_sha256':entry['target_sha256'],
                    'text':entry['text'],'reason':entry['explanation']}]
                before=document.derive(m,info,review)
                review=interpreted.review_of(before,[{'correction':'qualified','ranges':[[0,len(expected)]],'note':'Counts unchecked.'}])
                after=document.derive(m,info,review);document.validate(after,m,info)
                work,=[n for s in after['sections'] for n in s['items'] if n['type']=='work']
                self.assertEqual(work['text'],expected)
                self.assertFalse(any(n['type']=='row' for s in after['sections'] for n in s['items']))
                self.assertEqual(after['source'],before['source'])

    def test_sequence_body_cannot_drop_turns_operands_or_supply_a_different_label_or_total(self):
        from app.ai_import import native_tools,proposals
        payload=self.request('38. sr: 4X, turn (= 4 sts)')
        for body,operation in (('4 sc','body'),('5 sc, turn','body'),('Round 38: 4 sc, turn','rewrite'),
                               ('4 sc, turn (5 sts)','body'),(None,'reference')):
            raw=self.choice(payload,body,operation)
            wire={'choices':[{'message':{'tool_calls':[{'type':'function','function':{
                'name':native_tools.NAME,'arguments':json.dumps(raw)}}]},'finish_reason':'tool_calls'}]}
            with self.subTest(body=body,operation=operation):
                self.assertEqual(native_tools.proposal(wire,payload)['entries'][0]['action'],'keep')
        # A bound alias range keeps arithmetic, including an incorrect printed total.
        p=self.request('7 - 9. rd: 4X (= 5 sts)');raw=self.choice(p,'4 sc')
        from app.ai_import import sequence_plan
        entry=sequence_plan.normalize(raw,p)['entries'][0]
        self.assertEqual((entry['action'],entry['text']),('rewrite','Rounds 7-9: 4 sc (5 sts)'))
        self.assertEqual(sequence_plan.normalize(self.choice(p,'make 4 petal stitches','manual_body'),p)['entries'][0]['action'],'keep')
        wrong=copy.deepcopy(entry);wrong['text']='Rounds 7-10: 4 sc (5 sts)'
        with self.assertRaises(proposals.Invalid):sequence_plan.for_payload({'schema':'stitch-ai-proposal','version':10,'entries':[wrong]},p)
        repeated=self.request('38. sr: 4X, turn, 4X, turn (= 4 sts)')
        self.assertEqual(sequence_plan.normalize(self.choice(repeated,'4 sc, turn, 4 sc'),repeated)['entries'][0]['action'],'keep')
        # The printed continuation may be separated by a photo caption. It is
        # still unfinished work, not permission to drop its final stitches.
        for source,body,operation in (
            ('39. sr*: 15X, 1 slip stitch (now continue into the stitches','15 sc, 1 slip stitch (now continue into the stitches','manual_body'),
            ('which lie below) 3X (= 31 sts)',None,'reference'),
            ('Round 40: 11X (The row goes through the stitches,','11 sc (The row goes through the stitches,','manual_body'),
        ):
            with self.subTest(incomplete=source):
                incomplete=self.request(source)
                self.assertEqual(sequence_plan.normalize(self.choice(incomplete,body,operation),incomplete)['entries'][0]['action'],'keep')

    def test_new_sequence_wire_keeps_old_contract_and_unproven_labels_remain_unread(self):
        from app.ai_import import interpret_plan,native_tools,proposals,sequence_plan
        p=self.request('38. sr: 4X, turn (= 4 sts)')
        self.assertEqual(p['input']['library']['schema'],'stitch-import-library/13')
        self.assertEqual(sequence_plan.normalize(self.choice(p,'4 sc, turn'),p)['version'],10)
        plain=sequence_plan.prepare(p,json_mode=True)
        self.assertEqual(sequence_plan.normalize(self.choice(plain,'4 sc, turn'),plain),
                         sequence_plan.normalize(self.choice(p,'4 sc, turn'),p))
        self.assertEqual(proposals.schema_for_payload(plain),sequence_plan.schema(plain))
        for legend in (('X single crochet',),('sr shortened row','sr round','X single crochet')):
            bad=self.request('38. sr: 4X, turn (= 4 sts)',legend)
            self.assertEqual(sequence_plan.normalize(self.choice(bad,'4 sc, turn'),bad)['entries'][0]['action'],'keep')
        missing=self.request('15. rd*: 4X (= 4 sts)',('rd round','X single crochet'))
        self.assertEqual(sequence_plan.normalize(self.choice(missing,'4 sc'),missing)['entries'][0]['action'],'keep')
        marked=self.request('15. rd*: 4X (= 4 sts)');forged=copy.deepcopy(marked)
        forged['input']['source_notes'][0]['text']='* A different marker instruction.'
        import hashlib
        forged['input']['source_notes'][0]['sha256']=hashlib.sha256(forged['input']['source_notes'][0]['text'].encode()).hexdigest()
        with self.assertRaises(proposals.Invalid):sequence_plan.prepare(forged)
        with self.assertRaises(proposals.Invalid):sequence_plan.normalize(self.choice(p,'Changed source','keep'),p)
        # Explicit old payloads are still checked using their original plan12.
        old=interpret_plan.prepare(self.payload('1. rd: 4X (= 5 sts)'))
        self.assertEqual(old['input']['library']['schema'],'stitch-import-library/12')
        self.assertEqual(native_tools.tool(old)['function']['parameters'],interpret_plan.schema(old))


class InterpretedInstructions(unittest.TestCase):
    payload=SourceOperations.payload

    def plan(self,source,wording,operation='manual_body'):
        from app.ai_import import interpret_plan
        value=interpret_plan.prepare(self.payload(source,('rd round','X single crochet','Z petal stitch')))
        unit,=value['input']['units']
        raw={'format':'stitch-native-plan/12','entries':{unit['target']:{'operation':operation,'text':wording,
            'explanation':'Keep the custom stitch and every source operand.','uncertainty':None}}}
        return value,raw

    def test_custom_source_work_has_a_distinct_wire_contract_and_explicit_unchecked_counts(self):
        from app.ai_import import interpret_plan,native_tools,proposals
        payload,raw=self.plan('1. rd: 2X, 1Z, 2X (= 5 sts)','sc 2, make 1 petal stitch, sc 2')
        result=interpret_plan.normalize(raw,payload);entry,=result['entries']
        self.assertEqual((result['version'],entry['action'],entry['text']),
            (9,'rewrite_work','Round 1: sc 2, make 1 petal stitch, sc 2 (5 sts)'))
        self.assertIn('not checked',entry['uncertainty'])
        target=payload['input']['units'][0]['target']
        self.assertNotIn({'type':'null'},interpret_plan.schema(payload)['properties']['entries']['properties'][target]['anyOf'])
        empty=copy.deepcopy(raw);empty['entries'][target]=None
        with self.assertRaises(proposals.Invalid):interpret_plan.normalize(empty,payload)
        self.assertEqual(interpret_plan.for_payload(result,json.loads(json.dumps(payload))),result)
        wire={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{
            'name':native_tools.NAME,'arguments':json.dumps(raw)}}]}}]}
        self.assertEqual(native_tools.proposal(wire,payload),result)
        self.assertEqual(proposals.schema_for_payload(payload),native_tools.tool(payload)['function']['parameters'])
        plain=copy.deepcopy(payload);plain.pop('tool_schema');plain=interpret_plan.prepare(plain,json_mode=True)
        self.assertEqual(interpret_plan.normalize(raw,plain),result)
        # A supported arithmetic form stays structured even if the model asks
        # for unchecked work. Its deliberately incorrect printed total remains.
        known,choice=self.plan('1. rd: 4X (= 5 sts)','sc 4')
        self.assertEqual(interpret_plan.normalize(choice,known)['entries'][0]['action'],'rewrite')
        from app.native import document
        import native_fixtures as nf
        manifest=nf.manifest_of('1. rd: 4X (= 5 sts)');info=nf.info_of(manifest)
        reviewed=document.empty_review('crochet','en','us',profile='community-en/12')
        kept=interpret_plan.normalize(choice,known)['entries'][0]
        reviewed['corrections'].append({'id':'known-count','target':kept['target'],'target_sha256':kept['target_sha256'],
            'text':kept['text'],'reason':'The original total must still be checked.'})
        checked=document.derive(manifest,info,reviewed);document.validate(checked,manifest,info)
        self.assertIn('count_mismatch',[d['code'] for d in checked['diagnostics']])
        self.assertFalse(checked['summary']['approvable'])
        disguised=copy.deepcopy(choice)
        disguised['entries'][next(iter(disguised['entries']))]['text']='make 4 petal stitches'
        self.assertEqual(interpret_plan.normalize(disguised,known)['entries'][0]['action'],'keep')
        forged=copy.deepcopy(result);forged['entries'][0].update(action='rewrite_work',text='Round 1: sc 5 (5 sts)')
        with self.assertRaises(proposals.Invalid):interpret_plan.for_payload(forged,payload)

    def test_manual_wording_cannot_drop_operands_keep_raw_marks_or_hide_numbered_work_as_notes(self):
        from app.ai_import import interpret_plan
        for wording in ('sc 2, make a petal stitch, sc 2','sc 2, make 1 \uf001, sc 2'):
            payload,raw=self.plan('1. rd: 2X, 1Z, 2X (= 5 sts)',wording)
            with self.subTest(wording=wording):self.assertEqual(interpret_plan.normalize(raw,payload)['entries'][0]['action'],'keep')
        payload,raw=self.plan('1. rd: 2X, 1Z, 2X (= 5 sts)',None,operation='reference')
        self.assertEqual(interpret_plan.normalize(raw,payload)['entries'][0]['action'],'keep')
        # Each-stitch work cannot become each-chain work while keeping numbers.
        payload,raw=self.plan('1. rd: 2Z in each stitch (= 8 sts)','make 2 petal stitches in each chain')
        self.assertEqual(interpret_plan.normalize(raw,payload)['entries'][0]['action'],'keep')

    def test_chosen_unknown_span_becomes_native_work_without_resolving_another_fragment(self):
        from app.ai_import import fragments,interpreted_work,proposals
        from app.native import document,interpreted
        import native_fixtures as nf
        source='Chain 7.\nRow 1: sc 2, add 1 petal stitch, sc 2, add 1 leaf stitch (6 sts).'
        manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        review=document.empty_review('crochet','en','us',profile='community-en/12')
        regions=[{'page':p['number'],**r} for p in manifest['pages'] for r in p['regions']]
        units=[u for u in proposals.units(regions,craft='crochet',profile='community-en/12') if 'fragment' in u]
        self.assertEqual(len(units),2)
        first=units[0];bound=fragments.Fragment.model_validate(first['fragment']).bind(first)
        changes=[(bound,'make 1 petal stitch','chosen','Choose the petal instruction only.')]
        merged=fragments.patch(bound.statement_text,[(bound,changes[0][1])])
        ranges=interpreted_work.spans(bound.statement_text,changes,{'chosen'})
        review['corrections'].append({'id':'chosen-row','target':bound.statement_target,'target_sha256':bound.statement_sha256,
            'text':merged,'reason':'Keep the selected petal wording.'})
        before=document.derive(manifest,info,review)
        selected=interpreted.review_of(before,[{'correction':'chosen-row','ranges':ranges,'note':'Counts for the petal are not checked.'}])
        after=document.derive(manifest,info,selected);document.validate(after,manifest,info)
        self.assertEqual(after['source'],before['source'])
        row=next(n for s in after['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual([n['text'] for n in row['clauses'] if n['type']=='work'],['make 1 petal stitch'])
        self.assertEqual([n['text'] for n in row['clauses'] if n['type']=='unknown'],['add 1 leaf stitch'])
        self.assertEqual(row['computed'],[None])
        self.assertIn('unresolved_text',[x['code'] for x in after['diagnostics']])
        # Next chosen fragment preserves the first work decision and its note.
        last=units[1];tail=fragments.Fragment.model_validate(last['fragment']).bind(last)
        later=[(tail,'make 1 leaf stitch','leaf','Choose the leaf.')]
        combined=fragments.patch(merged,[(tail,later[0][1])])
        selected['corrections'][0]['text']=combined
        next_doc=document.derive(manifest,info,selected)
        final_review=interpreted.review_of(next_doc,[{'correction':'chosen-row',
            'ranges':interpreted_work.spans(merged,later,{'leaf'}),'note':'Counts for the leaf are not checked.'}])
        final=document.derive(manifest,info,final_review);document.validate(final,manifest,info)
        self.assertEqual(final_review['classifications'][0],selected['classifications'][0])
        self.assertTrue(final['summary']['approvable'],final['diagnostics'])

    def test_nested_custom_work_keeps_the_turning_chain_note_and_repeat_structure(self):
        from app.native import document,interpreted
        import native_fixtures as nf
        source='Row 1: ch 1 (does not count as a st), [sc 2, add 1 petal stitch] 2 times (6 sts).'
        manifest=nf.manifest_of(source);info=nf.info_of(manifest)
        reviewed=document.empty_review('crochet','en','us',profile='community-en/12')
        region=manifest['pages'][0]['regions'][0];text=source.replace('add 1','make 1')
        reviewed['corrections'].append({'id':'nested-petal','target':region['id']+':0','target_sha256':region['sha256'],
            'text':text,'reason':'Decode only the custom instruction.'})
        initial=document.derive(manifest,info,reviewed)
        start=text.index('make 1 petal stitch')
        selected=interpreted.review_of(initial,[{'correction':'nested-petal','ranges':[[start,start+len('make 1 petal stitch')]],
            'note':'The custom stitch counts are not checked.'}])
        after=document.derive(manifest,info,selected);document.validate(after,manifest,info)
        row=next(n for s in after['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual(row['clauses'][0]['turning'],'does_not_count')
        self.assertEqual([n['type'] for n in row['clauses'][1]['body']],['op','work'])
        self.assertEqual(row['computed'],[None])
        self.assertTrue(after['summary']['approvable'],after['diagnostics'])

    def test_compound_source_definition_can_supply_its_own_count_without_borrowing_other_numbers(self):
        from app.ai_import import interpret_plan
        key='\u25cb\u25a1\u25cb';meaning='Work into the two marked loops before continuing'
        value=self.payload('1. rd: 3X, '+key+', 3X (= 7 sts)',('rd round','X single crochet',key+' '+meaning))
        payload=interpret_plan.prepare(value);target=payload['input']['units'][0]['target']
        raw={'format':'stitch-native-plan/12','entries':{target:{'operation':'manual_body',
            'text':'sc 3, work into the two marked loop before continuing, sc 3',
            'explanation':'Retain the custom definition from this source.','uncertainty':None}}}
        result=interpret_plan.normalize(raw,payload)['entries'][0]
        self.assertEqual(result['action'],'rewrite_work')
        self.assertIn(meaning,result['text'],'the complete original words and plural must be restored')
        for changed in ('sc 3, work into the two marked loops, sc 3',
                        'sc 3, work into the four marked loops before continuing, sc 3'):
            bad=copy.deepcopy(raw);bad['entries'][target]['text']=changed
            with self.subTest(text=changed):self.assertEqual(interpret_plan.normalize(bad,payload)['entries'][0]['action'],'keep')
        for kind in ('partial','other_key','conflicting'):
            bad=copy.deepcopy(value)
            if kind=='other_key':
                bad=self.payload('1. rd: 3X, \u25cb\u25c7\u25cb, 3X (= 7 sts)',('rd round','X single crochet',key+' '+meaning))
            elif kind=='conflicting':
                bad=self.payload('1. rd: 3X, '+key+', 3X (= 7 sts)',
                    ('rd round','X single crochet',key+' '+meaning,key+' Work into the four marked loops before continuing'))
            else:
                for record in bad['images']:
                    for line in record['context']['lines']:line['partial']=True
                bad['input']['source_images']=images.describe(bad['images'])
            request=interpret_plan.prepare(bad);choice=copy.deepcopy(raw)
            next_target=request['input']['units'][0]['target'];choice['entries']={next_target:next(iter(choice['entries'].values()))}
            with self.subTest(legend=kind):self.assertEqual(interpret_plan.normalize(choice,request)['entries'][0]['action'],'keep')
        # A singular use of a count-prefixed technique name is retained as the
        # source's own words; it never becomes a different repetition count.
        value=self.payload('1. rd: 3X, '+key+', 3X (= 7 sts)',
            ('rd round','X single crochet',key+' 1 turn, 3-loop-petal, 1 turn'))
        request=interpret_plan.prepare(value);target=request['input']['units'][0]['target']
        for count,expected in (('1','rewrite_work'),('2','keep')):
            choice={'format':'stitch-native-plan/12','entries':{target:{'operation':'manual_body',
                'text':f'sc 3, 1 turn, make {count} 3-loop-petal, 1 turn, sc 3',
                'explanation':'One named technique from the source definition.','uncertainty':None}}}
            with self.subTest(multiplicity=count):
                result=interpret_plan.normalize(choice,request)['entries'][0]
                self.assertEqual(result['action'],expected)
                if count=='1':self.assertIn('1 turn, 3-loop-petal, 1 turn',result['text'])
