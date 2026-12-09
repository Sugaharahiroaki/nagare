from django.conf import settings
from django.utils import timezone


def branding(request):
    """全画面で使う表示情報（サービス名・導入先企業名・確認事項の件数など）。"""
    from apps.core.models import CompanyProfile

    context = {
        # 会社名・住所などは「設定 → 会社情報」で登録した値を優先する
        "brand": {**settings.BRAND, **CompanyProfile.load().as_brand()},
        "demo_mode": settings.DEMO_MODE,
        "today": timezone.localdate(),
    }
    if getattr(request, "user", None) is not None and request.user.is_authenticated:
        from apps.automation.models import Notification

        context["pending_task_count"] = Notification.objects.filter(is_resolved=False).count()
        user = request.user
        context["user_display_name"] = user.last_name or user.get_username()
    return context
