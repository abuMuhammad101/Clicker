"""
A sentence as work to do: "approve the disbursements for Makran over 50k,
then release JOB-7" becomes operations for `plans`, or a question back when
something is missing, or a stop that says what wasn't understood.

The verbs come from the schema (every workflow step the person holds, by its
own label) plus the few that mean the same for any record: create, set,
assign, mark, move, archive, restore. Nothing here runs anything.

The rule that matters: **a command that isn't understood whole doesn't
happen.** A question can ignore a stray word; "approve all but Makrn" can't.
"""
import re
from dataclasses import dataclass, field

from data import query
from data.importer import _convert
from foundation import workflow
from schema.engine import display_label

from . import language
from .language import AMOUNT, DATE, whole
from .lexicon import KNOWN_VERBS, field_forms, is_person, short_forms
from .plans import MAX_OPERATIONS
from .reading import _fields_named, _listed_texts, linkable, money_field, name_in, read

CREATE = r'(?:create|add|new|record|raise|log|register|start|open(?= an?\b)|make(?= an?\b)|draft(?= an?\b))'
CHANGE = r'(?:set|change|update|edit|correct|make|put)'
ASSIGN = r'(?:assign|reassign|give|hand(?: over)?)'
MOVE = r'(?:move|take|bring|push|advance|progress)'
ARCHIVE, RESTORE = ('archive',), ('restore', 'unarchive')
THEM = r"\b(?:them|these|those|all of (?:them|these|those)|(?:these|those) ones)\b"
IT = r'\b(?:it|(?:this|that)(?! (?:week|month|year|quarter|morning))(?: one)?)\b'
EVERY = r"\b(?:all|every|everything|each|any|both)\b"


class Ask(Exception):
    """Something is missing or could mean several things: a question back, with answers to click."""

    def __init__(self, text, choices=(), pending=None):
        super().__init__(text)
        self.text = text
        self.choices = list(choices)
        self.pending = pending


class Stop(Exception):
    """Understood enough to know it shouldn't be guessed at."""

    def __init__(self, text, suggestions=()):
        super().__init__(text)
        self.text = text
        self.suggestions = list(suggestions)


@dataclass
class Focus:
    """What "it" and "them" mean: the record and the list last talked about, or the page that is open."""

    record: tuple | None = None  # (thing key, id)
    reading: object = None
    page: tuple | None = None  # (thing key, id or None)


@dataclass
class Targets:
    thing: object
    ids: list
    many: bool
    said: str


@dataclass
class Command:
    operations: list = field(default_factory=list)
    said: list = field(default_factory=list)


def clauses(lexicon, sentence):
    """ "do this, then do that": the parts, split only where the next part starts with something to do."""
    parts = re.split(r'\s*;\s*|\s*[,.]?\s+(?:and\s+)?then\s+', sentence)
    result = []
    for part in parts:
        start = 0
        for match in re.finditer(r'\s*,?\s+and\s+(?:also\s+)?', part):
            rest = part[match.end():]
            if _starts_with_verb(lexicon, rest) and _starts_with_verb(lexicon, part[start:match.start()]):
                result.append(part[start:match.start()])
                start = match.end()
        result.append(part[start:])
    return [p.strip(' ,.') for p in result if p.strip(' ,.')]


def _starts_with_verb(lexicon, text):
    if re.match(rf'(?:{CREATE}|{CHANGE}|{ASSIGN}|{MOVE}|mark|archive|restore|clear|rename)\b', text, re.IGNORECASE):
        return True
    return any(re.match(whole(form), text, re.IGNORECASE) for thing in lexicon.things for form in thing.steps)


def command(lexicon, sentence, focus):
    """The sentence as a Command, or None when it isn't one. Raises Ask or Stop."""
    sentence = re.sub(r"^(?:please|kindly|can you|could you|would you|i want to|i need to|i'd like to|let's|go ahead and)\s+", '', sentence, flags=re.IGNORECASE).rstrip(' ?.!')
    parts = clauses(lexicon, sentence)
    result = Command()
    for index, part in enumerate(parts):
        operations = _one(lexicon, part, focus, len(result.operations))
        if operations is None:
            if index == 0:
                return None
            raise Stop(f'I understood the first part, but not “{part}”, so I haven’t prepared anything.')
        result.operations += operations
        result.said.append(part)
        # Within a chain, "it" is what the part before made or touched.
        last = operations[-1]
        made = f'${len(result.operations) - 1}' if last['do'] == 'create' else last['id']
        focus = Focus(record=(last['thing'], made), reading=focus.reading, page=focus.page)
    if len(result.operations) > MAX_OPERATIONS:
        raise Stop(f'That is {len(result.operations)} records. I change at most {MAX_OPERATIONS} at a time, so narrow it down first.')
    return result


def _one(lexicon, part, focus, offset):
    for reader in (_step, _archive, _delete, _create, _assign, _mark, _move, _change):
        operations = reader(lexicon, part, focus)
        if operations is not None:
            return operations
    return None


# ------------------------------------------------------------ which records


def handles(thing, objects, rebuild):
    return [{'label': display_label(o), 'say': rebuild(thing.handle(o))} for o in objects]


def _unused(text):
    return [run for run in text.leftover() if run.lower() not in KNOWN_VERBS]


