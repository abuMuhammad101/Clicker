"""
Turns a Django model into the JSON shape the renderer consumes.

Base field type, required-ness, choices, and FK targets are read straight off
the Django field — a module author never repeats that information. The
handful of things Django has no way to express (phone vs. plain text,
conditional visibility, list-view defaults, an FK's candidate domain) come
from an optional `Schema` inner class on the model. That class is the only
per-module hook this engine has; if a screen needs something the `Schema`
class can't say, that's a gap in this file, not a reason to special-case a
model in the frontend.
"""
from foundation import words
import datetime
import decimal
import re

from django.apps import apps

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import validators as djv
from django.core.exceptions import FieldDoesNotExist
from django.db import models as djm

from foundation import computed as computed_fields
from foundation import menu, numbering, workflow
from foundation.permissions import CREATE_ONLY, WRITE, can, field_access, roles_that_can_change


def json_safe(value):
    """
    A schema or record value as JSON can carry it exactly. Decimals become
    strings, never floats: money must survive the trip to the browser to the
    last paisa, and the frontend formats from the string.
    """
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


def _bounds(field):
    """The tightest min and max a field's validators allow (e.g. a PositiveIntegerField's 0)."""
    low = high = None
    for validator in field.validators:
        if isinstance(validator, djv.MinValueValidator):
            limit = validator.limit_value() if callable(validator.limit_value) else validator.limit_value
            low = limit if low is None else max(low, limit)
        elif isinstance(validator, djv.MaxValueValidator):
            limit = validator.limit_value() if callable(validator.limit_value) else validator.limit_value
            high = limit if high is None else min(high, limit)
    return low, high


def _base_type_for_field(field):
    if isinstance(field, djm.EmailField):
        return 'email'
    if isinstance(field, djm.URLField):
        return 'url'
    if isinstance(field, djm.ManyToManyField):
        return 'many_to_many'
    if isinstance(field, djm.ForeignKey):
        return 'many_to_one'
    if isinstance(field, djm.DateTimeField):
        return 'datetime'
    if isinstance(field, djm.DateField):
        return 'date'
    if isinstance(field, djm.BooleanField):
        return 'boolean'
    if isinstance(field, djm.DecimalField):
        return 'decimal'
    if isinstance(field, djm.IntegerField):
        return 'integer'
    if isinstance(field, (djm.FileField, djm.BinaryField)):
        return 'binary'
    if isinstance(field, djm.TextField):
        return 'longtext'
    if field.choices:
        return 'selection'
    return 'text'


def _is_state_field(model, name):
    from foundation import workflow

    decl = workflow.declaration(model)
    return bool(decl) and decl['field'] == name


def _field_schema(field, overrides):
    name = field.name
    base_type = overrides['field_types'].get(name, _base_type_for_field(field))

    # Sentence case, not title case: "Job title", not "Job Title" — matches
    # the density-focused UI references in CLAUDE.md (Linear, Attio) and
    # means an explicit verbose_name like "tax ID" survives as "Tax ID"
    # instead of Python's str.title() mangling it into "Tax Id".
    verbose_name = field.verbose_name
    label = verbose_name[:1].upper() + verbose_name[1:] if verbose_name else name

    # A checkbox has no "empty" state — it's always true or false — so
    # required-ness isn't meaningful for booleans even when blank=False.
    required = base_type != 'boolean' and not getattr(field, 'blank', True) and name != 'id'

    entry = {
        'type': base_type,
        'label': label,
        'required': required,
        # The primary key is identity, not input; a datetime is display-only
        # for now (audit and system times), never typed by a person.
        'read_only': name == 'id' or base_type == 'datetime',
        'visible_when': overrides['visible_when'].get(name),
    }

    max_length = getattr(field, 'max_length', None)
    if max_length:
        entry['max_length'] = max_length

    if base_type in ('decimal', 'currency'):
        # Precision and scale come from the field, not a frontend guess —
        # a decimal component has no correct default for either.
        entry['max_digits'] = field.max_digits
        entry['decimal_places'] = field.decimal_places
    if base_type == 'currency':
        # One organisation currency for now (multi-currency is parked).
        entry['currency'] = settings.CLICKER_CURRENCY['code']

    if base_type in ('integer', 'decimal', 'currency', 'date'):
        low, high = _bounds(field)
        if low is not None:
            entry['min_value'] = json_safe(low)
        if high is not None:
            entry['max_value'] = json_safe(high)

    help_text = getattr(field, 'help_text', '')
    if help_text:
        entry['help_text'] = words.reword(field.model, help_text)

    if field.has_default():
        entry['default'] = json_safe(field.get_default())

    if field.choices:
        model = field.model
        entry['choices'] = [
            # A workflow's states read in the company's own words ('Received', not 'Booked').
            {
                'value': value,
                'label': words.state_name(model, value, label)
                if _is_state_field(model, field.name)
                else words.choice_label(model, field.name, value, label),
            }
            for value, label in field.choices
        ]
        provider = overrides.get('field_choices', {}).get(name)
        if provider:
            # The model narrows its own choices at run time (the roles that exist in this journey).
            entry['choices'] = [dict(choice) for choice in provider()]

    if name in overrides.get('empty_groups', ()):
        entry['show_empty'] = True

    if base_type in ('many_to_one', 'many_to_many'):
        related_meta = field.related_model._meta
        entry['target'] = {'app_label': related_meta.app_label, 'model': related_meta.model_name}
        if field.related_model is get_user_model():
            entry['person'] = True
        elif getattr(getattr(field.related_model, 'Schema', None), 'people', False):
            # A link to a model whose records are people (a case's owner): shown with their initials,
            # and still a link, because unlike an account a team member has a page.
            entry['people'] = True
        domain = overrides['domains'].get(name)
        if domain:
            entry['domain'] = domain

    return entry


