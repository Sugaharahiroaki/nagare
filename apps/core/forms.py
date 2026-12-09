from django import forms

from .models import CompanyProfile


class StyledFormMixin:
    """入力欄に Bootstrap の見た目を付ける。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for form_field in self.fields.values():
            widget = form_field.widget
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()


class CompanyProfileForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = CompanyProfile
        fields = ["name", "short_name", "representative", "postal_code", "address", "phone", "fax", "email",
                  "invoice_number", "bank_name", "bank_branch", "bank_account_type", "bank_account_number",
                  "bank_account_holder"]
        error_messages = {"name": {"required": "会社名を入力してください。"},
                          "email": {"invalid": "メールアドレスの形を確認してください。"}}
        widgets = {
            "postal_code": forms.TextInput(attrs={"inputmode": "numeric", "placeholder": "例：000-0000"}),
            "phone": forms.TextInput(attrs={"inputmode": "tel"}),
            "fax": forms.TextInput(attrs={"inputmode": "tel"}),
            "invoice_number": forms.TextInput(attrs={"placeholder": "例：T1234567890123", "maxlength": 20}),
            "bank_account_number": forms.TextInput(attrs={"inputmode": "numeric"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 全角やハイフン入りでも受け付けて、保存時に整える（models.CompanyProfile.clean）
        self.fields["invoice_number"].max_length = 20
        self.fields["invoice_number"].validators = []


def date_field(label, required=False, **kwargs):
    return forms.DateField(
        label=label, required=required,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), **kwargs,
    )
