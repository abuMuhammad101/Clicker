"""
Plain-language questions about the company's own records:

    POST /api/ask/   {"question": "how many open projects for Makran this month?"}

    {"answer": "3 projects", "value": "3", "kind": "count",
     "model": {"app_label": "clearance", "model": "job"},
     "understood": ["Projects", "Stage is Received", "Client is Makran Machinery", "Opened this month"],
     "link": "/clearance/job?filter=state:in:booked&filter=client:in:4&filter=..."}

A question is turned into the list query grammar (`data.query`) and nothing
else: the model, filters, and a count or a sum. That query then runs exactly
as the list runs it, on `scoped_queryset` with filters checked against the
fields this user may read, so an answer can never include a record or a
field the user couldn't open in the list it links to. The link is that list,
so every answer can be checked by eye.

The reader here is rule-based and runs on this server: no question and no
record leaves it. It understands the words the company itself uses (its own
names for records and steps), counts, totals, "over/under <amount>" (k,
lakh, crore, million), date ranges ("today", "this month", "last month",
"this year", "older than 30 days") and a linked record by name ("for
Makran"). A language model can later replace `interpret()` without touching
how the answer is computed or checked.
"""
import decimal
import re

from django.apps import apps
from django.db.models import Sum
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from foundation import words
from foundation.permissions import can
from schema.engine import build_schema, display_label, is_exposed

from . import query
from .access import scoped_queryset

MAX_QUESTION = 300
STOP = {'the', 'a', 'an', 'of', 'in', 'on', 'for', 'from', 'by', 'to', 'is', 'are', 'was', 'were', 'and', 'with', 'my', 'our', 'all', 'me', 'show', 'list', 'how', 'many', 'much', 'what', 'which', 'total', 'sum', 'count', 'number', 'there', 'do', 'we', 'have', 'has', 'than', 'over', 'under', 'above', 'below', 'more', 'less', 'this', 'last', 'month', 'year', 'today', 'yesterday', 'days', 'day', 'older', 'open', 'still'}
PRESETS = [
    ('last month', 'last_month', 'last month'),
    ('this month', 'this_month', 'this month'),
    ('this year', 'this_year', 'this year'),
    ('yesterday', 'yesterday', 'yesterday'),
    ('today', 'today', 'today'),
]
SCALE = {'k': 1_000, 'thousand': 1_000, 'lakh': 100_000, 'lac': 100_000, 'lakhs': 100_000,
         'crore': 10_000_000, 'crores': 10_000_000, 'm': 1_000_000, 'million': 1_000_000}
AMOUNT = r'(?:rs\.?\s*|pkr\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|lakhs?|lac|crores?|m|million)?\b'


def _norm(text):
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9.,\s]', ' ', text.lower())).strip()


def _has(text, phrase):
    return re.search(rf'(?<![a-z0-9]){re.escape(phrase.lower())}(?![a-z0-9])', text) is not None


def _amount(number, scale):
    value = decimal.Decimal(number.replace(',', ''))
    if scale:
        value *= SCALE[scale.rstrip('s') if scale.rstrip('s') in SCALE else scale]
    return value


def _candidates(user):
    """Every model this user may read and ask about, with the words that name it."""
    for model in apps.get_models():
        if not getattr(model, 'Schema', None) or not is_exposed(model) or not can(user, model, 'view'):
            continue
        if getattr(model.Schema, 'nav', True) is False:
            continue
        names = {words.plural(model).lower(), words.singular(model).lower()}
        yield model, names


def pick_model(user, text):
    best = None
    for model, names in _candidates(user):
        for name in names:
            if _has(text, name) and (best is None or len(name) > best[1]):
                best = (model, len(name))
    return best[0] if best else None


