from django.contrib.auth.models import User
from django.db import models

from notebooks.models import Notebook, Source


class Exercise(models.Model):
    ORIGINS = [('document', 'From a document'), ('own', "The student's own")]
    STATUSES = [('new', 'New'), ('mastered', 'Mastered'), ('revisit', 'Revisit')]
    DIFFICULTIES = [('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='exercises')
    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, null=True, blank=True, related_name='exercises')
    source = models.ForeignKey(Source, on_delete=models.SET_NULL, null=True, blank=True, related_name='exercises')
    origin = models.CharField(max_length=10, choices=ORIGINS, default='document')
    prompt = models.TextField()
    difficulty = models.CharField(max_length=10, choices=DIFFICULTIES, default='medium')
    reference = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=STATUSES, default='new')
    revisit_on = models.DateField(null=True, blank=True)
    round_started_at = models.DateTimeField(auto_now_add=True)
    set_key = models.CharField(max_length=32, blank=True, default='', db_index=True)
    set_title = models.CharField(max_length=200, blank=True, default='')
    figures = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return self.prompt[:60]


class ExerciseAttempt(models.Model):
    KINDS = [('submit', 'Submit'), ('hint', 'Hint'), ('reveal', 'Reveal')]

    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name='attempts')
    kind = models.CharField(max_length=10, choices=KINDS)
    steps = models.JSONField(default=list)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
