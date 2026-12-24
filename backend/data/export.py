"""
Export: GET /api/data/<app>/<model>/export/?columns=name,city&filter=…&q=…&ordering=…

Any list, as the CSV of exactly what its reader sees: the same scope, filters,
search and order as the list (`_list_queryset`), and only fields in their own
schema. Nothing hidden from a person on screen can reach their file, and a
column they can't read is refused by name.

The headings are the field labels, which the importer (data.importer) matches,
so an export can be corrected in a spreadsheet and used as an import's sheet.
"""
import csv
import datetime
import io

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from foundation import workflow
from schema.engine import display_label

from . import views
from .access import visible_related_ids
from .serializers import json_safe

MAX_ROWS = 20_000
CHUNK = 500
NUMERIC = {'integer', 'decimal', 'currency'}
# A spreadsheet runs a cell that starts with one of these as a formula.
FORMULA_STARTS = ('=', '+', '-', '@', '\t', '\r')


def safe_text(text):
    """Text a spreadsheet will show and never run: `=HYPERLINK(…)` typed into a name stays a name."""
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def _applies(entry, record):
    """`visible_when`: a field that doesn't apply to a record is empty in the list, so empty here."""
    rule = entry.get('visible_when')
    return not rule or json_safe(getattr(record, rule['field'], None)) == rule['equals']


def cell(record, name, entry, visible, states):
    if not _applies(entry, record):
        return ''
    if entry['type'] == 'many_to_one' and 'computed' not in entry:
        linked = getattr(record, record._meta.get_field(name).attname)
        if linked is None:
            return ''
        return safe_text(display_label(getattr(record, name))) if linked in visible.get(name, ()) else 'Restricted'
    value = getattr(record, name, None)
    if value is None or value == '':
        return ''
    if entry['type'] == 'boolean':
        return 'Yes' if value else 'No'
    if name in states:
        return safe_text(workflow.state_label(type(record), value))
    if entry['type'] == 'selection':
        return safe_text(next((str(c['label']) for c in entry.get('choices') or [] if c['value'] == value), str(value)))
    if entry['type'] == 'datetime' and isinstance(value, datetime.datetime):
        return timezone.localtime(value).strftime('%Y-%m-%d %H:%M')
    text = str(json_safe(value))
    # A negative amount is a number, not a formula.
    return text if entry['type'] in NUMERIC else safe_text(text)


def _columns(schema, requested):
    fields = schema['fields']
    if not requested:
        return schema['list']['columns']
    names = list(dict.fromkeys(part.strip() for part in requested.split(',') if part.strip()))
    if any(name not in fields for name in names):
        # The same words whether it doesn't exist or is hidden from them.
        raise ValidationError({'columns': ['You can’t export one of these columns.']})
    return names or schema['list']['columns']


class ModelExportView(APIView):
    def get(self, request, app_label, model_name):
        model = views._resolve(app_label, model_name)
        schema = views._user_schema(request.user, model)
        fields = schema['fields']
        names = _columns(schema, request.GET.get('columns'))
        queryset = views._with_relations(views._list_queryset(request, model, schema), schema, model)
        queryset = queryset.order_by(*views._ordering(model, schema, request.GET.get('ordering')))
        # One more than the limit says there are more, without counting them.
        records = list(queryset[: MAX_ROWS + 1])
        if len(records) > MAX_ROWS:
            raise ValidationError(
                {'non_field_errors': [f'Export at most {MAX_ROWS:,} rows at a time. Add a filter and try again.']}
            )

        declared = workflow.declaration(model)
        states = {declared['field']} if declared else set()
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow([safe_text(str(fields[name]['label'])) for name in names])
        for start in range(0, len(records), CHUNK):
            chunk = records[start:start + CHUNK]
            visible = visible_related_ids(request.user, model, schema, chunk)
            writer.writerows([cell(record, name, fields[name], visible, states) for name in names] for record in chunk)

        # The byte-order mark is what makes Excel read names in Urdu as UTF-8.
        response = HttpResponse('\ufeff' + out.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{model_name}-{timezone.localdate():%Y-%m-%d}.csv"'
        response['Cache-Control'] = 'no-store'
        return response
