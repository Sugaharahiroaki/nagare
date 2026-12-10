import json

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles import finders
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_GET, require_POST

from apps.audit.models import record

from . import services
from .forms import PushSettingsForm
from .models import PushSettings, PushSubscription


@login_not_required
@require_GET
def service_worker(request):
    """通知を受け取るための小さなプログラム（サービスワーカー）。

    サイト全体で働かせるには、/static/ の下ではなくサイトの一番上（/sw.js）から配る必要がある。
    """
    path = finders.find("js/sw.js")
    if not path:
        raise Http404
    with open(path, encoding="utf-8") as source:
        response = HttpResponse(source.read(), content_type="text/javascript; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    return response


@require_POST
def settings_save(request):
    """どの場面で通知するかを保存する。"""
    form = PushSettingsForm(request.POST, instance=PushSettings.load())
    if form.is_valid():
        saved = form.save()
        chosen = [str(field.label) for name, field in form.fields.items() if getattr(saved, name)]
        record(request.user, "通知の設定を変更", saved, "通知する場面：" + ("、".join(chosen) or "なし"))
        messages.success(request, "通知の設定を保存しました。")
    return redirect("settings")


def _json_body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@require_POST
def subscribe(request):
    """この端末を、通知を受け取る端末として登録する。"""
    try:
        services.save_subscription(request.user, _json_body(request), request.headers.get("User-Agent", ""))
    except services.PushError as error:
        return JsonResponse({"ok": False, "message": str(error)}, status=400)
    return JsonResponse({"ok": True, "count": PushSubscription.objects.count()})


@require_POST
def unsubscribe(request):
    services.remove_subscription(request.user, str(_json_body(request).get("endpoint") or ""))
    return JsonResponse({"ok": True, "count": PushSubscription.objects.count()})


@require_POST
def send_test(request):
    """この端末にテストの通知を送る。"""
    endpoint = str(_json_body(request).get("endpoint") or "")
    subscription = PushSubscription.objects.filter(user=request.user, endpoint=endpoint).first()
    if subscription is None:
        return JsonResponse({"ok": False, "message": "この端末はまだ登録されていません。"}, status=400)
    if not services.is_configured():
        return JsonResponse({"ok": False, "message": "通知を送るための設定がサーバーにありません。"}, status=400)
    if services.send_to(subscription, services.test_payload()):
        return JsonResponse({"ok": True})
    return JsonResponse({"ok": False, "message": "通知を送れませんでした。少し待ってから、もう一度お試しください。"},
                        status=502)
