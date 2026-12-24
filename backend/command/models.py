"""
What Command remembers: conversations, what was said, and the plans it
proposed. None of these is a business record (no Schema, so they never reach
the registry or the record API); each belongs to one person and is only ever
looked up through them. What a plan *did* is in the audit log, like any write.
"""
from django.conf import settings
from django.db import models


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='command_conversations')
    title = models.CharField(max_length=80)
    # What "it", "them" and an unanswered question refer to (see engine.Memory).
    memory = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-id']
        indexes = [models.Index(fields=['user', '-updated_at'], name='command_recent')]

    def __str__(self):
        return self.title


class Turn(models.Model):
    """One thing said, by the person or by Command. `body` is Command's reply as data the page draws."""

    PERSON = 'person'
    COMMAND = 'command'

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='turns')
    speaker = models.CharField(max_length=8, choices=[(PERSON, 'Person'), (COMMAND, 'Command')])
    text = models.TextField(blank=True)
    body = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.speaker}: {self.text[:60]}'


class Plan(models.Model):
    """
    Work Command offered to do, rehearsed but not done until the person says
    so. `operations` is exactly what will run; `fingerprint` is what the
    rehearsal changed, so the real run can prove it did the same.
    """

    PROPOSED = 'proposed'
    DONE = 'done'
    DISMISSED = 'dismissed'
    UNDONE = 'undone'
    REPLACED = 'replaced'
    STATUS_CHOICES = [
        (PROPOSED, 'Proposed'), (DONE, 'Done'), (DISMISSED, 'Dismissed'), (UNDONE, 'Undone'), (REPLACED, 'Replaced'),
    ]

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='plans')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PROPOSED)
    operations = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    # What the card shows: the title, each effect, what was left out and why.
    shown = models.JSONField(default=dict)
    # How to put it back ([] when it can't be): see plans.undo.
    way_back = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.shown.get("title", "Plan")} ({self.status})'
