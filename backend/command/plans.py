"""
Doing things: rehearse, show, confirm, undo.

An operation is a small piece of data:

    {"do": "transition", "thing": "clearance.job", "id": 7, "steps": ["release"]}
    {"do": "change", "thing": "clearance.job", "id": 7, "values": {"assigned_to": 4}}
    {"do": "create", "thing": "billing.payment", "values": {"customer": 11, "amount": "50000"}}

`id` may be "$0": the record operation 0 creates. `steps` lists the steps
that share the verb; the record decides which one applies.

**Rehearse.** Every operation is really run, by the same functions the API
uses (`data.writes`, `data.transitions`), inside a transaction that is then
rolled back. Nothing is guessed: the card lists what the database did,
side effects included, and what a rule refused, in the rule's own words.
Emails and other `on_commit` work never happen in a rehearsal.

**Confirm.** The operations run again, for real, in one transaction: all of
them or none. If they would now change anything other than what the card
showed (somebody edited the record meanwhile), nothing is saved and a fresh
card is offered instead. What a person confirms is exactly what happens.

**Undo.** A change of fields goes back to the values it replaced, if nobody
has touched them since; a record just created is archived. A step in a
workflow is never silently reversed: that is the workflow's own business.
"""
import hashlib
import json

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from data.access import readable_fields, scoped_queryset, visible_labels
from data.transitions import run_transition
from data.writes import create_record, update_record
from foundation import numbering, words, workflow
from foundation.actions import Refused
from foundation.audit import collecting, snapshot
from foundation.models import AuditEntry
from schema.engine import display_label

from .models import Plan

TRAIL = 'Asked for in Ask Clicker'
MAX_OPERATIONS = 100
SHOWN_CHANGES = 8


class Stopped(Exception):
    """An operation that had to work didn't: `reason` in words, and `fields` when single values are to blame."""

    def __init__(self, reason, fields=None, index=0):
        super().__init__(reason)
        self.reason = reason
        self.fields = fields or {}
        self.index = index


class _RollBack(Exception):
    pass


def reason_of(error, thing=None):
    """What a refusal says, as one sentence, and by field when it was about values."""
    if isinstance(error, Http404):
        return 'That record isn’t there any more, or isn’t one you can open.', {}
    if isinstance(error, ValidationError) and isinstance(error.detail, dict):
        labels = thing.fields if thing else {}
        fields, said = {}, []
        for name, problems in error.detail.items():
            problem = ' '.join(str(p) for p in (problems if isinstance(problems, list) else [problems]))
            if name in labels:
                fields[name] = problem
                said.append(f'{labels[name]["label"]}: {problem}')
            else:
                said.append(problem)
        return ' '.join(said), fields
    detail = getattr(error, 'detail', None)
    return (' '.join(str(d) for d in detail) if isinstance(detail, list) else str(detail or error)), {}


def _step_for(user, obj, names):
    """Of the steps that share a verb, the one this record allows; else the first, whose refusal explains."""
    for name in names:
        if workflow.blocked_reason(user, obj, name) is None:
            return name
    state = workflow.state_of(obj)
    declared = workflow.declaration(type(obj))['transitions']
    fitting = [n for n in names if state in declared[n]['from'] and workflow.applies(obj, declared[n])]
    return (fitting or names)[0]


def _run_one(lexicon, operation, made, ip_address):
    user = lexicon.user
    thing = lexicon.thing(operation['thing'])
    if thing is None:
        raise Http404
    pk = operation.get('id')
    if isinstance(pk, str) and pk.startswith('$'):
        pk = made[int(pk[1:])]
    if operation['do'] == 'create':
        return create_record(user, thing.model, operation['values'], ip_address=ip_address, summary=TRAIL).pk
    if operation['do'] == 'change':
        return update_record(user, thing.model, pk, operation['values'], ip_address=ip_address, summary=TRAIL).pk
    obj = thing.records().filter(pk=pk).first()
    if obj is None:
        raise Http404
    names = [n for n in operation['steps'] if workflow.may_run(user, thing.model, n)]
    if not names:
        raise PermissionDenied('You don’t have permission to do this.')
    return run_transition(user, thing.model, pk, _step_for(user, obj, names), ip_address=ip_address, summary=TRAIL).pk


