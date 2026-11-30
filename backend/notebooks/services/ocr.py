import functools
import io
import logging
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

logger = logging.getLogger(__name__)

LANGUAGES = 'vie+eng'
PAGE_SECONDS = 90
MIN_CHARS_PER_PAGE = 40


def command() -> str | None:
    configured = getattr(settings, 'TESSERACT_COMMAND', '') or 'tesseract'
    return shutil.which(configured)


@functools.lru_cache(maxsize=1)
def available() -> bool:
    tesseract = command()
    if not tesseract:
        return False
    try:
        listed = subprocess.run([tesseract, '--list-langs'], capture_output=True, text=True,
                                timeout=20, check=False).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return False
    return all(lang in listed for lang in LANGUAGES.split('+'))


def is_scanned(text: str, page_count: int) -> bool:
    return page_count > 0 and len(text.strip()) < MIN_CHARS_PER_PAGE * page_count


def _page_picture(page) -> bytes | None:
    try:
        pictures = list(page.images)
    except Exception:
        return None
    if not pictures:
        return None
    biggest = max(pictures, key=lambda p: len(p.data))
    try:
        out = io.BytesIO()
        biggest.image.convert('L').save(out, format='PNG')
        return out.getvalue()
    except Exception:
        return None


def _read_picture(tesseract: str, picture: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
        tmp.write(picture)
        path = tmp.name
    try:
        env = {**os.environ, 'OMP_THREAD_LIMIT': '1'}
        run = subprocess.run([tesseract, path, 'stdout', '-l', LANGUAGES], capture_output=True,
                             text=True, timeout=PAGE_SECONDS, check=False, env=env)
        return run.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''
    finally:
        os.unlink(path)


def read_pdf(path: str, first_pages: int | None = None) -> str:
    from pypdf import PdfReader

    tesseract = command()
    if not tesseract:
        return ''
    reader = PdfReader(path)
    pages = reader.pages[:first_pages] if first_pages else reader.pages
    limit = int(getattr(settings, 'OCR_MAX_PAGES', 500))
    pages = list(pages)[:limit]
    workers = max(1, min(8, (os.cpu_count() or 2) - 1))

    pictures = [_page_picture(page) for page in pages]

    def one(picture):
        return _read_picture(tesseract, picture) if picture else ''

    with ThreadPoolExecutor(max_workers=workers) as pool:
        texts = list(pool.map(one, pictures))
    return '\n\n'.join(t.strip() for t in texts if t.strip())
