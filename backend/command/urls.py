from django.urls import path

from .views import CommandView, ConversationView, PlanView

urlpatterns = [
    path('', CommandView.as_view(), name='command'),
    path('<int:pk>/', ConversationView.as_view(), name='command-conversation'),
    path('plans/<int:pk>/', PlanView.as_view(), name='command-plan'),
]
