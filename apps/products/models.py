from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class Product(TimeStampedModel):
    class Category(models.TextChoices):
        MACHINE = "machine", "エコレ本体"
        FILTER = "filter", "フィルター"
        CONSUMABLE = "consumable", "ろ過関連消耗品"
        OTHER = "other", "その他"

    code = models.CharField("商品コード", max_length=30, unique=True)
    name = models.CharField("商品名", max_length=120)
    category = models.CharField("商品カテゴリ", max_length=20, choices=Category.choices, db_index=True)
    unit = models.CharField("単位", max_length=10, default="個")
    list_price = models.DecimalField(
        "標準販売価格（税抜）", max_digits=10, decimal_places=0, validators=[MinValueValidator(Decimal("0"))]
    )
    cost_price = models.DecimalField(
        "仕入価格（税抜）", max_digits=10, decimal_places=0, validators=[MinValueValidator(Decimal("0"))]
    )
    tax_rate = models.DecimalField("税率（%）", max_digits=4, decimal_places=1, default=Decimal("10.0"))
    maker = models.CharField("メーカー", max_length=80, blank=True)
    is_active = models.BooleanField("有効", default=True)
    note = models.TextField("備考", blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "商品"
        ordering = ["code"]

    def __str__(self):
        return self.name


class CustomerPrice(TimeStampedModel):
    """法人別・店舗別の特別価格。店舗か法人のどちらか一方を指定する。"""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="customer_prices")
    organization = models.ForeignKey(
        "customers.Organization", on_delete=models.CASCADE, null=True, blank=True, related_name="special_prices"
    )
    store = models.ForeignKey(
        "customers.Store", on_delete=models.CASCADE, null=True, blank=True, related_name="special_prices"
    )
    price = models.DecimalField(
        "特別価格（税抜）", max_digits=10, decimal_places=0, validators=[MinValueValidator(Decimal("0"))]
    )

    class Meta:
        verbose_name = verbose_name_plural = "特別価格"
        constraints = [
            models.CheckConstraint(
                condition=(Q(organization__isnull=False, store__isnull=True)
                           | Q(organization__isnull=True, store__isnull=False)),
                name="customer_price_one_target",
            ),
            models.UniqueConstraint(
                fields=["product", "store"], condition=Q(store__isnull=False), name="uniq_price_per_store"
            ),
            models.UniqueConstraint(
                fields=["product", "organization"], condition=Q(organization__isnull=False),
                name="uniq_price_per_org",
            ),
        ]

    def __str__(self):
        return f"{self.product}：{self.price}"

    @property
    def scope_label(self):
        return "店舗別" if self.store_id else "法人別"
