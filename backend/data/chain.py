"""
What a record was made from, and what was made from it: job → invoice → payment.

A model declares only its direct neighbours, as relation paths:

    class Schema:
        links = {'from': ['job', 'water_link.run'], 'to': ['allocations.payment']}

The chain follows them both ways from the record in hand. Every hop, the ones
passed through included, goes through the reader's own scope: a link held by a
field they can't read, or a record they can't see, ends the chain there. A row
marked `reversed` no longer links anything.
"""
from django.core.exceptions import FieldDoesNotExist

from foundation import words
from foundation.permissions import can

from .access import readable_fields, scoped_queryset

# Records named in one step of the chain; the rest are only counted.
SHOWN = 3
DEPTH = 3


def links(model):
    return getattr(getattr(model, 'Schema', None), 'links', None) or {}


def _hop(user, model, ids, name):
    """(model, ids) one relation away from `ids`, as far as `user` may see."""
    from schema.engine import is_exposed

    try:
        relation = model._meta.get_field(name)
    except FieldDoesNotExist:
        return None, []
    target = relation.related_model
    if not is_exposed(target) or not can(user, target, 'view'):
        return target, []
    # The field that holds the link sits on one side or the other; it must be readable there.
    holder, field = (model, relation.name) if relation.concrete else (target, relation.field.name)
    if field not in readable_fields(user, holder):
        return target, []

    queryset = scoped_queryset(user, target)
    if relation.concrete:
        linked = model._default_manager.filter(pk__in=ids).values(relation.attname)
        queryset = queryset.filter(pk__in=linked)
    else:
        queryset = queryset.filter(**{f'{field}__in': ids})
    if any(f.name == 'reversed' for f in target._meta.concrete_fields):
        queryset = queryset.filter(reversed=False)
    return target, list(queryset.order_by('pk').values_list('pk', flat=True))


def _walk(user, model, ids, direction):
    """Levels outwards from a record: [{model: ids}, ...], nearest first."""
    levels, frontier, seen = [], {model: ids}, {(model, pk) for pk in ids}
    for _ in range(DEPTH):
        found = {}
        for source, source_ids in frontier.items():
            for path in links(source).get(direction, ()):
                at, at_ids = source, source_ids
                for name in path.split('.'):
                    at, at_ids = _hop(user, at, at_ids, name)
                    if not at_ids:
                        break
                for pk in at_ids:
                    if (at, pk) not in seen:
                        seen.add((at, pk))
                        found.setdefault(at, []).append(pk)
        if not found:
            break
        levels.append(found)
        frontier = found
    return levels


def _records(user, level):
    from schema.engine import display_label

    named, total = [], 0
    for model, ids in level.items():
        total += len(ids)
        room = SHOWN - len(named)
        if room <= 0:
            continue
        for obj in scoped_queryset(user, model).filter(pk__in=ids[:room]).order_by('pk'):
            named.append({
                'app_label': model._meta.app_label,
                'model': model._meta.model_name,
                'id': obj.pk,
                'kind': words.singular(model),
                'label': getattr(obj, 'number', '') or display_label(obj),
            })
    return {'records': named, 'more': total - len(named)}


def chain_for(user, obj):
    """The steps of `obj`'s chain, earliest first; empty when nothing is linked to it."""
    model = type(obj)
    before = _walk(user, model, [obj.pk], 'from')
    after = _walk(user, model, [obj.pk], 'to')
    if not before and not after:
        return []
    levels = [*reversed(before), {model: [obj.pk]}, *after]
    steps = [_records(user, level) for level in levels]
    steps[len(before)]['current'] = True
    return steps