def display_label(obj):
    """
    The human label for one record: its model's `Schema.display_field` if
    declared, else `str()`. The one definition of "what a record is called",
    shared by the search endpoint, the record endpoint's FK labels, and the
    record envelope's own title.
    """
    if isinstance(obj, get_user_model()):
        # A person is named, never shown by their login.
        return obj.get_full_name() or obj.get_username()
    display_field = getattr(getattr(type(obj), 'Schema', None), 'display_field', None)
    return str(getattr(obj, display_field)) if display_field else str(obj)


def get_exposed_model(app_label, model_name):
    """
    Resolves a URL's app_label/model_name to a model, but only if that model
    opted in by declaring a `Schema` inner class. Without this gate the
    generic endpoints would serve any installed model — auth.User included,
    password hashes and all. Raises LookupError for anything not exposed.
    """
    from django.apps import apps

    model = apps.get_model(app_label, model_name)
    if not is_exposed(model):
        raise LookupError(f'{app_label}.{model_name} does not declare a Schema')
    return model


def is_exposed(model):
    """
    A model is part of Clicker's UI and API exactly when it declares a Schema, and
    (when a pack is running) it isn't another pack's: the water
    board's models don't exist in the clearing agency's deployment.
    """
    if not hasattr(model, 'Schema'):
        return False
    if words.is_off(model):
        return False  # a part this company switched off
    return model._meta.app_label not in _other_journeys_apps()


def _other_journeys_apps():
    from django.conf import settings

    from foundation.packs import running_journeys

    running = running_journeys()
    if not running:
        return set()
    every = {app for journey in settings.CLICKER_JOURNEYS.values() for app in journey['apps']}
    return every - {app for key in running for app in settings.CLICKER_JOURNEYS[key]['apps']}


def _sentence_case(text):
    text = str(text)
    return text[:1].upper() + text[1:]


_ICON_NAME = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')


def _part_here(label):
    """True when the model `label` ("app.model") runs in this company at all."""
    try:
        return is_exposed(apps.get_model(label))
    except LookupError:
        return False


def _icon_name(model):
    """`Schema.icon`, if declared and shaped like a lucide icon name (kebab-case)."""
    icon = words.icon(model, getattr(getattr(model, 'Schema', None), 'icon', None))
    return icon if isinstance(icon, str) and _ICON_NAME.match(icon) else None


