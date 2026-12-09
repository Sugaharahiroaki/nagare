from django.apps import AppConfig


class PortalConfig(AppConfig):
    """注文ページ（お客様が専用URLや LINE から自分で注文する画面）。"""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.portal"
    verbose_name = "注文ページ"
