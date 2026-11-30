from django.db import models
from django.contrib.auth.models import User
from materials.models import Topic

class Flashcard(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='flashcards')
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True, related_name='flashcards')
    notebook = models.ForeignKey(
        'notebooks.Notebook', on_delete=models.CASCADE, null=True, blank=True,
        related_name='flashcards',
        help_text='Deleted along with its notebook.',
    )
    sources = models.ManyToManyField(
        'notebooks.Source', related_name='flashcards', blank=True,
        help_text='The documents this card was generated from.',
    )
    question = models.TextField()
    answer = models.TextField()
    explanation = models.TextField(blank=True, default='')
    kind = models.CharField(max_length=10, default='basic',
                            choices=[('basic', 'Question and answer'), ('cloze', 'Fill in the blank')])
    difficulty = models.CharField(max_length=20, default='medium', choices=[('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')])
    is_public = models.BooleanField(default=False)
    views_count = models.IntegerField(default=0)
    correct_count = models.IntegerField(default=0)
    incorrect_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    origin = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='variants',
        help_text='The card this one was regenerated from.',
    )
    archived = models.BooleanField(
        default=False,
        help_text='Retired by regeneration; excluded from every study queue.',
    )
    needs_regeneration = models.BooleanField(
        default=False,
        help_text='Graded hard; replace with a new question when next due.',
    )
    generation = models.PositiveIntegerField(
        default=0,
        help_text='How many times this concept has been regenerated.',
    )
    regeneration_attempts = models.PositiveSmallIntegerField(
        default=0,
        help_text='Failed regeneration attempts since this card was flagged.',
    )

    def __str__(self):
        return self.question[:100]

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['topic', '-created_at']),
            models.Index(fields=['user', 'archived']),
            models.Index(fields=['user', 'needs_regeneration', 'archived']),
        ]
