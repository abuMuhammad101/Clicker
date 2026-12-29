"""
A sentence as a list query.

`read()` turns "open bills for Indus over 1 lakh, by month" into the same
query a person would build with the list's own filters: a kind of record,
filters in the list grammar (`data.query`), a grouping, an order, and what to
measure. Nothing is computed here, and nothing outside the grammar can be
asked for, so an answer is always a list its reader could have opened.

Every word it uses is crossed out (`language.Text`), so the caller knows
exactly what was not understood.
"""
import re
from dataclasses import dataclass
from dataclasses import field as fresh

from data import query
from data.views import _domain_filters
from foundation.permissions import can
from schema.engine import display_label

from . import language
from .language import AMOUNT, whole
from .lexicon import display_lookup, field_forms, is_person, plural, short_forms

MOST = r'biggest|largest|highest|top|most|greatest'
LEAST = r'smallest|lowest|least'
NEWEST = r'latest|newest|most recent|recent'
OLDEST = r'oldest|earliest'
LIST_WORDS = r'^(?:show|list|find|see|get|give|which|display|view)\b'


@dataclass
class Reading:
    thing: object
    filters: list = fresh(default_factory=list)
    said: list = fresh(default_factory=list)
    group_by: str | None = None
    ordering: str | None = None
    limit: int | None = None
    measure: str = 'list'  # list, count, sum or avg
    field: str | None = None  # what is summed or averaged
    period: tuple | None = None  # (field, op, words): the stretch of time asked about
    compare: bool = False
    leftover: list = fresh(default_factory=list)

    def add(self, name, op, sentence):
        """One filter; a second one on the same field and side replaces the first."""
        clash = {'gte': ('gte', 'between'), 'lte': ('lte', 'between')}.get(op.split(':')[0])
        kept = [
            (raw, words) for raw, words in zip(self.filters, self.said)
            if raw.split(':')[0] != name or (clash and raw.split(':')[1] not in clash)
        ]
        self.filters = [raw for raw, _ in kept] + [f'{name}:{op}']
        self.said = [words for _, words in kept] + [sentence]

    def rows(self):
        thing = self.thing
        parsed = query.parse_filters(self.filters, thing.fields)  # refuses any field this user can't read
        rows = query.apply_filters(thing.records(), parsed, thing.fields)
        archive = thing.schema.get('archive_field')
        if archive and archive not in {item.field for item in parsed}:
            rows = rows.filter(**{archive: True})
        return rows

    def ordered(self):
        from data.views import _ordering

        return self.rows().order_by(*_ordering(self.thing.model, self.thing.schema, self.ordering))

    def link(self):
        """The list that shows exactly these rows."""
        from urllib.parse import urlencode

        params = [('filter', raw) for raw in self.filters]
        if self.ordering:
            params.append(('sort', self.ordering))
        if self.group_by:
            params.append(('group', self.group_by))
        return self.thing.path + (f'?{urlencode(params)}' if params else '')

    def keep(self):
        """The part a conversation remembers, so "only the ones over 1 lakh" has something to narrow."""
        return {
            'thing': self.thing.key, 'filters': self.filters, 'said': self.said, 'measure': self.measure, 'field': self.field,
            'period': list(self.period) if self.period else None, 'ordering': self.ordering if self.limit else None, 'limit': self.limit,
        }


def recall(lexicon, kept):
    thing = lexicon.thing(kept['thing']) if kept else None
    if thing is None:
        return None
    return Reading(
        thing, filters=list(kept['filters']), said=list(kept['said']), measure=kept.get('measure') or 'list',
        field=kept.get('field'), period=tuple(kept['period']) if kept.get('period') else None,
        ordering=kept.get('ordering'), limit=kept.get('limit'),
    )


def money_field(thing):
    """The amount a kind of record is about: the first one its list shows, stored before calculated."""
    fields = thing.fields
    money = [n for n, f in fields.items() if f['type'] == 'currency'] or [n for n, f in fields.items() if f['type'] == 'decimal']
    columns = [n for n in thing.schema['list']['columns'] if n in money]
    stored = [n for n in [*columns, *money] if 'computed' not in fields[n]]
    return (stored or columns or money or [None])[0]


