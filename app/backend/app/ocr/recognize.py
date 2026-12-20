"""Page-scoped OCR inside the existing supervised extraction process. No network or database."""
import csv
import io
import math
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from app.extraction import tools
from app.ocr import models

DPI, MOST_PIXELS, MOST_PAGES = 200, 20_000_000, 50
MOST_WORDS = 20_000


def version():
    try:
        reply = subprocess.run(['tesseract', '--version'], capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
        found = re.search(rb'tesseract\s+([0-9.]+)', reply.stdout + reply.stderr)
        return found[1].decode() if found else 'unknown'
    except (OSError, subprocess.SubprocessError):
        return 'unavailable'


def words(data, number, width, height, pixels):
    """TSV reading order and confidence are observations, never corrected stitch text."""
    groups, found, index = [], None, 0
    required = {'level', 'block_num', 'par_num', 'line_num', 'left', 'top', 'width', 'height', 'conf', 'text'}
    try:
        rows = csv.DictReader(io.StringIO(data.decode('utf-8')), delimiter='\t', quoting=csv.QUOTE_NONE)
        if not required <= set(rows.fieldnames or ()):
            raise ValueError('OCR columns')
        for row in rows:
            if row['level'] != '5' or not row['text'].strip():
                continue
            confidence = float(row['conf'])
            x, y, w, h = (int(row[name]) for name in ('left', 'top', 'width', 'height'))
            if not math.isfinite(confidence) or not 0 <= confidence <= 100 or min(x, y, w, h) < 0 or x + w > pixels[0] or y + h > pixels[1]:
                raise ValueError('OCR geometry or confidence')
            index += 1
            if index > MOST_WORDS:
                raise tools.Stopped('too_many_words')
            key = tuple(row[name] for name in ('block_num', 'par_num', 'line_num'))
            if key != found:
                groups.append([])
                found = key
            groups[-1].append({'id': f'p{number}w{index}', 'text': row['text'].strip(),
                               'bbox': [round(x * width / pixels[0], 2), round(y * height / pixels[1], 2),
                                        round((x + w) * width / pixels[0], 2), round((y + h) * height / pixels[1], 2)],
                               'confidence': round(confidence, 2)})
    except (ValueError, KeyError, TypeError, UnicodeError, csv.Error, ZeroDivisionError) as exc:
        raise models.Unavailable('The OCR result could not be read') from exc
    return groups


class Reader:
    def __init__(self, language, folder, deadline, workspace=None):
        self.language, self.deadline, self.count = language, deadline, 0
        self.engine = version()
        self.pack = models.PACKS[language]
        self.temporary = tempfile.TemporaryDirectory(prefix='stitch-ocr-', dir=workspace)
        self.folder = Path(self.temporary.name)
        self.ready = False
        try:
            if self.engine in ('unavailable', 'unknown') or folder is None:
                raise models.Unavailable('OCR is unavailable')
            source = models.checked(language, folder)
            with source.open('rb') as reader, (self.folder / source.name).open('wb') as writer:
                remaining = self.pack['size']
                while remaining:
                    chunk = reader.read(min(128 * 1024, remaining))
                    if not chunk:
                        raise models.Unavailable('The OCR language data changed')
                    writer.write(chunk)
                    remaining -= len(chunk)
                if reader.read(1):
                    raise models.Unavailable('The OCR language data changed')
            models.checked(language, self.folder)
            self.ready = True
        except (models.Unavailable, OSError):
            pass

    def close(self):
        self.temporary.cleanup()

    def page(self, path, page):
        """Returns lines and an explicit outcome; a refused page remains needs_ocr."""
        if not self.ready:
            return [], 'ocr_unavailable'
        self.count += 1
        if self.count > MOST_PAGES:
            return [], 'ocr_page_limit'
        if page['width'] * page['height'] * (DPI / 72) ** 2 > MOST_PIXELS:
            return [], 'ocr_image_too_large'
        picture = self.folder / 'page.png'
        try:
            data = tools.run(['pdftoppm', '-f', str(page['number']), '-l', str(page['number']), '-singlefile', '-r', str(DPI),
                              '-png', str(path)], lambda: False, self.deadline)
            picture.write_bytes(data)
            with Image.open(picture) as image:
                pixels = image.size
                if min(pixels) < 1 or pixels[0] * pixels[1] > MOST_PIXELS:
                    return [], 'ocr_image_too_large'
            data = tools.run(['tesseract', str(picture), 'stdout', '--tessdata-dir', str(self.folder), '-l', self.pack['code'],
                              '--oem', '1', '--psm', '3', '-c', 'tessedit_create_tsv=1'], lambda: False, self.deadline)
            lines = words(data, page['number'], page['width'], page['height'], pixels)
            return lines, 'ocr_text' if lines else 'ocr_empty'
        except (models.Unavailable, OSError, Image.DecompressionBombError):
            return [], 'ocr_failed'
        except tools.Stopped as exc:
            if exc.code in ('timeout', 'cancelled', 'too_many_words'):
                raise
            return [], 'ocr_failed'
        finally:
            picture.unlink(missing_ok=True)

    def observation(self, lines):
        confidence = [word['confidence'] for line in lines for word in line]
        return {'engine_version': self.engine, 'language': self.language, 'model_sha256': self.pack['sha256'],
                'mean_confidence': round(sum(confidence) / len(confidence), 2)}
