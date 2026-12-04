from django import forms

from apps.core.forms import StyledFormMixin
from apps.customers.models import Organization, Store

from .models import CustomerPrice, Product


class ProductForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["code", "name", "category", "unit", "list_price", "cost_price", "tax_rate", "maker",
                  "is_active", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 3})}
        labels = {"is_active": "この商品を注文画面に表示する（有効）"}


class CustomerPriceForm(StyledFormMixin, forms.Form):
    """特別価格の登録。法人か店舗のどちらかを選ぶ。"""

    organization = forms.ModelChoiceField(
        label="法人全体に設定", queryset=Organization.objects.filter(is_active=True), required=False,
        empty_label="（法人を選ぶ）")
    store = forms.ModelChoiceField(
        label="店舗だけに設定", queryset=Store.objects.filter(is_deleted=False).select_related("organization"),
        required=False, empty_label="（店舗を選ぶ）")
    price = forms.DecimalField(label="特別価格（税抜・円）", min_value=0, max_digits=10, decimal_places=0)

    def clean(self):
        data = super().clean()
        if bool(data.get("organization")) == bool(data.get("store")):
            raise forms.ValidationError("「法人全体」か「店舗だけ」のどちらか一方を選んでください。")
        return data

    def save(self, product):
        data = self.cleaned_data
        target = {"store": data["store"]} if data.get("store") else {"organization": data["organization"]}
        price, _ = CustomerPrice.objects.update_or_create(product=product, defaults={"price": data["price"]}, **target)
        return price
