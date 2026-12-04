from django.urls import path

from . import views

app_name = "customers"

urlpatterns = [
    path("", views.customer_list, name="list"),
    path("create/", views.customer_create, name="create"),
    path("<int:pk>/", views.customer_detail, name="detail"),
    path("<int:pk>/registered/", views.customer_registered, name="registered"),
    path("<int:pk>/edit/", views.customer_edit, name="edit"),
    path("<int:pk>/deactivate/", views.customer_deactivate, name="deactivate"),
    path("<int:pk>/activities/add/", views.activity_add, name="activity_add"),
    path("<int:pk>/automation/<int:setting_id>/toggle/", views.automation_toggle, name="automation_toggle"),
]
