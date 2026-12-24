"""
Setting a company up: its name and the pack it runs, chosen once.

GET   /api/workspace/  what this company is, and whether it still needs setting up
POST  /api/workspace/  {name, pack, noun?, off?, states?}: choose, once (Owner, Manager or a superuser)
PATCH /api/workspace/  {noun?, off?, states?}: the company's own words, any time after

`noun` is one of the pack's names for one piece of work ("project"); `off` lists
the pack's optional parts to switch off; `states` renames the home model's
workflow states ({"booked": "Received"}). See foundation.words.

Choosing seeds the pack's roles in the same transaction and gives the person
who chose the pack's top role, so they land in the app they just picked. A
pack the environment fixes (CLICKER_JOURNEY on the demo machines) can't be
chosen or changed here.
"""
from django.apps import apps
from django.contrib.auth.models import Group
from django.db import transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import client_ip, record_change
from .models import AuditEntry, Workspace
from .packs import PACKS, fixed_by_server, forget, running_pack
from .permissions import can
from .roles import TOP_ROLES

NAME_MAX = 150


def may_set_up(user):
    return user.is_superuser or user.groups.filter(name__in=TOP_ROLES).exists()


def _home_route(user, pack_key):
    """The route of the model the pack opens on, if this person may see it."""
    from schema.engine import is_exposed

    label = (PACKS.get(pack_key) or {}).get('home')
    if not label:
        return None
    model = apps.get_model(label)
    if not is_exposed(model) or not can(user, model, 'view'):
        return None
    return f'/{model._meta.app_label}/{model._meta.model_name}'


STATE_LABEL_MAX = 40


def _home_model(pack_key):
    return apps.get_model(PACKS[pack_key]['home'])


def build_words(pack_key, data, current=None):
    """(words, errors) from {noun, off, states}, starting from `current`. Only the pack's own options."""
    spec = PACKS[pack_key]
    home = spec['home']
    words = {
        'apps': {home.split('.')[0]: spec['group']},
        'models': dict((current or {}).get('models') or {}),
        'states': dict((current or {}).get('states') or {}),
        'off': list((current or {}).get('off') or []),
        'fields': {home: dict((spec.get('neutral') or {}).get('fields') or {})},
        'look': {home: dict((current or {}).get('look', {}).get(home) or {})},
    }
    words['models'] = {key: names for key, names in words['models'].items() if key == home}
    if (spec.get('neutral') or {}).get('icon'):
        words['look'][home]['icon'] = spec['neutral']['icon']
    errors = {}
    if 'noun' in data:
        nouns = {singular: plural for singular, plural in spec['nouns']}
        noun = str(data.get('noun') or '').strip().lower()
        if noun not in nouns:
            errors['noun'] = [f'Choose one of: {", ".join(nouns)}.']
        else:
            words['models'][home] = {'singular': noun, 'plural': nouns[noun]}
            if noun in (spec.get('prefixes') or {}):
                words['look'][home]['prefix'] = spec['prefixes'][noun]
    if 'off' in data:
        off = data.get('off') or []
        if not isinstance(off, list) or any(item not in spec['optional'] for item in off):
            errors['off'] = ['Only this pack’s optional parts can be switched off.']
        else:
            words['off'] = sorted(set(off))
    if 'states' in data:
        from . import workflow

        states = data.get('states') or {}
        model = _home_model(pack_key)
        decl = workflow.declaration(model)
        values = {value for value, _ in model._meta.get_field(decl['field']).choices} if decl else set()
        if not isinstance(states, dict) or any(
            key not in values or not isinstance(label, str) or not label.strip() or len(label) > STATE_LABEL_MAX
            for key, label in states.items()
        ):
            errors['states'] = [f'Rename only this pack’s steps, each in {STATE_LABEL_MAX} characters or fewer.']
        else:
            words['states'][home] = {key: label.strip() for key, label in states.items()}
    neutral_roles = spec.get('neutral_roles') or {}
    if neutral_roles.get('when_off') in words['off']:
        words['roles'] = dict(neutral_roles['names'])
    neutral = spec.get('neutral_words') or {}
    if neutral.get('when_off') in words['off']:
        # The pack's neutral language underneath; the company's own renames on top.
        words['base_states'] = {home: dict(neutral.get('states', {}))}
        words['phrases'] = {key: dict(value) for key, value in neutral.get('phrases', {}).items()}
        words['choices'] = {key: dict(value) for key, value in neutral.get('choices', {}).items()}
        for key, names in neutral.get('models', {}).items():
            words['models'].setdefault(key, dict(names))
    else:
        for key in neutral.get('models', {}):
            words['models'].pop(key, None)
    return words, errors


def _pack_entry(key, spec):
    entry = {
        'key': key,
        'label': spec['label'],
        'promise': spec['promise'],
        'fits': spec['fits'],
        'icon': spec['icon'],
        'available': spec['available'],
        'nouns': [singular for singular, _ in spec.get('nouns', [])],
        'plurals': [plural for _, plural in spec.get('nouns', [])],
        'optional': [{'model': model, 'question': question} for model, question in spec.get('optional', {}).items()],
        'steps': [],
    }
    if spec['available']:
        from . import workflow

        model = _home_model(key)
        decl = workflow.declaration(model)
        if decl:
            entry['steps'] = [{'value': v, 'label': str(l)} for v, l in model._meta.get_field(decl['field']).choices]
        entry.update(_preview(key, spec))
    return entry