def _run(lexicon, operations, *, commit, ip_address=None, expected=None):
    """
    Run the operations in order. Returns (kept operations, effects, left out, fingerprint, way back). An
    operation marked `optional` (one of many) may be refused and is left out with the reason; any other
    refusal stops everything. With `expected`, a run that changes anything else is undone: Stopped.
    """
    kept, left_out, made = [], [], {}
    result = {}
    try:
        with transaction.atomic(), collecting() as entries:
            main = set()
            for index, operation in enumerate(operations):
                before = len(entries)
                thing = lexicon.thing(operation['thing'])
                try:
                    with transaction.atomic():
                        made[index] = _run_one(lexicon, operation, made, ip_address)
                        if operation['do'] == 'change' and not any(e.changes for e in entries[before:]):
                            raise Refused('It already says that, so there is nothing to change.')
                except (APIException, Http404) as error:
                    del entries[before:]
                    reason, fields = reason_of(error, thing)
                    if not operation.get('optional'):
                        raise Stopped(reason, fields, index) from error
                    left_out.append({'thing': operation['thing'], 'id': operation.get('id'), 'reason': reason})
                    continue
                kept.append(operation)
                # The entry about the record itself is the point; the others are what follows from it.
                main |= {position for position in range(before, len(entries))
                         if _is_about(entries[position], thing.model, made[index], operation['do'])}
            result = {
                'effects': _describe(lexicon, entries, main, not commit),
                'fingerprint': _fingerprint(lexicon, entries),
                'way_back': _way_back(lexicon, kept, entries, main),
                'made': made,
            }
            if expected is not None and result['fingerprint'] != expected:
                raise Stopped('changed')
            for item in left_out:
                item['display'] = _name(lexicon, item['thing'], item['id'])
            if not commit:
                raise _RollBack
    except _RollBack:
        pass
    return kept, result['effects'], left_out, result['fingerprint'], result['way_back'], result['made']


ACTION_OF = {'create': AuditEntry.ACTION_CREATE, 'change': AuditEntry.ACTION_UPDATE, 'transition': AuditEntry.ACTION_TRANSITION}


def _is_about(entry, model, pk, do):
    return entry.content_type.model_class() is model and entry.record_id == str(pk) and entry.action == ACTION_OF[do]


def _name(lexicon, key, pk):
    thing = lexicon.thing(key)
    obj = thing.records().filter(pk=pk).first() if thing else None
    return display_label(obj) if obj else 'A record you can’t open'


def _fingerprint(lexicon, entries):
    """
    What a run changed, without what differs between two identical runs: the ids and document numbers of
    records it creates.
    """
    born = {(e.content_type_id, e.record_id): f'new-{i}' for i, e in enumerate(entries) if e.action == AuditEntry.ACTION_CREATE}
    ids = {}
    for (content_type_id, record_id), alias in born.items():
        ids[(content_type_id, record_id)] = alias
    lines = []
    for entry in entries:
        model = entry.content_type.model_class()
        number_field = (numbering.declaration(model) or {}).get('field')
        changes = {}
        for name, change in sorted(entry.changes.items()):
            if name == number_field and change['before'] in (None, ''):
                continue
            pair = [change['before'], change['after']]
            field = model._meta.get_field(name)
            if field.is_relation and field.concrete:
                target = ContentType.objects.get_for_model(field.related_model).pk
                pair = [ids.get((target, str(v)), v) for v in pair]
            changes[name] = pair
        lines.append([entry.content_type_id, ids.get((entry.content_type_id, entry.record_id), entry.record_id), entry.action, changes])
    return hashlib.sha256(json.dumps(lines, sort_keys=True, default=str).encode()).hexdigest()


