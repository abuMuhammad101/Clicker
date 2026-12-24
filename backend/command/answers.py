"""
Answers as data: small blocks the page knows how to draw, the same few for
every module (a figure, a list, a breakdown, one record, what is waiting, a
record's history). Every value comes through the asker's own schema and
scope, and every answer links to the list it was read from, so it can be
checked by eye.
"""
import datetime
import decimal

from django.db.models import Avg, Sum

from data import query
from data.access import readable_fields, visible_labels
from data.views import _envelope, _envelopes
from foundation import words, workflow
from foundation.audit import history_for
from foundation.money import format_money
from userstate.waiting import waiting_for

from . import language
from .plans import say_step, shown_change
from .reading import Reading, date_field, money_field

ROWS = 6
MANY = 50


def capital(text):
    return text[:1].upper() + text[1:]


def lower(label):
    """A field's label inside a sentence: "service fee", but "GD number"."""
    return label if label[1:2].isupper() else label[:1].lower() + label[1:]


def money(value):
    """Money inside a sentence, without paisa when there are none."""
    said = format_money(value)
    return said[:-3] if said.endswith('.00') else said


def said_value(field, cell):
    """One cell in words, for a sentence."""
    value = cell['value']
    if value in (None, ''):
        return None
    if field['type'] == 'currency':
        return money(decimal.Decimal(value))
    if field['type'] == 'boolean':
        return 'yes' if value else 'no'
    if field['type'] == 'date':
        return language.say_date(datetime.date.fromisoformat(value))
    return str(cell.get('label') or value)


# -------------------------------------------------------------------- cells


def cell(thing, envelope, name):
    """One value as the page draws it: its type, its label when it is a link or a choice, and its tone."""
    field = thing.fields[name]
    value = envelope['values'].get(name)
    shown = {'field': name, 'label_of': field['label'], 'type': field['type'], 'value': value}
    if field['type'] == 'many_to_one':
        shown['label'] = envelope['labels'].get(name)
    elif field['type'] == 'selection':
        shown['label'] = next((str(c['label']) for c in field.get('choices', []) if c['value'] == value), value)
        flow = thing.schema.get('workflow')
        tones = {s['value']: s['tone'] for s in flow['states']} if flow and flow['field'] == name else field.get('tones') or {}
        shown['tone'] = tones.get(value)
    return shown


def columns(thing, reading=None):
    """The few things worth saying about each row: what was asked about, its state, its amount, its date, its owner."""
    fields = thing.fields
    asked = [raw.split(':')[0] for raw in reading.filters] if reading else []
    if reading and reading.ordering:
        asked.insert(0, reading.ordering.lstrip('-'))
    state = (thing.schema.get('workflow') or {}).get('field')
    listed = thing.schema['list']['columns']
    own = {thing.schema.get('display_field'), 'number', 'name', 'display_name'}
    wanted = [state, reading.field if reading else None, money_field(thing), date_field(thing), *asked, *listed]
    names = []
    for name in wanted:
        if name and name in fields and name not in names and name not in own and fields[name]['type'] not in ('one_to_many', 'longtext', 'boolean'):
            names.append(name)
    # The state sits last, as a chip at the end of the row; the amount beside it.
    chosen = names[:4]
    return sorted(chosen, key=lambda n: (n == state, fields[n]['type'] == 'currency'))


def rows_block(thing, objects, *, total, link, reading=None):
    names = columns(thing, reading)
    return {
        'type': 'records', 'model': thing.ref, 'icon': thing.icon, 'kinds': thing.plural, 'total': total, 'link': link,
        'rows': [
            {'id': e['id'], 'display': e['display'], 'cells': [cell(thing, e, n) for n in names]}
            for e in _envelopes(thing.user, thing.model, thing.schema, objects)
        ],
    }


# ---------------------------------------------------------------- questions


def _figure(reading, rows):
    """What a reading measures over `rows`: (value as text, type)."""
    if reading.measure == 'count' or not reading.field:
        return str(rows.count()), 'integer'
    field = reading.thing.fields[reading.field]
    total = rows.order_by().aggregate(v=(Avg if reading.measure == 'avg' else Sum)(reading.field))['v'] or 0
    places = 0 if field['type'] == 'integer' and reading.measure == 'sum' else field.get('decimal_places', 2)
    return str(decimal.Decimal(total).quantize(decimal.Decimal(1).scaleb(-places))), field['type']


