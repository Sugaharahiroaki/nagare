from django import forms

from apps.core.forms import StyledFormMixin, date_field
from apps.products.models import Product
from apps.sales.models import SalesActivity

from .models import Organization, Store, TradingCondition

PREFECTURES = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
    "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県",
    "岐阜県", "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県",
    "鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県",
    "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]
PREFECTURE_CHOICES = [("", "選んでください")] + [(p, p) for p in PREFECTURES]
UNSET = [("", "あとで決める")]


def _char(label, max_length=120, **kwargs):
    return forms.CharField(label=label, max_length=max_length, required=False, **kwargs)


class CustomerForm(StyledFormMixin, forms.Form):
    """お客様の登録・編集フォーム。必須は「法人名（屋号）」と「店舗名」だけ。"""

    organization_id = forms.IntegerField(required=False, widget=forms.HiddenInput)

    # --- 基本情報 ---
    org_name = _char("法人名・屋号")
    org_name_kana = _char("法人名フリガナ", 160)
    store_name = forms.CharField(label="店舗名", max_length=120,
                                 error_messages={"required": "店舗名を入力してください。"})
    representative = _char("代表者名", 60)
    contact_name = _char("担当者名", 60)
    phone = _char("電話番号", 20, widget=forms.TextInput(attrs={"inputmode": "tel"}))
    mobile = _char("携帯電話番号", 20, widget=forms.TextInput(attrs={"inputmode": "tel"}))
    email = forms.EmailField(label="メールアドレス", required=False,
                             error_messages={"invalid": "メールアドレスの形を確認してください。"})

    # --- 所在地・配送先 ---
    postal_code = _char("郵便番号", 8, widget=forms.TextInput(attrs={"inputmode": "numeric", "placeholder": "例：000-0000"}))
    prefecture = forms.ChoiceField(label="都道府県", choices=PREFECTURE_CHOICES, required=False)
    city = _char("市区町村", 60)
    address = _char("番地")
    building = _char("建物名")
    same_as_organization = forms.BooleanField(label="配送先は、上の所在地と同じ", required=False, initial=True)
    delivery_postal_code = _char("配送先の郵便番号", 8, widget=forms.TextInput(attrs={"inputmode": "numeric"}))
    delivery_prefecture = forms.ChoiceField(label="配送先の都道府県", choices=PREFECTURE_CHOICES, required=False)
    delivery_city = _char("配送先の市区町村", 60)
    delivery_address = _char("配送先の番地")
    delivery_building = _char("配送先の建物名")
    delivery_contact = _char("配送先担当者", 60)
    delivery_phone = _char("配送先電話番号", 20, widget=forms.TextInput(attrs={"inputmode": "tel"}))

    # --- 導入情報 ---
    status = forms.ChoiceField(label="導入状況", choices=Store.Status.choices, initial=Store.Status.ACTIVE)
    installed_on = date_field("導入日")
    trial_start = date_field("お試し開始日")
    trial_end = date_field("お試し終了日")
    fryer_count = forms.IntegerField(label="フライヤー台数", required=False, min_value=0, max_value=999)
    fryer_oil_liters = forms.DecimalField(label="フライヤー油量（L）", required=False, min_value=0,
                                          max_digits=6, decimal_places=1)
    product = forms.ModelChoiceField(label="導入商品", queryset=Product.objects.none(), required=False,
                                     empty_label="あとで決める")
    filter_product = forms.ModelChoiceField(label="フィルター種類", queryset=Product.objects.none(),
                                            required=False, empty_label="あとで決める")
    monthly_usage = forms.IntegerField(label="1ヶ月の想定使用量（箱など）", required=False, min_value=0)
    reorder_cycle_days = forms.IntegerField(label="想定再注文周期（日）", required=False, min_value=1, max_value=365)

    # --- 取引条件 ---
    price_tier = forms.ChoiceField(label="販売価格区分", choices=TradingCondition.PriceTier.choices,
                                   initial=TradingCondition.PriceTier.STANDARD)
    special_product = forms.ModelChoiceField(label="特別価格にする商品", queryset=Product.objects.none(),
                                             required=False, empty_label="選んでください")
    special_price = forms.DecimalField(label="店舗別の販売単価（税抜・円）", required=False, min_value=0,
                                       max_digits=10, decimal_places=0)
    billing_name = _char("請求先（法人名と違う場合のみ）")
    closing_day = forms.TypedChoiceField(label="締め日", required=False, coerce=int, empty_value=None,
                                         choices=UNSET + TradingCondition.CLOSING_DAY_CHOICES)
    payment_due = forms.ChoiceField(label="支払期限", required=False,
                                    choices=UNSET + TradingCondition.PaymentDue.choices)
    payment_method = forms.ChoiceField(label="支払方法", required=False,
                                       choices=UNSET + TradingCondition.PaymentMethod.choices)
    shipping_terms = forms.ChoiceField(label="送料条件", required=False,
                                       choices=UNSET + TradingCondition.ShippingTerms.choices)

    # --- その他 ---
    referral_source = _char("紹介元")
    is_tomoni_referral = forms.BooleanField(label="TOMONI からの紹介店舗", required=False)
    note = forms.CharField(label="備考", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, store=None, **kwargs):
        self.store = store
        super().__init__(*args, **kwargs)
        active = Product.objects.filter(is_active=True)
        self.fields["product"].queryset = active.filter(category=Product.Category.MACHINE)
        self.fields["filter_product"].queryset = active.filter(category=Product.Category.FILTER)
        self.fields["special_product"].queryset = active
        self.organization = None

    def clean(self):
        data = super().clean()
        store = self.store
        org_id = data.get("organization_id")
        if store is not None:
            self.organization = store.organization
        elif org_id:
            self.organization = Organization.objects.filter(pk=org_id, is_active=True).first()
            if self.organization is None:
                raise forms.ValidationError("選んだ法人が見つかりません。もう一度選び直してください。")

        org_name = (data.get("org_name") or "").strip()
        new_org = self.organization is None
        if new_org or store is not None:
            if not org_name:
                self.add_error("org_name", "法人名または屋号を入力してください。")
            else:
                same = Organization.objects.filter(name=org_name)
                if store is not None:
                    same = same.exclude(pk=store.organization_id)
                if same.exists():
                    self.add_error(
                        "org_name",
                        "同じ名前の法人がすでに登録されています。"
                        "店舗を追加する場合は「登録済みの法人に店舗を追加する」から選んでください。",
                    )

        store_name = (data.get("store_name") or "").strip()
        if store_name and self.organization is not None:
            same = Store.objects.filter(organization=self.organization, name=store_name)
            if store is not None:
                same = same.exclude(pk=store.pk)
            if same.exists():
                self.add_error("store_name", "この法人には、同じ名前の店舗がすでに登録されています。")

        start, end = data.get("trial_start"), data.get("trial_end")
        if start and end and end < start:
            self.add_error("trial_end", "お試し終了日は、開始日より後の日付にしてください。")

        if data.get("special_price") is not None and not data.get("special_product"):
            if data.get("filter_product"):
                data["special_product"] = data["filter_product"]
            else:
                self.add_error("special_product", "特別価格にする商品を選んでください。")
        return data


class ActivityForm(StyledFormMixin, forms.ModelForm):
    activity_date = date_field("対応日", required=True)

    class Meta:
        model = SalesActivity
        fields = ["activity_date", "kind", "summary", "staff"]
        widgets = {"summary": forms.Textarea(attrs={"rows": 3})}