def build_registry(user):
    """
    What exists: every installed app with at least one exposed model, and
    those models. Derived entirely from Django's app registry — the same
    opt-in rule (a `Schema` class) that exposes a model to the API exposes
    it to navigation. Installing a module makes it appear; there is no
    second, hand-maintained list of what the nav contains.

    Each model carries an optional `icon` (a lucide icon name) from its Schema.

    Apps keep INSTALLED_APPS order. Models within an app are alphabetical
    by label: predictable, and needs no extra metadata. (If a module ever
    needs a deliberate order, that's a `Schema` attribute, added then.)

    Only models `user` may view are listed: navigation is not a way to learn
    that a module exists.
    """
    from django.apps import apps

    registry = []
    for app_config in apps.get_app_configs():
        models = [
            {
                'model': model._meta.model_name,
                'label': _sentence_case(words.plural(model)),
                'label_singular': _sentence_case(words.singular(model)),
                'route': f'/{app_config.label}/{model._meta.model_name}',
                # Optional: a lucide icon name from the model's Schema. Absent
                # means the frontend uses its generic icon — icon design is
                # deferred without blocking a module from appearing.
                'icon': _icon_name(model),
                # False for a model that is reached through the records that point at it
                # (a bill's lines, a payment's allocations), not from the sidebar.
                'nav': bool(getattr(getattr(model, 'Schema', None), 'nav', True)),
                # Whether this user may add one: the command bar offers "New <thing>" only then.
                'can_create': can(user, model, 'add'),
            }
            for model in app_config.get_models()
            if is_exposed(model) and can(user, model, 'view')
        ]
        if not models:
            continue
        models.sort(key=lambda entry: entry['label'].lower())
        registry.append({
            'app_label': app_config.label,
            'label': _sentence_case(words.app_name(app_config)),
            'models': models,
        })
    return registry


def menu_places():
    """Where each exposed model sits in the menu (see foundation.menu)."""
    return {
        (model._meta.app_label, model._meta.model_name): menu.place(model)
        for model in apps.get_models()
        if is_exposed(model)
    }


ARCHIVE_VERB_KEYS = ('archive', 'restore', 'archived', 'restored', 'consequence', 'notice')


def _archive_verbs(schema_cls):
    """
    What archiving is *called* for this model, declared (`Schema.archive_verbs`), never decided in
    the renderer: {archive: 'Deactivate', restore: 'Reactivate', archived: 'Deactivated', restored:
    'Reactivated', consequence: the sentence under the confirmation, notice: the banner on an
    archived record}. Any key left out keeps the generic wording (the renderer's default), so null
    means the model says nothing and the whole set is the generic one.
    """
    declared = getattr(schema_cls, 'archive_verbs', None)
    if not declared:
        return None
    unknown = set(declared) - set(ARCHIVE_VERB_KEYS)
    if unknown:
        raise ValueError(f'{schema_cls.__qualname__}.archive_verbs has unknown keys: {sorted(unknown)}')
    return {key: declared[key] for key in ARCHIVE_VERB_KEYS if key in declared}


def _build_groups(schema_cls, field_names):
    """
    Form layout, as data. Two distinct "no explicit group" signals, not one:

    - The model declares no `groups` at all (e.g. Country) → one group with
      `label: None`. The renderer shows the fields with no section heading.
      This is the correct, unremarkable default for a model too small to
      need sections.
    - The model declares `groups` but misses some fields (a module author's
      oversight, not a design choice) → those fields are appended as a
      trailing group literally labelled "Ungrouped", so a missing field is
      visible in the rendered form instead of silently absent from it.
    """
    declared = getattr(schema_cls, 'groups', None)

    if not declared:
        return [{'label': None, 'fields': list(field_names)}]

    groups = []
    seen = set()
    valid_names = set(field_names)

    for group in declared:
        label = group['label']
        group_fields = group['fields']
        unknown = [f for f in group_fields if f not in valid_names]
        if unknown:
            raise ValueError(
                f'Schema.groups for group "{label}" references field(s) '
                f'{unknown} that do not exist on this model.'
            )
        groups.append({'label': label, 'fields': list(group_fields), 'requires': list(group.get('requires', ()))})
        seen.update(group_fields)

    leftover = [name for name in field_names if name not in seen]
    if leftover:
        groups.append({'label': 'Ungrouped', 'fields': leftover})

    return groups


