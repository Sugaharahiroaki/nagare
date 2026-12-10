from django.apps import AppConfig


class PushConfig(AppConfig):
    """スマホやパソコンへのプッシュ通知（アプリを開いていなくても届くお知らせ）。"""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.push"
    verbose_name = "プッシュ通知"
