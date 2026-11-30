from __future__ import annotations

from django.db.models import Q, QuerySet

from notebooks.models import Notebook, NotebookMember

OWNER = 'owner'
MEMBER = 'member'


def notebooks_for(user) -> QuerySet:
    return Notebook.objects.filter(Q(user=user) | Q(members__user=user)).distinct()


def role_of(notebook, user) -> str | None:
    if notebook.user_id == user.id:
        return OWNER
    row = NotebookMember.objects.filter(notebook=notebook, user=user).first()
    return row.role if row else None


def is_member(notebook, user) -> bool:
    return role_of(notebook, user) is not None


def can_manage(notebook, user) -> bool:
    return role_of(notebook, user) == OWNER


def members_of(notebook) -> list[NotebookMember]:
    return list(NotebookMember.objects.filter(notebook=notebook).select_related('user'))


def can_edit_item(item, user) -> bool:
    if _author_id(item) == user.id:
        return True
    notebook = _notebook_of(item)
    return bool(notebook) and can_manage(notebook, user)


def _author_id(item):
    own = getattr(item, 'user_id', None)
    if own is not None:
        return own
    quiz = getattr(item, 'quiz', None)
    return getattr(quiz, 'user_id', None)


def _notebook_of(item):
    notebook = getattr(item, 'notebook', None)
    if notebook is not None:
        return notebook
    sources = getattr(item, 'sources', None)
    if sources is None:
        quiz = getattr(item, 'quiz', None)
        sources = getattr(quiz, 'sources', None) if quiz else None
    if sources is None:
        return None
    src = sources.select_related('notebook').first()
    return src.notebook if src else None
