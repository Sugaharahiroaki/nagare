from django.urls import path

from . import views

app_name = "automation"

urlpatterns = [
    path("", views.flow_list, name="index"),
    path("flows/<int:pk>/toggle/", views.flow_toggle, name="toggle"),
    path("logs/", views.run_list, name="logs"),
    path("logs/<int:pk>/retry/", views.run_retry, name="retry"),
    path("tasks/", views.task_list, name="tasks"),
    path("tasks/<int:pk>/resolve/", views.task_resolve, name="task_resolve"),
]
