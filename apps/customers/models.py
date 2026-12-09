import secrets

from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from apps.core.models import TimeStampedModel


def generate_order_token():
    """注文ページの専用URLに入れるトークン（推測できない長さの乱数）。"""
    return secrets.token_urlsafe(24)


class Organization(TimeStampedModel):
    """法人・事業者（請求の単位）。"""

    code = models.CharField("顧客番号", max_length=20, unique=True)
    name = models.CharField("法人名・屋号", max_length=120, db_index=True)
    name_kana = models.CharField("フリガナ", max_length=160, blank=True)
    representative = models.CharField("代表者名", max_length=60, blank=True)
    phone = models.CharField("電話番号", max_length=20, blank=True)
    mobile = models.CharField("携帯電話番号", max_length=20, blank=True)
    email = models.EmailField("メールアドレス", blank=True)
    postal_code = models.CharField("郵便番号", max_length=8, blank=True)
    prefecture = models.CharField("都道府県", max_length=10, blank=True)
    city = models.CharField("市区町村", max_length=60, blank=True)
    address = models.CharField("番地", max_length=120, blank=True)
    building = models.CharField("建物名", max_length=120, blank=True)
    billing_name = models.CharField("請求先", max_length=120, blank=True)
    referral_source = models.CharField("紹介元", max_length=120, blank=True)
    is_tomoni_referral = models.BooleanField("TOMONI紹介", default=False)
    note = models.TextField("備考", blank=True)
    is_active = models.BooleanField("有効", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "法人"
        ordering = ["code"]

    def __str__(self):
        return self.name

    @property
    def full_address(self):
        return f"{self.prefecture}{self.city}{self.address} {self.building}".strip()

    @property
    def billing_display(self):
        return self.billing_name or self.name


class Store(TimeStampedModel):
    """店舗（配送・注文の単位）。法人に紐づく。"""

    class Status(models.TextChoices):
        ACTIVE = "active", "利用中"
        TRIAL = "trial", "お試し中"
        NEGOTIATING = "negotiating", "商談中"
        PAUSED = "paused", "休止中"
        CANCELLED = "cancelled", "解約済み"

    class SalesStage(models.TextChoices):
        INQUIRY = "inquiry", "新規問い合わせ"
        HEARING = "hearing", "ヒアリング"
        PRESENTATION = "presentation", "商品説明"
        QUOTE = "quote", "見積提示"
        TRIAL = "trial", "お試し導入"
        INSTALLED = "installed", "正式導入"
        CONTINUING = "continuing", "継続利用"
        LOST = "lost", "見送り"

    organization = models.ForeignKey(
        Organization, verbose_name="法人", on_delete=models.PROTECT, related_name="stores"
    )
    code = models.CharField("店舗番号", max_length=20, unique=True)
    # 店舗が1つだけのお客様（法人＝1アカウント）は、店舗名を空欄にできる
    name = models.CharField("店舗名", max_length=120, blank=True, db_index=True)
    status = models.CharField(
        "利用状況", max_length=20, choices=Status.choices, default=Status.NEGOTIATING, db_index=True
    )
    needs_follow = models.BooleanField("要フォロー", default=False)
    contact_name = models.CharField("担当者名", max_length=60, blank=True)
    phone = models.CharField("電話番号", max_length=20, blank=True)

    same_as_organization = models.BooleanField("配送先は法人所在地と同じ", default=False)
    delivery_postal_code = models.CharField("配送先 郵便番号", max_length=8, blank=True)
    delivery_prefecture = models.CharField("配送先 都道府県", max_length=10, blank=True)
    delivery_city = models.CharField("配送先 市区町村", max_length=60, blank=True)
    delivery_address = models.CharField("配送先 番地", max_length=120, blank=True)
    delivery_building = models.CharField("配送先 建物名", max_length=120, blank=True)
    delivery_contact = models.CharField("配送先担当者", max_length=60, blank=True)
    delivery_phone = models.CharField("配送先電話番号", max_length=20, blank=True)

    # 営業管理
    sales_stage = models.CharField(
        "営業状況", max_length=20, choices=SalesStage.choices, default=SalesStage.INQUIRY, db_index=True
    )
    first_inquiry_on = models.DateField("初回問い合わせ日", null=True, blank=True)
    last_contact_on = models.DateField("最終対応日", null=True, blank=True)
    next_action_on = models.DateField("次回対応予定日", null=True, blank=True)
    sales_memo = models.TextField("商談メモ", blank=True)

    # 注文ページ（お客様が自分で注文する専用URL）
    email = models.EmailField(
        "メールアドレス", blank=True, help_text="注文の受付メールの送り先。空欄のときは法人のメールアドレスに送ります。")
    order_token = models.CharField(
        "注文ページのトークン", max_length=64, unique=True, default=generate_order_token, editable=False)
    order_page_enabled = models.BooleanField(
        "注文ページで注文を受け付ける", default=True, help_text="オフにすると、専用URLとLINEのどちらからも注文できなくなります。")

    note = models.TextField("備考", blank=True)
    is_deleted = models.BooleanField("削除済み", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "店舗"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="uniq_store_name_per_org"),
        ]

    def __str__(self):
        return f"{self.organization.name} {self.name}".strip()

    def get_absolute_url(self):
        return reverse("customers:detail", args=[self.pk])

    @property
    def display_name(self):
        return f"{self.organization.name}　{self.name}" if self.name else self.organization.name

    @property
    def delivery_parts(self):
        """配送先（法人所在地と同じ場合は法人の住所）を辞書で返す。"""
        if self.same_as_organization:
            org = self.organization
            return {
                "postal_code": org.postal_code,
                "prefecture": org.prefecture,
                "city": org.city,
                "address": org.address,
                "building": org.building,
            }
        return {
            "postal_code": self.delivery_postal_code,
            "prefecture": self.delivery_prefecture,
            "city": self.delivery_city,
            "address": self.delivery_address,
            "building": self.delivery_building,
        }

    @property
    def delivery_full_address(self):
        p = self.delivery_parts
        if not (p["prefecture"] or p["city"] or p["address"]):
            return ""
        return f"{p['prefecture']}{p['city']}{p['address']} {p['building']}".strip()

    @property
    def delivery_contact_display(self):
        return self.delivery_contact or self.contact_name

    @property
    def delivery_phone_display(self):
        return self.delivery_phone or self.phone or self.organization.phone

    @property
    def can_order_online(self):
        """注文ページ（専用URL・LINE）から注文できる状態か。"""
        return self.order_page_enabled and not self.is_deleted and self.status != self.Status.CANCELLED

    @property
    def order_reply_email(self):
        """注文の受付メールの送り先。"""
        return self.email or self.organization.email

    def reissue_order_token(self):
        """専用URLを作り直す。前のURLはこの時点で使えなくなる。"""
        self.order_token = generate_order_token()
        self.save(update_fields=["order_token", "updated_at"])


