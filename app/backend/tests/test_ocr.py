"""Optional OCR: verified operator installs, source geometry, review gates, and an opt-in real-engine fixture.

The real-engine case runs with STITCH_TEST_OCR_MODELS pointing to explicitly
prepared, pinned language data; ordinary tests never download models.
"""
import copy
import hashlib
import io
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import extraction_fixtures as fx
import native_fixtures as nf
from app.extraction import extract, manifest
from app.native import document
from app.ocr import models, recognize
from test_extraction import job


TSV = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'


class Contract(unittest.TestCase):
    def test_operator_install_is_explicit_verified_atomic_and_works_offline(self):
        data = b'invented test data'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'download'
            source.write_bytes(data)
            pack = {**models.PACKS['en'], 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            with mock.patch.object(models, 'ROOT', root / 'installed'), mock.patch.dict(models.PACKS, en=pack):
                with self.assertRaises(models.Unavailable):
                    models.install('en')
                self.assertFalse(models.ROOT.exists())
                models.install('en', source=source)
                target = models.checked('en')
                self.assertEqual(target.read_bytes(), data)
                source.write_bytes(data[:-1])
                with self.assertRaises(models.Unavailable):
                    models.install('en', source=source)
                self.assertEqual(target.read_bytes(), data)
                self.assertEqual(list(models.ROOT.glob('.install-*')), [])
                target.unlink()
                target.symlink_to(source)
                with self.assertRaises(models.Unavailable):
                    models.checked('en')

    def test_words_keep_numbers_confidence_and_scaled_page_locations(self):
        data = (TSV + '5\t1\t1\t1\t1\t1\t20\t40\t60\t20\t91.25\tCh\n'
                '5\t1\t1\t1\t1\t2\t90\t40\t30\t20\t53.5\t12.\n').encode()
        lines = recognize.words(data, 3, 600, 800, (1200, 1600))
        self.assertEqual([word['text'] for word in lines[0]], ['Ch', '12.'])
        self.assertEqual(lines[0][0], {'id': 'p3w1', 'text': 'Ch', 'bbox': [10.0, 20.0, 40.0, 30.0], 'confidence': 91.25})
        with self.assertRaises(models.Unavailable):
            recognize.words(data.replace(b'91.25', b'nan'), 3, 600, 800, (1200, 1600))
        with self.assertRaises(models.Unavailable):
            recognize.words(data.replace(b'\t20\t40\t60', b'\t1201\t40\t60'), 3, 600, 800, (1200, 1600))

    def test_ocr_without_data_keeps_every_scan_explicitly_unread(self):
        data = fx.pdf(fx.scan)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'scan.pdf'
            path.write_bytes(data)
            source = job(data)
            source.update(extractor_version='1.2-en', settings_sha256=manifest.settings_sha256('pdf', '1.2-en'))
            made = extract.run(manifest.identity(source), path, lambda *args: None, time.monotonic() + 60, folder)
        manifest.validate(made)
        self.assertEqual(made['status'], 'needs_ocr')
        self.assertEqual(made['pages'][0]['diagnostics'][0], {'code': 'needs_ocr', 'reason': 'ocr_unavailable'})
        self.assertEqual(made['source']['sha256'], hashlib.sha256(data).hexdigest())


@unittest.skipUnless(os.environ.get('STITCH_TEST_OCR_MODELS'), 'Prepare pinned model data explicitly for the real OCR check')
class Engine(unittest.TestCase):
    def test_image_only_pdf_keeps_original_numbers_and_requires_native_review(self):
        data, lines = fx.ocr_pattern()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'scan.pdf'
            path.write_bytes(data)
            source = job(data)
            source.update(extractor_version='1.2-en', settings_sha256=manifest.settings_sha256('pdf', '1.2-en'))
            made = extract.run(manifest.identity(source), path, lambda *args: None, time.monotonic() + 60,
                               os.environ['STITCH_TEST_OCR_MODELS'])
            old = made
            source.update(extractor_version='1.4-en', settings_sha256=manifest.settings_sha256('pdf', '1.4-en'))
            made = extract.run(manifest.identity(source), path, lambda *args: None, time.monotonic() + 60,
                               os.environ['STITCH_TEST_OCR_MODELS'])
            previous=made
            source.update(extractor_version='1.6-en',settings_sha256=manifest.settings_sha256('pdf','1.6-en'))
            made=extract.run(manifest.identity(source),path,lambda *args:None,time.monotonic()+60,
                             os.environ['STITCH_TEST_OCR_MODELS'])
        manifest.validate(old);manifest.validate(previous)
        self.assertEqual(previous['extractor']['version'],'1.4-en')
        self.assertEqual(previous['pages'][0]['words'],made['pages'][0]['words'])
        self.assertEqual(previous['pages'][0]['ocr'],made['pages'][0]['ocr'])
        manifest.validate(made)
        self.assertEqual(old['pages'][0]['words'], made['pages'][0]['words'])
        self.assertEqual(old['pages'][0]['ocr'], made['pages'][0]['ocr'])
        self.assertEqual(manifest.ocr_language(old['extractor']['version']), 'en')
        self.assertEqual(manifest.ocr_language(made['extractor']['version']), 'en')
        page = made['pages'][0]
        text = '\n'.join(line['text'] for line in page['lines'])
        # Recognition may change punctuation/case; those observations are not silently
        # corrected. Check the consequential numbers and retain the review gate.
        self.assertEqual(re.findall(r'\d+', text), re.findall(r'\d+', '\n'.join(lines)))
        self.assertIn('row 1: sc in next 6 sts', text.lower())
        self.assertFalse(page['text_layer'])
        self.assertEqual(page['status'], 'uncertain')
        self.assertEqual(page['ocr']['model_sha256'], models.PACKS['en']['sha256'])
        self.assertTrue(all(0 <= word['confidence'] <= 100 for word in page['words']))
        self.assertEqual(made['source']['sha256'], hashlib.sha256(data).hexdigest())
        wrong = copy.deepcopy(made)
        wrong['pages'][0]['ocr']['model_sha256'] = '0' * 64
        with self.assertRaises(manifest.Invalid):
            manifest.validate(wrong)
        wrong = copy.deepcopy(made)
        wrong['extractor']['version'] = '1.1'
        with self.assertRaises(manifest.Invalid):
            manifest.validate(wrong)
        known = nf.info_of(made)
        native = document.derive(made, known, document.empty_review('crochet', 'en', 'us'))
        document.validate(native, made, known)
        self.assertIn('reading_order_uncertain', [item['code'] for item in native['diagnostics']])
        self.assertFalse(native['summary']['approvable'])
        rows = [item for section in native['sections'] for item in section['items'] if item['type'] == 'row']
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]['computed'], [6])


if __name__ == '__main__':
    unittest.main()
