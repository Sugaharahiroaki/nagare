import apps.customers.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('customers', '0004_fill_order_tokens'),
    ]

    operations = [
        migrations.AlterField(
            model_name='store',
            name='order_token',
            field=models.CharField(default=apps.customers.models.generate_order_token, editable=False, max_length=64, unique=True, verbose_name='注文ページのトークン'),
        ),
    ]