def _describe(lexicon, entries, main, rehearsing):
    """
    The effects a person reads, from the audit entries just written, one per record: only records they can
    open and fields they can read. Anything else is counted, never named.
    """
    order, unseen = [], set()
    records = {}
    for position, entry in enumerate(entries):
        key = (entry.content_type_id, entry.record_id)
        if key not in records:
            records[key] = {'entries': [], 'main': False}
            order.append(key)
        records[key]['entries'].append(entry)
        records[key]['main'] |= position in main
    born = {key for key, r in records.items() if r['entries'][0].action == AuditEntry.ACTION_CREATE}
    effects = []
    for key in order:
        written, is_main = records[key]['entries'], records[key]['main']
        model = written[0].content_type.model_class()
        thing = lexicon.thing(model._meta.label_lower)
        obj = scoped_queryset(lexicon.user, model).filter(pk=key[1]).first() if thing else None
        if obj is None:
            unseen.add(key)
            continue
        made = key in born
        changes = _changes(thing, model, written, made, born if rehearsing else ())
        if not made and not changes and not is_main:
            continue
        numbered = numbering.declaration(model)
        effects.append({
            'main': is_main,
            'action': written[0].action if made else written[-1].action,
            'model': thing.ref,
            'kind': thing.singular,
            'kinds': thing.plural,
            'icon': thing.icon,
            'minor': not thing.nav,
            # Rehearsed, then rolled back: no such record to open yet, and its number is only taken when it is made.
            'id': None if made and rehearsing else obj.pk,
            'display': f'New {thing.singular}' if made and rehearsing and numbered else display_label(obj),
            'made': made,
            'changes': changes[:SHOWN_CHANGES],
            'more_changes': max(0, len(changes) - SHOWN_CHANGES),
        })
    # What was asked for comes first, then what follows from it.
    effects.sort(key=lambda e: not e['main'])
    if unseen:
        effects.append({'main': False, 'unseen': len(unseen)})
    return effects


def _changes(thing, model, written, made, born):
    """One record's changes across every entry about it: from what it was to what it ends as, by way of any steps."""
    readable = readable_fields(thing.user, model) & set(thing.fields)
    state = (thing.workflow or {}).get('field')
    number = (numbering.declaration(model) or {}).get('field')
    given = {*thing.writable(creating=True), state}
    merged = {}
    for entry in written:
        for name, change in entry.changes.items():
            if name not in readable or 'computed' in thing.fields[name] or name == number:
                continue
            if name in merged:
                merged[name]['via'].append(merged[name]['after'])
                merged[name]['after'] = change['after']
            else:
                merged[name] = {**change, 'via': []}
    changes = []
    for name, change in merged.items():
        if made and (change['after'] in (None, '', False) or (name not in given and thing.fields[name]['type'] != 'currency')):
            continue
        shown = shown_change(thing, name, change, state)
        if name == state and change['via']:
            shown['via'] = [shown_change(thing, name, {'before': None, 'after': v}, state)['after'] for v in change['via']]
        field = model._meta.get_field(name)
        if born and field.is_relation and change['after'] is not None:
            target = ContentType.objects.get_for_model(field.related_model).pk
            if (target, str(change['after'])) in born:
                shown['after'] = f'New {field.related_model._meta.verbose_name}'
        changes.append(shown)
    # The step first, then the rest in the order the form has them.
    order = list(thing.fields)
    changes.sort(key=lambda c: (c['field'] != state, order.index(c['field'])))
    return changes


def shown_change(thing, name, change, state):
    field = thing.fields[name]
    shown = {'field': name, 'label': field['label'], 'type': field['type']}
    tones = {s['value']: s['tone'] for s in thing.states()} if name == state else field.get('tones') or {}
    if field['type'] == 'many_to_one':
        ids = [v for v in (change['before'], change['after']) if v is not None]
        names = visible_labels(thing.user, thing.model, name, ids)
    for side in ('before', 'after'):
        value = change[side]
        if field['type'] == 'many_to_one':
            value = None if value is None else names.get(value) or 'a record you can’t open'
        elif field['type'] == 'selection':
            shown[f'{side}_tone'] = tones.get(value)
            value = next((c['label'] for c in field.get('choices', []) if c['value'] == value), value)
        elif field['type'] == 'boolean':
            value = None if value is None else 'Yes' if value else 'No'
        shown[side] = value if value != '' else None
    return shown


