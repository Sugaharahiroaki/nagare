from django.db import migrations
from django.db.models import OuterRef, Subquery


def fill_product_names(apps, schema_editor):
    """これまでの注文明細に、いまの商品名を「注文時点の商品名」として写す。"""
    OrderItem = apps.get_model("orders", "OrderItem")
    Product = apps.get_model("products", "Product")
    name = Product.objects.filter(pk=OuterRef("product_id")).values("name")[:1]
    OrderItem.objects.filter(product_name="").update(product_name=Subquery(name))


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0002_order_page'),
        ('products', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(fill_product_names, migrations.RunPython.noop),
    ]