def _stop_on(run, thing=None, making=False):
    if making:
        raise Stop(f'I couldn’t tell where “{run}” goes on a new {thing.singular}. Put the field first, like “{_example_field(thing)} …”.')
    where = f' in {thing.plural}' if thing else ''
    raise Stop(f'I couldn’t match “{run}” to anything{where}, so I stopped rather than do more than you meant.')


def targets(lexicon, said, things, focus, rebuild, narrow=None):
    """
    The records a piece of a command names. `narrow(thing, rows)` keeps those it could apply to when a
    whole set is meant ("approve all disbursements" means the ones awaiting it).
    """
    text = language.Text(said)
    found = []
    for thing in [*things, *[t for t in lexicon.things if t not in things]]:
        objects, missing = thing.by_number(text)
        if missing:
            raise Stop(f'I couldn’t find {missing[0]}.')
        if objects and thing not in things:
            raise Stop(f'That can’t be done to {thing.handle(objects[0])}, which is a {thing.singular}.')
        if objects:
            found.append(Targets(thing, [o.pk for o in objects], len(objects) > 1, ', '.join(thing.handle(o) for o in objects)))
    if found:
        for target in found:
            for name in target.thing.names:
                text.take_phrase(name)
        text.take(r'\band\b')
        if _unused(text):
            _stop_on(_unused(text)[0])
        return found

    named = lexicon.named(text, things)
    if text.find(THEM):
        reading = focus.reading
        if reading is None or reading.thing not in things:
            raise Stop('I’m not sure which ones you mean. Name them, or ask me to list them first.')
        text.take(THEM)
        text.take(EVERY)
        return [_set(lexicon, reading.thing, text, narrow, rebuild, base=reading, many=True)]
    match = text.find(IT)
    if match and not text.find(EVERY):
        for spot in (focus.record, focus.page):
            thing = lexicon.thing(spot[0]) if spot and spot[1] else None
            if thing in things and (named is None or named is thing):
                text.take(IT)
                for name in thing.names:
                    text.take_phrase(name)
                if _unused(text):
                    _stop_on(_unused(text)[0], thing)
                return [Targets(thing, [spot[1]], False, 'it')]
        if named is None:
            raise Stop('I’m not sure which record you mean. Name it by its number or its name.')

    every = text.take(EVERY)
    if named:
        many = bool(every) or any(text.has(n) for n in (named.plural, str(named.model._meta.verbose_name_plural)))
        return [_set(lexicon, named, text, narrow, rebuild, many=many)]

    text.take(r'\b(?:waiting|pending|outstanding|due)\b(?:\s+(?:for|on)\s+(?:me|you))?')
    phrase = ' '.join(_unused(text))
    if phrase:
        by_name = lexicon.records_by_name(phrase, things)
        if len(by_name) == 1:
            thing, obj = by_name[0]
            return [Targets(thing, [obj.pk], False, display_label(obj))]
        if by_name and not every:
            raise Ask(f'Which “{phrase}” do you mean?', [c for t, o in by_name[:6] for c in handles(t, [o], rebuild)])
        if len(things) != 1:
            _stop_on(phrase)
    if every or phrase:
        sets = []
        for thing in things:
            try:
                sets.append(_set(lexicon, thing, language.Text(text.left), narrow, rebuild, many=True))
            except Stop:
                if len(things) == 1:
                    raise
        if sets:
            return sets
        raise Stop('There is nothing waiting for that.')

    # The verb alone: the record in hand, if it can be done to that one.
    for spot in (focus.record, focus.page):
        thing = lexicon.thing(spot[0]) if spot and isinstance(spot[1], int) else None
        if thing in things:
            rows = thing.records().filter(pk=spot[1])
            if (narrow(thing, rows) if narrow else rows).exists():
                return [Targets(thing, [spot[1]], False, 'it')]
    # Otherwise, offer what it could be done to.
    options = []
    for thing in things:
        rows = thing.current()
        rows = narrow(thing, rows) if narrow else rows
        options += handles(thing, rows.order_by('-pk')[: 6 - len(options)], rebuild)
    if not options:
        raise Stop('There is nothing waiting for that.')
    raise Ask('Which one?', options[:6])


def _set(lexicon, thing, text, narrow, rebuild, *, many, base=None):
    shown = list(base.ordered().values_list('pk', flat=True)[: base.limit]) if base and base.limit else None
    if base:
        base.limit = base.ordering = None
    reading = read(lexicon, text, thing=thing, base=base)
    left = [run for run in reading.leftover if run.lower() not in KNOWN_VERBS]
    if left:
        _stop_on(left[0], thing)
    rows = reading.ordered()
    if shown is not None:
        rows = rows.filter(pk__in=shown)  # "them", after "the biggest 3", is those three
    if reading.limit:
        rows = rows.filter(pk__in=list(narrow(thing, reading.ordered()).values_list('pk', flat=True)[: reading.limit]) if narrow
                           else list(rows.values_list('pk', flat=True)[: reading.limit]))
        many = many or reading.limit > 1
    matching = rows.count()
    fitting = narrow(thing, rows) if narrow else rows
    count = fitting.count()
    said = ', '.join(reading.said)
    if not count:
        raise Stop(f'No {thing.plural} match that{f" ({said})" if said else ""}.' if not matching
                   else f'{"That one isn’t" if matching == 1 else f"None of those {matching} {thing.plural} is"} at a point where that can be done.')
    if count > MAX_OPERATIONS:
        raise Stop(f'That is {count} {thing.plural}. I change at most {MAX_OPERATIONS} at a time, so narrow it down first.')
    if count > 1 and not many:
        raise Ask(f'{count} {thing.plural} match. Which one?', handles(thing, fitting[:6], rebuild))
    return Targets(thing, list(fitting.values_list('pk', flat=True)), count > 1, said or thing.plural)


