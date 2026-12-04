from django.db import models

from apps.core.models import TimeStampedModel


class SalesActivity(TimeStampedModel):
    """営業・対応履歴。"""

    class Kind(models.TextChoices):
        PHONE = "phone", "電話"
        VISIT = "visit", "訪問"
        EMAIL = "email", "メール"
        LINE = "line", "LINE"
        OTHER = "other", "その他"

    store = models.ForeignKey("customers.Store", on_delete=models.CASCADE, related_name="activities")
    activity_date = models.DateField("対応日", db_index=True)
    kind = models.CharField("対応方法", max_length=20, choices=Kind.choices, default=Kind.PHONE)
    summary = models.TextField("対応内容")
    staff = models.CharField("対応者", max_length=60, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "対応履歴"
        ordering = ["-activity_date", "-id"]


class FollowUpTask(TimeStampedModel):
    """フォロー予定。"""

    class Kind(models.TextChoices):
        ONBOARDING = "onboarding", "導入後フォロー"
        TRIAL = "trial", "お試し終了フォロー"
        REORDER = "reorder", "再注文のご案内"
        SALES = "sales", "商談フォロー"

    store = models.ForeignKey("customers.Store", on_delete=models.CASCADE, related_name="follow_ups")
    kind = models.CharField("種類", max_length=20, choices=Kind.choices, default=Kind.ONBOARDING)
    title = models.CharField("内容", max_length=120)
    due_date = models.DateField("予定日", db_index=True)
    is_done = models.BooleanField("完了", default=False)
    done_at = models.DateTimeField("完了日時", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "フォロー予定"
        ordering = ["is_done", "due_date", "id"]
