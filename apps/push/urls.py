from django.urls import path

from . import views

app_name = "push"

urlpatterns = [
    path("settings/", views.settings_save, name="settings"),
    path("subscribe/", views.subscribe, name="subscribe"),
    path("unsubscribe/", views.unsubscribe, name="unsubscribe"),
    path("test/", views.send_test, name="test"),
]
