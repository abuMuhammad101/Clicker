"""
"Waiting for you": the records, across every module, where the next step is
this user's to take. Derived from the workflow declarations and grants, so a
new module's approvals appear here with no change:

    GET /api/waiting/
        {"groups": [{"app_label", "model", "label", "action", "count",
                     "records": [{"id", "display", "state"}]}]}

A group is one model and one step forward along its path ("Adjustments ·
Approve"); exits such as Cancel are never a to-do. A record counts when
it is in a state the step starts from, the user holds the step's grant, the
step applies to it, and the user is not the person the step bars (whoever
made a document can't approve it). Rows come from `scoped_queryset`, so
nothing here can show a record the user couldn't open.
"""
from django.apps import apps
from rest_framework.response import Response
from rest_framework.views import APIView

from data.access import scoped_queryset
from foundation import words, workflow
from foundation.permissions import can
from schema.engine import display_label, is_exposed

SHOWN = 5
# Records looked at per step to apply each one's own `when` rule.
EXAMINED = 200


def waiting_for(user):
    groups = []
    for model in apps.get_models():
        decl = workflow.declaration(model)
        if not decl or not is_exposed(model) or not can(user, model, 'view'):
            continue
        field = decl['field']
        queryset = scoped_queryset(user, model, 'view')
        archive = getattr(getattr(model, 'Schema', None), 'archive_field', None)
        if archive:
            queryset = queryset.filter(**{archive: True})
        path = list(decl.get('path') or [value for value, _ in model._meta.get_field(field).choices])
        for name in workflow.granted(user, model):
            spec = decl['transitions'][name]
            # Only a step forward along the path is "waiting": an exit (cancel, reject) is always
            # possible and never anyone's to-do.
            if spec['to'] not in path:
                continue
            rows = queryset.filter(**{f'{field}__in': list(spec['from'])})
            for barred in workflow.not_by_fields(spec):
                rows = rows.exclude(**{model._meta.get_field(barred).attname: user.pk})
            ordering = ['updated_at'] if hasattr(model, 'updated_at') else ['pk']
            matching = [obj for obj in rows.order_by(*ordering)[:EXAMINED] if workflow.applies(obj, spec)]
            if not matching:
                continue
            action = words.reword(model, spec['label'])
            same = next((g for g in groups if (g['app_label'], g['model'], g['action']) == (model._meta.app_label, model._meta.model_name, action)), None)
            if same:
                # Two steps with one name (Approve, by one approver or the first of two): one group.
                known = {r['id'] for r in same['records']}
                same['count'] += len(matching)
                same['records'] += [
                    {'id': obj.pk, 'display': display_label(obj), 'state': workflow.state_label(model, workflow.state_of(obj))}
                    for obj in matching if obj.pk not in known
                ][: max(0, SHOWN - len(same['records']))]
                continue
            groups.append({
                'app_label': model._meta.app_label,
                'model': model._meta.model_name,
                'label': words.plural(model)[:1].upper() + words.plural(model)[1:],
                'action': action,
                'count': len(matching),
                'records': [
                    {'id': obj.pk, 'display': display_label(obj), 'state': workflow.state_label(model, workflow.state_of(obj))}
                    for obj in matching[:SHOWN]
                ],
            })
    groups.sort(key=lambda g: -g['count'])
    return groups


class WaitingView(APIView):
    def get(self, request):
        return Response({'groups': waiting_for(request.user)})
