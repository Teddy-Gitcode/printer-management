"""
URL configuration for printer project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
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
from django.contrib import admin
from django.urls import path

from devices.views import dashboard, printer_list_partial, printer_detail, printer_report

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", dashboard, name="dashboard"),
    path("printer/<int:printer_id>/", printer_detail, name="printer_detail"),
    path(
        "printer/<int:printer_id>/report/",
        printer_report,
        name="printer_report",
    ),
    path("htmx/printer-list/", printer_list_partial, name="printer_list_partial"),
]
