from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.sales_list, name="list"),
    path("<int:pk>/", views.sales_edit, name="edit"),
    path("follow-ups/<int:pk>/done/", views.follow_up_done, name="follow_up_done"),
]
