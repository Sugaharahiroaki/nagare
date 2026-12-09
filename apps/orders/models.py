from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Order(TimeStampedModel):
    class Status(models.TextChoices):
        RECEIVED = "received", "受付済み"
        NEEDS_CHECK = "needs_check", "確認待ち"
        TO_ORDER = "to_order", "発注待ち"
        ORDERED = "ordered", "発注済み"
        SHIPPED = "shipped", "発送済み"
        DELIVERED = "delivered", "配送完了"
        CANCELLED = "cancelled", "キャンセル"

    class Channel(models.TextChoices):
        PHONE = "phone", "電話"
        FAX = "fax", "FAX"
        LINE = "line", "LINE"
        EMAIL = "email", "メール"
        WEB = "web", "注文フォーム"
        AUTO = "auto", "定期・自動再注文"

    class Receipt(models.TextChoices):
        """お客様への受付の返信（注文ページから入った注文だけが対象）。"""

        NOT_NEEDED = "none", "対象外"
        PENDING = "pending", "未送信"
        SENT = "sent", "送信済み"
        FAILED = "failed", "送信失敗"

    number = models.CharField("注文番号", max_length=20, unique=True)
    store = models.ForeignKey("customers.Store", verbose_name="店舗", on_delete=models.PROTECT, related_name="orders")
    ordered_at = models.DateTimeField("注文日時", default=timezone.now, db_index=True)
    channel = models.CharField("注文受付経路", max_length=20, choices=Channel.choices, default=Channel.PHONE)
    status = models.CharField(
        "処理状況", max_length=20, choices=Status.choices, default=Status.RECEIVED, db_index=True
    )
    subtotal = models.DecimalField("小計（税抜）", max_digits=12, decimal_places=0, default=Decimal("0"))
    tax = models.DecimalField("消費税", max_digits=12, decimal_places=0, default=Decimal("0"))
    total = models.DecimalField("合計金額（税込）", max_digits=12, decimal_places=0, default=Decimal("0"))
    cost_total = models.DecimalField("仕入原価合計", max_digits=12, decimal_places=0, default=Decimal("0"))

    # 注文時点の配送先（顧客台帳から自動取得した内容の写し）
    delivery_postal_code = models.CharField("配送先 郵便番号", max_length=8, blank=True)
    delivery_address = models.CharField("配送先 住所", max_length=255, blank=True)
    delivery_contact = models.CharField("配送先担当者", max_length=60, blank=True)
    delivery_phone = models.CharField("配送先電話番号", max_length=20, blank=True)
    note = models.TextField("備考", blank=True)
    desired_date = models.DateField("お届け希望日", null=True, blank=True)

    # 注文ページ（専用URL・LINE）から入った注文の情報
    idempotency_key = models.CharField(
        "二重送信防止キー", max_length=64, unique=True, null=True, blank=True, editable=False)
    line_user_id = models.CharField("注文したLINEのユーザーID", max_length=64, blank=True, editable=False)
    receipt_status = models.CharField(
        "受付の返信", max_length=10, choices=Receipt.choices, default=Receipt.NOT_NEEDED, db_index=True)
    receipt_sent_at = models.DateTimeField("受付の返信日時", null=True, blank=True)
    receipt_error = models.CharField("受付の返信エラー", max_length=255, blank=True)

    verified_at = models.DateTimeField("確認日時", null=True, blank=True)
    supplier_ordered_at = models.DateTimeField("発注日時", null=True, blank=True)
    shipped_at = models.DateTimeField("発送日時", null=True, blank=True)
    delivered_at = models.DateTimeField("配送完了日時", null=True, blank=True)
    cancelled_at = models.DateTimeField("キャンセル日時", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "注文"
        ordering = ["-ordered_at", "-id"]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("orders:detail", args=[self.pk])

    @property
    def gross_profit(self):
        return self.subtotal - self.cost_total

    @property
    def is_processed(self):
        """メーカー発注まで自動処理が済んでいるか。"""
        return self.supplier_ordered_at is not None

    @property
    def shipping_label(self):
        if self.status == self.Status.CANCELLED:
            return "—"
        if self.delivered_at:
            return "配送完了"
        if self.shipped_at:
            return "配送中"
        return "発送準備中" if self.is_processed else "未手配"

    @property
    def items_summary(self):
        items = list(self.items.all())
        if not items:
            return "（商品なし）"
        first = f"{items[0].display_name} × {items[0].quantity}"
        return first if len(items) == 1 else f"{first}　ほか{len(items) - 1}点"

    @property
    def total_quantity(self):
        return sum(i.quantity for i in self.items.all())


class OrderItem(TimeStampedModel):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("products.Product", verbose_name="商品", on_delete=models.PROTECT)
    # あとで商品名が変わっても、注文した時点の名前を残す
    product_name = models.CharField("注文時点の商品名", max_length=120, blank=True)
    quantity = models.PositiveIntegerField("数量", validators=[MinValueValidator(1)])
    unit_price = models.DecimalField("販売単価（税抜）", max_digits=10, decimal_places=0)
    cost_price = models.DecimalField("仕入単価（税抜）", max_digits=10, decimal_places=0, default=Decimal("0"))
    tax_rate = models.DecimalField("税率（%）", max_digits=4, decimal_places=1, default=Decimal("10.0"))
    amount = models.DecimalField("金額（税抜）", max_digits=12, decimal_places=0, default=Decimal("0"))

    class Meta:
        verbose_name = verbose_name_plural = "注文明細"
        ordering = ["id"]

    def __str__(self):
        return f"{self.display_name} × {self.quantity}"

    @property
    def display_name(self):
        return self.product_name or self.product.name


class SupplierOrder(TimeStampedModel):
    """メーカー発注情報。注文1件につき1件だけ作成する（重複防止）。"""

    class Status(models.TextChoices):
        DRAFT = "draft", "作成済み"
        SENT = "sent", "発注済み（デモ）"
        ERROR = "error", "エラー"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="supplier_order")
    number = models.CharField("発注番号", max_length=20, unique=True)
    status = models.CharField("状況", max_length=20, choices=Status.choices, default=Status.DRAFT)
    payload = models.JSONField("発注データ", default=dict, blank=True)
    sent_at = models.DateTimeField("発注日時", null=True, blank=True)
    is_demo = models.BooleanField("デモ実行", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "メーカー発注"

    def __str__(self):
        return self.number


class Shipment(TimeStampedModel):
    """配送情報。注文1件につき1件。"""

    class Status(models.TextChoices):
        PREPARING = "preparing", "発送準備中"
        SHIPPED = "shipped", "配送中"
        DELIVERED = "delivered", "配送完了"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="shipment")
    status = models.CharField("配送状況", max_length=20, choices=Status.choices, default=Status.PREPARING)
    carrier = models.CharField("配送業者", max_length=60, blank=True)
    tracking_number = models.CharField("お問い合わせ番号", max_length=40, blank=True)
    shipped_at = models.DateTimeField("発送日時", null=True, blank=True)
    delivered_at = models.DateTimeField("配送完了日時", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "配送"

    def __str__(self):
        return f"配送：{self.order}"