def date_field(thing, text=None):
    fields = thing.fields
    dates = [n for n, f in fields.items() if f['type'] == 'date']
    if text is not None:
        for name in dates:
            if any(text.take_phrase(form) for form in field_forms(name, fields[name])):
                return name
        for name in dates:  # "due next week", "issued in March", "paid last week"
            stem = fields[name]['label'].lower().split()[0]
            if len(stem) > 2 and stem not in ('date', 'last') and text.take(rf'\b{re.escape(stem)}(?:d|ed)?\b'):
                return name
    columns = [n for n in thing.schema['list']['columns'] if n in dates]
    stored = [n for n in [*columns, *dates] if 'computed' not in fields[n]]
    return (stored or columns or dates or [None])[0]


def _fields_named(thing, text, wanted):
    """The field a sentence names, among those `wanted` accepts, by its longest form. Crossed out."""
    forms = [(form, name) for name, f in thing.fields.items() if wanted(f) for form in field_forms(name, f)]
    forms += [(form, name) for form, name in short_forms(thing.fields).items() if wanted(thing.fields[name])]
    for form, name in sorted(forms, key=lambda pair: -len(pair[0])):
        if text.take_phrase(form):
            return name
    return None


def _take_group(thing, text, reading):
    groupable = {n: thing.fields[n] for n in thing.schema['list'].get('groupable', [])}
    state = (thing.schema.get('workflow') or {}).get('field')
    ways = []
    for name, f in groupable.items():
        ways += [(form, name) for form in field_forms(name, f)]
        if f['type'] == 'many_to_one':
            target = thing.model._meta.get_field(name).related_model
            ways.append((str(target._meta.verbose_name).lower(), name))
    ways += [(form, name) for form, name in short_forms(groupable).items()]
    if state in groupable:
        ways += [(form, state) for form in ('stage', 'status', 'state', 'step')]
    dates = [n for n, f in groupable.items() if f['type'] == 'date']
    if dates:
        ways += [('month', date_field(thing) if date_field(thing) in dates else dates[0])]
    for form, name in sorted(ways, key=lambda pair: -len(pair[0])):
        if text.take(rf'\b(?:by|per|for each|for every|(?:grouped|split(?: it| them)?|broken down|group(?: it| them)?|break (?:it|them) down) by)\s+(?:the\s+)?{whole(form)}'):
            reading.group_by = name
            return


def _take_order(thing, text, reading):
    match = text.take(rf'\b(?:the\s+)?({MOST}|{LEAST}|{NEWEST}|{OLDEST})(?:\s+(\d{{1,3}})|\s+(first))?\b')
    if not match:
        match = text.take(r'\b(?:the\s+)?(last|first)\s+(\d{1,3})\b(?!\s*(?:days?|weeks?|months?|years?))')
    if not match:
        return
    word, count = match.group(1).lower(), match.group(2)
    if re.fullmatch(f'{MOST}|{LEAST}', word):
        # "biggest by balance", "highest service fee": the amount it names, else the one the record is about.
        named = _fields_named(thing, text, lambda f: f['type'] in query.NUMBER_TYPES)
        by = named or money_field(thing)
        descending = bool(re.fullmatch(MOST, word))
    else:
        by = date_field(thing)
        descending = word not in ('first',) and not re.fullmatch(OLDEST, word)
    reading.ordering = f'{"-" if descending else ""}{by}' if by else ('-id' if descending and 'id' in thing.fields else None)
    in_full = match.re.groups > 2 and match.group(3)  # "biggest first" is an order, not a pick
    reading.limit = min(int(count), 50) if count and int(count) else (None if in_full or re.fullmatch(NEWEST, word) else 5 if word == 'top' else 1)