def schema_field_names(model):
    """
    The fields a schema can expose for `model`, before any user is considered:
    concrete fields and forward relations, minus server-owned ones. Reverse
    relations (auto_created, not concrete) aren't exposed yet — no current
    module declares a one_to_many field to show one.
    """
    # Server-owned, but the point of the record: its workflow state and its
    # document number are read by everyone who can see it, written by no one.
    shown = {decl['field'] for decl in (workflow.declaration(model), numbering.declaration(model)) if decl}
    # Schema.read_only_fields: server-owned values a reader should see (a bill's
    # paid amount, who requested a reduction): shown, never writable.
    shown |= set(getattr(getattr(model, 'Schema', None), 'read_only_fields', ()) or ())
    names = []
    for field in model._meta.get_fields():
        if field.auto_created and not field.concrete:
            continue
        # Other server-owned fields (the audit fields, a transition's actor)
        # are not part of what a user reads or writes through a form.
        # `editable=False` is Django's own marker for them.
        if not field.editable and not field.primary_key and field.name not in shown:
            continue
        names.append(field.name)
    return names


def _may_read_required(user, label):
    """
    A computed field's `requires` entry: "app.model" (the user may view that model),
    or "app.model.field" (they may also read that field, on every row of it: a total
    over rows a record rule hides from them would leak what the rule hides).
    """
    from foundation import rules

    parts = label.split('.')
    model = apps.get_model('.'.join(parts[:2]))
    # Another pack's model isn't here at all, whoever is asking (a superuser included).
    if not is_exposed(model) or not can(user, model, 'view'):
        return False
    if len(parts) == 3:
        if parts[2] not in field_access(user, model, [parts[2]]):
            return False
        if rules.is_narrowed(user, model):
            return False
    return True


def readable_computed(model, readable, user=None):
    """
    Computed field names whose every dependency is in `readable`, and (when it
    reads other models' rows) whose `requires` models `user` may all view.
    """
    names = []
    for name, spec in computed_fields.declarations(model).items():
        if not all(dependency in readable for dependency in computed_fields.dependencies(spec)):
            continue
        required = spec.get('requires', ())
        if required and (user is None or not all(_may_read_required(user, label) for label in required)):
            continue
        names.append(name)
    return names


def related_lists(model, user):
    """
    The reverse relations a model's Schema asks to show under its form,
    narrowed to what this user may see:

        related_lists = [
            {'relation': 'children', 'label': 'People',
             'columns': ['name', 'job_title', 'email']},
        ]

    `relation` is the reverse accessor (the ForeignKey's related_name).
    A list appears only if the user can view the target model and read the
    linking field on it; `can_add` only if they may create a target record and
    set that field. The frontend renders each with the ordinary list renderer,
    filtered to this record. `lead: True` marks the list a new record is waiting
    for (a bill's items): it stays in view while empty, with its Add button plain to see.
    """
    schema_cls = getattr(model, 'Schema', None)
    entries = []
    for declared in getattr(schema_cls, 'related_lists', []) or []:
        try:
            relation = model._meta.get_field(declared['relation'])
        except FieldDoesNotExist:
            continue  # the module that adds this relation isn't installed
        target = relation.related_model
        link = relation.field.name
        if not is_exposed(target) or not can(user, target, 'view'):
            continue
        target_access = field_access(user, target, schema_field_names(target))
        if link not in target_access:
            continue
        target_meta = target._meta
        # A calculated column (a bill's balance) is as readable here as in the target's own list.
        shown = set(target_access) | set(readable_computed(target, set(target_access), user))
        entries.append({
            'name': declared['relation'],
            'label': words.reword(target, declared.get('label')) or _sentence_case(words.plural(target)),
            'target': {'app_label': target_meta.app_label, 'model': target_meta.model_name},
            'field': link,
            'columns': [c for c in declared.get('columns', []) if c in shown],
            'can_add': can(user, target, 'add') and target_access[link] == WRITE,
            'lead': bool(declared.get('lead')),
        })
    return entries


def document_for(model, user, fields):
    """
    `Schema.document` (see data.document) when `user` may read every part of
    it: the facts and totals among `fields` (their own), the addressee's model,
    and every line column. None otherwise: a document with a part missing would
    be a wrong one, so it isn't offered.
    """
    declared = getattr(getattr(model, 'Schema', None), 'document', None)
    if not declared:
        return None
    needed = [*declared['facts'], *(total['field'] for total in declared['totals'])]
    needed += [declared['to']] if declared.get('to') else []
    if any(name not in fields for name in needed):
        return None
    if declared.get('to') and not can(user, model._meta.get_field(declared['to']).related_model, 'view'):
        return None
    if not declared.get('lines'):
        return declared
    lines = next((entry for entry in related_lists(model, user) if entry['name'] == declared['lines']), None)
    if lines is None:
        return None
    target = model._meta.get_field(declared['lines']).related_model
    access = set(field_access(user, target, schema_field_names(target)))
    readable = access | set(readable_computed(target, access, user))
    return declared if readable.issuperset(declared['line_columns']) else None


