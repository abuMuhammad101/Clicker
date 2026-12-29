from django.urls import path

from .passwords import CheckView, ForgotView, SetView
from .views import CsrfView, LoginView, LogoutView, MeView, ProvidersView

urlpatterns = [
    path('csrf/', CsrfView.as_view(), name='auth-csrf'),
    path('login/', LoginView.as_view(), name='auth-login'),
    path('logout/', LogoutView.as_view(), name='auth-logout'),
    path('me/', MeView.as_view(), name='auth-me'),
    path('password/forgot/', ForgotView.as_view(), name='auth-password-forgot'),
    path('password/check/', CheckView.as_view(), name='auth-password-check'),
    path('password/set/', SetView.as_view(), name='auth-password-set'),
    path('providers/', ProvidersView.as_view(), name='auth-providers'),
]
