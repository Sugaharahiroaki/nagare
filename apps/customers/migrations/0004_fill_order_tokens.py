import secrets

from django.db import migrations


def fill_tokens(apps, schema_editor):
    """登録済みの店舗に、注文ページのトークンを 1 件ずつ発行する。"""
    Store = apps.get_model("customers", "Store")
    for store in Store.objects.filter(order_token__isnull=True).iterator():
        store.order_token = secrets.token_urlsafe(24)
        store.save(update_fields=["order_token"])


class Migration(migrations.Migration):

    dependencies = [
        ('customers', '0003_order_page'),
    ]

    operations = [
        migrations.RunPython(fill_tokens, migrations.RunPython.noop),
    ]
