from django.urls import path

from . import views

app_name = "products"

urlpatterns = [
    path("", views.product_list, name="list"),
    path("create/", views.product_edit, name="create"),
    path("<int:pk>/", views.product_edit, name="edit"),
    path("<int:pk>/prices/add/", views.price_add, name="price_add"),
    path("<int:pk>/prices/<int:price_id>/delete/", views.price_delete, name="price_delete"),
]