def _each(found, make):
    """One operation per record; one of many may be left out, a single one must work."""
    total = sum(len(t.ids) for t in found)
    return [{**make(t.thing), 'thing': t.thing.key, 'id': pk, 'optional': total > 1} for t in found for pk in t.ids]


# ------------------------------------------------------------------ the verbs


def _awaiting(names_for):
    def narrow(thing, rows):
        names = names_for(thing)
        states = {s for n in names for s in thing.workflow['transitions'][n]['from']}
        return rows.filter(**{f'{thing.workflow["field"]}__in': states})

    return narrow


def _step(lexicon, part, focus):
    """A workflow step by its own name, wherever it leads the sentence."""
    known = [(form, thing) for thing in lexicon.things for form in thing.steps if re.match(whole(form), part, re.IGNORECASE)
             and not any(form == f'{shorter} {n}' for shorter in thing.steps for n in thing.names)]
    if not known:
        for thing in lexicon.things:
            for form in thing.refused_steps:
                if re.match(whole(form), part, re.IGNORECASE):
                    raise Stop(f'You don’t have permission to {form} {thing.plural}.')
        return None
    longest = max(len(form) for form, _ in known)
    form = next(f for f, _ in known if len(f) == longest)
    things = [t for f, t in known if f == form]
    rest = part[re.match(whole(form), part, re.IGNORECASE).end():].strip()
    if re.match(r'(?:in|by|at|per)\b', rest) and not focus.record:
        return None  # "documents in by month" is a question about a stage
    verb = part[: len(part) - len(rest)].strip()
    refused = [t for t in lexicon.things if form in t.refused_steps]
    named = lexicon.named(language.Text(rest), things + refused)
    if named in refused:
        raise Stop(f'You don’t have permission to {form} {named.plural}.')
    found = targets(lexicon, rest, things, focus, lambda handle: f'{verb} {handle}', _awaiting(lambda t: t.steps[form]))
    return _each(found, lambda thing: {'do': 'transition', 'steps': thing.steps[form]})


def _archive(lexicon, part, focus):
    for thing_verbs, value in ((ARCHIVE, False), (RESTORE, True)):
        key = 'restore' if value else 'archive'
        verbs = {}
        for thing in lexicon.things:
            field_name = thing.schema.get('archive_field')
            if not field_name:
                continue
            for verb in {*thing_verbs, str((thing.schema.get('archive_verbs') or {}).get(key, key)).lower()}:
                verbs.setdefault(verb, []).append(thing)
        for verb, things in verbs.items():
            match = re.match(whole(verb), part, re.IGNORECASE)
            if not match:
                continue
            allowed = [t for t in things if t.schema['archive_field'] in t.writable(creating=False)]
            if not allowed:
                raise Stop(f'You don’t have permission to {verb} {things[0].plural}.')
            rest = part[match.end():].strip()
            if value:
                # What is archived is out of every ordinary list, so look for it there.
                rest = f'{rest} archived' if re.search(EVERY, rest) else rest
                for thing in allowed:
                    objects = thing.by_name(re.sub(r'^(?:the\s+)?(?:' + '|'.join(thing.names) + r')\s+', '', rest),
                                            thing.records().filter(**{thing.schema['archive_field']: False}))
                    if len(objects) == 1:
                        return _each([Targets(thing, [objects[0].pk], False, rest)], lambda t: {'do': 'change', 'values': {t.schema['archive_field']: True}})
            found = targets(lexicon, rest, allowed, focus, lambda handle: f'{verb} {handle}')
            return _each(found, lambda t: {'do': 'change', 'values': {t.schema['archive_field']: value}})
    return None


def _delete(lexicon, part, focus):
    match = re.match(r'(?:delete|remove|erase|destroy)\s+', part, re.IGNORECASE)
    if not match:
        return None
    cleared = _clear(lexicon, part[match.end():], focus)
    if cleared is not None:
        return cleared
    found = lexicon.records_by_name(part[match.end():], [t for t in lexicon.things if t.schema.get('archive_field')])
    raise Stop('Clicker keeps its records, so I don’t delete anything. What is no longer used is archived, and a document is cancelled while its step allows it.',
               [f'Archive {thing.handle(obj)}' for thing, obj in found[:1]])


