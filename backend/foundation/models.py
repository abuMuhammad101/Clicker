from django.conf import settings
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone


class ClickerModel(models.Model):
    """
    The base for every model a module exposes.

    The four audit fields are server-owned: `editable=False` keeps them out of
    every writable set (the API rejects them by name), and the data layer
    fills them in from the acting user. A client can never set or change who
    created or last changed a record, or when.

    A user who created or changed records is protected from deletion
    (PROTECT): deactivate them instead, so history keeps a name.
    """

    # db_default as well as the Python default: the database fills these in
    # for a row inserted by code that doesn't know the columns yet (the other
    # machine, before it pulls), so the migration is safe while both run.
    created_at = models.DateTimeField(default=timezone.now, db_default=Now(), editable=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name='+',
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name='+',
    )

    # The fields the data layer owns. Nothing outside it may write them.
    SERVER_OWNED_FIELDS = ('created_at', 'updated_at', 'created_by', 'updated_by')

    class Meta:
        abstract = True


class AppendOnlyError(Exception):
    """Raised on any attempt to change or remove an audit entry."""


class AuditEntryQuerySet(models.QuerySet):
    """No bulk path changes or removes an entry either."""

    def update(self, **kwargs):
        raise AppendOnlyError('Audit entries are append-only.')

    def delete(self):
        raise AppendOnlyError('Audit entries are append-only.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError('Audit entries are append-only.')


class AuditEntry(models.Model):
    """
    One write to one record: who, when, from where, and each changed field's
    value before and after. Written by the data layer in the same database
    transaction as the change, so a change without its entry can't exist.

    Append-only at three levels: this model refuses save() on an existing
    row and delete(), its queryset refuses update()/delete(), and on Postgres
    a trigger refuses UPDATE and DELETE outright (migration 0002). Django
    admin shows it read-only. Nobody, managers included, edits history.

    A user who appears here can't be deleted (PROTECT): deactivate them.
    """

    ACTION_CREATE = 'create'
    ACTION_UPDATE = 'update'
    ACTION_TRANSITION = 'transition'
    ACTION_VIEW_AS = 'view_as'
    ACTION_CHOICES = [
        (ACTION_CREATE, 'Created'),
        (ACTION_UPDATE, 'Updated'),
        (ACTION_TRANSITION, 'Moved'),
        (ACTION_VIEW_AS, 'Viewed as a role'),
    ]

    timestamp = models.DateTimeField(default=timezone.now, editable=False, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name='+',
        editable=False,
    )
    # The name at the time, so the entry still reads correctly if the
    # account is later renamed.
    actor_username = models.CharField(max_length=150, editable=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True, editable=False)
    content_type = models.ForeignKey(
        'contenttypes.ContentType', on_delete=models.PROTECT, related_name='+', editable=False
    )
    record_id = models.CharField(max_length=64, editable=False)
    action = models.CharField(max_length=16, choices=ACTION_CHOICES, editable=False)
    # {field_name: {"before": value, "after": value}}; before is null on create.
    changes = models.JSONField(default=dict, editable=False)
    # What happened, in a sentence, when the field changes alone don't say it
    # ("Payment PAY-2026-00012 allocated {money:420000.00}"). Amounts are
    # written as {money:<decimal>} so the reader formats them in its own
    # currency style. Empty for an ordinary edit.
    summary = models.CharField(max_length=300, blank=True, default='', db_default='', editable=False)

    objects = AuditEntryQuerySet.as_manager()

    class Meta:
        ordering = ['-timestamp', '-id']
        indexes = [models.Index(fields=['content_type', 'record_id', '-timestamp'], name='audit_record_idx')]
        verbose_name_plural = 'audit entries'

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError('Audit entries are append-only.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError('Audit entries are append-only.')

    def __str__(self):
        return f'{self.actor_username} {self.action} {self.content_type.model} #{self.record_id}'


class Sequence(models.Model):
    """
    One document-number counter (for example "catalog.invoice:2026"). Read
    and advanced only under a row lock inside the transaction that creates
    the record (see foundation.numbering), so two creates at once queue
    rather than share a number, and a create that rolls back takes its
    number with it: no duplicates and no gaps.
    """

    key = models.CharField(max_length=150, unique=True)
    last = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f'{self.key} = {self.last}'


class Workspace(models.Model):
    """
    The company this database belongs to, as it set itself up: its name and the
    pack it runs (see foundation.packs). One row, because one database is one
    company. Chosen once, on the setup page, by someone who may run everything;
    the choice is audited like any write and is not changed from the app.
    """

    SINGLETON = 1

    id = models.PositiveSmallIntegerField(primary_key=True, default=SINGLETON, editable=False)
    name = models.CharField(max_length=150)
    pack = models.CharField(max_length=24)
    # The company's own words and switched-off parts: see foundation.words.
    words = models.JSONField(default=dict, blank=True)
    # Packs run beside the first one, by key: their apps and roles add up.
    also = models.JSONField(default=list, blank=True, db_default=[])
    chosen_at = models.DateTimeField(default=timezone.now, editable=False)
    chosen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+', editable=False
    )

    def __str__(self):
        return f'{self.name} ({self.pack})'