def _say(value, kind):
    return money(decimal.Decimal(value)) if kind == 'currency' else f'{int(value):,}' if kind == 'integer' else language.plain(decimal.Decimal(value))


def _measured(reading):
    thing = reading.thing
    if reading.measure == 'count' or not reading.field:
        return capital(thing.plural)
    label = lower(thing.fields[reading.field]['label'])
    if reading.measure == 'sum' and 'total' in label:
        return capital(label)
    return f'{"Average" if reading.measure == "avg" else "Total"} {lower(thing.fields[reading.field]["label"])}'


def _about(reading):
    """The filters inside a sentence: " (client: Makran; still open)"."""
    said = [lower(s) for s in reading.said]
    return f' ({"; ".join(said)})' if said else ''


def answer(lexicon, reading):
    """A reading's answer: (sentence, blocks)."""
    thing = reading.thing
    if reading.compare:
        compared = _compare(lexicon, reading)
        if compared:
            return compared
    if reading.group_by:
        return _breakdown(reading)
    rows = reading.ordered()
    count = rows.count()
    if not count:
        return f'No {thing.plural} match that{_about(reading)}.', []
    if reading.measure != 'list':
        value, kind = _figure(reading, rows)
        block = {'type': 'figure', 'label': _measured(reading), 'value': value, 'kind': kind, 'link': reading.link(), 'count': count, 'kinds': thing.noun(count)}
        # The sentence says what the figure is of; the figure under it says how much.
        across = '' if reading.measure == 'count' else f' across {count:,} {thing.noun(count)}'
        text = f'{_measured(reading)}{across}{_about(reading)}.'
        return text, [block]
    shown = list(rows[: reading.limit or ROWS])
    if reading.limit:
        first = {'type': None}
        by = reading.ordering.lstrip('-') if reading.ordering else None
        if by:
            first = {'label': lower(thing.fields[by]['label'])}
        head = f'The {thing.singular} at the top' if len(shown) == 1 else f'The first {len(shown)} of {count:,} {thing.plural}'
        text = f'{head}{", by " + first["label"] if by else ""}{_about(reading)}.'
    else:
        text = f'{count:,} {thing.noun(count)}{_about(reading)}'
        amount = money_field(thing)
        if amount and count > 1 and thing.fields[amount]['type'] == 'currency':
            total = rows.order_by().aggregate(v=Sum(amount))['v']
            if total:
                text += f', {money(total)} in {lower(thing.fields[amount]["label"])}'
        text += '.'
    return text, [rows_block(thing, shown, total=count, link=reading.link(), reading=reading)]


def _breakdown(reading):
    thing = reading.thing
    rows = reading.rows()
    groups = query.groups(rows, thing.model, thing.fields, reading.group_by, lambda name, ids: visible_labels(thing.user, thing.model, name, ids))
    amount = reading.field if reading.measure == 'sum' else None
    by = thing.fields[reading.group_by]
    tones = {s['value']: s['tone'] for s in thing.states()} if thing.schema.get('workflow') and thing.schema['workflow']['field'] == reading.group_by else by.get('tones') or {}
    bars = []
    for group in groups:
        value = group['sums'].get(amount) if amount else group['count']
        narrowed = Reading(thing, filters=[f for f in reading.filters if f.split(':')[0] != reading.group_by] + ([group['filter']] if group['filter'] else []))
        bars.append({
            'label': group['label'] or 'One you can’t open', 'value': str(value or 0), 'count': group['count'], 'tone': tones.get(group['key']),
            'link': narrowed.link() if group['filter'] else None,
        })
    if by['type'] not in ('selection', 'date'):
        bars.sort(key=lambda bar: -decimal.Decimal(bar['value']))
    total = sum(b['count'] for b in bars)
    found = len(bars)
    if not total:
        return f'No {thing.plural} match that{_about(reading)}.', []
    if reading.limit and found > reading.limit:
        lead = f'The top {reading.limit} of {found}'
        return f'{lead}, by {lower(_measured(reading))}{_about(reading)}. First is {bars[0]["label"]}.', [{
            'type': 'breakdown', 'label': f'{_measured(reading)} by {lower(by["label"])}', 'kind': thing.fields[amount]['type'] if amount else 'integer',
            'bars': bars[: reading.limit], 'link': reading.link(),
        }]
    top = max(bars, key=lambda b: decimal.Decimal(b['value']))
    kind = thing.fields[amount]['type'] if amount else 'integer'
    label = 'month' if by['type'] == 'date' else lower(by['label'])
    text = (f'{total:,} {thing.noun(total)} by {label}{_about(reading)}. '
            f'The most is in {top["label"]}: {_say(top["value"], kind)}{"" if amount else " " + thing.noun(int(top["value"]))}.')
    return text, [{
        'type': 'breakdown', 'label': f'{_measured(reading) if amount else capital(thing.plural)} by {label}', 'kind': kind,
        'bars': bars[: reading.limit or MANY], 'link': reading.link(),
    }]