def _computed_entry(model, spec):
    entry = {
        'type': spec['type'],
        'label': spec['label'],
        'required': False,
        'read_only': True,
        'read_only_on_create': True,
        'visible_when': None,
        'computed': {
            'from': computed_fields.dependencies(spec),
            'description': words.reword(model, computed_fields.describe(model, spec)),
        },
    }
    if spec['type'] in ('currency', 'decimal'):
        entry['decimal_places'] = (
            settings.CLICKER_CURRENCY['decimal_places'] if spec['type'] == 'currency' else spec.get('decimal_places', 2)
        )
    if spec['type'] == 'currency':
        entry['currency'] = settings.CLICKER_CURRENCY['code']
    if spec['type'] == 'selection':
        entry['choices'] = [{'value': value, 'label': label} for value, label in spec['choices']]
        if spec.get('tones'):
            entry['tones'] = dict(spec['tones'])
    if spec.get('buckets'):
        # Ranges a list can be grouped into ("0–30 days", "31–60 days"…),
        # each {label, min?, max?}, inclusive.
        entry['buckets'] = [dict(bucket) for bucket in spec['buckets']]
    return entry


def all_fields(model):
    """
    Every field a schema could show for `model`, typed, with no user in mind.
    For checking a model's own declarations at startup (a view's filters, a
    summary's field), never for answering a request.
    """
    schema_cls = getattr(model, 'Schema', None)
    overrides = {
        'field_types': getattr(schema_cls, 'field_types', {}),
        'visible_when': getattr(schema_cls, 'visible_when', {}),
        'domains': getattr(schema_cls, 'domains', {}),
        'empty_groups': getattr(schema_cls, 'empty_groups', ()),
        'field_choices': _choice_providers(schema_cls),
    }
    fields = {name: _field_schema(model._meta.get_field(name), overrides) for name in schema_field_names(model)}
    for name, entry in fields.items():
        entry['label'] = words.field_label(model, name, entry['label'])
    for name, spec in computed_fields.declarations(model).items():
        fields[name] = _computed_entry(model, spec)
    return fields


def unused_columns(model, names):
    """Those of `Schema.columns_when_used` that no record has a value for yet."""
    declared = getattr(getattr(model, 'Schema', None), 'columns_when_used', ())
    return {
        name for name in declared
        if name in names and not model._default_manager.filter(**{f'{name}__isnull': False}).exists()
    }


def _list_tools(model, fields):
    """
    What a list can do with this user's fields: which they can group by, and
    the model's summaries (labels only; the values come from the aggregate
    endpoint). Saved views, module and personal, come from /api/views/.
    """
    from data import query

    summaries = []
    for index, spec in enumerate(query.declared_summaries(model)):
        if spec.get('field') is not None and spec['field'] not in fields:
            continue
        if query._filter_problems(spec.get('filter', []), fields, ''):
            continue
        summaries.append({'key': str(index), 'label': words.reword(model, spec['label']), 'aggregate': spec['aggregate'], 'icon': spec.get('icon'), 'tone': spec.get('tone', 'accent')})
    return {
        'groupable': [name for name, entry in fields.items() if query.groupable(entry)],
        'summaries': summaries,
    }


def _bulk_actions(model, user, fields):
    """
    `Schema.bulk_actions`: "set this field on the selected rows", e.g.

        bulk_actions = [{'key': 'assign_owner', 'label': 'Assign owner', 'field': 'owner'}]

    Offered only to someone who may write that field on records they can see:
    the same answer a PATCH of it gets (a field a user may not change is simply
    not an action they have). The picker is the field's own (target, domain).
    """
    from data.access import writable_fields

    declared = getattr(getattr(model, 'Schema', None), 'bulk_actions', None) or []
    if not declared:
        return []
    writable = writable_fields(user, model, 'change')
    return [
        {'key': spec['key'], 'label': words.reword(model, spec['label']), 'field': spec['field']}
        for spec in declared
        if spec['field'] in writable and spec['field'] in fields
    ]