def _take_measure(thing, text, reading):
    money = lambda f: f['type'] in ('currency', 'decimal')  # noqa: E731
    if text.take(r'\b(?:how many|number of|count(?: of)?)\b'):
        reading.measure = 'count'
    elif text.take(r'\b(?:average|avg|mean|typical)\b'):
        reading.measure = 'avg'
        reading.field = _fields_named(thing, text, lambda f: f['type'] in query.NUMBER_TYPES) or money_field(thing)
    elif text.take(r'\b(?:how much|total|sum(?: of)?|worth|value(?: of)?)\b'):
        reading.measure = 'sum'
        reading.field = _fields_named(thing, text, money) or money_field(thing)
    if reading.measure in ('sum', 'avg') and reading.field is None:
        reading.measure = 'count'


def _take_amounts(thing, text, reading):
    over = rf'(?:over|above|more than|greater than|bigger than|at least|exceeding|from)\s+{AMOUNT}(?!\s*days?)'
    under = rf'(?:under|below|less than|smaller than|at most|up to|not more than)\s+{AMOUNT}(?!\s*days?)'
    between = rf'between\s+{AMOUNT}\s+and\s+{AMOUNT}(?!\s*days?)'
    if not any(text.find(rf'\b{p}') for p in (over, under, between)):
        return
    numeric = lambda f: f['type'] in query.NUMBER_TYPES  # noqa: E731
    name = _fields_named(thing, text, numeric) or (reading.field if reading.measure in ('sum', 'avg') else None) or money_field(thing)
    if not name:
        return
    label, kind = thing.fields[name]['label'], thing.fields[name]['type']

    def say(value):
        return language_money(value) if kind == 'currency' else language.plain(value)

    def ok(value):
        return kind != 'integer' or value == value.to_integral_value()

    match = text.take(rf'\b{between}')
    if match:
        low, high = language.number(match.group(1), match.group(2)), language.number(match.group(3), match.group(4))
        if low <= high and ok(low) and ok(high):
            reading.add(name, f'between:{language.plain(low)},{language.plain(high)}', f'{label} between {say(low)} and {say(high)}')
        return
    for op, pattern, words in (('gte', over, 'at least'), ('lte', under, 'at most')):
        match = text.take(rf'\b{pattern}')
        if match:
            value = language.number(match.group(1), match.group(2))
            if ok(value):
                reading.add(name, f'{op}:{language.plain(value)}', f'{label} {words} {say(value)}')


def language_money(value):
    from foundation.money import format_money

    said = format_money(value)
    return said[:-3] if said.endswith('.00') else said


def _take_period(thing, text, reading, today):
    trial = language.Text(text.left)
    if language.take_period(trial, today) is None:
        return
    name = date_field(thing, text)
    if not name:
        return
    op, words = language.take_period(text, today)
    label = thing.fields[name]['label']
    reading.add(name, op, f'{label}: {words}')
    reading.period = (name, op, words)


def _take_missing(thing, text, reading):
    """ "without a phone", "with no field agent", "missing tax ID", "unassigned"."""
    while True:
        forms = [(form, name) for name, f in thing.fields.items() if 'empty' in query.OPERATORS.get(f['type'], ()) for form in field_forms(name, f)]
        forms += [(form, name) for form, name in short_forms(thing.fields).items() if 'empty' in query.OPERATORS.get(thing.fields[name]['type'], ())]
        for form, name in sorted(forms, key=lambda pair: -len(pair[0])):
            if text.take(rf'\b(?:without|with no|missing|lacking|that have no|who have no|have no|has no|no)\s+(?:an?\s+|the\s+|any\s+)?{whole(form)}'):
                reading.add(name, 'empty', f'No {thing.fields[name]["label"][:1].lower()}{thing.fields[name]["label"][1:]}')
                break
        else:
            break
    people = [n for n, f in thing.fields.items() if f.get('people') and 'computed' not in f]
    if people and text.take(r'\bunassigned\b'):
        reading.add(people[0], 'empty', f'No {thing.fields[people[0]]["label"].lower()}')


