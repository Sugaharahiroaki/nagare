"""ホーム画面の集計。すべてデータベースの内容から計算する。"""
import datetime as dt

from django.db.models import Count
from django.utils import timezone

from apps.analytics.services import change_rate, monthly_series, resolve_period, sales_summary, store_counts
from apps.automation.models import AutomationFlow, AutomationRun, Notification
from apps.core.utils import add_months, day_start
from apps.orders.models import Order

# 「本日の自動処理」に表示する区分 → 対応する共通フロー
TODAY_GROUPS = [
    ("注文受付", "clipboard-check", [AutomationFlow.ORDER_INTAKE]),
    ("メーカー発注", "factory", [AutomationFlow.SUPPLIER_ORDER]),
    ("配送情報更新", "truck", [AutomationFlow.SHIPMENT_UPDATE]),
    ("請求書作成", "file-text", [AutomationFlow.INVOICE_CREATE]),
    ("入金確認", "wallet", [AutomationFlow.PAYMENT_CHECK]),
    ("顧客フォロー通知", "bell-ring", [AutomationFlow.REORDER_REMINDER, AutomationFlow.TRIAL_FOLLOW,
                                 AutomationFlow.CUSTOMER_ONBOARDING]),
]


def greeting(now):
    hour = timezone.localtime(now).hour
    if 5 <= hour < 11:
        return "おはようございます"
    if 11 <= hour < 18:
        return "こんにちは"
    return "おつかれさまです"


def today_automation(today):
    start = day_start(today)
    runs = AutomationRun.objects.filter(executed_at__gte=start, executed_at__lt=start + dt.timedelta(days=1))
    counts = dict(runs.filter(result=AutomationRun.Result.SUCCESS).order_by()
                  .values_list("flow__code").annotate(n=Count("id")))
    groups = [{"label": label, "icon": icon, "count": sum(counts.get(code, 0) for code in codes)}
              for label, icon, codes in TODAY_GROUPS]
    return {
        "groups": groups, "total": sum(g["count"] for g in groups),
        "pending": runs.exclude(result=AutomationRun.Result.SUCCESS).count(),
    }


def home_context(today=None):
    today = today or timezone.localdate()
    period = resolve_period("this_month", today)
    month = sales_summary(period["start"], period["end"])
    previous = sales_summary(period["prev_start"], period["prev_end"])
    counts = store_counts()
    start = day_start(today)
    today_orders = Order.objects.exclude(status=Order.Status.CANCELLED).filter(
        ordered_at__gte=start, ordered_at__lt=start + dt.timedelta(days=1)).count()
    tasks = Notification.objects.filter(is_resolved=False).select_related("store__organization", "order", "invoice")
    series = monthly_series(6, today)
    return {
        "active_stores": counts["active"], "trial_stores": counts["trial"],
        "today_orders": today_orders, "month": month,
        "sales_change": change_rate(month["sales"], previous["sales"]),
        "profit_change": change_rate(month["profit"], previous["profit"]),
        "compare_label": period["compare_label"],
        "last_month": sales_summary(add_months(period["start"], -1), period["start"] - dt.timedelta(days=1)),
        "tasks": tasks[:6], "task_count": tasks.count(),
        "automation": today_automation(today),
        "chart_data": {"labels": [r["chart_label"] for r in series], "sales": [r["sales"] for r in series]},
    }
