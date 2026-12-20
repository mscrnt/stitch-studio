"""Native reference schematics, with invented pixels and source-bound review only."""
import copy
import hashlib
import io
import json
import random
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image,ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

from app.native import document,figures,transfer
from app.extraction import manifest
import native_fixtures as nf


def image_bytes(accent='red'):
    image=Image.new('RGB',(120,80),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((12,12,108,68),outline='black',width=2);draw.line((12,40,108,40),fill=accent,width=2)
    stream=io.BytesIO();image.save(stream,'PNG');return stream.getvalue()


def diagram_pdf():
    stream=io.BytesIO();pdf=canvas.Canvas(stream,pagesize=(300,300),invariant=1)
    pdf.drawString(20,278,'Cast on 4 sts.');pdf.drawString(20,260,'Row 1: k4 (4 sts).')
    pdf.drawImage(ImageReader(io.BytesIO(image_bytes())),60,60,width=120,height=80)
    pdf.save();return stream.getvalue()


class Figures(unittest.TestCase):
    def test_native_figure_keeps_exact_pixels_source_and_private_note_boundaries(self):
        source=nf.manifest_of('Cast on 4 sts.\nRow 1: k4 (4 sts).')
        source['kind']='pdf';source['pages'][0]['diagnostics'].append({'code':'graphics_not_interpreted'})
        source['extractor']['settings_sha256']=manifest.settings_sha256('pdf',source['extractor']['version'])
        info=nf.info_of(source);info['media_type']='application/pdf'
        review=document.empty_review('knitting','en','unknown',profile=figures.PROFILE)
        entry={'id':'diagram','page':1,'crop':[0.1,0.2,0.9,0.8],'caption':'How the two pieces meet',
               'file_sha256':info['file_sha256'],'note':'A private check of this source schematic.'}
        review['figures'].append(entry)
        image=figures.png_record(image_bytes());info['figures']={'diagram':figures.record(entry,image)}
        before=document.derive(source,info,review);document.validate(before,source,info)
        self.assertIn('graphics_not_interpreted',[d['code'] for d in before['diagnostics']])
        review['pages'].append({'id':'graphic-check','page':1,'decision':'graphics_schematic','note':'The graphics are supporting schematics, not a stitch chart.'})
        kept=document.derive(source,info,review);document.validate(kept,source,info)
        self.assertTrue(kept['summary']['approvable'],kept['diagnostics'])
        self.assertEqual(figures.checked_png(kept['figures'][0]['image']),image_bytes())
        self.assertEqual([n['type'] for s in kept['sections'] for n in s['items']],['setup','row'])
        self.assertEqual(kept['sections'][-1]['items'][-1]['computed'],[4])
        self.assertEqual(kept['source'],before['source'])
        uncertain=copy.deepcopy(source);uncertain['pages'][0]['status']='uncertain'
        self.assertIn('reading_order_uncertain',[d['code'] for d in document.derive(uncertain,info,review)['diagnostics']])
        unread=copy.deepcopy(source);unread['pages'][0]['status']='needs_ocr'
        self.assertIn('page_needs_ocr',[d['code'] for d in document.derive(unread,info,review)['diagnostics']])
        passed=transfer.from_approved(kept,{});transfer.validate(passed)
        self.assertEqual(passed['figures'],kept['figures'])
        self.assertNotIn(entry['note'],json.dumps(passed));self.assertNotIn('supporting schematics',json.dumps(passed))
        missing=copy.deepcopy(info);missing['figures']={}
        with self.assertRaises(document.Invalid):document.derive(source,missing,review)
        removed=copy.deepcopy(review);removed['figures']=[]
        after=document.derive(source,info,removed)
        self.assertIn('graphics_not_interpreted',[d['code'] for d in after['diagnostics']])
        legacy=copy.deepcopy(review);legacy['profile']='community-en/9'
        with self.assertRaises(document.Invalid):document.check_review(legacy)
        corrupt=copy.deepcopy(kept);corrupt['figures'][0]['image']['width']=True
        with self.assertRaises(document.Invalid):document.validate(corrupt,source,info)
        outside=copy.deepcopy(review);outside['figures'][0]['crop']=[0,0,2,1]
        with self.assertRaises(document.Invalid):document.check_review(outside)

    def test_crop_rendering_uses_source_bytes_and_reuses_saved_pixels_without_a_new_tool_run(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'invented.pdf'
            pdf=canvas.Canvas(str(path),pagesize=(240,160))
            pdf.drawImage(ImageReader(io.BytesIO(image_bytes())),60,40,width=120,height=80)
            pdf.showPage();pdf.setPageSize((600,900))
            photo=Image.frombytes('RGB',(1200,1800),random.Random(7).randbytes(1200*1800*3))
            pdf.drawImage(ImageReader(photo),0,0,width=600,height=900);pdf.save()
            data=path.read_bytes();sha=hashlib.sha256(data).hexdigest()
            source={'path':str(path),'sha256':sha,'size':len(data),'media_type':'application/pdf'}
            entry={'id':'diagram','page':1,'crop':[.25,.25,.75,.75],'caption':'Invented assembly', 'file_sha256':sha,'note':'Checked.'}
            made=figures.render(source,[entry],[],lambda:False,time.monotonic()+20)
            first=made['diagram'];self.assertEqual(first['crop'],entry['crop'])
            with Image.open(io.BytesIO(figures.checked_png(first['image']))) as image:
                self.assertGreater(image.width,image.height)
                self.assertLess(image.getpixel((image.width//2,image.height//2))[1],100)
            full={**entry,'id':'whole-page','page':2,'crop':[0,0,1,1]}
            page=figures.render(source,[full],[],lambda:False,time.monotonic()+20)['whole-page']
            self.assertEqual(page['crop'],[0,0,1,1])
            self.assertLessEqual(page['image']['size'],figures.MOST_PNG)
            self.assertLessEqual(max(page['image']['width'],page['image']['height']),figures.MOST_SIDE)
            self.assertAlmostEqual(page['image']['width']/page['image']['height'],2/3,places=2)
            figures.checked_png(page['image'])
            path.unlink()
            changed={**entry,'caption':'A different public caption','note':'A different private note'}
            reused=figures.render(source,[changed],list(made.values()),lambda:False,time.monotonic()+1)
            self.assertEqual(reused['diagram']['image'],first['image'])
            wrong={**entry,'file_sha256':'0'*64}
            with self.assertRaises(document.Invalid):figures.render(source,[wrong],[],lambda:False,time.monotonic()+1)


if __name__=='__main__':unittest.main()