def _take_choices(thing, text, reading):
    """Steps and other choices by the company's words for them: "Received", "overdue", "not approved"."""
    forms = []
    for name, f in thing.fields.items():
        if f['type'] == 'selection':
            forms += [(str(c['label']), name, str(c['value'])) for c in f.get('choices', [])]
    chosen = {}
    for form, name, value in sorted(forms, key=lambda entry: -len(entry[0])):
        negative = text.take(rf"\b(?:not|except|excluding|other than|aren't|isn't)\s+(?:yet\s+)?{whole(form)}|\bun{re.escape(form)}\b")
        if negative or text.take_phrase(form) or text.take_phrase(plural(form)):
            chosen.setdefault(name, ([], []))[1 if negative else 0].append(value)
    for name, (yes, no) in chosen.items():
        f = thing.fields[name]
        choices = [(str(c['value']), str(c['label'])) for c in f['choices']]
        values = [v for v, _ in choices if (v in yes if yes else True) and v not in no]
        if not values:
            continue
        reading.add(name, f'in:{",".join(values)}', (
            f'{f["label"]}: ' + (' or '.join(label for v, label in choices if v in values) if yes else 'not ' + ' or '.join(label for v, label in choices if v in no))
        ))
    # "Open": not in a finished state, when the record has a workflow and no step was named.
    flow = thing.schema.get('workflow')
    if flow and flow['field'] not in chosen and text.take(r'\b(?:open|unfinished|in progress|ongoing|active)\b'):
        finished = {s['value'] for s in flow['states'] if 'after' in s} | set(flow['path'][-1:])
        still = [s['value'] for s in flow['states'] if s['value'] not in finished]
        if still:
            reading.add(flow['field'], f'in:{",".join(still)}', 'Still open')


def _take_switches(thing, text, reading):
    """Yes/no fields named outright: "customers", "not billable", "archived"."""
    archive = thing.schema.get('archive_field')
    if archive and text.take(r'\b(?:archived|inactive|deactivated)\b'):
        reading.add(archive, 'is:false', 'Archived')
    for name, f in thing.fields.items():
        if f['type'] != 'boolean' or 'computed' in f:
            continue
        for form in field_forms(name, f):
            match = text.take(rf"\b(not\s+|non[\s-]?|un)?{re.escape(form)}s?\b")
            if match:
                yes = not match.group(1)
                reading.add(name, f'is:{"true" if yes else "false"}', f'{f["label"]}: {"yes" if yes else "no"}')
                break


def linkable(thing, name):
    """The records a picker on this kind may point at: what the person may see, within the field's own domain."""
    from data.access import scoped_queryset

    target = thing.model._meta.get_field(name).related_model
    if not getattr(target, 'Schema', None) or not can(thing.user, target, 'view') or not display_lookup(target):
        return None
    domain = _domain_filters(target, thing.fields[name].get('domain') or {})
    return scoped_queryset(thing.user, target, 'view').filter(**domain)


def _links(thing):
    return [n for n, f in thing.fields.items() if f['type'] == 'many_to_one' and 'computed' not in f and not f.get('person')]


def name_in(rows, model, phrase):
    """The longest run of words from the front of a phrase that names one of `rows`: (records, words used)."""
    lookup = display_lookup(model)
    words = phrase.split()
    for size in range(min(len(words), 8), 0, -1):
        said = ' '.join(words[:size]).strip(" .,'\"")
        if len(said) < 2 or (size == 1 and said.lower() in language.STOP):
            continue
        exact = list(rows.filter(**{f'{lookup}__iexact': said})[:2])
        found = exact if len(exact) == 1 else list(rows.filter(**{f'{lookup}__icontains': said})[:6])
        if found:
            return found, size
    return [], 0


