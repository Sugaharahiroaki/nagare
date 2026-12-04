from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("", views.order_list, name="list"),
    path("create/", views.order_create, name="create"),
    path("stores/<int:store_id>/info/", views.store_info, name="store_info"),
    path("<int:pk>/", views.order_detail, name="detail"),
    path("<int:pk>/process/", views.order_process, name="process"),
    path("<int:pk>/delivery/", views.order_delivery_update, name="delivery"),
    path("<int:pk>/ship/", views.order_ship, name="ship"),
    path("<int:pk>/deliver/", views.order_deliver, name="deliver"),
    path("<int:pk>/cancel/", views.order_cancel, name="cancel"),
]