def interpret(user, question):
    """The question as a list query: (model, schema, filters, understood, kind, sum_field)."""
    text = _norm(question)
    model = pick_model(user, text)
    if model is None:
        return None
    schema = build_schema(model, user)
    fields = schema['fields']
    plural = words.plural(model)
    understood = [plural[:1].upper() + plural[1:]]
    filters = []
    used = set()

    # Steps and other choices, by the words the company uses for them ("Received", "Posted").
    for name, field in fields.items():
        if field['type'] != 'selection':
            continue
        values = [c for c in field.get('choices', []) if _has(text, c['label'])]
        if values:
            filters.append(f'{name}:in:{",".join(str(c["value"]) for c in values)}')
            understood.append(f'{field["label"]} is {" or ".join(c["label"] for c in values)}')
            used.add(name)

    # "Open": not in a finished state, when the record has a workflow and no step was named.
    workflow = schema.get('workflow')
    if workflow and workflow['field'] not in used and _has(text, 'open'):
        finished = {s['value'] for s in workflow['states'] if 'after' in s} | set(workflow['path'][-1:])
        open_states = [s for s in workflow['states'] if s['value'] not in finished]
        if open_states:
            filters.append(f'{workflow["field"]}:in:{",".join(s["value"] for s in open_states)}')
            understood.append('Still open')
            used.add(workflow['field'])

    # Yes/no fields named outright ("customers", "active").
    for name, field in fields.items():
        if field['type'] == 'boolean' and name not in used and _has(text, field['label']):
            filters.append(f'{name}:is:true')
            understood.append(f'{field["label"]}')
            used.add(name)

    money = [n for n, f in fields.items() if f['type'] in ('currency', 'decimal') and 'computed' not in f]
    mentioned_money = [n for n in money if _has(text, fields[n]['label'])]
    amount_field = (mentioned_money or money or [None])[0]

    # Amounts: over / under / between.
    if amount_field:
        label = fields[amount_field]['label']
        over = re.search(rf'(?:over|above|more than|greater than|at least)\s+{AMOUNT}', text)
        under = re.search(rf'(?:under|below|less than|at most)\s+{AMOUNT}', text)
        if over:
            value = _amount(over.group(1), over.group(2))
            filters.append(f'{amount_field}:gte:{value}')
            understood.append(f'{label} at least {value:,.0f}')
        if under:
            value = _amount(under.group(1), under.group(2))
            filters.append(f'{amount_field}:lte:{value}')
            understood.append(f'{label} at most {value:,.0f}')

    # Dates: the one named, else the first date the list shows.
    dates = [n for n, f in fields.items() if f['type'] == 'date']
    named_dates = [n for n in dates if _has(text, fields[n]['label'])]
    date_field = (named_dates or [n for n in schema['list']['columns'] if n in dates] or dates or [None])[0]
    if date_field:
        label = fields[date_field]['label']
        for phrase, preset, said in PRESETS:
            if _has(text, phrase):
                filters.append(f'{date_field}:preset:{preset}')
                understood.append(f'{label} {said}')
                break
        older = re.search(r'older than (\d+) days?', text)
        if older:
            filters.append(f'{date_field}:older_than:{older.group(1)}')
            understood.append(f'{label} more than {older.group(1)} days ago')

    # A linked record by name: "for Makran", "from Indus Textiles".
    for match in re.finditer(r'\b(?:for|from|of|by|with)\s+(?=([a-z0-9][a-z0-9 .,&-]{1,60}))', text):
        phrase = re.split(r'\b(?:this|last|over|under|above|below|older|today|yesterday|in|on|that|which|with|for|from|of|by)\b', match.group(1))[0].strip(' .,')
        if len(phrase) < 2 or phrase in STOP:
            continue
        found = _linked(user, model, fields, phrase, used)
        if found:
            name, pk, display = found
            filters.append(f'{name}:in:{pk}')
            understood.append(f'{fields[name]["label"]} is {display}')
            used.add(name)

    # A place or other listed text, by its value: "contacts in Lahore".
    for match in re.finditer(r'\bin\s+([a-z][a-z .-]{1,40})', text):
        phrase = re.split(r'\b(?:this|last|over|under|for|from|with|that|which)\b', match.group(1))[0].strip(' .')
        for name in schema['list']['columns']:
            field = fields.get(name)
            if not field or field['type'] != 'text' or name in used or 'computed' in field:
                continue
            if scoped_queryset(user, model, 'view').filter(**{f'{name}__iexact': phrase}).exists():
                filters.append(f'{name}:is:{phrase}')
                understood.append(f'{field["label"]} is {phrase.title()}')
                used.add(name)
                break

    total = re.search(r'\b(total|sum|how much|amount|value|worth)\b', text)
    kind = 'sum' if total and amount_field else 'count'
    return model, schema, filters, understood, kind, amount_field


def _linked(user, model, fields, phrase, used):
    """The one record a phrase names, among the records each picker on this model may point at."""
    for name, field in fields.items():
        if field['type'] != 'many_to_one' or name in used or 'computed' in field:
            continue
        target = model._meta.get_field(name).related_model
        display = getattr(getattr(target, 'Schema', None), 'display_field', None)
        lookup = display if display and display in {f.name for f in target._meta.concrete_fields} else None
        if not lookup:
            lookup = next((f for f in ('name', 'display_name', 'number') if f in {x.name for x in target._meta.concrete_fields}), None)
        if not lookup:
            continue
        rows = list(scoped_queryset(user, target, 'view').filter(**{f'{lookup}__icontains': phrase})[:2])
        if len(rows) == 1:
            return name, rows[0].pk, display_label(rows[0])
    return None


def answer(user, question):
    interpreted = interpret(user, question)
    if interpreted is None:
        return {
            'answer': None,
            'kind': 'unknown',
            'understood': [],
            'help': 'Name the kind of record you mean, like “open bills this month” or “how many contacts in Lahore”.',
        }
    model, schema, filters, understood, kind, amount_field = interpreted
    fields = schema['fields']
    parsed = query.parse_filters(filters, fields)  # refuses any field this user can't read
    queryset = query.apply_filters(scoped_queryset(user, model, 'view'), parsed, fields)
    archive = schema.get('archive_field')
    if archive and archive not in {item.field for item in parsed}:
        queryset = queryset.filter(**{archive: True})
    count = queryset.count()
    plural, singular = words.plural(model), words.singular(model)
    noun = singular if count == 1 else plural
    result = {
        'kind': kind,
        'model': {'app_label': model._meta.app_label, 'model': model._meta.model_name},
        'understood': understood,
        'count': count,
        'link': f'/{model._meta.app_label}/{model._meta.model_name}'
        + ('?' + '&'.join(f'filter={f}' for f in filters) if filters else ''),
    }
    if kind == 'sum' and 'computed' not in fields[amount_field]:
        total = queryset.aggregate(total=Sum(amount_field))['total'] or decimal.Decimal('0')
        result.update(value=str(total), field=fields[amount_field]['label'], type=fields[amount_field]['type'],
                      answer=f'{fields[amount_field]["label"]} across {count:,} {noun}')
    else:
        result.update(kind='count', value=str(count), answer=f'{count:,} {noun}')
    return result


class AskView(APIView):
    def post(self, request):
        question = request.data.get('question')
        if not isinstance(question, str) or not question.strip():
            raise ValidationError({'question': ['Ask a question about your records.']})
        if len(question) > MAX_QUESTION:
            raise ValidationError({'question': [f'Keep it under {MAX_QUESTION} characters.']})
        return Response(answer(request.user, question))
