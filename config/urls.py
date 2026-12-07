"""NAGARE の URL 設定。"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from apps.accounts.forms import LoginForm
from apps.core.views import manifest_view, settings_view, version_view
from apps.dashboard.views import home

urlpatterns = [
    path("", home, name="home"),
    path("login/", auth_views.LoginView.as_view(authentication_form=LoginForm, redirect_authenticated_user=True),
         name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("customers/", include("apps.customers.urls")),
    path("orders/", include("apps.orders.urls")),
    path("products/", include("apps.products.urls")),
    path("billing/", include("apps.billing.urls")),
    path("sales/", include("apps.sales.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("automation/", include("apps.automation.urls")),
    path("history/", include("apps.audit.urls")),
    path("settings/", settings_view, name="settings"),
    path("version/", version_view, name="version"),
    path("manifest.webmanifest", manifest_view, name="manifest"),
    path("admin/", admin.site.urls),
]
