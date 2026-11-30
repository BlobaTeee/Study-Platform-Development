from __future__ import annotations

import requests
from django.utils.translation import gettext as _, gettext_noop

from .web_source import html_to_text, is_public_url

TIMEOUT_SECONDS = 10
MAX_BYTES = 5 * 1024 * 1024
USER_AGENT = 'StudyFlow/1.0 (+study notes importer)'


_GUARD_REASONS = (
    gettext_noop('Only http and https links can be added.'),
    gettext_noop('That link has no host.'),
    gettext_noop('That host could not be found.'),
    gettext_noop('Links to private or local addresses cannot be added.'),
)


class PageFetchError(ValueError):
    pass


class FetchedPage:
    def __init__(self, kind: str, title: str = '', text: str = '', pdf: bytes = b''):
        self.kind, self.title, self.text, self.pdf = kind, title, text, pdf


def fetch_page(url: str) -> FetchedPage:
    ok, why = is_public_url(url)
    if not ok:
        raise PageFetchError(_(why))
    try:
        resp = requests.get(url, timeout=TIMEOUT_SECONDS, stream=True,
                            headers={'User-Agent': USER_AGENT}, allow_redirects=True)
    except requests.RequestException as exc:
        raise PageFetchError(_('Could not fetch that link (%(why)s).') % {'why': exc.__class__.__name__}) from exc

    status = getattr(resp, 'status_code', 200)
    if status in (401, 403, 429, 503):
        raise PageFetchError(_('That site blocks automated access. Download the file in your '
                               'browser and upload it here instead.'))
    if status >= 400:
        raise PageFetchError(_('Could not fetch that link (HTTP %(status)s).') % {'status': status})

    body = resp.content
    if len(body) > MAX_BYTES:
        raise PageFetchError(_('That page is too large to import.'))

    ctype = (resp.headers.get('Content-Type') or '').lower()
    if 'pdf' in ctype or body[:5] == b'%PDF-':
        return FetchedPage('pdf', pdf=body)
    if 'html' not in ctype and 'xml' not in ctype:
        raise PageFetchError(_('That link is not a web page or a PDF. Upload the file instead.'))

    title, text = html_to_text(body.decode(getattr(resp, 'encoding', None) or 'utf-8', errors='replace'))
    if not text.strip():
        raise PageFetchError(_('No readable text was found on that page.'))
    return FetchedPage('html', title=title, text=text)
