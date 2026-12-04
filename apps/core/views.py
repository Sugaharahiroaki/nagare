from django.conf import settings
from django.shortcuts import render

from apps.automation.models import AutomationFlow
from apps.customers.models import Store
from apps.products.models import Product


def settings_view(request):
    """設定画面。表示情報の確認と、各種マスタへの入口。"""
    return render(request, "core/settings.html", {
        "product_count": Product.objects.filter(is_active=True).count(),
        "flow_count": AutomationFlow.objects.filter(is_enabled=True).count(),
        "store_count": Store.objects.filter(is_deleted=False).count(),
        "debug": settings.DEBUG,
    })
