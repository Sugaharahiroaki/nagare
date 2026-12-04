from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("", views.invoice_list, name="list"),
    path("<int:pk>/", views.invoice_detail, name="detail"),
    path("<int:pk>/print/", views.invoice_print, name="print"),
    path("<int:pk>/issue/", views.invoice_issue, name="issue"),
    path("<int:pk>/pay/", views.invoice_pay, name="pay"),
]
