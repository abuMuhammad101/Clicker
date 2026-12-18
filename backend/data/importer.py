"""
Spreadsheet import, for every model that declares a `Schema` class:

    POST /api/data/<app>/<model>/import/
        {"columns": ["Client", "Fee", ...],      # the sheet's header row
         "rows": [["Makran", "185,000"], ...],   # its cells, as text
         "mapping": {"0": "client", "1": "service_fee"},   # optional: column index -> field
         "commit": false,                        # false = dry run
         "skip_invalid": false}                  # commit only the rows that pass

The browser reads the file (CSV); the server does everything that decides
anything. With no mapping, it proposes one. Each row is turned into field
values the same way for every model (by field type, never by model), then
checked by the same serializer a create uses: the write allowlist, the
scoped pickers, `Model.clean()`. A dry run writes nothing and says, row by
row, what would happen.

A commit writes every passing row in one transaction, each with its audit
entry ("Imported from <file>"), or nothing at all. Unless `skip_invalid` is
set, a single failing row refuses the whole commit, so a sheet is never
half-imported by accident.
"""
import datetime
import decimal
import re

from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from foundation import actions, numbering, words
from foundation.audit import client_ip, record_change, snapshot
from foundation.models import AuditEntry
from schema.engine import display_label

from .access import scoped_queryset, writable_fields
from .serializers import serializer_for

MAX_ROWS = 2000
MAX_COLUMNS = 60
MAX_CELL = 2000
# A picker target bigger than this is matched by the database, one name at a time.
LOOKUP_IN_MEMORY = 5000

# Headers people use for common things, in any business. Keys are field types
# or field names; nothing here names a module.
ALIASES = {
    'email': ['email', 'e mail', 'mail', 'email address'],
    'phone': ['phone', 'tel', 'telephone', 'phone no', 'contact no', 'cell', 'mobile', 'mobile no'],
    'name': ['name', 'full name', 'title'],
    'notes': ['notes', 'note', 'remarks', 'comments', 'comment', 'description', 'details'],
    'city': ['city', 'town'],
    'type': ['type', 'kind', 'category'],
    'tax_id': ['tax id', 'ntn', 'gst', 'vat', 'tax number'],
}

TRUE_WORDS = {'yes', 'y', 'true', '1', 'active', 'on', 'x', '✓'}
FALSE_WORDS = {'no', 'n', 'false', '0', 'inactive', 'off'}
DATE_FORMATS = (
    '%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%d %b %Y', '%d %B %Y', '%d-%b-%Y', '%d-%b-%y',
    '%b %d %Y', '%B %d %Y', '%Y/%m/%d', '%d/%m/%y',
)


def _norm(text):
    return re.sub(r'[^a-z0-9]+', ' ', str(text).lower()).strip()


def importable_fields(user, model, schema):
    """The fields a sheet may fill for this user: the create allowlist, in schema order."""
    writable = writable_fields(user, model, 'add')
    return {
        name: field
        for name, field in schema['fields'].items()
        if name in writable and 'computed' not in field and field['type'] not in ('one_to_many', 'many_to_many', 'binary')
    }


def suggest_mapping(columns, fields):
    """
    Column index -> field name, best guess. Exact name or label first, then a
    known alias, then a header that holds every word of a label (or the other
    way round: "Fee" for "Service fee"). A field is used once.
    """
    taken = set()
    mapping = {}

    def claim(index, name):
        mapping[str(index)] = name
        taken.add(name)

    headers = [_norm(c) for c in columns]
    passes = [
        lambda h, n, f: h in (_norm(n), _norm(f['label'])),
        lambda h, n, f: h in ALIASES.get(n, []) or h in ALIASES.get(f['type'], []),
        lambda h, n, f: bool(h) and (set(h.split()) >= set(_norm(f['label']).split())
                                     or set(_norm(f['label']).split()) >= set(h.split())),
    ]
    for test in passes:
        for index, header in enumerate(headers):
            if str(index) in mapping:
                continue
            for name, field in fields.items():
                if name not in taken and test(header, name, field):
                    claim(index, name)
                    break
    return mapping