def _choice_providers(schema_cls):
    """`Schema.field_choices = {'role': 'journey_roles'}`: name → a static method on the model returning choices."""
    declared = getattr(schema_cls, 'field_choices', {}) or {}
    if not declared:
        return {}
    model = next(m for m in apps.get_models() if getattr(m, 'Schema', None) is schema_cls)
    return {name: getattr(model, method) for name, method in declared.items()}


def _related_lists_after(schema_cls, groups):
    after = getattr(schema_cls, 'related_lists_after', None)
    return after if after in [group['label'] for group in groups] else None


def _record_summary_labels(model, fields):
    """The record's own figures this user can read (labels only; values come on the record)."""
    from data import query

    labels = []
    for index, spec in enumerate(query.declared_record_summaries(model)):
        if spec.get('field') is not None and spec['field'] not in fields:
            continue
        if query._filter_problems(spec.get('filter', []), fields, ''):
            continue
        field_type = 'integer' if spec['aggregate'] == 'count' else fields[spec['field']]['type']
        label = {'key': str(index), 'label': words.reword(model, spec['label']), 'type': field_type}
        # The figure is this field, unfiltered: a record that leads with it need not list it again.
        if spec.get('field') is not None and not spec.get('filter'):
            label['field'] = spec['field']
        labels.append(label)
    return labels


def _write_once_note(model, field_name):
    """What a write-once field tells the person, before and after they set it."""
    roles = roles_that_can_change(model, field_name)
    if not roles:
        return 'Set when the record is created. It can’t be changed afterwards.'
    article = 'an' if roles[0][:1].lower() in 'aeiou' else 'a'
    return f'Set when the record is created. Ask {article} {" or ".join(roles)} to change it.'


SCHEMA_MODES = ('create', 'edit')