def _preview(key, spec):
    """
    What the setup page draws while a company answers: the pack's own lists (the
    sidebar its team will see) and its roles. Read from the same app registry
    and role table the running app uses, so the preview can't promise a list
    that isn't there. Names only: no records, nothing a person couldn't see.
    """
    from django.conf import settings

    journey = settings.CLICKER_JOURNEYS.get(spec['journey']) or {}
    parts = []
    for app in journey.get('apps', []):
        for model in sorted(apps.get_app_config(app).get_models(), key=lambda m: str(m._meta.verbose_name_plural)):
            if not hasattr(model, 'Schema'):
                continue
            label = model._meta.label_lower
            parts.append(
                {
                    'model': label,
                    'label': str(model._meta.verbose_name_plural)[:1].upper() + str(model._meta.verbose_name_plural)[1:],
                    'icon': getattr(model.Schema, 'icon', None),
                    'home': label == spec['home'],
                    'neutral_label': (((spec.get('neutral_words') or {}).get('models') or {}).get(label) or {})
                    .get('plural', '')
                    .capitalize()
                    or None,
                }
            )
    parts.sort(key=lambda part: not part['home'])  # the list the pack opens on comes first
    return {
        'parts': parts,
        'group': spec.get('group'),
        'roles': list(journey.get('roles', [])),
        'top_role': journey.get('top_role'),
        'neutral_roles': spec.get('neutral_roles'),
        'neutral_states': (spec.get('neutral_words') or {}).get('states'),
        'neutral_when_off': (spec.get('neutral_words') or {}).get('when_off'),
    }


def describe(user):
    row = Workspace.objects.filter(pk=Workspace.SINGLETON).first()
    pack = running_pack()
    return {
        'name': row.name if row else '',
        'pack': pack,
        'pack_label': PACKS[pack]['label'] if pack in PACKS else None,
        'home': _home_route(user, pack),
        'fixed': fixed_by_server(),
        'needs_setup': pack is None,
        'can_set_up': pack is None and not fixed_by_server() and may_set_up(user),
        'words': (row.words if row else {}) or {},
        'packs': [_pack_entry(key, spec) for key, spec in PACKS.items()],
    }


class WorkspaceView(APIView):
    def get(self, request):
        return Response(describe(request.user))

    def post(self, request):
        if fixed_by_server():
            return Response(
                {'detail': 'This server runs a fixed pack, set where Clicker is installed.'},
                status=status.HTTP_409_CONFLICT,
            )
        if not may_set_up(request.user):
            return Response(
                {'detail': 'Only an Owner or Manager can set the company up.'}, status=status.HTTP_403_FORBIDDEN
            )
        unknown = set(request.data) - {'name', 'pack', 'noun', 'off', 'states'}
        if unknown:
            return Response({key: ['This can’t be set here.'] for key in sorted(unknown)}, status=400)
        name = str(request.data.get('name') or '').strip()
        pack = request.data.get('pack')
        errors = {}
        if not name:
            errors['name'] = ['Give the company a name.']
        elif len(name) > NAME_MAX:
            errors['name'] = [f'Keep the name under {NAME_MAX} characters.']
        if pack not in PACKS:
            errors['pack'] = ['Choose one of the packs.']
        elif not PACKS[pack]['available']:
            errors['pack'] = ['This pack is not ready yet.']
        if not errors:
            words, word_errors = build_words(pack, request.data)
            errors.update(word_errors)
        if errors:
            return Response(errors, status=400)

        with transaction.atomic():
            # Lock-free "only once": the primary key is the singleton, so a second
            # insert racing this one fails on the key instead of making a second company.
            if Workspace.objects.select_for_update().filter(pk=Workspace.SINGLETON).exists():
                return Response({'detail': 'This company is already set up.'}, status=status.HTTP_409_CONFLICT)
            row = Workspace.objects.create(name=name, pack=pack, words=words, chosen_by=request.user)
            record_change(
                actor=request.user,
                ip_address=client_ip(request),
                obj=row,
                action=AuditEntry.ACTION_CREATE,
                before=None,
                after={'name': name, 'pack': pack, 'words': words},
                summary=f'Set up as {PACKS[pack]["label"]}',
            )
            forget()
            transaction.on_commit(forget)
            from .roles import seed_roles, top_roles

            seed_roles()
            top, _ = Group.objects.get_or_create(name=top_roles()[0])
            request.user.groups.add(top)
        return Response(describe(request.user), status=status.HTTP_201_CREATED)

    def patch(self, request):
        if fixed_by_server():
            return Response(
                {'detail': 'This server runs a fixed pack, set where Clicker is installed.'},
                status=status.HTTP_409_CONFLICT,
            )
        if not may_set_up(request.user):
            return Response(
                {'detail': 'Only an Owner or Manager can change the company’s words.'}, status=status.HTTP_403_FORBIDDEN
            )
        unknown = set(request.data) - {'noun', 'off', 'states'}
        if unknown:
            return Response({key: ['This can’t be changed here.'] for key in sorted(unknown)}, status=400)
        with transaction.atomic():
            row = Workspace.objects.select_for_update().filter(pk=Workspace.SINGLETON).first()
            if row is None:
                return Response({'detail': 'Set the company up first.'}, status=status.HTTP_409_CONFLICT)
            words, errors = build_words(row.pack, request.data, current=row.words)
            if errors:
                return Response(errors, status=400)
            before = {'words': row.words}
            row.words = words
            row.save(update_fields=['words'])
            record_change(
                actor=request.user,
                ip_address=client_ip(request),
                obj=row,
                action=AuditEntry.ACTION_UPDATE,
                before=before,
                after={'words': words},
                summary='Changed the company’s words',
            )
            forget()
            transaction.on_commit(forget)
            from .roles import seed_roles

            seed_roles()
        return Response(describe(request.user))
