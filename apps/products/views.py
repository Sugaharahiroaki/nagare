from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.models import record

from .forms import CustomerPriceForm, ProductForm
from .models import CustomerPrice, Product


def product_list(request):
    products = Product.objects.annotate(special_count=Count("customer_prices"))
    return render(request, "products/list.html", {"products": products})


def product_edit(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, instance=product)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        record(request.user, "商品を変更" if product else "商品を登録", saved)
        messages.success(request, f"商品「{saved.name}」を保存しました。")
        return redirect("products:edit", pk=saved.pk) if product else redirect("products:list")
    return render(request, "products/form.html", {
        "form": form, "product": product,
        "price_form": CustomerPriceForm() if product else None,
        "special_prices": product.customer_prices.select_related("organization", "store__organization")
        if product else [],
    })


@require_POST
def price_add(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = CustomerPriceForm(request.POST)
    if form.is_valid():
        price = form.save(product)
        record(request.user, "特別価格を設定", product, f"{price.store or price.organization}：{int(price.price):,}円")
        messages.success(request, "特別価格を保存しました。次の注文から自動で反映されます。")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("products:edit", pk=product.pk)


@require_POST
def price_delete(request, pk, price_id):
    price = get_object_or_404(CustomerPrice, pk=price_id, product_id=pk)
    record(request.user, "特別価格を削除", price.product, str(price.store or price.organization))
    price.delete()
    messages.success(request, "特別価格を削除しました。")
    return redirect("products:edit", pk=pk)
