from django.db import models
from django.contrib.auth.models import User
from materials.models import Topic

class Quiz(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='quizzes')
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True, related_name='quizzes')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    sources = models.ManyToManyField(
        'notebooks.Source', related_name='quizzes', blank=True,
        help_text='The documents this quiz was generated from.',
    )
    time_limit = models.IntegerField(default=0)
    is_public = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)
    practice_key = models.CharField(max_length=12, blank=True, default='', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['topic', '-created_at']),
        ]


class Question(models.Model):
    QUESTION_TYPES = [
        ('multiple_choice', 'Multiple Choice'),
        ('true_false', 'True/False'),
        ('short_answer', 'Short Answer'),
        ('fill_blank', 'Fill in the blank'),
    ]

    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='questions')
    source = models.ForeignKey('notebooks.Source', on_delete=models.SET_NULL, null=True,
                               blank=True, related_name='questions')
    source_excerpt = models.TextField(blank=True, default='')
    question_text = models.TextField()
    question_type = models.CharField(max_length=20, choices=QUESTION_TYPES)
    options = models.JSONField(default=list)
    correct_answer = models.CharField(max_length=500)
    explanation = models.TextField(blank=True, null=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.question_text[:100]

    class Meta:
        ordering = ['order', 'created_at']


class QuizAttempt(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='attempts')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='quiz_attempts')
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True)
    total_points = models.IntegerField(default=0)
    is_completed = models.BooleanField(default=False)
    is_redo = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} - {self.quiz.title}"

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['user', '-started_at']),
            models.Index(fields=['quiz', '-started_at']),
        ]


class Answer(models.Model):
    quiz_attempt = models.ForeignKey(QuizAttempt, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    user_answer = models.TextField()
    is_correct = models.BooleanField(default=False)
    points_earned = models.IntegerField(default=0)
    MODE_CHOICES = [('choice', 'Multiple choice'), ('typed', 'Typed')]
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='choice')
    verdict = models.CharField(max_length=10, blank=True, default='')
    graded_how = models.CharField(max_length=10, blank=True, default='')
    overridden = models.BooleanField(default=False)
    answered_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.quiz_attempt.user.username} - Question {self.question.id}"

    class Meta:
        ordering = ['question__order', 'answered_at']


class MockTest(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mock_tests')
    notebook = models.ForeignKey('notebooks.Notebook', on_delete=models.CASCADE,
                                 related_name='mock_tests', null=True, blank=True)
    paper_title = models.CharField(max_length=200, blank=True, default='')
    question_count = models.PositiveSmallIntegerField(default=20)
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True)
    template = models.CharField(max_length=10, blank=True, default='')

    class Meta:
        ordering = ['-started_at']
        indexes = [models.Index(fields=['user', '-started_at'])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(question_count__gte=1),
                name='mock_test_question_count_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gte=1),
                name='mock_test_duration_minutes_positive',
            ),
        ]

    def __str__(self):
        return f'{self.user.username} — {self.notebook_id} ({self.question_count}q)'

    @property
    def deadline(self):
        from datetime import timedelta
        return self.started_at + timedelta(minutes=self.duration_minutes)


class MockTestQuestion(models.Model):
    id = models.BigAutoField(primary_key=True)
    mock_test = models.ForeignKey(MockTest, on_delete=models.CASCADE, related_name='paper')
    question = models.ForeignKey(Question, on_delete=models.SET_NULL, null=True, blank=True)
    order = models.PositiveSmallIntegerField()
    user_answer = models.TextField(blank=True, default='')
    is_correct = models.BooleanField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    question_text = models.TextField(default='')
    options = models.JSONField(default=list)
    correct_answer = models.CharField(max_length=500, default='')
    explanation = models.TextField(blank=True, null=True)
    source = models.ForeignKey('notebooks.Source', on_delete=models.SET_NULL, null=True,
                               blank=True, related_name='+')
    source_excerpt = models.TextField(blank=True, default='')
    ai_explanation = models.TextField(blank=True, default='')

    section = models.CharField(max_length=12, default='choice')
    statements = models.JSONField(default=list, blank=True)
    points = models.FloatField(default=0)
    earned = models.FloatField(null=True, blank=True)
    reference = models.JSONField(default=dict, blank=True)
    grade = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['order']
        unique_together = [('mock_test', 'order'), ('mock_test', 'question')]
        indexes = [models.Index(fields=['mock_test', 'order'])]

    def __str__(self):
        return f'{self.mock_test_id} #{self.order}'


class TrueFalseItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    notebook = models.ForeignKey('notebooks.Notebook', on_delete=models.CASCADE,
                                 related_name='true_false_items')
    source = models.ForeignKey('notebooks.Source', on_delete=models.SET_NULL, null=True,
                               blank=True, related_name='+')
    stem = models.TextField()
    statements = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.stem[:60]


class PlannedTest(models.Model):
    REMINDER_CHOICES = [
        (1, '1 hour before'),
        (24, '1 day before'),
        (72, '3 days before'),
    ]

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='planned_tests')
    notebook = models.ForeignKey('notebooks.Notebook', on_delete=models.CASCADE,
                                 related_name='planned_tests')
    scheduled_for = models.DateTimeField()
    question_count = models.PositiveSmallIntegerField(default=20)
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    reminder_lead_hours = models.PositiveSmallIntegerField(
        default=24, choices=REMINDER_CHOICES,
        help_text='How far ahead of the test the reminder goes out.')
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_skipped_at = models.DateTimeField(null=True, blank=True)
    mock_test = models.OneToOneField(MockTest, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='plan')
    sat_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['scheduled_for']
        indexes = [
            models.Index(fields=['reminder_sent_at', 'reminder_skipped_at', 'scheduled_for']),
            models.Index(fields=['user', 'scheduled_for']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reminder_lead_hours__in=[1, 24, 72]),
                name='planned_test_reminder_lead_choices',
            ),
            models.CheckConstraint(
                condition=models.Q(question_count__gte=1),
                name='planned_test_question_count_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gte=1),
                name='planned_test_duration_minutes_positive',
            ),
        ]

    def __str__(self):
        return f'{self.user.username} — {self.scheduled_for:%Y-%m-%d %H:%M}'
