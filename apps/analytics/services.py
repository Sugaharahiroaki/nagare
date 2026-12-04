"""売上・経営数値の集計。

集計の基準（デモ内で統一）
- 売上　　：注文日が期間内の注文の「税抜の小計」。キャンセルした注文は含めない。
- 粗利益　：売上 −（仕入単価 × 数量）。
- 導入店舗：導入日（Installation.installed_on）で数える。
"""
import datetime as dt
from decimal import Decimal

from django.db.models import Count, Sum

from apps.core.utils import add_months, day_start, month_end, month_start
from apps.customers.models import Installation, Store
from apps.orders.models import Order, OrderItem
from apps.products.models import Product

BASIS_NOTE = "売上は「注文日」を基準に、税抜金額で集計しています（キャンセルした注文は除く）。粗利益は 売上 − 仕入原価 です。"

PERIODS = [
    ("this_month", "今月"), ("last_month", "先月"), ("3m", "直近3ヶ月"),
    ("6m", "直近6ヶ月"), ("12m", "直近12ヶ月"),
]

ZERO = Decimal("0")


def _orders_between(start, end):
    """開始日〜終了日（両端を含む）に注文された、キャンセル以外の注文。"""
    return Order.objects.exclude(status=Order.Status.CANCELLED).filter(
        ordered_at__gte=day_start(start), ordered_at__lt=day_start(end + dt.timedelta(days=1)))


def sales_summary(start, end):
    row = _orders_between(start, end).aggregate(
        sales=Sum("subtotal"), cost=Sum("cost_total"), orders=Count("id"), stores=Count("store", distinct=True))
    sales, cost = row["sales"] or ZERO, row["cost"] or ZERO
    profit = sales - cost
    return {
        "sales": sales, "profit": profit, "orders": row["orders"], "stores": row["stores"],
        "margin": (profit / sales * 100).quantize(Decimal("0.1")) if sales else None,
        "average": (sales / row["stores"]).quantize(Decimal("1")) if row["stores"] else None,
    }


def change_rate(current, previous):
    """増減率（%）。比較できないときは None。"""
    if not previous:
        return None
    return ((Decimal(current) - Decimal(previous)) / Decimal(previous) * 100).quantize(Decimal("0.1"))


def resolve_period(key, today):
    """期間の選択肢から、集計期間と比較期間（その直前の同じ長さ）を決める。"""
    this_start = month_start(today)
    if key == "last_month":
        start, end = add_months(this_start, -1), this_start - dt.timedelta(days=1)
        prev_start, prev_end = add_months(start, -1), start - dt.timedelta(days=1)
        months, compare = 6, "前々月と比べて"
    elif key in ("3m", "6m", "12m"):
        months = int(key[:-1])
        start, end = add_months(this_start, -(months - 1)), today
        prev_start, prev_end = add_months(start, -months), add_months(today, -months)
        compare = f"その前の{months}ヶ月と比べて"
    else:
        key, start, end = "this_month", this_start, today
        prev_start, prev_end = add_months(start, -1), add_months(today, -1)
        months, compare = 6, "前月の同じ日までと比べて"
    return {
        "key": key, "label": dict(PERIODS)[key], "start": start, "end": end,
        "prev_start": prev_start, "prev_end": prev_end, "chart_months": months, "compare_label": compare,
    }


def monthly_series(months, today):
    """直近 N ヶ月（今月を含む）の月別の売上・粗利益・注文件数・導入店舗数。"""
    rows = []
    first = add_months(month_start(today), -(months - 1))
    stores = Installation.objects.filter(store__is_deleted=False, installed_on__isnull=False)
    for index in range(months):
        start = add_months(first, index)
        end = month_end(start)
        summary = sales_summary(start, min(end, today))
        is_current = start == month_start(today)
        rows.append({
            "label": f"{start.month}月" + ("（途中）" if is_current else ""),
            "chart_label": [f"{start.month}月", "（途中）"] if is_current else f"{start.month}月",
            "sales": int(summary["sales"]), "profit": int(summary["profit"]), "orders": summary["orders"],
            "installed_total": stores.filter(installed_on__lte=min(end, today)).count(),
            "installed_new": stores.filter(installed_on__gte=start, installed_on__lte=end).count(),
        })
    return rows


def category_sales(start, end):
    labels = dict(Product.Category.choices)
    rows = (
        OrderItem.objects.filter(order__in=_orders_between(start, end))
        .order_by().values("product__category").annotate(amount=Sum("amount")).order_by("-amount")
    )
    return [{"label": labels.get(r["product__category"], "その他"), "amount": int(r["amount"] or 0)} for r in rows]


def store_counts():
    base = Store.objects.filter(is_deleted=False)
    return {
        "active": base.filter(status=Store.Status.ACTIVE).count(),
        "trial": base.filter(status=Store.Status.TRIAL).count(),
    }


def new_installations(start, end):
    return Installation.objects.filter(
        store__is_deleted=False, installed_on__gte=start, installed_on__lte=end).count()


def period_report(key, today):
    period = resolve_period(key, today)
    current = sales_summary(period["start"], period["end"])
    previous = sales_summary(period["prev_start"], period["prev_end"])
    return {
        "period": period, "current": current, "previous": previous,
        "sales_change": change_rate(current["sales"], previous["sales"]),
        "profit_change": change_rate(current["profit"], previous["profit"]),
        "orders_change": change_rate(current["orders"], previous["orders"]),
        "counts": store_counts(),
        "new_installed": new_installations(period["start"], period["end"]),
        "categories": category_sales(period["start"], period["end"]),
        "series": monthly_series(period["chart_months"], today),
    }
