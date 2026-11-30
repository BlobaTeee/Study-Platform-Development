import logging
import os
import tempfile

from django.db import transaction

from ml_pipeline.subject_match import best_notebook

from ..models import Notebook, Source
from .document_extract import extract_text_from_document, title_from_filename
from .textnorm import normalise_text
from .key_points import read_document

logger = logging.getLogger(__name__)

class NothingToRead(ValueError):
    pass


def place_upload(user, uploaded, file_type: str, ui_language: str = 'en'):
    text, page_count, scanned = _read(uploaded, file_type)
    title = title_from_filename(uploaded.name)

    own = {nb.id: nb for nb in Notebook.objects.filter(user=user)}
    documents = {nb_id: [] for nb_id in own}
    for nb_id, doc in (Source.objects.filter(notebook__in=own.values(), status='ready')
                       .values_list('notebook_id', 'extracted_text')):
        documents[nb_id].append(doc)

    match = best_notebook(text, documents)
    created = False
    if scanned:
        notebook, created = (own[match], False) if match is not None else _notebook_named(
            user, title.replace('_', ' '))
        with transaction.atomic():
            source = Source.objects.create(
                notebook=notebook, title=title, file=uploaded, file_type=file_type,
                original_filename=uploaded.name, status='processing', page_count=page_count)
            notebook.save(update_fields=['updated_at'])
        from .ingest import process_in_background
        process_in_background(source)
        return source, notebook, created
    reading = read_document(text, title, subject_language=None if match is not None else ui_language)
    summary, subject = reading['summary'], reading['subject']
    if match is not None:
        notebook = own[match]
    else:
        notebook, created = _notebook_named(user, subject or title.replace('_', ' '))

    with transaction.atomic():
        source = Source.objects.create(
            notebook=notebook, title=title, file=uploaded, file_type=file_type,
            original_filename=uploaded.name, status='ready', extracted_text=text,
            page_count=page_count, gemini_summary=summary, key_points=reading['key_points'])
        notebook.save(update_fields=['updated_at'])
    return source, notebook, created


QUICK_LOOK_PAGES = 3


def _read(uploaded, file_type: str) -> tuple[str, int, bool]:
    from . import ocr
    suffix = os.path.splitext(uploaded.name)[1]
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        for chunk in uploaded.chunks():
            tmp.write(chunk)
        path = tmp.name
    try:
        text, page_count = extract_text_from_document(path, file_type)
        text = normalise_text(text)
        scanned = file_type == 'pdf' and ocr.is_scanned(text, page_count) and ocr.available()
        if scanned:
            text = normalise_text(ocr.read_pdf(path, first_pages=QUICK_LOOK_PAGES))
    finally:
        os.unlink(path)
        uploaded.seek(0)
    if not text.strip():
        raise NothingToRead('No text could be extracted from this file.')
    return text, page_count, scanned


def _notebook_named(user, name: str) -> tuple[Notebook, bool]:
    name = ' '.join(name.split())[:255] or 'Untitled'
    for nb in Notebook.objects.filter(user=user):
        if nb.title.casefold().strip() == name.casefold():
            return nb, False
    return Notebook.objects.create(user=user, title=name), True