class LineAccount(TimeStampedModel):
    """LINE から注文する人。LIFF で確認した LINE のユーザーIDと、店舗を結び付ける。

    お客様が LINE で初回登録した時点では店舗が決まっておらず、注文もできない。
    管理画面で店舗を選んで承認すると、その店舗として注文できるようになる。
    """

    line_user_id = models.CharField("LINEのユーザーID", max_length=64, unique=True)
    name = models.CharField("登録時に入力された名前", max_length=120)
    store = models.ForeignKey(
        Store, verbose_name="店舗", on_delete=models.SET_NULL, null=True, blank=True, related_name="line_accounts")
    is_active = models.BooleanField("承認済み（注文を受け付ける）", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "LINE連携"
        ordering = ["is_active", "-created_at", "-id"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.is_active and self.store_id is None:
            raise ValidationError({"store": "承認するには、どの店舗のお客様かを選んでください。"})

    @property
    def can_order(self):
        return self.is_active and self.store_id is not None and self.store.can_order_online


class Contact(TimeStampedModel):
    """担当者・連絡先。"""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="contacts")
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="contacts", null=True, blank=True)
    name = models.CharField("氏名", max_length=60)
    role = models.CharField("役割", max_length=40, blank=True)
    phone = models.CharField("電話番号", max_length=20, blank=True)
    mobile = models.CharField("携帯電話番号", max_length=20, blank=True)
    email = models.EmailField("メールアドレス", blank=True)
    is_primary = models.BooleanField("主担当", default=False)

    class Meta:
        verbose_name = verbose_name_plural = "担当者"
        ordering = ["-is_primary", "id"]

    def __str__(self):
        return self.name