class _Lookup:
    """Names to ids for one many_to_one target, within what the user may see."""

    def __init__(self, user, field_schema, model, name):
        target = model._meta.get_field(name).related_model
        self.target = target
        self.queryset = scoped_queryset(user, target, 'view')
        self.noun = words.singular(target)
        self.names = None
        self.extra = {}
        if self.queryset.count() <= LOOKUP_IN_MEMORY:
            self.names = {}
            for record in self.queryset:
                self.names.setdefault(_norm(display_label(record)), []).append(record.pk)

    def add(self, label, pk):
        # A record the same sheet adds, earlier than the row that points at it.
        if self.names is not None:
            self.names.setdefault(_norm(label), []).append(pk)
        else:
            self.extra.setdefault(_norm(label), []).append(pk)

    extra = None

    def find(self, text):
        key = _norm(text)
        if self.names is not None:
            ids = self.names.get(key, [])
        elif self.extra and key in self.extra:
            ids = self.extra[key]
        else:
            display = getattr(getattr(self.queryset.model, 'Schema', None), 'display_field', None)
            ids = list(self.queryset.filter(**{f'{display}__iexact': text.strip()}).values_list('pk', flat=True)[:2]) if display else []
        if len(ids) == 1:
            return ids[0], None
        if not ids:
            return None, f'No {self.noun} called “{text.strip()}”. Add it first, or fix the spelling.'
        return None, f'More than one {self.noun} is called “{text.strip()}”.'


def _convert(text, field, lookup):
    """One cell to one field value, by type. Returns (value, error)."""
    kind = field['type']
    text = text.strip()
    if kind in ('text', 'longtext', 'email', 'phone', 'url'):
        return text, None
    if kind == 'boolean':
        if _norm(text) in TRUE_WORDS or text in TRUE_WORDS:
            return True, None
        if _norm(text) in FALSE_WORDS:
            return False, None
        return None, f'“{text}” isn’t yes or no.'
    if kind == 'selection':
        for choice in field.get('choices', []):
            if _norm(text) in (_norm(choice['value']), _norm(choice['label'])):
                return choice['value'], None
        allowed = ', '.join(c['label'] for c in field.get('choices', []))
        return None, f'“{text}” isn’t one of: {allowed}.'
    if kind in ('decimal', 'currency', 'integer'):
        cleaned = re.sub(r'(?i)^(rs\.?|pkr|usd|\$|€|£)\s*|\s*(rs\.?|pkr)$', '', text).replace(',', '').replace(' ', '')
        negative = cleaned.startswith('(') and cleaned.endswith(')')
        cleaned = cleaned.strip('()')
        try:
            number = decimal.Decimal(cleaned)
        except decimal.InvalidOperation:
            return None, f'“{text}” isn’t a number.'
        if negative:
            number = -number
        if kind == 'integer':
            if number != number.to_integral_value():
                return None, f'“{text}” isn’t a whole number.'
            return int(number), None
        return str(number), None
    if kind == 'date':
        for fmt in DATE_FORMATS:
            try:
                return datetime.datetime.strptime(text, fmt).date().isoformat(), None
            except ValueError:
                continue
        return None, f'“{text}” isn’t a date Clicker can read. Use 2026-12-31 or 31/12/2026.'
    if kind == 'datetime':
        for fmt in ('%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M', '%d/%m/%Y %H:%M'):
            try:
                return datetime.datetime.strptime(text, fmt).isoformat(), None
            except ValueError:
                continue
        return None, f'“{text}” isn’t a date and time Clicker can read.'
    if kind == 'many_to_one':
        return lookup.find(text)
    return None, 'This kind of field can’t be imported.'


def _validated(payload):
    columns = payload.get('columns')
    rows = payload.get('rows')
    if not isinstance(columns, list) or not columns or not all(isinstance(c, str) for c in columns):
        raise ValidationError({'columns': ['Send the sheet’s header row.']})
    if len(columns) > MAX_COLUMNS:
        raise ValidationError({'columns': [f'A sheet can have at most {MAX_COLUMNS} columns.']})
    if not isinstance(rows, list) or not rows:
        raise ValidationError({'rows': ['The sheet has no rows under its header.']})
    if len(rows) > MAX_ROWS:
        raise ValidationError({'rows': [f'Import at most {MAX_ROWS:,} rows at a time. Split the sheet.']})
    for row in rows:
        if not isinstance(row, list) or not all(isinstance(c, str) and len(c) <= MAX_CELL for c in row):
            raise ValidationError({'rows': ['Every row must be a list of text cells.']})
    unknown = set(payload) - {'columns', 'rows', 'mapping', 'commit', 'skip_invalid', 'file_name'}
    if unknown:
        raise ValidationError({name: ['Not part of an import.'] for name in sorted(unknown)})
    return columns, rows