def _take_links(lexicon, thing, text, reading):
    """A linked record by name: "for Makran", "assigned to Rashid", or just "the Makran jobs"."""
    used = {raw.split(':')[0] for raw in reading.filters}
    if text.find(r'\b(?:my|mine|assigned to me)\b'):
        for name in _links(thing):
            target = thing.model._meta.get_field(name).related_model
            if is_person(target) and hasattr(target, 'user') and name not in used:
                me = target._default_manager.filter(user=thing.user).values_list('pk', flat=True).first()
                if me:
                    text.take(r'\b(?:my|mine|assigned to me)\b')
                    reading.add(name, f'in:{me}', f'{thing.fields[name]["label"]}: you')
                    used.add(name)
                    break
    for name in _links(thing):  # "payments on JOB-2026-0007"
        target = lexicon.thing(thing.model._meta.get_field(name).related_model._meta.label_lower)
        if target is None or name in used:
            continue
        found, _ = target.by_number(text)
        if found:
            reading.add(name, f'in:{",".join(str(o.pk) for o in found)}', f'{thing.fields[name]["label"]}: ' + ', '.join(display_label(o) for o in found))
            used.add(name)
    prepositions = r'(?:for|from|of|by|with|to|at|belonging to|assigned to|under|handled by)'
    for pattern in (rf"\b{prepositions}\s+(?=[\w'])", r"(?<![\w'])(?=[\w'])"):
        at = 0
        while match := re.compile(pattern, re.IGNORECASE).search(text.left, at):
            at = max(match.end(), match.start() + 1)
            run = re.match(r"[^|,;:?!()\"]+", text.left[match.end():])
            words = run.group(0).split() if run else []
            if not words or (pattern.startswith('(?<!') and (words[0].lower() in language.STOP or len(words[0]) < 3)):
                continue
            best = None
            for name in _links(thing):
                rows = linkable(thing, name) if name not in used else None
                if rows is None:
                    continue
                found, size = name_in(rows, rows.model, run.group(0))
                if found and (best is None or size > best[2]):
                    best = (name, found, size, None)
            best = best or _through(lexicon, thing, run.group(0), used)
            if best:
                name, found, size, through = best
                consumed = re.match(rf'\s*(?:\S+\s*){{{size}}}', text.left[match.end():]).end()
                said = text.left[match.end(): match.end() + consumed].strip()
                text.cross_out(match.start(), match.end() + len(text.left[match.end(): match.end() + consumed].rstrip()))
                label = thing.fields[name]['label']
                if through:
                    reading.add(name, f'in:{",".join(str(o.pk) for o in found)}', f'{label}: {len(found)} for {through}')
                    used.add(name)
                    at = 0
                    continue
                everyone = f'any of {len(found)} called “{said}”' if len(found) > 1 else display_label(found[0])
                reading.add(name, f'in:{",".join(str(o.pk) for o in found)}', f'{label}: {everyone}')
                used.add(name)
                at = 0


def _through(lexicon, thing, phrase, used):
    """
    One link further: "payments out for Makran", where the payment points at a job and the job at Makran.
    Written as the jobs' ids, so it stays a filter the list itself can show.
    """
    for name in _links(thing):
        middle = lexicon.thing(thing.model._meta.get_field(name).related_model._meta.label_lower)
        if name in used or middle is None or middle is thing:
            continue
        for inner in _links(middle):
            rows = linkable(middle, inner)
            if rows is None or rows.model is middle.model:
                continue
            found, size = name_in(rows, rows.model, phrase)
            if len(found) != 1:
                continue
            between = list(middle.records().filter(**{inner: found[0]})[: MAX_THROUGH + 1])
            if between and len(between) <= MAX_THROUGH:
                return name, between, size, display_label(found[0])
    return None


MAX_THROUGH = 150


def _listed_texts(thing):
    fields = thing.fields
    return [n for n in thing.schema['list']['columns'] if fields[n]['type'] == 'text' and 'computed' not in fields[n]]


def _take_places(thing, text, reading):
    """ "in Lahore": a listed text by its exact value, before a name that merely contains it."""
    for match in re.finditer(r"\bin\s+([A-Za-z][\w' .-]{1,40})", text.left):
        words = match.group(1).split()
        for size in range(min(3, len(words)), 0, -1):
            said = ' '.join(words[:size]).strip(' .')
            name = next((n for n in _listed_texts(thing) if thing.records().filter(**{f'{n}__iexact': said}).exists()), None)
            if name:
                text.take(rf'\bin\s+{whole(said)}')
                reading.add(name, f'is:{said}', f'{thing.fields[name]["label"]}: {said}')
                return


