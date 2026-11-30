from django.db import models
from django.contrib.auth.models import User
from django.dispatch import receiver


class Notebook(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notebooks')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    concept_links = models.JSONField(blank=True, default=dict)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.title


@receiver(models.signals.post_save, sender=Notebook)
def _own_new_notebook(sender, instance, created, **kwargs):
    if created:
        NotebookMember.objects.get_or_create(
            notebook=instance, user=instance.user, defaults={'role': 'owner'})


class NotebookMember(models.Model):
    ROLE_CHOICES = [('owner', 'Owner'), ('member', 'Member')]

    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notebook_memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='member')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['notebook', 'user'], name='one_membership_per_user'),
        ]
        ordering = ['-role', 'joined_at']

    def __str__(self):
        return f'{self.user} in {self.notebook} ({self.role})'


class NotebookInvite(models.Model):
    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='invites')
    email = models.EmailField()
    token = models.CharField(max_length=43, unique=True, db_index=True)
    invited_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notebook_invites_sent')
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='notebook_invites_accepted')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.email} → {self.notebook}'


class ChatGroup(models.Model):
    name = models.CharField(max_length=120)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='chat_groups_created')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']

    def __str__(self):
        return self.name


class ChatGroupMember(models.Model):
    group = models.ForeignKey(ChatGroup, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='chat_group_memberships')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['group', 'user'], name='one_chat_membership_per_user'),
        ]
        ordering = ['joined_at']


class GroupMessage(models.Model):
    group = models.ForeignKey(ChatGroup, on_delete=models.CASCADE, related_name='messages')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='group_messages')
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['group', '-id'])]

    def __str__(self):
        return f'{self.user}: {self.body[:40]}'


class DirectMessage(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='direct_sent')
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='direct_received')
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        indexes = [
            models.Index(fields=['sender', 'recipient', '-id']),
            models.Index(fields=['recipient', 'sender', '-id']),
        ]

    def __str__(self):
        return f'{self.sender} → {self.recipient}: {self.body[:40]}'


class Source(models.Model):
    STATUS_CHOICES = [
        ('processing', 'Processing'),
        ('ready', 'Ready'),
        ('failed', 'Failed'),
    ]
    FILE_TYPE_CHOICES = [
        ('pdf', 'PDF'),
        ('docx', 'Word'),
        ('pptx', 'PowerPoint'),
        ('text', 'Pasted text'),
        ('url', 'Web page'),
    ]

    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='sources')
    title = models.CharField(max_length=255)
    file = models.FileField(upload_to='notebook_sources/%Y/%m/', blank=True)
    file_type = models.CharField(max_length=10, choices=FILE_TYPE_CHOICES, default='pdf')
    original_filename = models.CharField(max_length=255, blank=True)
    page_count = models.PositiveIntegerField(default=0)
    extracted_text = models.TextField(blank=True, default='')
    gemini_summary = models.TextField(blank=True, default='')
    key_points = models.JSONField(blank=True, default=list)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='processing')
    error_message = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class MapBuild(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='map_builds')
    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='map_builds')
    source = models.ForeignKey('Source', on_delete=models.SET_NULL, null=True, blank=True, related_name='map_builds')
    cards = models.JSONField(default=list)
    links = models.JSONField(default=list)
    missed = models.JSONField(default=list)
    missed_points = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class Translation(models.Model):
    text_hash = models.CharField(max_length=64)
    target = models.CharField(max_length=2)
    translated = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['text_hash', 'target'], name='one_translation_per_text')]
