"""Reading copies preserve picture order/orientation without changing originals."""
import hashlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

import native_fixtures as nf
import extraction_fixtures as fx
from app.extraction import extract, manifest, tools
from app.native import document
from app.native.crochet_loops import PROFILE
from app.ocr import pages
from test_extraction import job


def source(path, image, media='image/png', **options):
    image.save(path, format=pages.FORMATS[media], **options)
    data = path.read_bytes()
    return {'path': str(path), 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data), 'media_type': media}


class ReadingPages(unittest.TestCase):
    def test_page_order_orientation_and_exact_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = Image.new('RGB', (300, 100), 'white')
            ImageDraw.Draw(image).rectangle((0, 0, 150, 100), fill='red')
            exif = Image.Exif()
            exif[274] = 6
            first = source(root / 'first.jpg', image, 'image/jpeg', exif=exif, quality=98)
            second = source(root / 'second.png', Image.new('RGBA', (120, 200), (0, 0, 0, 0)))
            inputs = [first, second]
            originals = [Path(item['path']).read_bytes() for item in inputs]
            target, again = root / 'one.pdf', root / 'two.pdf'
            result = pages.render(inputs, target, time.monotonic() + 60)
            self.assertEqual(pages.render(inputs, again, time.monotonic() + 60), result)
            self.assertEqual(target.read_bytes(), again.read_bytes())
            self.assertEqual([(p['width'], p['height'], p['sha256']) for p in result['pages']],
                             [(100, 300, first['sha256']), (120, 200, second['sha256'])])
            self.assertEqual(tools.page_count(target, lambda: False, time.monotonic() + 20), 2)
            self.assertEqual([Path(item['path']).read_bytes() for item in inputs], originals)
            for number in (1, 2):
                raster = tools.run(['pdftoppm', '-f', str(number), '-l', str(number), '-singlefile', '-r', '200', '-png', str(target)],
                                   lambda: False, time.monotonic() + 20)
                with Image.open(io.BytesIO(raster)) as shown:
                    if number == 1:
                        self.assertLess(shown.width, shown.height)
                        self.assertGreater(shown.getpixel((50, 30))[0], 240)
                        self.assertLess(shown.getpixel((50, 30))[1], 20)
                        self.assertGreater(shown.getpixel((50, 270))[1], 240)
                    else:
                        self.assertEqual(shown.convert('RGB').getpixel((50, 50)), (255, 255, 255))

    def test_unreadable_changed_and_over_limit_images_never_leave_a_reading_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = source(root / 'one.png', Image.new('RGB', (100, 100), 'white'))
            animated = Image.new('RGB', (100, 100), 'red')
            animated.save(root / 'animated.webp', save_all=True, append_images=[Image.new('RGB', (100, 100), 'blue')])
            data = (root / 'animated.webp').read_bytes()
            animation = {'path': str(root / 'animated.webp'), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'media_type': 'image/webp'}
            target = root / 'reading.pdf'
            for items, expected in (([first, {**first, 'sha256': '0' * 64}], 'asset_changed'), ([animation], 'unreadable_image')):
                with self.subTest(expected), self.assertRaises(tools.Stopped) as raised:
                    pages.render(items, target, time.monotonic() + 60)
                self.assertEqual(raised.exception.code, expected)
                self.assertFalse(target.exists())
            with mock.patch.object(pages, 'MOST_IMAGE_PIXELS', 9999), self.assertRaises(tools.Stopped) as raised:
                pages.render([first], target, time.monotonic() + 60)
            self.assertEqual(raised.exception.code, 'source_too_large')
            self.assertFalse(target.exists())


@unittest.skipUnless(os.environ.get('STITCH_TEST_OCR_MODELS'), 'Prepare pinned language data explicitly')
class Recognition(unittest.TestCase):
    def test_two_pictures_become_native_rows_in_source_order_with_review_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root, inputs = Path(folder), []
            pictures, _lines = fx.picture_pattern()
            for name, data in pictures:
                path = root / name
                path.write_bytes(data)
                inputs.append({'path': str(path), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'media_type': 'image/png'})
            target = root / 'reading.pdf'
            pages.render(inputs, target, time.monotonic() + 60)
            original = target.read_bytes()
            identity = job(original)
            identity.update(extractor_version='1.2-en', settings_sha256=manifest.settings_sha256('pdf', '1.2-en'))
            made = extract.run(manifest.identity(identity), target, lambda *_: None, time.monotonic() + 60,
                               os.environ['STITCH_TEST_OCR_MODELS'])
            info = nf.info_of(made)
            native = document.derive(made, info, document.empty_review('crochet', 'en', 'us', PROFILE))
            document.validate(native, made, info)
            rows = [node for section in native['sections'] for node in section['items'] if node['type'] == 'row']
            self.assertEqual([node['from'] for node in rows], [1, 2])
            self.assertEqual([node['computed'] for node in rows], [[6], [6]])
            self.assertEqual(made['counts']['pages'], 2)
            self.assertTrue(all(page.get('ocr') for page in made['pages']))
            self.assertFalse(native['summary']['approvable'])


if __name__ == '__main__':
    unittest.main()
