import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class TimeStampedModel(models.Model):
    """作成日時・更新日時を持つ共通の基底モデル。"""

    created_at = models.DateTimeField("作成日時", auto_now_add=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        abstract = True


class CompanyProfile(TimeStampedModel):
    """自社（NAGARE を使う会社）の情報。請求書・受付メール・画面の表示に使う。1 件だけ持つ。

    まだ登録していない間は、環境変数（settings.BRAND）の値を初期値として使う。
    """

    class AccountType(models.TextChoices):
        ORDINARY = "ordinary", "普通"
        CURRENT = "current", "当座"

    name = models.CharField("会社名", max_length=120)
    short_name = models.CharField("短い呼び名", max_length=40, blank=True, help_text="メールの件名などに使います。例：蔵屋")
    representative = models.CharField("代表者名", max_length=60, blank=True)
    postal_code = models.CharField("郵便番号", max_length=8, blank=True)
    address = models.CharField("住所", max_length=255, blank=True)
    phone = models.CharField("電話番号", max_length=20, blank=True)
    fax = models.CharField("FAX番号", max_length=20, blank=True)
    email = models.EmailField("メールアドレス", blank=True)
    invoice_number = models.CharField(
        "インボイス登録番号", max_length=20, blank=True, help_text="T＋数字13桁。例：T1234567890123")
    bank_name = models.CharField("銀行名", max_length=60, blank=True)
    bank_branch = models.CharField("支店名", max_length=60, blank=True)
    bank_account_type = models.CharField(
        "口座種別", max_length=10, choices=AccountType.choices, default=AccountType.ORDINARY)
    bank_account_number = models.CharField("口座番号", max_length=10, blank=True)
    bank_account_holder = models.CharField("口座名義", max_length=120, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "会社情報"

    def __str__(self):
        return self.name

    @classmethod
    def load(cls):
        """登録済みの会社情報。未登録なら、環境変数の値を入れた（未保存の）ものを返す。"""
        profile = cls.objects.filter(pk=1).first()
        if profile is None:
            brand = settings.BRAND
            profile = cls(pk=1, name=brand["client_name"], short_name=brand["client_short_name"],
                          postal_code=brand["client_postal_code"], address=brand["client_address"],
                          phone=brand["client_phone"])
        return profile

    def clean(self):
        number = re.sub(r"[\s\-－ー]", "", self.invoice_number or "").upper().replace("Ｔ", "T")
        number = number.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
        if number and not re.fullmatch(r"T\d{13}", number):
            raise ValidationError({"invoice_number": "インボイス登録番号は、T と数字13桁で入力してください。"})
        self.invoice_number = number

    def save(self, *args, **kwargs):
        self.pk = 1  # 1 件だけ
        super().save(*args, **kwargs)

    @property
    def has_bank_account(self):
        return bool(self.bank_name and self.bank_account_number)

    @property
    def bank_info(self):
        """請求書に出す振込先。口座が未登録の間は、環境変数の文言を出す。"""
        if not self.has_bank_account:
            return settings.BRAND["client_bank_info"]
        parts = [self.bank_name, self.bank_branch, f"{self.get_bank_account_type_display()} {self.bank_account_number}"]
        text = "　".join(p for p in parts if p)
        return f"{text}　{self.bank_account_holder}" if self.bank_account_holder else text

    def as_brand(self):
        """テンプレートの brand.client_… に上書きする値。"""
        return {
            "client_name": self.name, "client_short_name": self.short_name or self.name,
            "client_representative": self.representative,
            "client_postal_code": self.postal_code, "client_address": self.address,
            "client_phone": self.phone, "client_fax": self.fax, "client_email": self.email,
            "client_invoice_number": self.invoice_number, "client_bank_info": self.bank_info,
        }
