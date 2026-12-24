"""
What one person can talk about: every kind of record they may see, with the
words that name it, its fields, its choices and its steps, all from the
schema they receive. A new module's words are understood the day it is
declared; nothing here names one.

A model may add words people use for it that its label doesn't:

    class Schema:
        also_called = ['invoice', 'invoices']
"""
import difflib
import re
from functools import cached_property

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Q

from data.access import scoped_queryset
from foundation import computed, numbering, words, workflow
from foundation.packs import PACKS, running_pack
from foundation.permissions import can
from schema.engine import build_schema, display_label, is_exposed

from .language import STOP, whole


def display_lookup(model):
    """The stored column a record is called by, for finding one by name (a label like "JOB-7 · Makran" is computed)."""
    columns = {f.name for f in model._meta.concrete_fields}
    declared = getattr(getattr(model, 'Schema', None), 'display_field', None)
    return next((name for name in (declared, 'name', 'display_name', 'number') if name in columns), None)


class Thing:
    """One kind of record, as this user sees it."""

    def __init__(self, user, model):
        self.user = user
        self.model = model
        self.key = model._meta.label_lower
        self.app_label = model._meta.app_label
        self.model_name = model._meta.model_name
        self.singular = words.singular(model)
        self.plural = words.plural(model)
        self.nav = getattr(model.Schema, 'nav', True) is not False
        self.icon = getattr(model.Schema, 'icon', None)

    @cached_property
    def schema(self):
        return build_schema(self.model, self.user)

    @property
    def fields(self):
        return self.schema['fields']

    @property
    def ref(self):
        return {'app_label': self.app_label, 'model': self.model_name}

    @property
    def path(self):
        return f'/{self.app_label}/{self.model_name}'

    @cached_property
    def names(self):
        meta = self.model._meta
        names = {self.singular, self.plural, str(meta.verbose_name), str(meta.verbose_name_plural)}
        names |= set(getattr(self.model.Schema, 'also_called', ()) or ())
        if getattr(self.model.Schema, 'people', False):
            names |= {'team', 'people', 'staff'}
        return sorted({n.lower() for n in names}, key=len, reverse=True)

    def named_in(self, text):
        """Where the sentence names this kind of record: (start, length) of the earliest, longest name, or None."""
        found = [(m.start(), -len(n)) for n in self.names for m in [text.find(whole(n))] if m]
        return min(found) if found else None

    def records(self, action='view'):
        return scoped_queryset(self.user, self.model, action)

    def current(self):
        """The records a list shows: archived ones left out."""
        archive = self.schema.get('archive_field')
        return self.records().filter(**{archive: True}) if archive else self.records()

    def noun(self, count):
        return self.singular if count == 1 else self.plural

    @cached_property
    def workflow(self):
        return workflow.declaration(self.model)

    @cached_property
    def steps(self):
        """
        The ways of saying each step this user may take: {"gate out": ["gate_out"], "approve": ["approve",
        "approve_first"]}. Two steps that share a verb share an entry; the record decides which applies.
        """
        return self._step_forms(workflow.granted(self.user, self.model)) if self.workflow else {}

    @cached_property
    def refused_steps(self):
        """The same for steps this user may not take, so asking for one is refused by name, not misread."""
        if not self.workflow:
            return {}
        granted = set(workflow.granted(self.user, self.model))
        forms = self._step_forms([n for n in self.workflow['transitions'] if n not in granted])
        return {form: names for form, names in forms.items() if form not in self.steps}

    def _step_forms(self, transitions):
        forms = {}
        noun = {n for n in self.names}
        for name in transitions:
            spec = self.workflow['transitions'][name]
            label = words.reword(self.model, spec['label']).lower()
            said = {label, str(spec['label']).lower(), name.replace('_', ' ')}
            if spec.get('waiting_verb'):
                phrase = re.sub(r'\s+(?:on|for|as [a-z ]+ on)\s+\{this\}|\s*\{this\}\s*', ' ', spec['waiting_verb']).strip().lower()
                said |= {phrase, re.sub(r'\bthe ', '', phrase)}
            for form in list(said):
                for n in noun:
                    if form.endswith(f' {n}'):
                        said.add(form[: -len(n) - 1])
            for form in said:
                if form:
                    forms.setdefault(form, [])
                    if name not in forms[form]:
                        forms[form].append(name)
        return forms

    def states(self):
        return self.schema['workflow']['states'] if self.schema.get('workflow') else []

    def writable(self, creating):
        flag = 'read_only_on_create' if creating else 'read_only'
        return {
            name: field for name, field in self.fields.items()
            if not field.get(flag) and 'computed' not in field
            and field['type'] not in ('one_to_many', 'many_to_many', 'binary', 'datetime')
        }

    def by_name(self, phrase, queryset=None, limit=6):
        """Records called by (or containing) a phrase: an exact name wins outright."""
        lookup = display_lookup(self.model)
        phrase = phrase.strip(" .,'\"")
        if not lookup or len(phrase) < 2:
            return []
        rows = self.current() if queryset is None else queryset
        exact = list(rows.filter(**{f'{lookup}__iexact': phrase})[:2])
        if len(exact) == 1:
            return exact
        starts = list(rows.filter(**{f'{lookup}__istartswith': phrase})[:2])
        if len(starts) == 1:
            return starts
        condition = Q()
        for word in phrase.split():
            condition &= Q(**{f'{lookup}__icontains': word})
        return list(rows.filter(condition)[:limit])

    def handle(self, obj):
        """What to call one record in a sentence so that it is found again: its number, else its name."""
        declared = numbering.declaration(self.model)
        return str(getattr(obj, declared['field'] if declared else display_lookup(self.model) or 'pk') or display_label(obj))

    def by_number(self, text):
        """Every record the sentence names by its document number: "JOB-2026-0007", "job 7", "JOB-7". Crossed out."""
        declared = numbering.declaration(self.model)
        if not declared or declared['field'] not in self.fields:
            return [], []
        # The company's own prefix, and the one its older records may still carry.
        prefixes, field = {words.prefix(self.model, declared['prefix']), declared['prefix']}, declared['field']
        prefix = f'(?:{"|".join(re.escape(p) for p in prefixes)})'
        found, missing = [], []
        nouns = '|'.join(re.escape(n) for n in self.names)
        patterns = (rf'\b{prefix}-(\d{{4}})-(\d+)\b', rf'\b{prefix}[\s#-]*()(\d{{1,6}})\b', rf'\b(?:{nouns})\s*(?:no\.?|number|#)?\s*()#?(\d{{1,6}})\b(?!\s*(?:days?|k\b|lakh|%))')
        for pattern in patterns:
            while match := text.take(pattern):
                year, digits = match.group(1), match.group(2).zfill(declared.get('digits', 5))
                wanted = {f'{field}__iexact': f'{match.group(0).split("-")[0]}-{year}-{digits}'} if year else {f'{field}__endswith': f'-{digits}'}
                obj = self.records().filter(**wanted).order_by(f'-{field}').first()
                (found if obj else missing).append(obj or match.group(0).strip())
        return found, missing


