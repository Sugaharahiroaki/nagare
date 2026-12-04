import datetime as dt
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.billing import services
from apps.billing.models import Invoice
from apps.orders import services as order_services

from .base import NagareTestCase


class BillingPeriodTests(NagareTestCase):
    def test_billing_period(self):
        self.assertEqual(services.billing_period(dt.date(2026, 12, 8), 31), (dt.date(2026, 12, 1), dt.date(2026, 12, 31)))
        self.assertEqual(services.billing_period(dt.date(2026, 12, 8), 20), (dt.date(2026, 11, 21), dt.date(2026, 12, 20)))
        self.assertEqual(services.billing_period(dt.date(2026, 12, 25), 20), (dt.date(2026, 12, 21), dt.date(2027, 1, 20)))
        self.assertEqual(services.billing_period(dt.date(2027, 2, 10), None), (dt.date(2027, 2, 1), dt.date(2027, 2, 28)))

    def test_due_date(self):
        self.assertEqual(services.due_date_for(dt.date(2026, 12, 31), "next_month_end"), dt.date(2027, 1, 31))
        self.assertEqual(services.due_date_for(dt.date(2026, 12, 20), "next_month_10"), dt.date(2027, 1, 10))
        self.assertEqual(services.due_date_for(dt.date(2027, 1, 31), "next_month_end"), dt.date(2027, 2, 28))


class InvoiceTests(NagareTestCase):
    def make_invoice(self):
        second = self.make_store("駅前店", "S-0002")
        for store in (self.store, second):
            order = order_services.create_order(store, [{"product": self.filter, "quantity": 1}])
            order_services.process_order(order)
        return Invoice.objects.get()

    def test_orders_of_multiple_stores_are_billed_together(self):
        invoice = self.make_invoice()
        self.assertEqual(invoice.organization, self.organization)
        self.assertEqual(invoice.items.count(), 2)
        self.assertEqual(invoice.total, Decimal("28160"))
        self.assertEqual(invoice.status, Invoice.Status.DRAFT)

    def test_issue_and_payments_update_status_and_balance(self):
        invoice = self.make_invoice()
        with self.assertRaises(ValidationError):
            services.register_payment(invoice, Decimal("1000"))  # 未発行には入金できない

        self.client.post(reverse("billing:issue", args=[invoice.pk]))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.ISSUED)
        self.assertIsNotNone(invoice.issue_date)
        # 2回発行しても変わらない
        _, issued_again = services.issue_invoice(invoice)
        self.assertFalse(issued_again)

        self.client.post(reverse("billing:pay", args=[invoice.pk]), {
            "amount": "10000", "paid_on": dt.date.today().isoformat(), "method": "銀行振込"})
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PARTIAL)
        self.assertEqual(invoice.balance, Decimal("18160"))

        with self.assertRaises(ValidationError):
            services.register_payment(invoice, Decimal("18161"))  # 残高を超える入金は不可

        services.register_payment(invoice, Decimal("18160"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        self.assertEqual(invoice.balance, Decimal("0"))
        self.assertEqual(invoice.payments.count(), 2)

    def test_overdue_invoice_appears_as_task(self):
        invoice = self.make_invoice()
        services.issue_invoice(invoice)
        Invoice.objects.filter(pk=invoice.pk).update(due_date=dt.date.today() - dt.timedelta(days=1))
        home = self.client.get(reverse("home"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.OVERDUE)
        self.assertContains(home, "支払期限を過ぎた請求")
        services.register_payment(invoice, invoice.balance)
        self.assertEqual(self.client.get(reverse("home")).context["task_count"], 0)

    def test_print_preview_is_marked_as_demo(self):
        invoice = self.make_invoice()
        response = self.client.get(reverse("billing:print", args=[invoice.pk]))
        self.assertContains(response, "DEMO・正式な請求書ではありません")
