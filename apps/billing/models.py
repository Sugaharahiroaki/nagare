from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse

from apps.core.models import TimeStampedModel


class Invoice(TimeStampedModel):
    """請求。法人単位で、複数店舗の注文をまとめる。"""

    class Status(models.TextChoices):
        DRAFT = "draft", "未発行"
        ISSUED = "issued", "発行済み"
        PARTIAL = "partial", "一部入金"
        PAID = "paid", "入金済み"
        OVERDUE = "overdue", "支払期限超過"

    number = models.CharField("請求番号", max_length=20, unique=True)
    organization = models.ForeignKey(
        "customers.Organization", verbose_name="請求先", on_delete=models.PROTECT, related_name="invoices"
    )
    period_start = models.DateField("対象期間（開始）")
    period_end = models.DateField("対象期間（終了）", db_index=True)
    issue_date = models.DateField("請求日", null=True, blank=True)
    due_date = models.DateField("支払期限", null=True, blank=True, db_index=True)
    status = models.CharField("請求状況", max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    subtotal = models.DecimalField("小計（税抜）", max_digits=12, decimal_places=0, default=Decimal("0"))
    tax = models.DecimalField("消費税", max_digits=12, decimal_places=0, default=Decimal("0"))
    total = models.DecimalField("請求金額（税込）", max_digits=12, decimal_places=0, default=Decimal("0"))
    paid_amount = models.DecimalField("入金済み金額", max_digits=12, decimal_places=0, default=Decimal("0"))
    is_demo = models.BooleanField("デモ発行", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "請求"
        ordering = ["-period_end", "-id"]
        indexes = [models.Index(fields=["organization", "period_start", "period_end"])]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("billing:detail", args=[self.pk])

    @property
    def balance(self):
        return self.total - self.paid_amount


class InvoiceItem(TimeStampedModel):
    """請求明細。注文1件は1つの請求明細にしかならない（重複請求の防止）。"""

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    order = models.OneToOneField("orders.Order", on_delete=models.PROTECT, related_name="invoice_item")
    store = models.ForeignKey("customers.Store", on_delete=models.PROTECT, related_name="invoice_items")
    description = models.CharField("内容", max_length=255)
    subtotal = models.DecimalField("金額（税抜）", max_digits=12, decimal_places=0)
    tax = models.DecimalField("消費税", max_digits=12, decimal_places=0)
    total = models.DecimalField("金額（税込）", max_digits=12, decimal_places=0)

    class Meta:
        verbose_name = verbose_name_plural = "請求明細"
        ordering = ["order__ordered_at", "id"]


class Payment(TimeStampedModel):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    paid_on = models.DateField("入金日")
    amount = models.DecimalField(
        "入金額", max_digits=12, decimal_places=0, validators=[MinValueValidator(Decimal("1"))]
    )
    method = models.CharField("入金方法", max_length=20, default="銀行振込")
    note = models.CharField("メモ", max_length=200, blank=True)
    is_demo = models.BooleanField("デモ登録", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "入金"
        ordering = ["-paid_on", "-id"]
