from django.conf import settings
from django.db import models


class TwoStep(models.Model):
    """
    A person's second sign-in step: the secret their authenticator app shares
    with us, and one-time recovery codes (hashed, like passwords). Not a
    ClickerModel: it is never exposed as data.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='two_step')
    secret = models.CharField(max_length=64)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # The last 30-second step a code was accepted for, so a code works once.
    last_step = models.BigIntegerField(default=0)
    recovery = models.JSONField(default=list, blank=True)
