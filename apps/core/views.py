from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.contrib import messages
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.audit.models import record
from apps.automation.models import AutomationFlow
from apps.customers.models import Store
from apps.products.models import Product
from apps.push import services as push_services
from apps.push.forms import PushSettingsForm
from apps.push.models import PushSettings, PushSubscription

from .forms import CompanyProfileForm
from .models import CompanyProfile


def settings_view(request):
    """設定画面。表示情報の確認と、各種マスタへの入口。"""
    return render(request, "core/settings.html", {
        "product_count": Product.objects.filter(is_active=True).count(),
        "flow_count": AutomationFlow.objects.filter(is_enabled=True).count(),
        "store_count": Store.objects.filter(is_deleted=False).count(),
        "debug": settings.DEBUG,
        "company": CompanyProfile.load(),
        "push_form": PushSettingsForm(instance=PushSettings.load()),
        "push_ready": push_services.is_configured(),
        "push_public_key": settings.VAPID_PUBLIC_KEY,
        "push_devices": PushSubscription.objects.select_related("user"),
    })


def company_edit(request):
    """会社情報（請求書や受付メールに出す自社の情報）の登録・変更。"""
    form = CompanyProfileForm(request.POST or None, instance=CompanyProfile.load())
    if request.method == "POST" and form.is_valid():
        company = form.save()
        record(request.user, "会社情報を変更", company)
        messages.success(request, "会社情報を保存しました。請求書と受付メールに反映されます。")
        return redirect("settings")
    return render(request, "core/company_form.html", {"form": form})


@login_not_required
@require_GET
def manifest_view(request):
    """スマホのホーム画面に追加したときの名前とアイコン。ログイン前でも読めるようにしている。"""
    def icon(name, size, purpose):
        return {"src": static(f"images/{name}"), "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}

    return JsonResponse({
        "name": f"{settings.BRAND['service_name']} − {CompanyProfile.load().name}",
        "short_name": settings.BRAND["service_name"],
        "lang": "ja",
        "start_url": reverse("home"),
        "scope": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#0b4634",
        "icons": [
            icon("icon-192.png", 192, "any"),
            icon("icon-512.png", 512, "any"),
            icon("icon-maskable-512.png", 512, "maskable"),
        ],
    }, content_type="application/manifest+json")


@login_not_required
@never_cache
@require_GET
def version_view(request):
    """いま動いているバージョン（コミット番号）だけを返す。GitHub Actions が本番への反映を確かめるのに使う。"""
    return HttpResponse(settings.RELEASE_COMMIT, content_type="text/plain")
