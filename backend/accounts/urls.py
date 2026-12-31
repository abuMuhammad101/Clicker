from django.urls import path

from .passwords import CheckView, ForgotView, SetView
from .two_step import ConfirmView, DisableView, StartView, StatusView
from .views import CsrfView, LoginView, LogoutView, MeView, ProvidersView

urlpatterns = [
    path('csrf/', CsrfView.as_view(), name='auth-csrf'),
    path('login/', LoginView.as_view(), name='auth-login'),
    path('logout/', LogoutView.as_view(), name='auth-logout'),
    path('me/', MeView.as_view(), name='auth-me'),
    path('password/forgot/', ForgotView.as_view(), name='auth-password-forgot'),
    path('password/check/', CheckView.as_view(), name='auth-password-check'),
    path('password/set/', SetView.as_view(), name='auth-password-set'),
    path('two-step/', StatusView.as_view(), name='auth-two-step'),
    path('two-step/start/', StartView.as_view(), name='auth-two-step-start'),
    path('two-step/confirm/', ConfirmView.as_view(), name='auth-two-step-confirm'),
    path('two-step/disable/', DisableView.as_view(), name='auth-two-step-disable'),
    path('providers/', ProvidersView.as_view(), name='auth-providers'),
]