def _compare(lexicon, reading):
    """This stretch of time beside the one before it."""
    thing = reading.thing
    if not reading.period:
        name = date_field(thing)
        if not name:
            return None
        reading.add(name, 'preset:this_month', f'{thing.fields[name]["label"]}: this month')
        reading.period = (name, 'preset:this_month', 'this month')
    name, op, said = reading.period
    before = language.previous_period(op, lexicon.today)
    if before is None:
        return None
    if reading.measure == 'list':
        reading.measure, reading.field = ('sum', money_field(thing)) if money_field(thing) else ('count', None)
    earlier = Reading(thing, filters=list(reading.filters), said=list(reading.said), measure=reading.measure, field=reading.field)
    earlier.add(name, before[0], before[1])
    (now, kind), (then, _) = _figure(reading, reading.rows()), _figure(earlier, earlier.rows())
    difference = decimal.Decimal(now) - decimal.Decimal(then)
    change = None if not decimal.Decimal(then) else int((difference / decimal.Decimal(then) * 100).quantize(decimal.Decimal(1), rounding=decimal.ROUND_HALF_UP))
    trend = 'the same as' if not difference else f'{"up" if difference > 0 else "down"} {_say(str(abs(difference)), kind)}{f" ({abs(change)}%)" if change else ""} on'
    text = f'{_measured(reading)} for {said}, {trend} {before[1]}.'
    return text, [{
        'type': 'figure', 'label': f'{_measured(reading)}, {said}', 'value': now, 'kind': kind, 'link': reading.link(),
        'before': {'label': capital(before[1]), 'value': then, 'link': earlier.link()}, 'change': change,
    }]


def summary_named(lexicon, sentence):
    """
    A figure the company already keeps on a list, asked for by its own name: "how much is outstanding",
    "what's overdue", "to be invoiced". Returns (thing, summary) or None.
    """
    text = language.Text(sentence)
    measured = text.find(r'\b(?:how much|how many|total|sum|what is|what\'s)\b')
    best = None
    for index, thing in enumerate(lexicon.things):
        for spec in query.declared_summaries(thing.model):
            label = words.reword(thing.model, spec['label'])
            if not text.has(label) or label.lower() in thing.names:
                continue
            trial = language.Text(sentence)
            trial.take_phrase(label)
            for name in thing.names:
                if trial.take_phrase(name) and not measured:
                    trial.left += ' list'  # "overdue bills" wants the bills, "how much is overdue" the figure
                    break
            if trial.leftover() or trial.left.endswith(' list'):
                continue  # it says more than the figure's name, so it is a question of its own
            if best is None or len(label) > best[0]:
                best = (len(label), thing, label)
    if best is None:
        return None
    _, thing, label = best
    for summary in figures(thing):
        if summary['label'] == label:
            return thing, summary
    return None


def figures(thing):
    """A kind of record's own headline figures, over everything current."""
    return query.summaries(thing.current(), thing.model, thing.fields, whole=thing.records())


def summary_answer(thing, summary):
    link = Reading(thing, filters=summary['filter']).link()
    named = any(n in summary['label'].lower() for n in thing.names)
    text = f'{summary["label"]}{"" if named else f", from your {thing.plural}"}.'
    return text, [{'type': 'figure', 'label': summary['label'], 'value': summary['value'], 'kind': summary['type'], 'link': link, 'help': summary['help']}]


