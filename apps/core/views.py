from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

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


@login_not_required
@never_cache
@require_GET
def version_view(request):
    """いま動いているバージョン（コミット番号）だけを返す。GitHub Actions が本番への反映を確かめるのに使う。"""
    return HttpResponse(settings.RELEASE_COMMIT, content_type="text/plain")
