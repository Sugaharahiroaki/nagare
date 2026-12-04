from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out

        from apps.audit.models import record

        def on_login(sender, request, user, **kwargs):
            record(user, "ログイン")

        def on_logout(sender, request, user, **kwargs):
            if user is not None:
                record(user, "ログアウト")

        user_logged_in.connect(on_login, weak=False, dispatch_uid="nagare_login")
        user_logged_out.connect(on_logout, weak=False, dispatch_uid="nagare_logout")
