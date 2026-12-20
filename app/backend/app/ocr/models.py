"""Pinned, optional Tesseract language data. Importing this module never writes or downloads.

Only the operator CLI installs data. Recognition itself has no network access and
uses a hash-checked pack copied into the extraction child's private directory.
"""
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from app.core.paths import DATA_ROOT

REGISTRY = json.loads(Path(__file__).with_name('models.json').read_text(encoding='utf-8'))
PACKS = {item['language']: {'code': code, **item} for code, item in REGISTRY['models'].items()}
ROOT = DATA_ROOT / 'models' / 'ocr' / REGISTRY['commit']
PROFILE = 'community-ocr/1/'
PREVIOUS_PROFILE = 'community-ocr/2/'
CURRENT_PROFILE = 'community-ocr/3/'
MOST_SECONDS = 90


class Unavailable(ValueError):
    pass


def profile(language):
    return CURRENT_PROFILE + language


def language(selected):
    if isinstance(selected, str):
        for prefix in (PROFILE, PREVIOUS_PROFILE, CURRENT_PROFILE):
            if selected.startswith(prefix) and selected.removeprefix(prefix) in PACKS:
                return selected.removeprefix(prefix)
    return None


def _plain(path):
    """The managed path and every existing ancestor must be ordinary files/directories."""
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise Unavailable('The OCR data path includes a symbolic link')
    return path


def checked(selected, folder=None):
    pack = PACKS.get(selected)
    if not pack:
        raise Unavailable('Choose one of the supported OCR languages')
    path = _plain(Path(folder) if folder is not None else ROOT) / (pack['code'] + '.traineddata')
    _plain(path)
    try:
        if not path.is_file() or path.stat().st_size != pack['size']:
            raise Unavailable('The OCR language data is missing or has changed')
        digest = hashlib.sha256()
        size = 0
        with path.open('rb') as reader:
            while chunk := reader.read(128 * 1024):
                size += len(chunk)
                if size > pack['size']:
                    raise Unavailable('The OCR language data changed while it was being read')
                digest.update(chunk)
        if digest.hexdigest() != pack['sha256']:
            raise Unavailable('The OCR language data did not match its recorded checksum')
    except OSError as exc:
        raise Unavailable('The OCR language data could not be read') from exc
    return path


def available(selected):
    if selected not in PACKS or not shutil.which('tesseract'):
        return False
    try:
        checked(selected)
        return True
    except Unavailable:
        return False


def describe():
    engine = bool(shutil.which('tesseract'))
    result = []
    for selected, pack in PACKS.items():
        try:
            checked(selected)
            installed = True
        except Unavailable:
            installed = False
        result.append({'language': selected, 'code': pack['code'], 'size': pack['size'], 'sha256': pack['sha256'],
                       'license': pack['license'], 'license_url': pack['license_url'], 'url': pack['url'],
                       'installed': installed, 'ready': installed and engine})
    return {'engine_available': engine, 'languages': result}


def install(selected, source=None, download=False):
    """Explicit CLI action. An offline file is accepted only if its size and checksum match."""
    if selected not in PACKS:
        raise Unavailable('Choose one of the supported OCR languages')
    if bool(source) == bool(download):
        raise Unavailable('Choose --download or --from-file, not both')
    pack = PACKS[selected]
    _plain(ROOT).mkdir(parents=True, exist_ok=True)
    target = _plain(ROOT / (pack['code'] + '.traineddata'))
    started = time.monotonic()
    filename = None
    try:
        with tempfile.NamedTemporaryFile(dir=ROOT, prefix='.install-', delete=False) as writer:
            filename = Path(writer.name)
            digest, size = hashlib.sha256(), 0

            def keep(chunk):
                nonlocal size
                size += len(chunk)
                if size > pack['size'] or time.monotonic() - started > MOST_SECONDS:
                    raise Unavailable('The OCR download exceeded its size or time limit')
                digest.update(chunk)
                writer.write(chunk)

            if download:
                import httpx
                try:
                    with httpx.stream('GET', pack['url'], timeout=10, follow_redirects=False,
                                      headers={'Accept-Encoding': 'identity', 'User-Agent': 'StitchStudio/OCR-language-install'}) as response:
                        if response.status_code != 200:
                            raise Unavailable('The language download was not available; the existing pack was kept')
                        for chunk in response.iter_bytes(128 * 1024):
                            keep(chunk)
                except httpx.HTTPError as exc:
                    raise Unavailable('The language download could not finish; the existing pack was kept') from exc
            else:
                with Path(source).open('rb') as reader:
                    while chunk := reader.read(128 * 1024):
                        keep(chunk)
            if size != pack['size'] or digest.hexdigest() != pack['sha256']:
                raise Unavailable('The language data did not match its recorded size and checksum; the existing pack was kept')
            writer.flush()
            os.fsync(writer.fileno())
        # Public model data, readable by the app even if the operator ran the CLI as root.
        filename.chmod(0o644)
        os.replace(filename, target)
        filename = None
    except (OSError, ValueError) as exc:
        if isinstance(exc, Unavailable):
            raise
        raise Unavailable('The language data could not be installed; check the file or storage permissions') from exc
    finally:
        if filename is not None:
            filename.unlink(missing_ok=True)
    return {'language': selected, 'sha256': pack['sha256'], 'size': pack['size'], 'installed': True}