def _clear(lexicon, rest, focus):
    """ "clear the vessel on JOB-7"."""
    match = re.match(r"(?:the\s+)?(.+?)\s+(?:on|of|from|for)\s+(.+)$", rest, re.IGNORECASE)
    if not match:
        return None
    for thing in lexicon.things:
        name = _exact_field(thing, match.group(1))
        if name and name in thing.writable(creating=False):
            if thing.fields[name].get('required'):
                raise Stop(f'{thing.fields[name]["label"]} can’t be empty on a {thing.singular}.')
            try:
                found = targets(lexicon, match.group(2), [thing], focus, lambda handle: f'clear {match.group(1)} on {handle}')
            except Stop:
                continue
            empty = '' if thing.fields[name]['type'] in query.TEXT_TYPES else None
            return _each(found, lambda t: {'do': 'change', 'values': {name: empty}})
    return None


def _exact_field(thing, said):
    said = re.sub(r'^(?:the|its|their)\s+', '', said.strip().lower())
    for name, f in thing.fields.items():
        if said in field_forms(name, f):
            return name
    return short_forms(thing.fields).get(said)


# ------------------------------------------------------------- values


def value_of(lexicon, thing, name, said):
    """What a person typed as the value a field takes, or a Stop (or Ask) that says why not."""
    f = thing.fields[name]
    said = said.strip(' .,\'"')
    kind = f['type']
    if kind in query.NUMBER_TYPES:
        value = language.read_amount(said)
        if value is None or (kind == 'integer' and value != value.to_integral_value()):
            raise Stop(f'{f["label"]} takes {"a whole number" if kind == "integer" else "an amount"}, and “{said}” isn’t one I can read.')
        return int(value) if kind == 'integer' else language.plain(value)
    if kind == 'date':
        value = language.read_date(said, lexicon.today)
        if value is None:
            raise Stop(f'{f["label"]} takes a date, and “{said}” isn’t one I can read. Try 12 March or 2026-03-12.')
        return value.isoformat()
    if kind == 'many_to_one':
        return _linked(lexicon, thing, name, said)[0]
    value, error = _convert(said, f, None)
    if error:
        raise Stop(f'{f["label"]}: {error}')
    return value


def _linked(lexicon, thing, name, said):
    """The one record a link should point at: (id, words used). Raises Ask when several fit."""
    rows = linkable(thing, name)
    label = thing.fields[name]['label']
    target = lexicon.thing(thing.model._meta.get_field(name).related_model._meta.label_lower)
    if rows is None or target is None:
        raise Stop(f'I can’t look up {label.lower()} for you.')
    if is_person(target.model) and re.fullmatch(r'(?:me|myself)', said, re.IGNORECASE):
        me = rows.filter(user=thing.user).values_list('pk', flat=True).first() if hasattr(target.model, 'user') else None
        if me:
            return me, 1
        raise Stop(f'You aren’t on the list for {label.lower()}.')
    text = language.Text(said)
    objects, missing = target.by_number(text)
    if missing:
        raise Stop(f'I couldn’t find {missing[0]}.')
    if objects:
        return objects[0].pk, len(said.split())
    found, size = name_in(rows, target.model, said)
    if not found:
        raise Stop(f'I couldn’t find “{said}” to use as the {label[:1].lower()}{label[1:]}.')
    if len(found) > 1:
        raise Ask(f'Which “{" ".join(said.split()[:size])}” is the {label[:1].lower()}{label[1:]}?', [
            {'label': display_label(o), 'say': target.handle(o), 'replace': ' '.join(said.split()[:size])} for o in found
        ])
    return found[0].pk, size


def _example_field(thing):
    names = [f['label'].lower() for f in thing.writable(creating=True).values() if f['type'] == 'text']
    return names[-1] if names else 'notes'


def _create(lexicon, part, focus):
    match = re.match(rf'{CREATE}\b\s*(?:(?:a|an|the|another|new)\s+)*', part, re.IGNORECASE)
    if not match:
        return None
    text = language.Text(part)
    text.cross_out(0, match.end())
    values = {}
    head = text.left[match.end():]
    # The kind of record comes straight after the verb: "a draft payment", "a customer called Bolan".
    makeable = [t for t in lexicon.things if t.writable(creating=True)]
    spot = [(m.start(), -len(n), i, n) for i, t in enumerate(lexicon.things) for n in t.names for m in [re.search(whole(n), head, re.IGNORECASE)] if m and len(head[: m.start()].split()) < 3]
    if spot:
        _, _, index, said = min(spot)
        thing = lexicon.things[index]
        if thing not in makeable:
            raise Stop(f'You don’t have permission to add {thing.plural}.')
        text.take(whole(said))
    else:
        first = language.Text(' '.join(head.split()[:2]))
        thing = next((t for t in makeable if any(f['type'] == 'boolean' and any(first.has(form) for form in field_forms(n, f)) for n, f in t.writable(True).items())), None)
        if thing is None:
            return None
        for name, f in thing.writable(True).items():
            if f['type'] == 'boolean' and any(first.has(form) and text.take_phrase(form) for form in field_forms(name, f)):
                values[name] = True
    values.update(_values(lexicon, thing, text, focus, values))
    left = _unused(text)
    if left:
        _stop_on(left[0], thing, making=True)
    return [{'do': 'create', 'thing': thing.key, 'values': values}]