def field_forms(name, field):
    """The ways of saying a field: its label, without a leading "Is" or a bracket, and its own name."""
    label = re.sub(r'\s*\(.*?\)', '', field['label']).lower().strip()
    forms = {label, name.replace('_', ' ')}
    if field['type'] == 'boolean':
        forms |= {re.sub(r'^is ', '', form) for form in forms}
    if field['type'] == 'many_to_one' and field.get('people') or field.get('person'):
        forms |= {label.split()[-1]}
    return sorted((f for f in forms if len(f) > 1), key=len, reverse=True)


def short_forms(fields):
    """{last word of a label: field name} for the words only one field ends in ("fee" for Service fee)."""
    owners = {}
    for name, field in fields.items():
        for form in field_forms(name, field):
            if ' ' in form:
                owners.setdefault(form.split()[-1], set()).add(name)
    whole_labels = {form for name, field in fields.items() for form in field_forms(name, field)}
    return {word: next(iter(names)) for word, names in owners.items()
            if len(names) == 1 and word not in whole_labels and len(word) > 2 and word not in STOP | {'date', 'days', 'day', 'week', 'month', 'year', 'today', 'open'}}


def plural(word):
    return f'{word[:-1]}ies' if word.endswith('y') else f'{word}s'


class Lexicon:
    """Everything one user can name, built once per request."""

    def __init__(self, user):
        self.user = user
        self.things = [
            Thing(user, model) for model in apps.get_models()
            if getattr(model, 'Schema', None) and is_exposed(model) and can(user, model, 'view')
        ]
        self.today = computed.today()
        # The pack's own work comes first when a word could mean two things.
        home = (PACKS.get(running_pack()) or {}).get('home', '').lower()
        self.things.sort(key=lambda t: (t.key != home, not t.nav, t.app_label in ('core', 'catalog')))

    def thing(self, key):
        return next((t for t in self.things if t.key == key), None)

    def implied(self, text):
        """
        The kind of record a sentence is about without saying so: "customers without a phone" (a yes/no field),
        "anything overdue" (a choice). Only when one kind fits; otherwise None, and the caller asks.
        """
        fits = self.implied_all(text)
        return fits[0] if len(fits) == 1 else None

    def implied_all(self, text):
        fits = []
        for thing in self.things:
            if not thing.nav:
                continue
            forms = []
            for name, field in thing.fields.items():
                if field['type'] == 'boolean':
                    forms += field_forms(name, field)
                elif field['type'] == 'selection':
                    forms += [str(c['label']).lower() for c in field.get('choices', [])]
            if any(text.has(form) or text.has(plural(form)) for form in forms):
                fits.append(thing)
        return fits

    def example(self):
        """A record of this company's own, one of its stages and a field to change, to show how something is said."""
        for thing in self.things:
            obj = thing.current().order_by('-pk').first() if thing.workflow and thing.nav else None
            if obj is not None:
                path = [s['label'] for s in thing.states()]
                field = next((f['label'] for f in thing.writable(creating=False).values() if f['type'] in ('text', 'currency', 'date')), None)
                return thing.handle(obj), path[min(1, len(path) - 1)], field
        return None, None, None

    def of(self, obj):
        return self.thing(type(obj)._meta.label_lower)

    def named(self, text, things=None):
        """The kind of record a sentence names first (the longest name, if two start there), or None."""
        found = [(at, index, t) for index, t in enumerate(things or self.things) for at in [t.named_in(text)] if at]
        return min(found)[2] if found else None

    def records_by_name(self, phrase, things=None):
        """Records of any kind called by a phrase, best kind first."""
        found = []
        for thing in things or [t for t in self.things if t.nav]:
            found += [(thing, obj) for obj in thing.by_name(phrase)]
            if len(found) > 8:
                break
        exact = [pair for pair in found if display_label(pair[1]).lower() == phrase.lower().strip()]
        return exact if len(exact) == 1 else found

    @cached_property
    def vocabulary(self):
        """Every single word Command knows, for putting a typing slip right."""
        known = set()
        for thing in self.things:
            phrases = [*thing.names, *thing.steps, *thing.refused_steps]
            for name, field in thing.fields.items():
                phrases += field_forms(name, field)
                phrases += [str(c['label']) for c in field.get('choices', [])]
            for phrase in phrases:
                known |= {w for w in re.findall(r'[a-z]+', phrase.lower()) if len(w) > 3}
        return known

    def corrected(self, sentence):
        """
        The sentence with typing slips in Clicker's own words put right, and what was changed. Names are left
        alone: a word with a capital, or one after "for", "from" or "called", may be somebody's.
        """
        changed = []
        sentence = re.sub(r'\bover due\b', 'overdue', sentence)

        def fix(match):
            word = match.group(0)
            before = sentence[: match.start()].rstrip().rsplit(' ', 1)[-1].lower()
            if len(word) < 4 or word != word.lower() or word in self.vocabulary or word in STOP | KNOWN_VERBS:
                return word
            if before in ('for', 'from', 'called', 'named', 'to'):
                return word
            close = difflib.get_close_matches(word, self.vocabulary | KNOWN_VERBS, n=1, cutoff=0.86)
            if not close or close[0].rstrip('s') == word.rstrip('s'):
                return word
            changed.append((word, close[0]))
            return close[0]

        return re.sub(r"[A-Za-z']+", fix, sentence), changed


KNOWN_VERBS = {
    'create', 'record', 'change', 'update', 'assign', 'archive', 'restore', 'deactivate', 'reactivate', 'month', 'today', 'yesterday',
    'tomorrow', 'average', 'biggest', 'largest', 'smallest', 'highest', 'lowest', 'newest', 'latest', 'oldest', 'without', 'missing',
    'between', 'older', 'first', 'created', 'changed', 'edited', 'touched', 'assigned', 'approved', 'posted', 'under', 'above', 'below', 'since', 'before', 'after', 'happened', 'attention', 'history', 'called', 'named',
}


def is_person(model):
    return model is get_user_model() or bool(getattr(getattr(model, 'Schema', None), 'people', False))