class TradingCondition(TimeStampedModel):
    """取引条件（締め日・支払条件・送料条件など）。店舗ごとに1件。"""

    class PriceTier(models.TextChoices):
        STANDARD = "standard", "標準価格"
        SPECIAL = "special", "特別価格（個別設定）"

    class PaymentDue(models.TextChoices):
        NEXT_MONTH_END = "next_month_end", "翌月末"
        NEXT_MONTH_10 = "next_month_10", "翌月10日"
        NEXT_MONTH_20 = "next_month_20", "翌月20日"

    class PaymentMethod(models.TextChoices):
        BANK = "bank", "銀行振込"
        DEBIT = "debit", "口座振替"
        CASH = "cash", "現金・集金"

    class ShippingTerms(models.TextChoices):
        SELLER = "seller", "送料は当社負担"
        BUYER = "buyer", "送料はお客様負担"
        FREE_OVER = "free_over", "一定金額以上で送料無料"

    CLOSING_DAY_CHOICES = [(31, "月末締め"), (20, "20日締め"), (15, "15日締め"), (10, "10日締め")]

    store = models.OneToOneField(Store, on_delete=models.CASCADE, related_name="trading_condition")
    price_tier = models.CharField(
        "販売価格区分", max_length=20, choices=PriceTier.choices, default=PriceTier.STANDARD
    )
    closing_day = models.PositiveSmallIntegerField("締め日", choices=CLOSING_DAY_CHOICES, null=True, blank=True)
    payment_due = models.CharField("支払期限", max_length=20, choices=PaymentDue.choices, blank=True)
    payment_method = models.CharField("支払方法", max_length=20, choices=PaymentMethod.choices, blank=True)
    shipping_terms = models.CharField("送料条件", max_length=20, choices=ShippingTerms.choices, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "取引条件"

    def __str__(self):
        return f"取引条件：{self.store}"

    @property
    def is_complete(self):
        """請求に必要な条件（締め日・支払期限・支払方法）がそろっているか。"""
        return bool(self.closing_day and self.payment_due and self.payment_method)


class Installation(TimeStampedModel):
    """導入情報。店舗ごとに1件。"""

    store = models.OneToOneField(Store, on_delete=models.CASCADE, related_name="installation")
    installed_on = models.DateField("導入日", null=True, blank=True, db_index=True)
    trial_start = models.DateField("お試し開始日", null=True, blank=True)
    trial_end = models.DateField("お試し終了日", null=True, blank=True)
    fryer_count = models.PositiveSmallIntegerField("フライヤー台数", null=True, blank=True)
    fryer_oil_liters = models.DecimalField("フライヤー油量（L）", max_digits=6, decimal_places=1, null=True, blank=True)
    product = models.ForeignKey(
        "products.Product", verbose_name="導入商品", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="installations",
    )
    filter_product = models.ForeignKey(
        "products.Product", verbose_name="フィルター種類", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="filter_installations",
    )
    monthly_usage = models.PositiveIntegerField("1ヶ月の想定使用量", null=True, blank=True)
    reorder_cycle_days = models.PositiveSmallIntegerField("想定再注文周期（日）", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "導入情報"

    def __str__(self):
        return f"導入情報：{self.store}"