def _values(lexicon, thing, text, focus, already):
    """Every value a "create" sentence gives, labelled first, then by what it looks like."""
    fields = thing.writable(creating=True)
    values = {}

    def free(*types):
        return [n for n, f in fields.items() if f['type'] in types and n not in values and n not in already]

    # Records it belongs to: by number anywhere, or what "it" means.
    for name in free('many_to_one'):
        target = lexicon.thing(thing.model._meta.get_field(name).related_model._meta.label_lower)
        if target is None:
            continue
        objects, missing = target.by_number(text)
        if missing:
            raise Stop(f'I couldn’t find {missing[0]}.')
        if objects:
            values[name] = objects[0].pk
            text.take(r'\b(?:on|for|to|against)\b')
            continue
        if focus.record and focus.record[0] == target.key and text.find(IT):
            values[name] = focus.record[1]
            text.take(rf'\b(?:on|for|to)?\s*(?:this|that|it)\b(?:\s+(?:{"|".join(map(re.escape, target.names))}))?')
        elif focus.page and focus.page[1] and focus.page[0] == target.key and text.find(IT):
            values[name] = focus.page[1]
            text.take(rf'\b(?:on|for|to)?\s*(?:this|that|it)\b(?:\s+(?:{"|".join(map(re.escape, target.names))}))?')
    labels = sorted(((form, name) for name, f in fields.items() for form in field_forms(name, f)), key=lambda pair: -len(pair[0]))
    labels += [(form, name) for form, name in short_forms(fields).items()]
    any_label = '|'.join(whole(form) for form, _ in labels)
    until = rf'(?=\s*(?:[,|]|\band\s*(?:\||$)|\band\s+(?:the\s+)?(?:{any_label})|(?:{any_label})\s*(?:is|of|:|=)|\b(?:on|for|from|by|to|at|due|with|called|named)\s|$))'
    for form, name in labels:
        if name in values or name in already:
            continue
        f = fields[name]
        lead = rf'(?:\bwith\s+)?(?:\b(?:a|an|the)\s+)?{whole(form)}\s*(?:is|of|:|=|to|as)?\s*'
        shape = {'date': DATE, 'integer': AMOUNT, 'decimal': AMOUNT, 'currency': AMOUNT}.get(f['type'])
        if f['type'] == 'boolean':
            match = text.take(rf'\b(not\s+|non[\s-]?)?{whole(form)}')
            if match:
                values[name] = not match.group(1)
            continue
        if f['type'] == 'selection':
            shape = '|'.join(whole(str(c['label'])) for c in sorted(f.get('choices', []), key=lambda c: -len(str(c['label']))))
        match = text.find(rf'{lead}({shape})') if shape else text.find(rf'{lead}("[^"]+"|[^,|"]+?){until}')
        if match:
            said = match.group(1) if not shape or f['type'] == 'selection' else re.search(shape, match.group(0)[len(form):], re.IGNORECASE).group(0)
            values[name] = value_of(lexicon, thing, name, said)
            text.cross_out(*match.span())

    match = text.take(r'\b(?:called|named)\s+("[^"]+"|[^,|"]+?)(?=\s*(?:[,|]|\s(?:in|with|for|from)\s|$))')
    display = _name_field(thing)
    if match and display and display not in values:
        values[display] = match.group(1).strip('" ')
    match = text.find(rf'\b(?:for|from|to|by|with)?\s*(?:{AMOUNT})')
    money = money_field(thing)
    if match and money in free('currency', 'decimal') and match.group(1):
        values[money] = language.plain(language.number(match.group(1), match.group(2)))
        text.cross_out(*match.span())
    for name in free('selection'):
        for choice in sorted(fields[name].get('choices', []), key=lambda c: -len(str(c['label']))):
            if text.take(rf'(?:\b(?:by|as|in|for|at|a|an)\s+)*{whole(str(choice["label"]))}'):
                values[name] = choice['value']
                break
    for kind, pattern in (('email', r'[^\s|,]+@[^\s|,]+\.[a-z]+'), ('url', r'(?:https?://|www\.)[^\s|,]+'), ('phone', r'\+?\d[\d\s-]{8,}\d')):
        names = free(kind)
        match = text.take(pattern) if names else None
        if match:
            values[names[0]] = match.group(0).strip()
    dates = free('date')
    match = text.take(rf'\b(?:(due|on|dated|for|by)\s+)?({DATE})') if dates else None
    if match:
        due = [n for n in dates if fields[n]['label'].lower().startswith('due')]
        name = due[0] if match.group(1) and match.group(1).lower() in ('due', 'by') and due else next((n for n in dates if fields[n].get('required')), dates[0])
        values[name] = value_of(lexicon, thing, name, match.group(2))
    for name in free('many_to_one'):
        if is_person(thing.model._meta.get_field(name).related_model):
            match = text.find(r'\b(?:assigned to|assign to|with|to)\s+([^|,]+)')
        else:
            match = text.find(r"\b(?:for|from|of|to)\s+([^|,]+)")
        if not match or linkable(thing, name) is None:
            continue
        try:
            pk, size = _linked(lexicon, thing, name, match.group(1).strip())
        except Stop:
            continue
        words = re.match(r'\s*(?:\S+\s*){%d}' % size, text.left[match.start(1):])
        values[name] = pk
        text.cross_out(match.start(), match.start(1) + words.end())
    # "in Quetta": a listed text that already holds that value somewhere.
    for name in _listed_texts(thing):
        match = text.find(r'\bin\s+([A-Za-z][\w .-]*)')
        if match and name in free('text') and thing.records().filter(**{f'{name}__iexact': match.group(1).strip()}).exists():
            values[name] = match.group(1).strip()
            text.cross_out(*match.span())
    left = _unused(text)
    if display and display not in values and len(left) == 1:
        values[display] = left[0]
        text.take_phrase(left[0])
    elif len(left) == 1:
        # One link still unnamed and one name left over: "new job Makran".
        for name in free('many_to_one'):
            if fields[name].get('required'):
                values[name] = _linked(lexicon, thing, name, left[0])[0]
                text.take_phrase(left[0])
                break
    return values


