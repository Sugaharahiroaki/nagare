from django.db import models


class TimeStampedModel(models.Model):
    """作成日時・更新日時を持つ共通の基底モデル。"""

    created_at = models.DateTimeField("作成日時", auto_now_add=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        abstract = True
