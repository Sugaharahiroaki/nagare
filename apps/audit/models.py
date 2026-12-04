from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """操作履歴。"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField("操作", max_length=60)
    target_type = models.CharField("対象の種類", max_length=40, blank=True)
    target_id = models.CharField("対象ID", max_length=40, blank=True)
    target_label = models.CharField("対象", max_length=200, blank=True)
    detail = models.CharField("詳細", max_length=255, blank=True)
    created_at = models.DateTimeField("操作日時", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "操作履歴"
        ordering = ["-created_at", "-id"]


def record(user, action, target=None, detail=""):
    """操作履歴を1件保存する。"""
    AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        target_type=target._meta.verbose_name if target is not None else "",
        target_id=str(target.pk) if target is not None else "",
        target_label=str(target)[:200] if target is not None else "",
        detail=detail[:255],
    )