def _name_field(thing):
    """The free text a record is called by, when a person gives it (a contact's name, not a job's number)."""
    declared = thing.schema.get('display_field')
    for name in (declared, 'name', 'display_name'):
        if name in thing.writable(creating=True) and thing.fields[name]['type'] == 'text':
            return name
    return None


def missing(lexicon, operations):
    """The first required value a "create" still needs: (operation index, thing, field name), or None."""
    for index, operation in enumerate(operations):
        if operation['do'] != 'create':
            continue
        thing = lexicon.thing(operation['thing'])
        for name, f in thing.writable(creating=True).items():
            if f.get('required') and f.get('default') is None and operation['values'].get(name) in (None, ''):
                return index, thing, name
    return None


def question(lexicon, thing, name):
    """How to ask for one value, with answers to click when they are few."""
    f = thing.fields[name]
    label = f['label'][:1].lower() + f['label'][1:] if not f['label'][1:2].isupper() else f['label']
    asks = {'many_to_one': f'Which {label}?', 'selection': f'Which {label}?', 'date': f'What {label}? A date like 12 March or “tomorrow” works.',
            'currency': f'What {label}? “50k” and “1.5 lakh” both work.'}
    choices = []
    if f['type'] == 'selection':
        choices = [{'label': str(c['label']), 'say': str(c['label'])} for c in f.get('choices', [])]
    elif f['type'] == 'many_to_one':
        rows = linkable(thing, name)
        target = lexicon.thing(thing.model._meta.get_field(name).related_model._meta.label_lower)
        if rows is not None and target is not None:
            archive = target.schema.get('archive_field')
            rows = rows.filter(**{archive: True}) if archive else rows
            choices = [{'label': display_label(o), 'say': target.handle(o)} for o in rows.order_by('-updated_at' if hasattr(target.model, 'updated_at') else '-pk')[:6]]
    return asks.get(f['type'], f'What is the {label}?'), choices


# ------------------------------------------------------- assign, mark, move, set


def _assign(lexicon, part, focus):
    match = re.match(rf'{ASSIGN}\s+(.+)\s+to\s+(.+)$', part, re.IGNORECASE)
    if not match:
        return None
    left, right = match.group(1), match.group(2)
    owned = {}
    for thing in lexicon.things:
        name = next((n for n, f in thing.writable(creating=False).items() if f.get('people')), None)
        if name:
            owned[thing.key] = name
    things = [t for t in lexicon.things if t.key in owned]
    if not things:
        if any(f.get('people') for t in lexicon.things for f in t.fields.values()):
            raise Stop('You don’t have permission to assign work.')
        return None
    # "assign Rashid to JOB-7" says it the other way round.
    trial = language.Text(right)
    if any(t.by_number(trial)[0] for t in things) or re.fullmatch(IT, right.strip(), re.IGNORECASE):
        left, right = right, left
    found = targets(lexicon, left, things, focus, lambda handle: f'assign {handle} to {right}')
    if len({t.thing.key for t in found}) > 1:
        raise Stop('Assign one kind of record at a time.')
    thing = found[0].thing
    name = owned[thing.key]
    value = _value_or_ask(lexicon, thing, name, right, part)
    return _each(found, lambda t: {'do': 'change', 'values': {name: value}})


def _value_or_ask(lexicon, thing, name, said, part):
    """`value_of`, whose question back repeats the whole command with the clearer name in it."""
    try:
        return value_of(lexicon, thing, name, said)
    except Ask as ask:
        for choice in ask.choices:
            if 'replace' in choice:
                choice['say'] = re.sub(re.escape(choice.pop('replace')), lambda _: choice['say'], part, count=1, flags=re.IGNORECASE)
        raise


