"""A deterministic reading copy of ordered source pictures, inside the bounded child.

This copy is input for the PDF/OCR reader. It adds no words or furniture, never
crops a page, and never changes an uploaded file. Database ownership and frozen
revision membership are the caller's responsibility; every input is verified
again here before decoding. No network or application startup imports.
"""
import hashlib
import io
import math
import time
import warnings
from pathlib import Path

from PIL import Image, ImageOps, __version__ as PILLOW_VERSION
from reportlab import Version as REPORTLAB_VERSION
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.extraction.manifest import MOST_MANIFEST
from app.extraction.tools import Stopped
from app.ocr.recognize import DPI, MOST_PAGES, MOST_PIXELS

PROFILE = 'image-pages/1'
MOST_BYTES, MOST_INPUT_BYTES = 64 * 1024 * 1024, 128 * 1024 * 1024
MOST_IMAGE_PIXELS, MOST_TOTAL_PIXELS = 40_000_000, 100_000_000
FORMATS = {'image/png': 'PNG', 'image/jpeg': 'JPEG', 'image/webp': 'WEBP'}


def render(inputs, target: Path, deadline: float, progress=lambda *_: None):
    """One whole, orientation-corrected image per page, in the supplied order.

    Page dimensions keep the picture's aspect ratio. At the OCR profile's DPI
    they fit its pixel limit; the embedded image keeps its original resolution.
    The child supervisor supplies the overall memory/time/file-size limits and
    removes its private directory on failure or cancellation.
    """
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= MOST_PAGES:
        raise Stopped('too_many_pages')
    if any(not isinstance(item, dict) or set(item) != {'path', 'sha256', 'size', 'media_type'} for item in inputs):
        raise Stopped('asset_changed')
    if any(type(item['size']) is not int or not 0 < item['size'] <= MOST_BYTES for item in inputs):
        raise Stopped('source_too_large')
    if sum(item['size'] for item in inputs) > MOST_INPUT_BYTES:
        raise Stopped('source_too_large')
    target = Path(target)
    pdf = Canvas(str(target), invariant=1, pageCompression=1)
    pdf.setTitle('Pattern reading pages')
    pdf.setAuthor('')
    pdf.setCreator(PROFILE)
    pages, total_pixels = [], 0
    try:
        for number, item in enumerate(inputs, 1):
            if time.monotonic() > deadline:
                raise Stopped('timeout')
            path = Path(item['path'])
            if path.stat().st_size != item['size']:
                raise Stopped('asset_changed')
            raw = path.read_bytes()
            if len(raw) != item['size'] or hashlib.sha256(raw).hexdigest() != item['sha256']:
                raise Stopped('asset_changed')
            # Header checks precede load(), colour conversion and orientation.
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as image:
                    width, height = image.size
                    total_pixels += width * height
                    if min(width, height) < 1 or width * height > MOST_IMAGE_PIXELS or total_pixels > MOST_TOTAL_PIXELS:
                        raise Stopped('source_too_large')
                    if image.format != FORMATS.get(item['media_type']) or getattr(image, 'n_frames', 1) != 1:
                        raise Stopped('unreadable_image')
                    oriented = ImageOps.exif_transpose(image)
                    try:
                        # A white background preserves transparent screenshot text.
                        rgba = oriented.convert('RGBA')
                        try:
                            rgb = Image.new('RGB', rgba.size, 'white')
                            try:
                                rgb.paste(rgba, mask=rgba.getchannel('A'))
                                width, height = rgb.size
                                # Leave rounding room for Poppler's integer pixels.
                                scale = min(1.0, math.sqrt((MOST_PIXELS - 20_000) / (width * height)))
                                points = (width * scale * 72 / DPI, height * scale * 72 / DPI)
                                pdf.setPageSize(points)
                                pdf.drawImage(ImageReader(rgb), 0, 0, width=points[0], height=points[1])
                                pdf.showPage()
                                pages.append({'number': number, 'width': width, 'height': height,
                                              'page_width': points[0], 'page_height': points[1], 'sha256': item['sha256']})
                            finally:
                                rgb.close()
                        finally:
                            rgba.close()
                    finally:
                        oriented.close()
            progress(number, len(inputs))
        pdf.save()
        if time.monotonic() > deadline:
            raise Stopped('timeout')
        if target.stat().st_size > MOST_MANIFEST:
            raise Stopped('output_too_large')
        return {'profile': PROFILE, 'pages': pages, 'tools': {'pillow': PILLOW_VERSION, 'reportlab': REPORTLAB_VERSION}}
    except Stopped:
        target.unlink(missing_ok=True)
        raise
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        target.unlink(missing_ok=True)
        raise Stopped('unreadable_image') from exc
