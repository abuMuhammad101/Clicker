"""
Two-step sign-in, turned on by each person for their own account:

    GET  /api/auth/two-step/          {"enabled"}
    POST /api/auth/two-step/start/    {password} → {secret, uri}
    POST /api/auth/two-step/confirm/  {code} → {recovery_codes}, shown once
    POST /api/auth/two-step/disable/  {password, code}

Once on, signing in needs a code from the authenticator app, or one of the
recovery codes (each works once). Someone who has lost both is reset on the
server: `manage.py reset_two_step <username>`.
"""
import secrets

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from foundation.audit import client_ip, record_change
from foundation.models import AuditEntry

from . import totp
from .models import TwoStep

# Set on a session that has passed the second step (see accounts.admin).
SESSION_KEY = 'two_step_ok'
RECOVERY_CODES = 8
WRONG_CODE = 'That code isn’t right.'


def enabled_for(user):
    return TwoStep.objects.filter(user=user, confirmed_at__isnull=False).exists()


def accept(user, code):
    """Spend `code` for `user`: an app code not used before, or an unused recovery code."""
    code = code.strip().replace(' ', '').lower()
    with transaction.atomic():
        row = TwoStep.objects.select_for_update().filter(user=user, confirmed_at__isnull=False).first()
        if row is None:
            return False
        if code.isdigit() and len(code) == 6:
            step = totp.matching_step(row.secret, code, after=row.last_step)
            if step is None:
                return False
            row.last_step = step
            row.save(update_fields=['last_step'])
            return True
        for hashed in row.recovery:
            if check_password(code, hashed):
                row.recovery = [other for other in row.recovery if other != hashed]
                row.save(update_fields=['recovery'])
                return True
        return False


def _log(request, row, summary):
    record_change(
        actor=request.user, ip_address=client_ip(request), obj=row, action=AuditEntry.ACTION_UPDATE,
        before={}, after={}, summary=summary,
    )


def _refuse(field, message):
    return Response({field: [message]}, status=status.HTTP_400_BAD_REQUEST)


def _password_ok(request):
    password = request.data.get('password')
    return isinstance(password, str) and request.user.check_password(password)


class StatusView(APIView):
    def get(self, request):
        return Response({'enabled': enabled_for(request.user)})


class StartView(APIView):
    def post(self, request):
        if not _password_ok(request):
            return _refuse('password', 'That isn’t your password.')
        if enabled_for(request.user):
            return _refuse('password', 'Two-step sign-in is already on.')
        row, _ = TwoStep.objects.update_or_create(
            user=request.user, defaults={'secret': totp.new_secret(), 'confirmed_at': None, 'recovery': []}
        )
        return Response({'secret': row.secret, 'uri': totp.uri(row.secret, request.user.get_username())})


class ConfirmView(APIView):
    def post(self, request):
        code = str(request.data.get('code') or '').strip().replace(' ', '')
        with transaction.atomic():
            row = TwoStep.objects.select_for_update().filter(user=request.user, confirmed_at=None).first()
            step = row and code.isdigit() and totp.matching_step(row.secret, code)
            if not step:
                return _refuse('code', WRONG_CODE)
            codes = [f'{secrets.token_hex(2)}-{secrets.token_hex(2)}' for _ in range(RECOVERY_CODES)]
            row.recovery = [make_password(value) for value in codes]
            row.confirmed_at = timezone.now()
            row.last_step = step
            row.save()
            _log(request, row, 'Turned on two-step sign-in')
        request.session[SESSION_KEY] = True
        return Response({'recovery_codes': codes})


class DisableView(APIView):
    def post(self, request):
        if not _password_ok(request):
            return _refuse('password', 'That isn’t your password.')
        if not accept(request.user, str(request.data.get('code') or '')):
            return _refuse('code', WRONG_CODE)
        with transaction.atomic():
            row = TwoStep.objects.get(user=request.user)
            _log(request, row, 'Turned off two-step sign-in')
            row.delete()
        return Response({'enabled': False})
