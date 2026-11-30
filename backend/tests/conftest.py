import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from notebooks.models import Notebook, Source
from users.models import UserProfile

User = get_user_model()

SOURCE_TEXT = ' '.join(
    f'Sentence number {i} explains a distinct idea about the topic under study.'
    for i in range(80)
)


@pytest.fixture(autouse=True)
def _english_unless_asked(settings):
    settings.LANGUAGE_CODE = 'en'


@pytest.fixture(autouse=True)
def _isolated_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _forget_failed_models():
    from notebooks.services.gemini_client import forget_failures
    forget_failures()
    yield
    forget_failures()


@pytest.fixture(autouse=True)
def _no_ocr(monkeypatch):
    from notebooks.services import ocr
    monkeypatch.setattr(ocr, 'available', lambda: False)


class _NoProvider:
    name = 'none'

    def generate_json(self, prompt):
        from notebooks.services.gemini_client import GeminiNotConfiguredError
        raise GeminiNotConfiguredError('no provider in tests')

    def summarize(self, text, title=''):
        raise RuntimeError('no provider in tests')


def _no_translation(texts, source, target):
    raise RuntimeError('no translation model in tests')


@pytest.fixture(autouse=True)
def _no_outside_generation(settings, monkeypatch):
    settings.USE_ML_PRIMARY = False
    settings.USE_LOCAL_FALLBACK_ON_QUOTA = False
    settings.MISCONCEPTIONS_IN_BACKGROUND = False
    settings.CARD_VARIANTS_IN_BACKGROUND = False
    for target in ('notebooks.services.generate.get_ai_provider',
                   'notebooks.services.ai_provider.get_ai_provider',
                   'notebooks.services.ingest.get_ai_provider',
                   'quizzes.services.concepts.get_ai_provider',
                   'quizzes.services.practice.get_ai_provider',
                   'quizzes.services.explain.get_ai_provider',
                   'flashcards.services.tutor.get_ai_provider',
                   'study_sessions.forgotten.get_ai_provider',
                   'notebooks.services.key_points.get_ai_provider',
                   'quizzes.services.misconceptions.get_ai_provider',
                   'study_sessions.feynman.get_ai_provider'):
        monkeypatch.setattr(target, lambda: _NoProvider())
    monkeypatch.setattr('notebooks.services.translate.machine_translate', _no_translation)
    monkeypatch.setattr('notebooks.services.translate.machine_translate_in_context', _no_translation)


@pytest.fixture
def user(db):
    u = User.objects.create_user(username='supabase:test-user', email='student@example.com')
    UserProfile.objects.create(user=u, supabase_uid='11111111-1111-1111-1111-111111111111')
    return u


@pytest.fixture
def other_user(db):
    u = User.objects.create_user(username='supabase:other-user', email='other@example.com')
    UserProfile.objects.create(user=u, supabase_uid='22222222-2222-2222-2222-222222222222')
    return u


@pytest.fixture
def client(user):
    c = APIClient(HTTP_HOST='localhost')
    c.force_authenticate(user)
    return c


@pytest.fixture
def other_client(other_user):
    c = APIClient(HTTP_HOST='localhost')
    c.force_authenticate(other_user)
    return c


@pytest.fixture
def shared_notebook(notebook, other_user):
    from notebooks.models import NotebookMember
    NotebookMember.objects.create(notebook=notebook, user=other_user, role='member')
    return notebook


def make_source(notebook, title='Lecture', text=SOURCE_TEXT):
    return Source.objects.create(
        notebook=notebook, title=title, file=f'notebook_sources/{title}.pdf',
        file_type='pdf', extracted_text=text, status='ready',
    )


@pytest.fixture
def notebook(user):
    nb = Notebook.objects.create(user=user, title='Biology')
    make_source(nb, 'Cells')
    make_source(nb, 'Genetics')
    return nb