def _way_back(lexicon, operations, entries, main):
    """How to undo it all, or [] when any part of it can't be."""
    back = []
    if len(main) != len(operations):
        return []
    for operation, position in zip(operations, sorted(main)):
        entry, thing = entries[position], lexicon.thing(operation['thing'])
        if operation['do'] == 'change':
            names = [n for n in operation['values'] if n in entry.changes]
            back.append({
                'do': 'change', 'thing': operation['thing'], 'id': int(entry.record_id),
                'values': {n: entry.changes[n]['before'] for n in names},
                'if': {n: entry.changes[n]['after'] for n in names},
            })
        elif operation['do'] == 'create':
            archive = thing.schema.get('archive_field')
            if not archive or archive not in thing.writable(creating=False):
                return []
            back.append({'do': 'change', 'thing': operation['thing'], 'id': int(entry.record_id), 'values': {archive: False}, 'if': {archive: True}})
        else:
            return []
    return back


# ------------------------------------------------------------------ the card


def _grouped(left_out):
    """What was left out, gathered by reason: thirty bills refused for one reason is one line."""
    groups = {}
    for item in left_out:
        groups.setdefault(item['reason'], []).append(item['display'])
    return [{'reason': reason, 'count': len(names), 'records': names[:5]} for reason, names in groups.items()]


def step_label(thing, name):
    return words.reword(thing.model, thing.workflow['transitions'][name]['label'])


def title_of(lexicon, operations, effects):
    """What the card is headed with: "Approve 7 disbursements", "Release JOB-2026-0007", "New payment"."""
    mains = [e for e in effects if e.get('main')]
    first = operations[0]
    thing = lexicon.thing(first['thing'])
    kinds = {(o['do'], o['thing'], tuple(o.get('steps', ())), tuple(o.get('values', ())) if o['do'] == 'change' else ()) for o in operations}
    count = len(operations)
    if len(kinds) > 1:
        if first['do'] == 'transition' and len({(o['do'], o['thing'], o['id']) for o in operations}) == 1:
            to = thing.workflow['transitions'][operations[-1]['steps'][0]]['to']
            return f'Move {mains[0]["display"]} to {next(s["label"] for s in thing.states() if s["value"] == to)}'
        parts = [_part(lexicon.thing(o['thing']), o) for o in operations]
        said = ', then '.join(dict.fromkeys(parts))
        return said if len(said) < 90 else f'{count} changes'
    who = mains[0]['display'] if count == 1 and mains else f'{count} {thing.noun(count)}'
    if first['do'] == 'create':
        return f'New {thing.singular}' if count == 1 else f'{count} new {thing.plural}'
    if first['do'] == 'transition':
        label = step_label(thing, first['steps'][0])
        return say_step(thing, label, who)
    archive = thing.schema.get('archive_field')
    names = list(first['values'])
    if names == [archive]:
        verbs = thing.schema.get('archive_verbs') or {}
        return f'{verbs.get("restore", "Restore") if first["values"][archive] else verbs.get("archive", "Archive")} {who}'
    labels = ' and '.join(thing.fields[n]['label'].lower() if not thing.fields[n]['label'][1:2].isupper() else thing.fields[n]['label'] for n in names)
    return f'Change {labels} on {who}'


def _part(thing, operation):
    """One operation of several, in a few words: "New payment", "post it"."""
    if operation['do'] == 'create':
        return f'New {thing.singular}'
    if operation['do'] == 'transition':
        return say_step(thing, step_label(thing, operation['steps'][0]), 'it' if isinstance(operation['id'], str) else thing.singular).lower()
    return 'set ' + ' and '.join(thing.fields[n]['label'].lower() for n in operation['values'])


def say_step(thing, label, who):
    """A step said to a record: "Approve 7 bills", "Close JOB-7", "Mark JOB-7 as duty paid". Command reads each back."""
    tail = f' {thing.singular}'
    label = label[: -len(tail)] if label.lower().endswith(tail.lower()) else label
    return f'{label} {who}' if _is_verb(label) else f'Mark {who} as {label[:1].lower()}{label[1:]}'


def _is_verb(label):
    """ "Approve" and "Gate out" read before a name as they are; "Duty paid" and "Documents received" don't."""
    return not label.lower().split()[-1].endswith(('ed', 'paid'))


