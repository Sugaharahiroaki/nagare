from django.shortcuts import render
from django.utils import timezone

from apps.automation.services import refresh_checks

from . import services


def home(request):
    # 期限超過・お試し終了などの確認事項を、表示のたびに最新にする
    refresh_checks()
    context = services.home_context()
    context["greeting"] = services.greeting(timezone.now())
    # refresh_checks 後の件数をヘッダーにも反映する
    context["pending_task_count"] = context["task_count"]
    return render(request, "dashboard/home.html", context)