def run_import(request, model, schema):
    user = request.user
    scoped_queryset(user, model, 'add')  # 403 without the add permission
    columns, rows = _validated(request.data)
    fields = importable_fields(user, model, schema)

    mapping = request.data.get('mapping')
    if mapping is None:
        mapping = suggest_mapping(columns, fields)
    if not isinstance(mapping, dict):
        raise ValidationError({'mapping': ['Send column numbers mapped to field names.']})
    used = {}
    for key, name in mapping.items():
        if name in (None, ''):
            continue
        if not str(key).isdigit() or int(key) >= len(columns):
            raise ValidationError({'mapping': [f'There is no column {key}.']})
        if name not in fields:
            # Same answer for a field that doesn't exist and one this user may not set.
            raise ValidationError({'mapping': [f'“{name}” can’t be imported.']})
        if name in used.values():
            raise ValidationError({'mapping': [f'Two columns are matched to {fields[name]["label"]}.']})
        used[int(key)] = name

    missing = [
        fields[name]['label'] for name, field in fields.items()
        if field.get('required') and name not in used.values() and not _has_default(model, name)
    ]

    lookups = {
        name: _Lookup(user, fields[name], model, name)
        for name in used.values() if fields[name]['type'] == 'many_to_one'
    }
    serializer_class = serializer_for(model, writable_fields(user, model, 'add'), user)

    pending = {}
    commit = bool(request.data.get('commit'))
    if commit and missing:
        raise ValidationError({'mapping': [f'Match a column to {", ".join(missing)} first.']})
    # Pickers that point back at this model: a row may name a record an earlier row adds.
    own = {name: lookup for name, lookup in lookups.items() if lookup.target is model}
    file_name = str(request.data.get('file_name') or 'a spreadsheet')[:120]
    ctx = actions.Context(user, client_ip(request))
    from .views import _audited_fields, _server_owned, _unique_as_conflict

    results = []
    created = 0
    with _unique_as_conflict(), transaction.atomic():
        for number, row in enumerate(rows, start=2):  # row 1 is the header, as in the sheet
            if not any(cell.strip() for cell in row):
                continue
            values, errors = {}, {}
            for index, name in used.items():
                cell = row[index] if index < len(row) else ''
                if not cell.strip():
                    continue
                value, error = _convert(cell, fields[name], lookups.get(name))
                if error and name in own and not commit and _norm(cell) in pending.get(name, set()):
                    continue  # an earlier row of this sheet adds it; checked for real on import
                if error:
                    errors[name] = [error]
                else:
                    values[name] = value
            serializer = serializer_class(data={k: v for k, v in values.items() if k not in errors})
            if not serializer.is_valid():
                for key, messages in serializer.errors.items():
                    errors.setdefault(key, [str(m) for m in messages])
            results.append({'row': number, 'ok': not errors, 'errors': errors})
            if errors:
                continue
            if commit:
                obj = serializer.save(**_server_owned(user, model, creating=True), **numbering.assigned_values(model))
                actions.after_save(obj, ctx, created=True)
                obj.refresh_from_db()
                record_change(
                    actor=user, ip_address=client_ip(request), obj=obj, action=AuditEntry.ACTION_CREATE,
                    before=None, after=snapshot(obj, _audited_fields(model)),
                    summary=f'Imported from {file_name}, row {number}',
                )
                created += 1
                for lookup in own.values():
                    lookup.add(display_label(obj), obj.pk)
            else:
                candidate = model(**{k: v for k, v in serializer.validated_data.items()})
                for name in own:
                    pending.setdefault(name, set()).add(_norm(display_label(candidate)))
        failed = sum(1 for r in results if not r['ok'])
        if commit:
            if failed and not request.data.get('skip_invalid'):
                raise ValidationError({'rows': [f'{failed} row{"s" if failed != 1 else ""} need fixing. Fix them, or import only the rows that pass.']})
            if not created:
                raise ValidationError({'rows': ['No row passes the checks, so there is nothing to import.']})

    failed = sum(1 for r in results if not r['ok'])
    body = {
        'fields': [{'name': n, 'label': f['label'], 'type': f['type'], 'required': bool(f.get('required'))} for n, f in fields.items()],
        'mapping': {str(k): v for k, v in used.items()},
        'missing_required': missing,
        'total': len(results),
        'ready': len(results) - failed,
        'failed': failed,
        'rows': [r for r in results if not r['ok']][:200],
        'created': created,
    }
    return Response(body, status=status.HTTP_201_CREATED if commit else status.HTTP_200_OK)


def _has_default(model, name):
    field = model._meta.get_field(name)
    return field.has_default() or field.blank


class ModelImportView(APIView):
    def post(self, request, app_label, model_name):
        from .views import _resolve, _user_schema
        model = _resolve(app_label, model_name)
        schema = _user_schema(request.user, model)
        return run_import(request, model, schema)
