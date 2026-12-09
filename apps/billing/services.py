"""請求・入金の業務処理。金額はすべて Decimal で扱う。"""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from django.utils import timezone

from apps.automation.models import AutomationFlow, Notification
from apps.automation.services import DEMO, resolve_notifications, run_flow
from apps.core.utils import add_months, month_end, month_start, next_code, round_yen
from apps.orders.models import OrderItem

from .models import Invoice, InvoiceItem, Payment


def billing_period(day, closing_day):
    """注文日と締め日から、請求の対象期間（開始日, 終了日）を求める。"""
    if not closing_day or closing_day >= 28:
        return month_start(day), month_end(day)
    if day.day <= closing_day:
        end = day.replace(day=closing_day)
    else:
        end = add_months(day.replace(day=1), 1).replace(day=closing_day)
    start = add_months(end, -1) + dt.timedelta(days=1)
    return start, end


def due_date_for(period_end, payment_due):
    """締め日（期間終了日）と支払期限の条件から、支払期限日を求める。"""
    next_month = add_months(month_start(period_end), 1)
    if payment_due == "next_month_10":
        return next_month.replace(day=10)
    if payment_due == "next_month_20":
        return next_month.replace(day=20)
    return month_end(next_month)


STANDARD_TAX_RATE = Decimal("10")


def tax_breakdown(invoice):
    """税率ごとの「対象額（税抜）」と「消費税額」。インボイス（適格請求書）に記載する内容。

    消費税は、1 枚の請求書につき税率ごとに 1 回だけ端数処理（1円未満を四捨五入）する。
    注文ごとに丸めた消費税を足し合わせることはしない。
    """
    by_rate = defaultdict(Decimal)
    lines = OrderItem.objects.filter(order__invoice_item__invoice=invoice).values_list("tax_rate", "amount")
    for rate, amount in lines:
        by_rate[Decimal(rate)] += amount
    return [
        {"rate": rate, "taxable": taxable, "tax": round_yen(taxable * rate / Decimal("100")),
         "reduced": rate < STANDARD_TAX_RATE}
        for rate, taxable in sorted(by_rate.items(), reverse=True)
    ]


def recalc_invoice(invoice):
    rows = tax_breakdown(invoice)
    invoice.subtotal = sum((row["taxable"] for row in rows), Decimal("0"))
    invoice.tax = sum((row["tax"] for row in rows), Decimal("0"))
    invoice.total = invoice.subtotal + invoice.tax
    invoice.save(update_fields=["subtotal", "tax", "total", "updated_at"])
    return invoice


@transaction.atomic
def add_order_to_invoice(order):
    """注文を請求対象にする。すでに請求対象なら何も作らない。戻り値：(請求明細, 新規作成したか)"""
    existing = InvoiceItem.objects.filter(order=order).select_related("invoice").first()
    if existing:
        return existing, False
    store = order.store
    terms = getattr(store, "trading_condition", None)
    order_day = timezone.localtime(order.ordered_at).date()
    start, end = billing_period(order_day, terms.closing_day if terms else None)
    invoice = Invoice.objects.filter(
        organization=store.organization, period_start=start, period_end=end, status=Invoice.Status.DRAFT
    ).first()
    if invoice is None:
        invoice = Invoice.objects.create(
            number=next_code(Invoice, "number", "INV-", 6),
            organization=store.organization, period_start=start, period_end=end,
            due_date=due_date_for(end, terms.payment_due if terms else ""),
        )
    item = InvoiceItem.objects.create(
        invoice=invoice, order=order, store=store,
        description=f"{order_day:%m/%d} {store.name}　{order.items_summary}",
        subtotal=order.subtotal, tax=order.tax, total=order.total,
    )
    recalc_invoice(invoice)
    return item, True


@transaction.atomic
def remove_order_from_invoice(order):
    """未発行の請求から注文を外す（注文キャンセル時）。"""
    item = InvoiceItem.objects.filter(order=order, invoice__status=Invoice.Status.DRAFT).first()
    if item:
        invoice = item.invoice
        item.delete()
        recalc_invoice(invoice)


@transaction.atomic
def issue_invoice(invoice, today=None):
    """請求書を疑似発行する。会計ソフト連携・メール送付は行わない。"""
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != Invoice.Status.DRAFT:
        return invoice, False
    if not invoice.items.exists():
        raise ValidationError("請求対象の注文がないため、発行できません。")
    today = today or timezone.localdate()

    recalc_invoice(invoice)  # 発行する時点の明細で、金額と消費税を確定する
    invoice.issue_date = today
    if not invoice.due_date:
        invoice.due_date = due_date_for(invoice.period_end, "")
    invoice.status = Invoice.Status.ISSUED
    invoice.save()

    def process(ctx):
        ctx.step("請求金額の確定", f"{int(invoice.total):,}円（税込）")
        result = ctx.gateways.accounting.publish_invoice(invoice)
        ctx.step("請求書の発行・送付", result.message, DEMO)

    run_flow(AutomationFlow.INVOICE_CREATE, invoice=invoice, process=process,
             success_message=f"請求書 {invoice.number} を疑似発行しました（{invoice.organization.billing_display}）")
    return invoice, True


@transaction.atomic
def register_payment(invoice, amount, paid_on=None, method="銀行振込", note=""):
    """入金を登録し、請求の入金済み金額・状況を更新する。"""
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    amount = Decimal(amount)
    if invoice.status == Invoice.Status.DRAFT:
        raise ValidationError("未発行の請求には入金を登録できません。先に請求書を発行してください。")
    if amount <= 0:
        raise ValidationError("入金額は1円以上で入力してください。")
    if amount > invoice.balance:
        raise ValidationError(f"入金額が未入金残高（{int(invoice.balance):,}円）を超えています。")
    paid_on = paid_on or timezone.localdate()
    payment = Payment.objects.create(invoice=invoice, paid_on=paid_on, amount=amount, method=method, note=note)
    invoice.paid_amount += amount
    update_status(invoice, timezone.localdate())
    invoice.save()

    def process(ctx):
        ctx.step("入金の照合", f"{int(amount):,}円を請求 {invoice.number} に充当")
        ctx.step("未入金残高の更新", f"残高 {int(invoice.balance):,}円／{invoice.get_status_display()}")

    run_flow(AutomationFlow.PAYMENT_CHECK, invoice=invoice, process=process,
             success_message=f"入金 {int(amount):,}円を確認しました（{invoice.organization.billing_display}）")
    if invoice.status == Invoice.Status.PAID:
        resolve_notifications(kinds=[Notification.Kind.OVERDUE], invoice=invoice)
    return payment


def update_status(invoice, today):
    """入金額と支払期限から請求状況を決める（未発行は対象外）。保存は呼び出し側で行う。"""
    if invoice.status == Invoice.Status.DRAFT:
        return
    if invoice.paid_amount >= invoice.total:
        invoice.status = Invoice.Status.PAID
    elif invoice.due_date and invoice.due_date < today:
        invoice.status = Invoice.Status.OVERDUE
    elif invoice.paid_amount > 0:
        invoice.status = Invoice.Status.PARTIAL
    else:
        invoice.status = Invoice.Status.ISSUED


def refresh_overdue(today=None):
    """支払期限を過ぎた未入金の請求を「支払期限超過」にする。"""
    today = today or timezone.localdate()
    return Invoice.objects.filter(
        status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIAL], due_date__lt=today
    ).update(status=Invoice.Status.OVERDUE)