def _mark(lexicon, part, focus):
    """ "mark JOB-7 as duty paid", "mark Bolan as a vendor", "mark it released"."""
    match = re.match(r'(?:mark|flag)\s+(.+)$', part, re.IGNORECASE)
    if not match:
        return None
    text = language.Text(match.group(1))
    ends = []  # (form, thing, what it means)
    for thing in lexicon.things:
        ends += [(form, thing, ('step', names)) for form, names in thing.steps.items()]
        ends += [(s['label'].lower(), thing, ('state', s['value'])) for s in thing.states() if thing.steps]
        for name, f in thing.writable(creating=False).items():
            if f['type'] == 'boolean':
                ends += [(form, thing, ('value', {name: True})) for form in field_forms(name, f)]
            elif f['type'] == 'selection':
                ends += [(str(c['label']).lower(), thing, ('value', {name: c['value']})) for c in f.get('choices', [])]
    fits = [(form, thing, what) for form, thing, what in ends if text.find(rf'(?:\bas\s+)?(?:\b(?:an?|not)\s+)?{whole(form)}$')]
    if not fits:
        record, stage, _ = lexicon.example()
        like = f', like “mark {record} as {stage.lower()}”' if record else ''
        raise Stop(f'I couldn’t tell what to mark it as. Name one of its steps{like}.' if match else '')
    longest = max(len(form) for form, *_ in fits)
    fits = [fit for fit in fits if len(fit[0]) == longest]
    form = fits[0][0]
    end = text.find(rf'(?:\bas\s+)?(?:\b(an?|not)\s+)?{whole(form)}$')
    negative = (end.group(1) or '').lower() == 'not'
    rest = text.original[: end.start()].strip()
    things = list(dict.fromkeys(thing for _, thing, _ in fits))
    found = targets(lexicon, rest, things, focus, lambda handle: f'mark {handle} as {form}')
    meaning = {}
    for _, thing, what in fits:
        meaning.setdefault(thing.key, what)
    operations = []
    for target in found:
        kind, value = meaning[target.thing.key]
        if kind == 'value':
            if negative:
                value = {n: False for n, v in value.items() if v is True}
                if not value:
                    raise Stop('Say what it should be instead.')
            operations += _each([target], lambda t: {'do': 'change', 'values': value})
        elif negative:
            raise Stop('A step can’t be taken back that way. Open the record to see what its workflow allows.')
        elif kind == 'step':
            operations += _each([target], lambda t: {'do': 'transition', 'steps': value})
        else:
            operations += _walk(target, value)
    if len(operations) > 1 and len({o['id'] for o in operations}) > 1:
        operations = [{**o, 'optional': True} for o in operations]
    return operations


def _walk(target, state):
    """The steps that take one record from where it is to a state, by the shortest way this person may go."""
    thing = target.thing
    if len(target.ids) > 1:
        raise Stop('I move one record through several steps at a time. Name a single step for a whole set.')
    pk = target.ids[0]
    if isinstance(pk, str):
        now = thing.model._meta.get_field(thing.workflow['field']).default
    else:
        now = workflow.state_of(thing.records().get(pk=pk))
    label = next(s['label'] for s in thing.states() if s['value'] == state)
    if now == state:
        raise Stop(f'It is already at {label}.')
    granted = workflow.granted(thing.user, thing.model)
    paths, seen = [(now, [])], {now}
    while paths:
        at, steps = paths.pop(0)
        if at == state:
            return [{'do': 'transition', 'thing': thing.key, 'id': pk, 'steps': names, 'optional': False} for names in steps]
        onward = {}
        for name in granted:
            spec = thing.workflow['transitions'][name]
            if at in spec['from'] and spec['to'] not in seen:
                onward.setdefault(spec['to'], []).append(name)
        for to, names in onward.items():
            seen.add(to)
            paths.append((to, [*steps, names]))
    raise Stop(f'There is no way for you to take it from {workflow.state_label(thing.model, now)} to {label}.')


def _move(lexicon, part, focus):
    match = re.match(rf'{MOVE}\s+(.+)$', part, re.IGNORECASE)
    following = re.match(r'(?:next step|(?:do|take) the next step)\s*(?:on|for|with)?\s*(.*)$', part, re.IGNORECASE)
    if not match and not following:
        return None
    flowing = [t for t in lexicon.things if t.steps]
    if not flowing:
        raise Stop('You don’t have permission to move anything through its steps.')
    rest = (following or match).group(1) or 'it'
    onward = following or re.search(r'\s+(?:to the next (?:step|stage)|forwards?|along|on|ahead)$', rest, re.IGNORECASE)
    to = None if following else re.search(r'\s+(?:in)?to\s+(.+)$', rest, re.IGNORECASE)
    if to and not (onward and onward.re.pattern.startswith(r'\s+')):
        said = to.group(1).strip().lower()
        rest = rest[: to.start()]
        fits = [(t, s['value']) for t in flowing for s in t.states() if s['label'].lower() == said or str(s['value']).replace('_', ' ') == said]
        if not fits:
            raise Stop(f'“{to.group(1)}” isn’t a stage I know.')
        found = targets(lexicon, rest, [t for t, _ in fits], focus, lambda handle: f'move {handle} to {said}')
        return _walk(found[0], next(v for t, v in fits if t is found[0].thing))
    if onward and not following:
        rest = rest[: onward.start()]
    elif not following and not re.match(r'(?:advance|progress)', part, re.IGNORECASE):
        record, stage, _ = lexicon.example()
        raise Stop(f'Move it where? Name the stage{f", like “move {record} to {stage}”" if record else ""}.')
    found = targets(lexicon, rest, flowing, focus, lambda handle: f'advance {handle}')
    operations = []
    for target in found:
        for pk in target.ids:
            if isinstance(pk, str):
                raise Stop('Say which step to take next.')
            obj = target.thing.records().get(pk=pk)
            steps = next_steps(target.thing, obj)
            if not steps:
                raise Stop(f'{target.thing.handle(obj)} has no next step for you right now.')
            if len(steps) > 1:
                raise Ask(f'{target.thing.handle(obj)} can go more than one way.', [{'label': label, 'say': f'{label} {target.thing.handle(obj)}'} for label, _ in steps])
            operations.append({'do': 'transition', 'thing': target.thing.key, 'id': pk, 'steps': steps[0][1], 'optional': False})
    return operations


