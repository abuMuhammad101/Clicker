"""
Creating and updating one record for a person: the only way the API does either.

Both the record endpoints (`data.views`) and Command (`command.plans`) call
these, so a write asked for in a sentence passes exactly the checks a write
from a form does: the add/change grant, the write allowlist, the scoped
pickers, `Model.clean()`, locked and archived records, document numbers, the
model's own follow-up, and an audit entry in the same transaction.
"""
from django.db import IntegrityError, transaction

from foundation import actions, numbering, words, workflow
from foundation.audit import record_change, snapshot
from foundation.models import AuditEntry, ClickerModel
from schema.engine import build_schema, schema_field_names

from .access import get_record, scoped_queryset, writable_fields
from .serializers import serializer_for


class unique_as_conflict:
    """
    A uniqueness rule the database enforces (two people saving the same bank
    reference at the same instant) is a refusal with a sentence, not a 500.
    """

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if kind is IntegrityError:
            raise actions.Refused('Someone else just saved the same value. Reload and check.') from error
        return False


def server_owned(user, model, creating):
    """
    The values the data layer sets on every write, never the client: who
    created the record (on create) and who changed it last.
    """
    if not issubclass(model, ClickerModel):
        return {}
    values = {'updated_by': user}
    if creating:
        values['created_by'] = user
        values.update(words.hidden_defaults(model))
    return values


def audited_fields(model):
    """What the audit log records for a model: every field a schema can show (minus the pk)."""
    pk = model._meta.pk.name
    return [name for name in schema_field_names(model) if name != pk]


def create_record(user, model, data, *, ip_address=None, summary=''):
    """Create one record from client values. Raises what the API answers with: 403, 404, a 400 by field, or a 409."""
    scoped_queryset(user, model, 'add')
    serializer = serializer_for(model, writable_fields(user, model, 'add'), user)(data=data)
    serializer.is_valid(raise_exception=True)
    # The record and its audit entry commit together or not at all. Its
    # document number, if it has one, is taken inside the same
    # transaction, so a failed create never uses one up.
    ctx = actions.Context(user, ip_address)
    with unique_as_conflict(), transaction.atomic():
        obj = serializer.save(**server_owned(user, model, creating=True), **numbering.assigned_values(model))
        # The model's own follow-up (a bill's due date, its parent's total),
        # in the same transaction, before the entry says what the record is.
        actions.after_save(obj, ctx, created=True)
        obj.refresh_from_db()
        record_change(
            actor=user,
            ip_address=ip_address,
            obj=obj,
            action=AuditEntry.ACTION_CREATE,
            before=None,
            after=snapshot(obj, audited_fields(model)),
            summary=summary,
        )
    return obj


def update_record(user, model, pk, data, *, ip_address=None, summary=''):
    """Change one record from client values (a partial update), with the same refusals as the API."""
    obj = get_record(user, model, pk, 'change')
    if workflow.is_locked(obj):
        # A posted document is reversed, never edited.
        raise actions.Refused(
            f'This {words.singular(model)} is {workflow.state_label(model, workflow.state_of(obj))}, '
            'so it can’t be edited.'
        )
    archive_field = build_schema(model, user).get('archive_field')
    if archive_field and getattr(obj, archive_field) is False:
        # Archived means read-only until restored: the only write is the restore.
        if not (set(data) == {archive_field} and data[archive_field] is True):
            raise actions.Refused(
                f'This {words.singular(model)} is archived, so it can’t be edited. Restore it first.'
            )
    serializer = serializer_for(model, writable_fields(user, model, 'change'), user)(obj, data=data, partial=True)
    serializer.is_valid(raise_exception=True)
    fields = audited_fields(model)
    # The change and its audit entry commit together or not at all. The
    # row is locked while it's read and written, so two saves at once
    # can't record the same "before".
    ctx = actions.Context(user, ip_address)
    with unique_as_conflict(), transaction.atomic():
        locked = scoped_queryset(user, model, 'change').select_for_update().get(pk=obj.pk)
        before = snapshot(locked, fields)
        serializer.instance = locked
        obj = serializer.save(**server_owned(user, model, creating=False))
        actions.after_save(obj, ctx, created=False)
        obj.refresh_from_db()
        record_change(
            actor=user,
            ip_address=ip_address,
            obj=obj,
            action=AuditEntry.ACTION_UPDATE,
            before=before,
            after=snapshot(obj, fields),
            summary=summary,
        )
    return obj
