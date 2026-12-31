"""
The /admin/ site signs in with a password alone, so someone with two-step
sign-in on may only use it from a session that passed the second step in the app.
"""
from django.contrib import admin

from .two_step import SESSION_KEY, enabled_for

_has_permission = admin.site.has_permission


def has_permission(request):
    return _has_permission(request) and (request.session.get(SESSION_KEY) is True or not enabled_for(request.user))


admin.site.has_permission = has_permission
