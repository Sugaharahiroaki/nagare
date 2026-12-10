from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class PushSettings(TimeStampedModel):
    """どの場面でプッシュ通知を出すか。1 件だけ持つ（全員に共通の設定）。"""

    on_order_received = models.BooleanField(
        "お客様から注文が入ったとき", default=True,
        help_text="お客様が注文ページ（専用URL・LINE）から注文を送ったときに通知します。")
    on_order_completed = models.BooleanField(
        "注文の処理がすべて完了したとき", default=True,
        help_text="注文の受付・本部への発注・請求の準備まで、自動処理がすべて済んだときに通知します。")

    class Meta:
        verbose_name = verbose_name_plural = "プッシュ通知の設定"

    def __str__(self):
        return "プッシュ通知の設定"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        """保存済みの設定。まだ保存していなければ、初期値（どちらも通知する）を返す。"""
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class PushSubscription(TimeStampedModel):
    """通知を受け取る端末（ブラウザ）。端末ごとに 1 件。"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="利用者", on_delete=models.CASCADE,
                             related_name="push_subscriptions")
    endpoint = models.URLField("送信先", max_length=1000, unique=True)
    p256dh = models.CharField("暗号化の鍵", max_length=200)
    auth = models.CharField("認証の鍵", max_length=100)
    device = models.CharField("端末", max_length=60, blank=True)
    last_sent_at = models.DateTimeField("最後に通知した日時", null=True, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "通知を受け取る端末"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user}（{self.device or '端末'}）"

    def as_info(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}
