"""NAGARE の URL 設定。"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from apps.accounts.forms import LoginForm
from apps.core.views import company_edit, manifest_view, settings_view, version_view
from apps.dashboard.views import home
from apps.portal.views import line_webhook
from apps.push.views import service_worker

urlpatterns = [
    path("", home, name="home"),
    path("login/", auth_views.LoginView.as_view(authentication_form=LoginForm, redirect_authenticated_user=True),
         name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("customers/", include("apps.customers.urls")),
    path("orders/", include("apps.orders.urls")),
    # お客様が自分で注文するページ（ログイン不要。専用URLのトークンか LINE の本人確認で守る）
    path("order/", include("apps.portal.urls")),
    path("line/webhook/", line_webhook, name="line_webhook"),
    path("products/", include("apps.products.urls")),
    path("billing/", include("apps.billing.urls")),
    path("sales/", include("apps.sales.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("automation/", include("apps.automation.urls")),
    path("history/", include("apps.audit.urls")),
    path("settings/", settings_view, name="settings"),
    path("settings/company/", company_edit, name="company_edit"),
    path("push/", include("apps.push.urls")),
    # 通知を受け取るためのプログラム。サイト全体で働かせるため、一番上の階層から配る
    path("sw.js", service_worker, name="service_worker"),
    path("version/", version_view, name="version"),
    path("manifest.webmanifest", manifest_view, name="manifest"),
    path("admin/", admin.site.urls),
]