def _notes(lexicon, operations):
    """What each step warns about on its own button, once each."""
    notes = []
    for operation in operations:
        if operation['do'] != 'transition':
            continue
        thing = lexicon.thing(operation['thing'])
        for name in operation['steps'][:1]:
            spec = thing.workflow['transitions'][name]
            note = spec.get('confirm') or spec.get('hint')
            obj = thing.records().filter(pk=operation['id']).first() if spec.get('confirm_with') and isinstance(operation['id'], int) else None
            if obj is not None and workflow.state_of(obj) in spec['from']:
                note = getattr(obj, spec['confirm_with'])(thing.user)  # worded for this very record
            if note and words.reword(thing.model, note) not in notes:
                notes.append(words.reword(thing.model, note))
    return notes[:3]


def propose(lexicon, conversation, operations, *, unused=()):
    """Rehearse the operations and keep them as a plan. Raises Stopped when nothing can be done."""
    if len(operations) > MAX_OPERATIONS:
        raise Stopped(f'That is {len(operations)} records. Command changes at most {MAX_OPERATIONS} at a time, so narrow it down first.')
    kept, effects, left_out, fingerprint, _, _ = _run(lexicon, operations, commit=False)
    if not kept:
        reasons = _grouped(left_out)
        raise Stopped(reasons[0]['reason'] if len(reasons) == 1 else ' '.join(r['reason'] for r in reasons[:3]))
    shown = {
        'title': title_of(lexicon, kept, effects),
        'effects': effects,
        'left_out': _grouped(left_out),
        'notes': _notes(lexicon, kept),
    }
    conversation.plans.filter(status=Plan.PROPOSED).update(status=Plan.REPLACED)
    return Plan.objects.create(conversation=conversation, operations=kept, fingerprint=fingerprint, shown=shown)


def confirm(lexicon, plan, ip_address):
    """
    Do it. Returns True, or False when the world moved since the rehearsal: nothing was changed, and the
    caller proposes again. Raises Stopped when a rule now refuses. The caller holds the plan's row lock.
    """
    try:
        _, effects, _, _, way_back, _ = _run(
            lexicon, [{**o, 'optional': False} for o in plan.operations], commit=True, ip_address=ip_address, expected=plan.fingerprint
        )
    except Stopped as stopped:
        if stopped.reason == 'changed':
            return False
        raise
    plan.status = Plan.DONE
    plan.settled_at = timezone.now()
    plan.shown = {**plan.shown, 'effects': effects}
    plan.way_back = way_back
    plan.save()
    return True


def undo(lexicon, plan, ip_address):
    """Put back what a plan changed, all of it or none. Raises Stopped with the reason when it can't be."""
    if plan.status != Plan.DONE or not plan.way_back:
        raise Stopped('That can’t be undone from here: a step in a workflow may already be acted on by someone else. Open the record to see what it allows next.')
    with transaction.atomic():
        for operation in plan.way_back:
            thing = lexicon.thing(operation['thing'])
            obj = thing.records('view').select_for_update(of=('self',)).filter(pk=operation['id']).first() if thing else None
            if obj is None:
                raise Stopped('One of these records isn’t one you can open any more, so nothing was put back.')
            now = snapshot(obj, list(operation['if']))
            if now != operation['if']:
                raise Stopped(f'{display_label(obj)} has been changed since, so nothing was put back.')
            try:
                update_record(lexicon.user, thing.model, obj.pk, operation['values'], ip_address=ip_address, summary='Undone in Ask Clicker')
            except (APIException, Http404) as error:
                raise Stopped(f'{reason_of(error, thing)[0]} Nothing was put back.') from error
        plan.status = Plan.UNDONE
        plan.settled_at = timezone.now()
        plan.save(update_fields=['status', 'settled_at'])


def card(plan):
    """A plan as the page draws it."""
    return {
        'type': 'plan', 'id': plan.pk, 'status': plan.status, **plan.shown,
        'can_undo': plan.status == Plan.DONE and bool(plan.way_back),
        'settled_at': plan.settled_at.isoformat() if plan.settled_at else None,
    }


