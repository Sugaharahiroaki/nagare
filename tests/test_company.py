"""会社情報（設定 → 会社情報）のテスト。"""
from django.core import mail
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.core.models import CompanyProfile
from apps.customers.models import Store
from apps.orders import services as order_services
from apps.portal import services as portal_services

from .base import NagareTestCase

DATA = {
    "name": "有限会社蔵屋", "short_name": "蔵屋", "representative": "植田 太郎",
    "postal_code": "123-4567", "address": "東京都みどり野市中央9-9-9", "phone": "03-1234-5678",
    "fax": "03-1234-5679", "email": "info@example.com", "invoice_number": "t-1234567890123",
    "bank_name": "みどり銀行", "bank_branch": "中央支店", "bank_account_type": "ordinary",
    "bank_account_number": "1234567", "bank_account_holder": "ユ）クラヤ",
}


class CompanyProfileTests(NagareTestCase):
    def test_defaults_come_from_environment_until_registered(self):
        self.assertEqual(CompanyProfile.objects.count(), 0)
        page = self.client.get(reverse("settings"))
        self.assertContains(page, "有限会社蔵屋")
        self.assertContains(page, reverse("company_edit"))
        self.assertContains(self.client.get(reverse("company_edit")), 'value="有限会社蔵屋"')

    def test_register_and_change(self):
        response = self.client.post(reverse("company_edit"), DATA)
        self.assertRedirects(response, reverse("settings"))
        company = CompanyProfile.objects.get()
        self.assertEqual(company.invoice_number, "T1234567890123")  # 小文字・ハイフン入りでも整えて保存
        self.assertEqual(company.bank_info, "みどり銀行　中央支店　普通 1234567　ユ）クラヤ")
        self.assertTrue(AuditLog.objects.filter(action="会社情報を変更").exists())
        page = self.client.get(reverse("settings"))
        for text in ("東京都みどり野市中央9-9-9", "T1234567890123", "みどり銀行", "info@example.com"):
            self.assertContains(page, text)
        # 2回保存しても 1 件のまま
        self.client.post(reverse("company_edit"), {**DATA, "phone": "03-0000-1111"})
        self.assertEqual(CompanyProfile.objects.get().phone, "03-0000-1111")

    def test_validation(self):
        response = self.client.post(reverse("company_edit"), {**DATA, "name": "", "invoice_number": "T12345"})
        self.assertContains(response, "会社名を入力してください。")
        self.assertContains(response, "インボイス登録番号は、T と数字13桁で入力してください。")
        self.assertEqual(CompanyProfile.objects.count(), 0)

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("company_edit")).status_code, 302)

    def test_invoice_shows_registered_company(self):
        self.client.post(reverse("company_edit"), DATA)
        order = order_services.create_order(self.store, [{"product": self.filter, "quantity": 1}])
        order_services.process_order(order)
        invoice = Invoice.objects.get()
        with self.settings(DEMO_MODE=False):
            page = self.client.get(reverse("billing:print", args=[invoice.pk]))
        for text in ("有限会社蔵屋", "〒123-4567", "東京都みどり野市中央9-9-9", "電話 03-1234-5678", "FAX 03-1234-5679",
                     "登録番号：T1234567890123", "みどり銀行　中央支店　普通 1234567　ユ）クラヤ"):
            self.assertContains(page, text)
        self.assertNotContains(page, "正式な請求書ではありません")
        self.assertNotContains(page, "デモ版が作成した見本")
        with self.settings(DEMO_MODE=True):
            self.assertContains(self.client.get(reverse("billing:print", args=[invoice.pk])), "正式な請求書ではありません")

    def test_receipt_mail_uses_registered_company(self):
        self.client.post(reverse("company_edit"), DATA)
        Store.objects.filter(pk=self.store.pk).update(email="honten@example.com")
        self.store.refresh_from_db()
        cart = portal_services.read_cart(self.store, {f"qty_{self.filter.pk}": "1"})
        order, _ = portal_services.place_order(self.store, cart, channel="web", key=portal_services.new_key())
        portal_services.send_receipt_email(order)
        message = mail.outbox[0]
        self.assertTrue(message.subject.startswith("【蔵屋】"))
        self.assertIn("電話：03-1234-5678", message.body)
        self.assertIn("メール：info@example.com", message.body)


class QualifiedInvoiceTests(NagareTestCase):
    """インボイス（適格請求書）としての記載。"""

    def test_tax_is_rounded_once_per_rate_and_shown_by_rate(self):
        from decimal import Decimal

        from apps.billing import services as billing_services
        from apps.products.models import Product

        food = Product.objects.create(code="X08", name="食用油", category="other", unit="缶",
                                      list_price=Decimal("1005"), cost_price=Decimal("700"), tax_rate=Decimal("8.0"))
        odd = Product.objects.create(code="X10", name="端数の商品", category="other", unit="個",
                                     list_price=Decimal("105"), cost_price=Decimal("50"))
        # 105円×10% = 10.5円。注文ごとに丸めると 11円×3 = 33円だが、請求書単位では 315円×10% = 31.5 → 32円
        for _ in range(3):
            order = order_services.create_order(self.store, [{"product": odd, "quantity": 1}, {"product": food, "quantity": 1}])
            order_services.process_order(order)
        invoice = Invoice.objects.get()
        rows = billing_services.tax_breakdown(invoice)
        self.assertEqual([(r["rate"], r["taxable"], r["tax"], r["reduced"]) for r in rows],
                         [(Decimal("10.0"), Decimal("315"), Decimal("32"), False),
                          (Decimal("8.0"), Decimal("3015"), Decimal("241"), True)])
        self.assertEqual((invoice.subtotal, invoice.tax, invoice.total), (Decimal("3330"), Decimal("273"), Decimal("3603")))

        self.client.post(reverse("company_edit"), DATA)
        page = self.client.get(reverse("billing:print", args=[invoice.pk]))
        for text in ("10%対象（税抜）", "消費税（10%）", "8%対象（税抜）", "消費税（8%）", "食用油 ※",
                     "※ は軽減税率（8%）の対象です。", "登録番号：T1234567890123", "テスト食堂 御中"):
            self.assertContains(page, text)
        billing_services.issue_invoice(invoice)
        invoice.refresh_from_db()
        self.assertEqual(invoice.total, Decimal("3603"))
