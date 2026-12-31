"""
Printable documents: GET /api/data/<app>/<model>/<pk>/document/

A model that is handed to someone outside the company (an invoice) says how in
its Schema, and the page that prints it knows nothing about which model it is:

    document = {
        'title': 'Invoice',
        'to': 'customer',                     # a many_to_one: who it is addressed to
        'to_fields': ['street', 'city'],      # that record's own fields, under its name
        'facts': ['number', 'issue_date'],
        'lines': 'lines',                     # a relation in related_lists
        # A report leaves out `to` and `lines`; its `extras` method returns `columns` and `rows`.
        'line_columns': ['description', 'amount'],
        'totals': [{'field': 'amount_total', 'label': 'Total'}, …],
        'final': ['posted'],                  # states in which it is the real thing
        'note': '…',                          # a line at the foot of the page
    }

A document that leaves out what its reader can't see would be a wrong document,
so it is all or nothing: someone who can't read every part isn't offered it.
Internal notes are for the author to leave out of the declaration.
"""
from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import APIView

from foundation import workflow
from foundation.models import Workspace
from foundation.permissions import can
from schema.engine import build_schema, display_label, document_for, is_exposed

from . import views
from .access import scoped_queryset
from .serializers import json_safe


def _value(record, name, entry):
    return {'label': entry['label'], 'type': entry['type'], 'value': json_safe(getattr(record, name, None))}


def _addressee(user, record, declared):
    link = record._meta.get_field(declared['to'])
    target = link.related_model
    linked = getattr(record, link.attname)
    party = scoped_queryset(user, target, 'view').filter(pk=linked).first() if can(user, target, 'view') else None
    if party is None:
        raise Http404('Not found.')
    readable = build_schema(target, user)['fields']
    # A document already issued keeps the words it was issued with (Schema.document's `to_frozen`).
    frozen = getattr(record, declared['to_frozen'], None) if declared.get('to_frozen') else None
    values = frozen['fields'] if frozen else {name: getattr(party, name) for name in declared.get('to_fields', [])}
    lines = [
        {'label': readable[name]['label'], 'value': str(values[name])}
        for name in declared.get('to_fields', [])
        if name in readable and values.get(name)
    ]
    return {'name': frozen['name'] if frozen else display_label(party), 'lines': lines}


def _sender(user, record, declared):
    """
    Where it comes from, under the company's name: the lines of the record the
    model names (its branch). Unlike the addressee it is optional, so a document
    without one is still whole.
    """
    name = declared.get('from_record')
    if not name or getattr(record, record._meta.get_field(name).attname) is None:
        return []
    target = record._meta.get_field(name).related_model
    if not can(user, target, 'view'):
        return []
    place = getattr(record, name)
    readable = build_schema(target, user)['fields']
    return [display_label(place)] + [
        str(getattr(place, field)) for field in declared.get('from_fields', []) if field in readable and getattr(place, field)
    ]


def _from_lines(user, record, declared, extras):
    """The branch's lines, then the business's. A branch with no street of its own adds nothing to the latter."""
    own = extras.get('from_lines', [])
    place = _sender(user, record, declared)
    if own and place and not getattr(getattr(record, declared['from_record']), 'address', ''):
        place = []
    return place + own


class ModelDocumentView(APIView):
    def get(self, request, app_label, model_name, pk):
        user = request.user
        model = views._resolve(app_label, model_name)
        schema = views._user_schema(user, model)
        declared = document_for(model, user, schema['fields'])
        record = scoped_queryset(user, model, 'view').filter(pk=pk).first()
        if declared is None or record is None:
            raise Http404('Not found.')
        fields = schema['fields']

        extras = getattr(record, declared['extras'])() if declared.get('extras') else {}
        if not declared.get('lines'):
            # A report has no addressee and no line model: its `extras` bring the table.
            to = _addressee(user, record, declared) if declared.get('to') else {'name': '', 'lines': []}
            return _respond(record, model, declared, fields, extras, [], [], to)
        relation = model._meta.get_field(declared['lines'])
        line_model = relation.related_model
        if not is_exposed(line_model):
            raise Http404('Not found.')
        line_schema = build_schema(line_model, user)
        rows = scoped_queryset(user, line_model, 'view').filter(**{relation.field.name: record.pk})
        rows = list(rows.order_by(*views._ordering(line_model, line_schema, None)))
        columns = list(declared['line_columns'])
        if declared.get('taxed_when') and getattr(record, declared['taxed_when']):
            columns += [n for n in declared['tax_columns'] if n in line_schema['fields'] and any(getattr(r, n, None) for r in rows)]
            # The line totals need their annotations; fetch them with the computed columns applied.

        return _respond(record, model, declared, fields, extras, columns, rows, _addressee(user, record, declared),
                        line_schema, _from_lines(user, record, declared, extras))


def _respond(record, model, declared, fields, extras, columns, rows, to, line_schema=None, from_lines=None):
        state = workflow.state_of(record) if workflow.declaration(model) else None
        return Response({
            'title': extras.get('title') or declared['title'],
            'from': Workspace.objects.filter(pk=Workspace.SINGLETON).values_list('name', flat=True).first() or '',
            'from_lines': from_lines if from_lines is not None else extras.get('from_lines', []),
            'pay_to': extras.get('pay_to', []),
            'to': extras.get('to') or to,
            'facts': [_value(record, name, fields[name]) for name in declared['facts']] + extras.get('facts', []),
            'columns': extras.get('columns') or [
                {'name': name, 'label': line_schema['fields'][name]['label'], 'type': line_schema['fields'][name]['type']}
                for name in columns
            ],
            'rows': extras.get('rows') or [{name: json_safe(getattr(row, name, None)) for name in columns} for row in rows],
            'stamp': extras.get('stamp'),
            'signature': extras.get('signature', ''),
            'totals': extras.get('totals', []) + [
                {**_value(record, total['field'], fields[total['field']]), 'label': total['label']}
                for total in declared['totals']
                if (not total.get('hide_zero') or getattr(record, total['field']))
                and (not total.get('when') or getattr(record, total['when']))
            ],
            'note': extras.get('note', declared.get('note', '')),
            # Set while it isn't the real thing ("Draft", "Cancelled"): the page prints it large.
            'not_final': None if state is None or state in declared.get('final', ()) else workflow.state_label(model, state),
        })