def build_schema(model, user, mode=None):
    """
    The schema `user` receives for `model`, or None if they can't see it.

    This is the permission check, not a picture of it: the API enforces the
    same `field_access` answer this function filters by. Hidden fields are
    absent everywhere (fields, groups, list columns, sort, search, default
    filters); fields the user may read but not write come back `read_only`
    (for editing an existing record) and `read_only_on_create` (for a new
    one); `actions` says which writes the user may attempt at all.

    A write-once field (writable on create only) is writable in the create
    flags and read-only in the edit ones, and carries `write_once.note`, the
    rule in words, so the form can say it before and after.

    `mode` narrows the answer to one form: `create` or `edit` makes
    `read_only` mean that mode's answer. Without it both flags are sent, which
    is what a form that may be either uses.
    """
    if mode is not None and mode not in SCHEMA_MODES:
        raise ValueError(f'Unknown schema mode {mode!r}')
    if not can(user, model, 'view'):
        return None

    meta = model._meta
    schema_cls = getattr(model, 'Schema', None)
    overrides = {
        'field_types': getattr(schema_cls, 'field_types', {}),
        'visible_when': getattr(schema_cls, 'visible_when', {}),
        'domains': getattr(schema_cls, 'domains', {}),
        'empty_groups': getattr(schema_cls, 'empty_groups', ()),
        'field_choices': _choice_providers(schema_cls),
    }

    all_names = schema_field_names(model)
    access = field_access(user, model, all_names)
    computed_specs = computed_fields.declarations(model)
    may_update = can(user, model, 'change')
    may_create = can(user, model, 'add')

    fields = {}
    for name in all_names:
        if name not in access:
            continue
        entry = _field_schema(meta.get_field(name), overrides)
        entry['label'] = words.field_label(model, name, entry['label'])
        writable = access[name] == WRITE
        create_only = access[name] == CREATE_ONLY
        entry['read_only_on_create'] = entry['read_only'] or not ((writable or create_only) and may_create)
        entry['read_only'] = entry['read_only'] or not (writable and may_update)
        if create_only and may_create:
            entry['write_once'] = {'note': _write_once_note(model, name)}
        if mode == 'create':
            entry['read_only'] = entry['read_only_on_create']
        fields[name] = entry

    # Computed fields: read-only for everyone, and visible only to someone
    # who can read everything they're calculated from.
    for name in readable_computed(model, set(access), user):
        fields[name] = _computed_entry(model, computed_specs[name])

    # A document number is empty until the record is saved; the form says so
    # rather than showing a blank that looks like something to fill in.
    numbered = numbering.declaration(model)
    if numbered and numbered['field'] in fields:
        fields[numbered['field']]['assigned'] = 'Assigned when saved'

    # Archiving: a boolean field where False means archived. Archived records
    # leave lists and pickers until asked for; archiving is an edit of that
    # one field, so it's allowed exactly when the user may write it.
    archive_field = getattr(schema_cls, 'archive_field', None)
    may_archive = bool(archive_field) and archive_field in fields and not fields[archive_field]['read_only'] and may_update

    # An auto-created primary key is the record's identity, not something a
    # user fills in — the form shows it in its header, not as a field. It
    # stays in `fields` (a list column may still want it); it just never
    # lands in a form group by default. A model can still place it in a
    # group explicitly if it ever has a reason to.
    auto_pk = meta.pk.name if isinstance(meta.pk, (djm.AutoField, djm.BigAutoField)) else None
    form_field_names = [name for name in all_names if name != auto_pk] + [
        name for name, spec in computed_specs.items() if spec.get('form', True)
    ]

    # Groups are laid out from every field (so "Ungrouped" still catches an
    # author's oversight), then narrowed to what this user may see.
    groups = []
    for group in _build_groups(schema_cls, form_field_names):
        if not all(_part_here(label) for label in group.get('requires', ())):
            # A group about a part this company doesn't run (the consignment, when
            # nothing is shipped) isn't here, and nor are its optional fields.
            for name in group['fields']:
                if name in fields and not fields[name].get('required'):
                    del fields[name]
            continue
        visible = [name for name in group['fields'] if name in fields]
        if visible:
            groups.append({'label': group['label'], 'fields': visible})

    document = document_for(model, user, fields)

    # A column the model holds back until some record has a value: still a field, and the
    # person can turn its column on, but not in the list (or grouped by) until then.
    unused = unused_columns(model, fields)

    return {
        'model': meta.model_name,
        'app_label': meta.app_label,
        'verbose_name': words.singular(model),
        'verbose_name_plural': words.plural(model),
        'display_field': getattr(schema_cls, 'display_field', None),
        'groups': [{**group, 'label': words.reword(model, group['label'])} for group in groups],
        'list': {
            'columns': [c for c in getattr(schema_cls, 'list_display', all_names) if c in fields and c not in unused],
            'sort': [s for s in getattr(schema_cls, 'list_sort', []) if s['field'] in fields],
            'default_filters': {
                k: v for k, v in getattr(schema_cls, 'list_filter_defaults', {}).items() if k in fields
            },
            'search_fields': [f for f in getattr(schema_cls, 'search_fields', []) if f in fields],
            **_list_tools(model, fields),
            'bulk_actions': _bulk_actions(model, user, fields),
        },
        'fields': fields,
        # What it was made from and led to (see data.chain): the form asks for it.
        'has_chain': bool(getattr(schema_cls, 'links', None)),
        'related_lists': related_lists(model, user),
        # Where the related lists sit among the groups: after the group with this label
        # (the statement of a customer leads with its bills, not its phone numbers).
        'related_lists_after': words.reword(model, _related_lists_after(schema_cls, groups)),
        # Computed chips shown beside the state in the record's header (the countdown on a job).
        'header_fields': [name for name in getattr(schema_cls, 'header_fields', []) or [] if name in fields],
        # Up to four figures under the title, scoped to the record (values ride on the record).
        'record_summaries': _record_summary_labels(model, fields),
        # States and the transitions this user holds a grant for (none others).
        'workflow': workflow.schema_for(user, model),
        # What this record prints as ("Invoice"), or None (see data.document).
        'document': {'title': document['title']} if document else None,
        'archive_field': archive_field if archive_field in fields else None,
        'archive_verbs': _archive_verbs(schema_cls) if archive_field in fields else None,
        # Each record is a person (the team): a list leads each row with their initials.
        'people': bool(getattr(schema_cls, 'people', False)),
        'actions': {
            'view': True,
            'create': may_create,
            'update': may_update,
            'archive': may_archive,
            'delete': can(user, model, 'delete'),
        },
    }
