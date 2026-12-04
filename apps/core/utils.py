"""共通の小さな道具（採番・日付計算・ページ分割）。"""
import calendar
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from django.core.paginator import Paginator
from django.utils import timezone


def next_code(model, field, prefix, width=4):
    """「C-0001」のような連番コードを発行する。トランザクション内で呼ぶこと。"""
    last = (
        model._base_manager.filter(**{f"{field}__startswith": prefix})
        .order_by(f"-{field}")
        .values_list(field, flat=True)
        .first()
    )
    number = int(last[len(prefix):]) + 1 if last else 1
    return f"{prefix}{number:0{width}d}"


def month_start(day):
    return day.replace(day=1)


def month_end(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def add_months(day, months):
    """日付に月数を加える（月末は丸める）。"""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return dt.date(year, month, min(day.day, last))


def round_yen(value):
    """1円未満を四捨五入する。"""
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def day_start(day):
    """その日の 0:00（日本時間）を、タイムゾーン付きの日時で返す。"""
    return timezone.make_aware(dt.datetime.combine(day, dt.time.min))


def paginate(request, queryset, per_page=20):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))
