"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404
from django.urls import include, path, re_path

from foundation.guide import GuideView
from foundation.setup import WorkspaceView
from foundation.viewas import RolesView, StartView
from schema.views import RegistryView

urlpatterns = [
    path('api/registry/', RegistryView.as_view(), name='registry'),
    path('api/workspace/', WorkspaceView.as_view(), name='workspace'),
    path('api/guide/', GuideView.as_view(), name='guide'),
    path('admin/', admin.site.urls),
    path('api/auth/', include('accounts.urls')),
    path('api/view-as/roles/', RolesView.as_view(), name='view-as-roles'),
    path('api/view-as/start/', StartView.as_view(), name='view-as-start'),
    path('api/schema/', include('schema.urls')),
    path('api/data/', include('data.urls')),
    path('api/command/', include('command.urls')),
    path('api/', include('userstate.urls')),
]

# Deployed as one link (settings, "One link"): every path that is not the API,
# the admin or a static file is a frontend route, answered with the app shell.
if settings.FRONTEND_DIST:
    def frontend(request):
        index = settings.FRONTEND_DIST / 'index.html'
        if not index.exists():
            raise Http404('The frontend has not been built.')
        return FileResponse(open(index, 'rb'), content_type='text/html')

    urlpatterns.append(re_path(r'^(?!api/|admin/|static/).*$', frontend, name='frontend'))
