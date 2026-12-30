"""
The owner's guide: from an empty company to the first sale, in their own words.

A pack lists the parts its companies need (`guide` in foundation.packs); each
model says how it introduces itself, once, in its Schema:

    guide = {
        'order': 10,
        'title': 'Add your branches',          # the step, as a thing to do
        'why': '…',                            # one sentence: what it gives them
        'tip': '…',                            # shown on that screen while the step is open
        'ask': 'Where does {company} work from?',   # optional: also a question during setup
        'quick': ['name', 'city'],             # …answered with just these fields
        'preset': {'is_customer': True},       # …and these values, set for them
        'each': {'field': 'product', 'hint': 'unit', 'where': {…}},   # one row per record, to fill down
        'per': 'branch',                       # …for one of these at a time
        'filter': {'state': 'posted'},         # what counts as done; any record when absent
        # Where it goes on the example bill setup fills in: 'from', 'for', 'by', 'line' or 'shelf'.
        # A line names its price and the unit it is sold in; any part may name one 'detail' field.
        'bill': {'part': 'line', 'price': 'sales_price', 'unit': 'unit'},
        'tab': 'Customers',                    # optional: the preview's name during setup
        'others': 'user',                      # a link to a user: your own record doesn't count
    }

    GET /api/guide/   {"company", "steps": [...]}

`{company}`, `{one}` and `{many}` are the company's own words. Nothing is
stored: a step is done when its records exist, so the guide can't drift from
the truth, and two packs together are simply both lists. Only the people who
may set the company up get steps; everyone else gets none.
"""
from django.apps import apps
from rest_framework.response import Response
from rest_framework.views import APIView

from . import words
from .models import Workspace
from .packs import PACKS, added_packs, running_pack
from .permissions import can

BILL_PARTS = ('from', 'for', 'by', 'line', 'shelf')
EACH_SHOWN = 40
NAMED = 8


def declaration(model):
    return getattr(getattr(model, 'Schema', None), 'guide', None)


def _models():
    from schema.engine import is_exposed

    labels = {}
    for key in [running_pack(), *added_packs()]:
        for label in (PACKS.get(key) or {}).get('guide', ()):
            labels[label] = apps.get_model(label)
    found = [model for model in labels.values() if is_exposed(model) and declaration(model)]
    return sorted(found, key=lambda model: declaration(model)['order'])


def _capital(text):
    return text[:1].upper() + text[1:]


def _in_use(model):
    """Archived records don't count: taking one back off a step takes it out of the guide."""
    field = getattr(model.Schema, 'archive_field', None)
    return {field: True} if field else {}


def _rows(user, model, spec):
    """One row for every record the step is filled in against (each product, to count it)."""
    from data.access import scoped_queryset
    from schema.engine import display_label

    target = model._meta.get_field(spec['field']).related_model
    if not can(user, target, 'view'):
        return []
    hint = spec.get('hint')
    everything = scoped_queryset(user, target, 'view').filter(**_in_use(target))
    records = everything.filter(**spec.get('where', {})).order_by('pk')[:EACH_SHOWN]
    return [
        {
            'id': record.pk,
            'display': display_label(record),
            'hint': str(getattr(record, f'get_{hint}_display')()).lower() if hint else '',
        }
        for record in records
    ]


def steps_for(user, company):
    from data.access import scoped_queryset
    from schema.engine import display_label

    steps = []
    for model in _models():
        if not can(user, model, 'view') or not can(user, model, 'add'):
            continue
        spec = declaration(model)
        names = {'company': company, 'one': words.singular(model), 'many': words.plural(model)}

        def say(key):
            return str(spec[key]).format(**names) if spec.get(key) else ''

        everything = scoped_queryset(user, model, 'view').filter(**_in_use(model))
        if spec.get('others'):
            everything = everything.exclude(**{spec['others']: user})
        counted = everything.filter(**spec.get('filter', {}))
        count = counted.count()
        route = f'/{model._meta.app_label}/{model._meta.model_name}'
        step = {
            'app_label': model._meta.app_label,
            'model': model._meta.model_name,
            'route': route,
            'icon': words.icon(model, getattr(model.Schema, 'icon', None)),
            'title': say('title'),
            'why': say('why'),
            'tip': say('tip'),
            'ask': say('ask'),
            'count': count,
            'done': count > 0,
            'noun': names['one'],
            'nouns': _capital(names['many']),
            # Entries against something else (stock against products) have no name worth reading back: the count says it.
            'named': [] if spec.get('each') else [display_label(record) for record in counted.order_by('-pk')[:NAMED]],
            'quick': list(spec.get('quick', ())),
            'preset': spec.get('preset', {}),
            'bill': spec.get('bill'),
            # What its preview is called, where the list's own plural isn't how anyone would say it.
            'tab': say('tab') or _capital(names['many']),
        }
        if spec.get('each'):
            step['each'] = {'field': spec['each']['field'], 'rows': _rows(user, model, spec['each'])}
        if spec.get('per'):
            step['per'] = {'field': spec['per'], 'rows': _rows(user, model, {'field': spec['per']})}
        steps.append(step)
    return steps


class GuideView(APIView):
    def get(self, request):
        from .setup import may_set_up

        company = Workspace.objects.filter(pk=Workspace.SINGLETON).values_list('name', flat=True).first()
        # Without a company there is nothing to guide: the setup page comes first.
        steps = steps_for(request.user, company) if company and may_set_up(request.user) else []
        return Response({'company': company or '', 'steps': steps})
