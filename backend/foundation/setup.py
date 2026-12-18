"""
Setting a company up: its name and the pack it runs, chosen once.

GET  /api/workspace/  what this company is, and whether it still needs setting up
POST /api/workspace/  {name, pack}: choose, once (Owner, Manager or a superuser)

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
        'packs': [
            {key: value for key, value in {'key': key, **spec}.items() if key not in ('journey', 'home')}
            for key, spec in PACKS.items()
        ],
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
        unknown = set(request.data) - {'name', 'pack'}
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
        if errors:
            return Response(errors, status=400)

        with transaction.atomic():
            # Lock-free "only once": the primary key is the singleton, so a second
            # insert racing this one fails on the key instead of making a second company.
            if Workspace.objects.select_for_update().filter(pk=Workspace.SINGLETON).exists():
                return Response({'detail': 'This company is already set up.'}, status=status.HTTP_409_CONFLICT)
            row = Workspace.objects.create(name=name, pack=pack, chosen_by=request.user)
            record_change(
                actor=request.user,
                ip_address=client_ip(request),
                obj=row,
                action=AuditEntry.ACTION_CREATE,
                before=None,
                after={'name': name, 'pack': pack},
                summary=f'Set up as {PACKS[pack]["label"]}',
            )
            forget()
            transaction.on_commit(forget)
            from .roles import seed_roles, top_roles

            seed_roles()
            top, _ = Group.objects.get_or_create(name=top_roles()[0])
            request.user.groups.add(top)
        return Response(describe(request.user), status=status.HTTP_201_CREATED)