# --------------------------------------------------------------- one record


def record(thing, obj):
    """One record at a glance: its state, what it is waiting for, its own figures and the facts its list shows."""
    envelope = _envelope(thing.user, thing.model, thing.schema, obj)
    state = (thing.schema.get('workflow') or {}).get('field')
    facts = [cell(thing, envelope, n) for n in thing.schema['list']['columns']
             if n != state and n not in (thing.schema.get('display_field'), 'number', 'name', 'display_name') and thing.fields[n]['type'] != 'longtext']
    return envelope, {
        'type': 'record', 'model': thing.ref, 'icon': thing.icon, 'kind': capital(thing.singular), 'id': obj.pk, 'display': envelope['display'],
        'state': cell(thing, envelope, state) if state else None,
        'facts': [f for f in facts if f['value'] not in (None, '')][:6],
        'figures': [{'label': s['label'], 'value': s['value'], 'kind': s['type'], 'tone': s['tone']} for s in envelope.get('summaries', []) if s['value'] is not None][:3],
    }


def history(thing, obj):
    entries = history_for(obj, readable_fields(thing.user, thing.model), lambda name, ids: visible_labels(thing.user, thing.model, name, ids))
    state = (thing.workflow or {}).get('field')
    shown = []
    for entry in entries[:12]:
        changes = [
            shown_change(thing, name, {'before': c['before'], 'after': c['after']}, state)
            for name, c in entry['changes'].items()
            if name in thing.fields and 'computed' not in thing.fields[name] and not (entry['action'] == 'create' and c['after'] in (None, '', False))
        ]
        changes.sort(key=lambda c: c['field'] != state)
        shown.append({
            'id': entry['id'], 'at': entry['timestamp'].isoformat(), 'action': entry['action'],
            'who': entry['actor']['display_name'] if entry['actor'] else 'Clicker', 'summary': entry['summary'], 'changes': changes[:4],
        })
    return {'type': 'history', 'model': thing.ref, 'id': obj.pk, 'entries': shown, 'more': max(0, len(entries) - 12)}


# --------------------------------------------------------- what needs doing


def attention(lexicon):
    """What is waiting on this person, and what the company's own figures flag: (sentence, blocks)."""
    groups = waiting_for(lexicon.user)
    tasks, steps = [], 0
    for group in groups:
        thing = lexicon.thing(f'{group["app_label"]}.{group["model"]}')
        if thing is None:
            continue
        steps += group['count']
        form = next((f for f in thing.steps if f == group['action'].lower()), None)
        tasks.append({
            'model': thing.ref, 'icon': thing.icon, 'label': f'{group["action"]}', 'count': group['count'], 'kinds': thing.noun(group['count']),
            'records': group['records'][:3], 'say': say_step(thing, group['action'], f'all {thing.plural}') if form else None,
        })
    alerts = []
    for thing in lexicon.things:
        if not thing.nav:
            continue
        for summary in figures(thing):
            if summary['tone'] == 'danger' and decimal.Decimal(summary['value']):
                alerts.append({
                    'label': summary['label'], 'value': summary['value'], 'kind': summary['type'], 'kinds': thing.plural, 'icon': summary['icon'],
                    'link': Reading(thing, filters=summary['filter']).link(),
                })
    if not tasks and not alerts:
        return 'Nothing is waiting for you, and nothing is flagged. You are clear.', []
    parts = []
    if steps:
        parts.append(f'{steps} {"record is" if steps == 1 else "records are"} at a step you can take')
    if alerts:
        parts.append(f'{len(alerts)} {"figure is" if len(alerts) == 1 else "figures are"} worth a look')
    return capital(' and '.join(parts)) + '.', [{'type': 'attention', 'tasks': tasks[:8], 'alerts': alerts[:4]}]


def next_for(thing, obj, steps):
    """What happens next to a record, in words."""
    status = workflow.record_status(thing.user, obj, checks=True)
    if steps:
        return f'Next: {" or ".join(lower(label) for label, _ in steps)}.'
    return ' '.join(filter(None, [status['waiting'], *status['held_back'][:1]]))