def next_steps(thing, obj):
    """The steps forward this person may take on a record now: [(label, names)], exits such as Cancel left out."""
    if not thing.workflow:
        return []
    path = thing.schema['workflow']['path']
    steps = {}
    for name in workflow.available(thing.user, obj, checks=True):
        spec = thing.workflow['transitions'][name]
        if spec['to'] in path:
            label = next(t['label'] for t in thing.schema['workflow']['transitions'] if t['name'] == name)
            steps.setdefault(label, []).append(name)
    return list(steps.items())


def _change(lexicon, part, focus):
    clear = re.match(r'(?:clear|empty|blank)\s+(.+)$', part, re.IGNORECASE)
    if clear:
        operations = _clear(lexicon, clear.group(1), focus)
        if operations is None:
            raise Stop('I couldn’t tell which field to clear, or on what.')
        return operations
    rename = re.match(r'rename\s+(.+?)\s+(?:to|as)\s+(.+)$', part, re.IGNORECASE)
    if rename:
        things = [t for t in lexicon.things if _name_field(t) and _name_field(t) in t.writable(creating=False)]
        found = targets(lexicon, rename.group(1), things, focus, lambda handle: f'rename {handle} to {rename.group(2)}')
        return _each(found, lambda t: {'do': 'change', 'values': {_name_field(t): rename.group(2).strip('" ')}})
    match = re.match(rf'{CHANGE}\s+(.+)$', part, re.IGNORECASE)
    if not match:
        return None
    # A record named by number may stand anywhere: "set the fee to 1.5 lakh on JOB-7".
    text = language.Text(match.group(1))
    split = re.search(r"\s+(?:to|=|as|be)\s+", text.original)
    if not split:
        record, _, name = lexicon.example()
        raise Stop(f'Say what to change it to{f", like “set the {name.lower()} on {record} to …”" if name else ""}.')
    left, value_said = text.original[: split.start()], text.original[split.end():]
    tail = language.Text(value_said)
    numbered = [(t, o) for t in lexicon.things for objs in [t.by_number(tail)[0]] for o in objs]
    if numbered:
        value_said = re.sub(r'\s*\b(?:on|for|of|in)\s*\|+.*$|\|+', '', tail.left).strip()
        left = f'{left} {numbered[0][0].handle(numbered[0][1])}'
    else:
        spot = re.search(r'\s+(?:on|for)\s+(it|this(?:\s+\w+)?|that(?:\s+\w+)?|them|all .+)$', value_said, re.IGNORECASE)
        if spot:
            left, value_said = f'{left} {spot.group(1)}', value_said[: spot.start()]
    options = []
    left_text = language.Text(left)
    # "the fee on job 7": the record named decides which kind's field is meant.
    owner = next((t for t in lexicon.things for trial in [language.Text(left)] if t.by_number(trial)[0]), None)
    for thing in [owner] if owner else lexicon.things:
        trial = language.Text(left_text.left)
        writable = thing.writable(creating=False)
        name = _fields_named(thing, trial, lambda f: f in thing.fields.values())
        if name:
            options.append((thing, name, trial, name in writable))
    if not options:
        raise Stop(f'I couldn’t find that field on a {owner.singular}.' if owner else 'I couldn’t tell which field to change.')
    problem = None
    for thing, name, trial, may in sorted(options, key=lambda o: not o[3]):
        rest = re.sub(r"'s\b|\b(?:on|of|for|in)\b(?=\s*(?:\||$))", ' ', trial.left).replace('|', ' ')
        rest = re.sub(r"^\s*(?:the\s+)?(?:on|of|for|in)\b", ' ', re.sub(r"'s(?=\s|$)", '', rest)).strip()
        try:
            found = targets(lexicon, rest or 'it', [thing], focus, lambda handle: f'set {thing.fields[name]["label"].lower()} on {handle} to {value_said}')
        except Stop as stop:
            problem = problem or stop
            continue
        if not may:
            if name == (thing.workflow or {}).get('field'):
                state = next((s['value'] for s in thing.states() if s['label'].lower() == value_said.lower()), None)
                if state:
                    return _walk(found[0], state)
            raise Stop(f'{thing.fields[name]["label"]} on a {thing.singular} isn’t something you can change.')
        values = {}
        joined = re.split(r'\s+and\s+(?:the\s+)?([\w ]+?)\s+(?:to|=|as)\s+', value_said)
        for said_name, said_value in [(None, joined[0]), *zip(joined[1::2], joined[2::2])]:
            field_name = name if said_name is None else _exact_field(thing, said_name)
            if field_name not in thing.writable(creating=False):
                raise Stop(f'“{said_name}” isn’t a field you can change on a {thing.singular}.')
            values[field_name] = _value_or_ask(lexicon, thing, field_name, said_value, part)
        return _each(found, lambda t: {'do': 'change', 'values': values})
    raise problem


