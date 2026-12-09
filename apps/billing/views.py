from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.models import record
from apps.core.forms import StyledFormMixin, date_field
from apps.core.utils import paginate

from . import services
from .models import Invoice

UNPAID = [Invoice.Status.ISSUED, Invoice.Status.PARTIAL, Invoice.Status.OVERDUE]


class PaymentForm(StyledFormMixin, forms.Form):
    amount = forms.DecimalField(label="入金額（円）", min_value=1, max_digits=12, decimal_places=0)
    paid_on = date_field("入金日", required=True)
    method = forms.ChoiceField(label="入金方法", choices=[(m, m) for m in ("銀行振込", "口座振替", "現金・集金")])
    note = forms.CharField(label="メモ", max_length=200, required=False)


def invoice_list(request):
    services.refresh_overdue()
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    invoices = Invoice.objects.select_related("organization").annotate(
        item_count=Count("items")).order_by("-period_end", "-id")
    if query:
        invoices = invoices.filter(
            Q(number__icontains=query) | Q(organization__name__icontains=query)
            | Q(organization__billing_name__icontains=query))
    counts = dict(Invoice.objects.order_by().values_list("status").annotate(n=Count("id")))
    filters = [("", "すべて", sum(counts.values()))]
    filters += [(value, label, counts.get(value, 0)) for value, label in Invoice.Status.choices]
    if status in Invoice.Status.values:
        invoices = invoices.filter(status=status)

    unpaid = Invoice.objects.filter(status__in=UNPAID).aggregate(
        total=Sum(F("total") - F("paid_amount")), n=Count("id"))
    overdue = Invoice.objects.filter(status=Invoice.Status.OVERDUE).aggregate(
        total=Sum(F("total") - F("paid_amount")), n=Count("id"))
    draft = Invoice.objects.filter(status=Invoice.Status.DRAFT).aggregate(total=Sum("total"), n=Count("id"))
    return render(request, "billing/list.html", {
        "page": paginate(request, invoices, 20), "query": query, "status": status, "filters": filters,
        "unpaid": unpaid, "overdue": overdue, "draft": draft, "total": invoices.count(),
    })


def invoice_detail(request, pk):
    services.refresh_overdue()
    invoice = get_object_or_404(Invoice.objects.select_related("organization"), pk=pk)
    return render(request, "billing/detail.html", {
        "invoice": invoice,
        "items": invoice.items.select_related("order", "store"),
        "payments": invoice.payments.all(),
        "payment_form": PaymentForm(initial={"amount": invoice.balance, "paid_on": timezone.localdate()}),
        "can_pay": invoice.status in UNPAID and invoice.balance > Decimal("0"),
    })


def invoice_print(request, pk):
    """印刷用の請求書プレビュー（デモ表示つき）。"""
    invoice = get_object_or_404(Invoice.objects.select_related("organization"), pk=pk)
    breakdown = services.tax_breakdown(invoice)
    return render(request, "billing/print.html", {
        "invoice": invoice, "breakdown": breakdown,
        "has_reduced": any(row["reduced"] for row in breakdown),
        "items": invoice.items.select_related("order", "store").prefetch_related("order__items__product"),
    })


@require_POST
def invoice_issue(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        invoice, issued = services.issue_invoice(invoice)
    except ValidationError as exc:
        messages.error(request, "、".join(exc.messages))
    else:
        if issued:
            record(request.user, "請求書を疑似発行", invoice)
            messages.success(request, f"請求書 {invoice.number} を発行しました（デモ：実際の送付・会計ソフト連携は行っていません）。")
        else:
            messages.info(request, "この請求書はすでに発行済みです。")
    return redirect(invoice)


@require_POST
def invoice_pay(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    form = PaymentForm(request.POST)
    if not form.is_valid():
        messages.error(request, "入金額と入金日を正しく入力してください。")
        return redirect(invoice)
    data = form.cleaned_data
    try:
        payment = services.register_payment(invoice, data["amount"], data["paid_on"], data["method"], data["note"])
    except ValidationError as exc:
        messages.error(request, "、".join(exc.messages))
    else:
        record(request.user, "入金を登録", invoice, f"{int(payment.amount):,}円")
        messages.success(request, f"入金 {int(payment.amount):,}円を登録しました。未入金残高を更新しました。")
    return redirect(invoice)
