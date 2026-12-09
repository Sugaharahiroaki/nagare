from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    # LINE（LIFF）から開いたとき。LIFF のエンドポイントURLは /order/liff/ にする。
    # 以降の画面もすべてその下に置く（LIFF は、エンドポイントURLより下のページでしか使えないため）。
    path("liff/", views.liff_entry, name="liff_entry"),
    path("liff/verify/", views.liff_verify, name="liff_verify"),
    path("liff/register/", views.liff_register, name="liff_register"),
    path("liff/pending/", views.liff_pending, name="liff_pending"),
    path("liff/form/", views.order_form, name="liff_form"),
    path("liff/confirm/", views.order_confirm, name="liff_confirm"),
    path("liff/submit/", views.order_submit, name="liff_submit"),
    path("liff/done/<str:number>/", views.order_done, name="liff_done"),
    # 専用URLから開いたとき
    path("<str:order_token>/", views.order_form, name="form"),
    path("<str:order_token>/confirm/", views.order_confirm, name="confirm"),
    path("<str:order_token>/submit/", views.order_submit, name="submit"),
    path("<str:order_token>/done/<str:number>/", views.order_done, name="done"),
]