def _take_values(thing, text, reading):
    """Anything still unused: a listed text by its value, or words in the fields the list searches."""
    fields = thing.fields
    texts = _listed_texts(thing)
    for run in text.leftover():
        for name in texts:
            if thing.records().filter(**{f'{name}__iexact': run}).exists():
                text.take(rf'\b(?:in|at|from|of)?\s*{whole(run)}')
                reading.add(name, f'is:{run}', f'{fields[name]["label"]}: {run}')
                break
    for run in text.leftover():
        for name in [n for n in thing.schema['list']['search_fields'] if n in fields and fields[n]['type'] in query.TEXT_TYPES]:
            words = run.split()
            tail = next((t for t in (' '.join(words[i:]) for i in range(len(words)))
                         if len(t) > 2 and t.lower() not in language.STOP and thing.records().filter(**{f'{name}__icontains': t}).exists()), None)
            if tail:
                text.take_phrase(tail)
                reading.add(name, f'contains:{tail}', f'{fields[name]["label"]} contains “{tail}”')
                break


def ranking(lexicon, sentence):
    """
    "top 3 customers by balance", "clients with the most disbursements": the records a kind links to, put in
    order by what it adds up to. A Reading grouped by that link, or None.
    """
    text = language.Text(sentence)
    match = text.take(rf'\b(?:the\s+)?(?:{MOST})(?:\s+(\d{{1,2}}))?\b')
    if not match:
        return None
    text.take(rf'\b(?:with|by|has|have|had)?\s*(?:the\s+)?(?:{MOST})\b')  # "clients with the most jobs"
    for thing in lexicon.things:
        if not thing.nav:
            continue
        for name in thing.schema['list'].get('groupable', []):
            f = thing.fields[name]
            if f['type'] != 'many_to_one':
                continue
            trial = language.Text(text.left)
            if not any(trial.take_phrase(plural(form)) or trial.take_phrase(form) for form in field_forms(name, f)):
                continue
            said_kind = [trial.take_phrase(n) for n in thing.names]
            numbers = set(query.money_fields(thing.fields))
            by = _fields_named(thing, trial, lambda x: any(x is thing.fields[n] for n in numbers))
            if not by and not any(said_kind):
                continue
            reading = Reading(thing, group_by=name, measure='sum' if by else 'count', field=by, limit=int(match.group(1) or 5))
            period = language.take_period(trial, lexicon.today)
            if period and date_field(thing):
                reading.add(date_field(thing), period[0], f'{thing.fields[date_field(thing)]["label"]}: {period[1]}')
            if not trial.leftover():
                return reading
    return None


def read(lexicon, sentence, *, thing=None, base=None):
    """
    The sentence as a list query about `thing` (the kind it names, if not given), narrowing `base` (the
    conversation's last list) when there is one. None when it names no kind of record.
    """
    text = sentence if isinstance(sentence, language.Text) else language.Text(sentence)
    named = thing or lexicon.named(text) or (base.thing if base else None) or lexicon.implied(text)
    if named is None:
        return None
    reading = base if base is not None and base.thing is named else Reading(named)
    reading.leftover = []
    listing = bool(re.match(LIST_WORDS, text.left, re.IGNORECASE))
    text.take(LIST_WORDS)
    if text.take(r'\b(?:compared?(?: (?:it|that|them))? (?:to|with)|versus|vs\.?|against)\s+(?:the\s+)?(?:last|previous|prior)\s+(?:month|week|year|period)(?: before)?\b') or text.take(r'\bcompare(?:d)?\b'):
        reading.compare = True
        text.take(r'\b(?:with|to|and)\s+(?:the\s+)?(?:last|previous|prior)\s+(?:month|week|year|period)\b')
    if listing:
        reading.measure = 'list'
    _take_group(named, text, reading)
    _take_order(named, text, reading)
    for name in named.names:
        while text.take_phrase(name):
            pass
    _take_missing(named, text, reading)
    _take_measure(named, text, reading)
    _take_choices(named, text, reading)
    _take_period(named, text, reading, lexicon.today)
    _take_amounts(named, text, reading)
    _take_switches(named, text, reading)
    _take_places(named, text, reading)
    _take_links(lexicon, named, text, reading)
    _take_values(named, text, reading)
    reading.leftover = text.leftover()
    return reading
