from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import TimeStampedModel


class AutomationFlow(TimeStampedModel):
    """共通の自動化フロー。全顧客が同じフローで処理される。"""

    CUSTOMER_ONBOARDING = "customer_onboarding"
    ORDER_INTAKE = "order_intake"
    SUPPLIER_ORDER = "supplier_order"
    SHIPMENT_UPDATE = "shipment_update"
    INVOICE_CREATE = "invoice_create"
    PAYMENT_CHECK = "payment_check"
    REORDER_REMINDER = "reorder_reminder"
    TRIAL_FOLLOW = "trial_follow"

    DEFAULTS = [
        (CUSTOMER_ONBOARDING, "新規顧客登録", "user-plus", "お客様の登録時に、台帳・注文受付・フォロー予定をまとめて準備します。"),
        (ORDER_INTAKE, "注文受付", "clipboard-check", "注文内容・配送先・価格を確認し、受付の通知を行います。"),
        (SUPPLIER_ORDER, "メーカー発注", "factory", "確認が済んだ注文のメーカー発注データを作成します。"),
        (SHIPMENT_UPDATE, "配送情報更新", "truck", "発送・配送完了の状況を注文に反映します。"),
        (INVOICE_CREATE, "請求書作成", "file-text", "注文を法人ごとの請求にまとめます。"),
        (PAYMENT_CHECK, "入金確認", "wallet", "入金を請求と照合し、未入金残高を更新します。"),
        (REORDER_REMINDER, "再注文案内", "repeat", "注文の間隔があいた店舗にご案内します。"),
        (TRIAL_FOLLOW, "お試し終了フォロー", "calendar-clock", "お試し期間の終了が近い店舗をお知らせします。"),
    ]

    code = models.SlugField("フローコード", max_length=40, unique=True)
    name = models.CharField("フロー名", max_length=60)
    icon = models.CharField("アイコン", max_length=40, default="workflow")
    description = models.CharField("説明", max_length=200, blank=True)
    is_enabled = models.BooleanField("有効", default=True)
    sort_order = models.PositiveSmallIntegerField("表示順", default=0)

    class Meta:
        verbose_name = verbose_name_plural = "自動化フロー"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name


class CustomerAutomationSetting(TimeStampedModel):
    """店舗ごとの自動化設定（フローの対象にするかどうか）。"""

    store = models.ForeignKey("customers.Store", on_delete=models.CASCADE, related_name="automation_settings")
    flow = models.ForeignKey(AutomationFlow, on_delete=models.CASCADE, related_name="customer_settings")
    is_enabled = models.BooleanField("自動処理の対象", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "顧客別自動化設定"
        constraints = [models.UniqueConstraint(fields=["store", "flow"], name="uniq_setting_per_store_flow")]
        ordering = ["flow__sort_order"]


class AutomationRun(TimeStampedModel):
    """自動化の実行記録（ログ）。"""

    class Result(models.TextChoices):
        SUCCESS = "success", "成功"
        PENDING = "pending", "確認待ち"
        ERROR = "error", "エラー"

    flow = models.ForeignKey(AutomationFlow, on_delete=models.PROTECT, related_name="runs")
    store = models.ForeignKey("customers.Store", on_delete=models.SET_NULL, null=True, blank=True, related_name="automation_runs")
    order = models.ForeignKey("orders.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="automation_runs")
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.SET_NULL, null=True, blank=True, related_name="automation_runs")
    executed_at = models.DateTimeField("実行日時", default=timezone.now, db_index=True)
    result = models.CharField("処理結果", max_length=20, choices=Result.choices, db_index=True)
    message = models.CharField("処理内容", max_length=255, blank=True)
    error_detail = models.TextField("エラー内容", blank=True)
    steps = models.JSONField("処理ステップ", default=list, blank=True)
    can_retry = models.BooleanField("再実行できる", default=False)
    is_demo = models.BooleanField("デモ実行", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "自動化ログ"
        ordering = ["-executed_at", "-id"]
        indexes = [models.Index(fields=["flow", "result"])]


class Notification(TimeStampedModel):
    """確認が必要な業務（例外・お知らせ）。"""

    class Kind(models.TextChoices):
        ADDRESS = "address", "配送先住所の確認"
        ORDER_CHECK = "order_check", "注文内容の確認"
        SUPPLIER_ERROR = "supplier_error", "メーカー発注エラー"
        OVERDUE = "overdue", "支払期限を過ぎた請求"
        TRIAL_END = "trial_end", "お試し期間の終了"
        NO_ORDER = "no_order", "長期間注文のない店舗"
        SALES_FOLLOW = "sales_follow", "対応予定日を過ぎた商談"
        CUSTOMER_INFO = "customer_info", "お客様情報の不足"

    ICONS = {
        "address": "map-pin", "order_check": "clipboard-list", "supplier_error": "triangle-alert",
        "overdue": "receipt", "trial_end": "calendar-clock", "no_order": "package-x",
        "sales_follow": "phone-call", "customer_info": "user-round-pen",
    }

    kind = models.CharField("種類", max_length=20, choices=Kind.choices, db_index=True)
    title = models.CharField("件名", max_length=160)
    message = models.CharField("内容", max_length=255, blank=True)
    store = models.ForeignKey("customers.Store", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")
    is_resolved = models.BooleanField("対応済み", default=False, db_index=True)
    resolved_at = models.DateTimeField("対応日時", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "確認事項"
        ordering = ["is_resolved", "-created_at", "-id"]

    def __str__(self):
        return self.title

    @property
    def icon(self):
        return self.ICONS.get(self.kind, "circle-alert")

    @property
    def is_urgent(self):
        return self.kind in ("supplier_error", "overdue", "address", "order_check")

    def get_target_url(self):
        if self.order_id:
            return reverse("orders:detail", args=[self.order_id])
        if self.invoice_id:
            return reverse("billing:detail", args=[self.invoice_id])
        if self.store_id:
            return reverse("customers:detail", args=[self.store_id])
        return reverse("automation:tasks")
