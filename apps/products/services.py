"""販売価格の決定。優先順位：店舗別価格 → 法人別価格 → 標準販売価格。"""
from .models import CustomerPrice, Product


def get_price(store, product):
    """(単価, 価格の種類) を返す。"""
    special = CustomerPrice.objects.filter(product=product, store=store).first()
    if special:
        return special.price, "店舗別価格"
    special = CustomerPrice.objects.filter(product=product, organization_id=store.organization_id).first()
    if special:
        return special.price, "法人別価格"
    return product.list_price, "標準価格"


def price_table_for_store(store):
    """注文画面用：有効な全商品の単価一覧。"""
    store_prices = {p.product_id: p.price for p in CustomerPrice.objects.filter(store=store)}
    org_prices = {
        p.product_id: p.price for p in CustomerPrice.objects.filter(organization_id=store.organization_id)
    }
    rows = []
    for product in Product.objects.filter(is_active=True):
        if product.id in store_prices:
            price, kind = store_prices[product.id], "店舗別価格"
        elif product.id in org_prices:
            price, kind = org_prices[product.id], "法人別価格"
        else:
            price, kind = product.list_price, "標準価格"
        rows.append({
            "id": product.id, "name": product.name, "unit": product.unit,
            "price": int(price), "price_kind": kind, "tax_rate": str(product.tax_rate),
            "category": product.get_category_display(),
        })
    return rows
