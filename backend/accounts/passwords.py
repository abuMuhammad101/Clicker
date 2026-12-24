"""
Setting a password from a link: the invitation a new team member gets, and
"forgot password" for everyone else. One kind of link for both.

    POST /api/auth/password/forgot/  public: {email} → always the same answer
    POST /api/auth/password/check/   public: {uid, token} → whose link it is, or 400
    POST /api/auth/password/set/     public: {uid, token, password} → password set

The link carries Django's password-reset token: it stops working once the
password changes (so it works once), when the account is deactivated, and
after PASSWORD_RESET_TIMEOUT. Asking for a link never says whether an email
belongs to anyone. Nothing here signs anyone in: they sign in afterwards, so
the sign-in throttle applies as always.
"""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.utils.decorators import method_decorator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

log = logging.getLogger(__name__)

SENT = 'If an account uses that email, a link to set a new password is on its way. It works once, for 3 days.'
BAD_LINK = 'This link has expired or was already used. Ask for a new one from the sign-in page.'


class LinkThrottle(AnonRateThrottle):
    scope = 'password_link'
    rate = '5/hour'


def link_for(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f'{settings.CLICKER_APP_URL.rstrip("/")}/set-password?uid={uid}&token={token}'


def _name(user):
    """What a person is called: their team name, else their account's."""
    staff = getattr(user, 'staff', None)
    return getattr(staff, 'display_name', None) or user.get_full_name() or user.get_username()


def send_link(user, invited_by=None):
    """Email the link. A failure to send is logged, never shown to whoever asked."""
    name = _name(user)
    if invited_by is not None:
        inviter = _name(invited_by)
        subject = f'{inviter} invited you to Clicker'
        body = (
            f'Hello {name},\n\n{inviter} added you to the team on Clicker. '
            f'Set your password here to sign in:\n\n{link_for(user)}\n\n'
            f'You will sign in with this email address. The link works once, for 3 days.\n'
        )
    else:
        subject = 'Set a new Clicker password'
        body = (
            f'Hello {name},\n\nSomeone asked to set a new password for your Clicker account. '
            f'If it was you, use this link:\n\n{link_for(user)}\n\n'
            f'If it wasn’t, ignore this email: your password stays as it is.\n'
        )
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:  # noqa: BLE001 — mail is best effort; the person can ask again
        log.exception('Could not send the password link')


def _user_from(uid, token):
    if not isinstance(uid, str) or not isinstance(token, str):
        return None
    try:
        pk = force_str(urlsafe_base64_decode(uid))
        user = get_user_model().objects.get(pk=pk, is_active=True)
    except (ValueError, TypeError, OverflowError, get_user_model().DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, token) else None


@method_decorator(csrf_protect, name='dispatch')
class ForgotView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LinkThrottle]

    def post(self, request):
        email = request.data.get('email')
        if not isinstance(email, str) or '@' not in email or len(email) > 254:
            return Response({'email': ['Enter the email you sign in with.']}, status=status.HTTP_400_BAD_REQUEST)
        for user in get_user_model().objects.filter(email__iexact=email.strip(), is_active=True)[:1]:
            send_link(user)
        return Response({'detail': SENT})


@method_decorator(csrf_protect, name='dispatch')
class CheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        user = _user_from(request.data.get('uid'), request.data.get('token'))
        if user is None:
            return Response({'detail': BAD_LINK}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'name': _name(user),
            'username': user.get_username(),
            'first_time': not user.has_usable_password(),
        })


@method_decorator(csrf_protect, name='dispatch')
class SetView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LinkThrottle]

    def post(self, request):
        user = _user_from(request.data.get('uid'), request.data.get('token'))
        if user is None:
            return Response({'detail': BAD_LINK}, status=status.HTTP_400_BAD_REQUEST)
        password = request.data.get('password')
        if not isinstance(password, str) or not password:
            return Response({'password': ['Choose a password.']}, status=status.HTTP_400_BAD_REQUEST)
        try:
            password_validation.validate_password(password, user)
        except DjangoValidationError as error:
            return Response({'password': list(error.messages)}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(password)
        user.save(update_fields=['password'])
        # Every other session of theirs ends: whoever had the old password is out.
        from foundation.sessions import end_sessions

        end_sessions(user)
        return Response({'username': user.get_username()})
