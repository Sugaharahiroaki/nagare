from decimal import Decimal

from django.core import mail
from django.urls import reverse

from apps.automation import adapters
from apps.automation.models import AutomationFlow, AutomationRun, Notification
from apps.billing.models import InvoiceItem
from apps.customers.models import Organization
from apps.orders import services
from apps.orders.models import Order, SupplierOrder
from apps.products.models import CustomerPrice
from apps.products.services import get_price

from .base import NagareTestCase


class PriceTests(NagareTestCase):
    def test_price_priority_store_then_organization_then_list(self):
        self.assertEqual(get_price(self.store, self.filter), (Decimal("12800"), "標準価格"))
        CustomerPrice.objects.create(product=self.filter, organization=self.organization, price=Decimal("11800"))
        self.assertEqual(get_price(self.store, self.filter), (Decimal("11800"), "法人別価格"))
        CustomerPrice.objects.create(product=self.filter, store=self.store, price=Decimal("11200"))
        self.assertEqual(get_price(self.store, self.filter), (Decimal("11200"), "店舗別価格"))
        # ほかの店舗には店舗別価格は効かない
        other = self.make_store("駅前店", "S-0002")
        self.assertEqual(get_price(other, self.filter), (Decimal("11800"), "法人別価格"))


class OrderTests(NagareTestCase):
    def test_totals_use_decimal_and_round_tax_per_rate(self):
        totals = services.calculate_totals([(3, Decimal("12800"), Decimal("10.0"), Decimal("8300")),
                                            (1, Decimal("4805"), Decimal("10.0"), Decimal("3000"))])
        self.assertEqual(totals["subtotal"], Decimal("43205"))
        self.assertEqual(totals["tax"], Decimal("4321"))  # 4320.5 → 四捨五入
        self.assertEqual(totals["total"], Decimal("47526"))
        self.assertEqual(totals["cost_total"], Decimal("27900"))
        self.assertIsInstance(totals["total"], Decimal)

    def test_store_info_reflects_customer_master(self):
        CustomerPrice.objects.create(product=self.filter, store=self.store, price=Decimal("11200"))
        data = self.client.get(reverse("orders:store_info", args=[self.store.pk])).json()
        self.assertEqual(data["delivery"]["address"], "東京都みどり野市中央1-2-3")
        self.assertEqual(data["delivery"]["contact"], "担当 太郎")
        self.assertEqual(data["terms"]["closing"], "月末締め")
        prices = {row["id"]: row for row in data["prices"]}
        self.assertEqual(prices[self.filter.pk]["price"], 11200)
        self.assertEqual(prices[self.filter.pk]["price_kind"], "店舗別価格")
        self.assertEqual(prices[self.powder.pk]["price"], 4800)
        self.assertEqual(data["missing"], [])

    def test_create_order_from_screen(self):
        CustomerPrice.objects.create(product=self.filter, store=self.store, price=Decimal("11200"))
        response = self.client.post(reverse("orders:create"), {
            "store": self.store.pk, "channel": "line",
            "product": [self.filter.pk, self.powder.pk], "quantity": ["2", "1"], "unit_price": ["", "4800"],
            "delivery_postal_code": "000-0000", "delivery_address": "東京都みどり野市中央1-2-3",
            "delivery_contact": "担当 太郎", "delivery_phone": "000-0000-0002"})
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.number, "ORD-000001")
        self.assertEqual(order.status, Order.Status.RECEIVED)
        self.assertEqual(order.items.count(), 2)
        # 単価を空にすると、店舗別価格が自動で使われる
        self.assertEqual(order.items.get(product=self.filter).unit_price, Decimal("11200"))
        self.assertEqual(order.subtotal, Decimal("27200"))
        self.assertEqual(order.tax, Decimal("2720"))
        self.assertEqual(order.total, Decimal("29920"))
        self.assertEqual(order.cost_total, Decimal("19600"))

    def test_create_order_validation(self):
        response = self.client.post(reverse("orders:create"), {"store": "", "product": [""], "quantity": ["1"], "unit_price": [""]})
        self.assertContains(response, "お客様（店舗）を選んでください。")
        self.assertContains(response, "商品を1つ以上選んでください。")
        response = self.client.post(reverse("orders:create"), {
            "store": self.store.pk, "product": [self.filter.pk], "quantity": ["0"], "unit_price": [""]})
        self.assertContains(response, "数量は1以上の数字で入力してください。")
        self.assertEqual(Order.objects.count(), 0)


class AutomationTests(NagareTestCase):
    def make_order(self, store=None, **kwargs):
        return services.create_order(store or self.store, [{"product": self.filter, "quantity": 2}], **kwargs)

    def test_process_order_runs_common_flows_and_logs(self):
        order = self.make_order()
        result = services.process_order(order)
        order.refresh_from_db()
        self.assertEqual(result.status, "success")
        self.assertEqual(order.status, Order.Status.ORDERED)
        self.assertIsNotNone(order.verified_at)
        self.assertEqual(SupplierOrder.objects.get(order=order).status, SupplierOrder.Status.SENT)
        item = InvoiceItem.objects.get(order=order)
        self.assertEqual(item.invoice.total, order.total)
        codes = list(AutomationRun.objects.filter(order=order).order_by("id").values_list("flow__code", flat=True))
        self.assertEqual(codes, [AutomationFlow.ORDER_INTAKE, AutomationFlow.SUPPLIER_ORDER, AutomationFlow.INVOICE_CREATE])
        self.assertTrue(all(AutomationRun.objects.filter(order=order).values_list("is_demo", flat=True)))
        intake = AutomationRun.objects.get(order=order, flow__code=AutomationFlow.ORDER_INTAKE)
        self.assertIn("注文金額の計算", [step["label"] for step in intake.steps])

    def test_repeated_processing_does_not_duplicate(self):
        order = self.make_order()
        services.process_order(order)
        again = services.process_order(order)
        self.assertEqual(again.status, "already")
        self.client.post(reverse("orders:process", args=[order.pk]))
        self.assertEqual(SupplierOrder.objects.filter(order=order).count(), 1)
        self.assertEqual(InvoiceItem.objects.filter(order=order).count(), 1)
        self.assertEqual(AutomationRun.objects.filter(order=order).count(), 3)

    def test_missing_address_becomes_pending_and_appears_on_home(self):
        blank = {"postal_code": "", "address": "", "contact": "", "phone": ""}
        order = self.make_order(delivery=blank)
        response = self.client.post(reverse("orders:process", args=[order.pk]), follow=True)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEEDS_CHECK)
        self.assertContains(response, "確認が必要です")
        self.assertFalse(SupplierOrder.objects.filter(order=order).exists())
        self.assertFalse(InvoiceItem.objects.filter(order=order).exists())
        note = Notification.objects.get(order=order, kind=Notification.Kind.ADDRESS, is_resolved=False)
        run = AutomationRun.objects.get(order=order)
        self.assertEqual(run.result, "pending")
        self.assertTrue(run.can_retry)

        home = self.client.get(reverse("home"))
        self.assertContains(home, note.title)
        self.assertEqual(home.context["task_count"], 1)

        # 何度実行しても確認事項は増えない
        services.process_order(order)
        self.assertEqual(Notification.objects.filter(order=order, is_resolved=False).count(), 1)

        # 配送先を入力すると自動処理が再開し、確認事項が解消される
        self.client.post(reverse("orders:delivery", args=[order.pk]), {"delivery_address": "東京都みどり野市中央1-2-3"})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ORDERED)
        self.assertFalse(Notification.objects.filter(order=order, is_resolved=False).exists())
        self.assertEqual(SupplierOrder.objects.filter(order=order).count(), 1)

    def test_missing_terms_becomes_pending(self):
        organization = Organization.objects.create(code="C-0005", name="条件未設定の店", prefecture="東京都", city="A市", address="1-1")
        store = self.make_store("本店", "S-0005", organization=organization, complete=False, same_as_organization=True)
        order = self.make_order(store=store)
        result = services.process_order(order)
        self.assertEqual(result.status, "pending")
        self.assertTrue(Notification.objects.filter(order=order, kind=Notification.Kind.CUSTOMER_INFO).exists())

    def test_disabled_flow_and_per_store_setting(self):
        order = self.make_order()
        self.store.automation_settings.filter(flow__code=AutomationFlow.ORDER_INTAKE).update(is_enabled=False)
        self.assertEqual(services.process_order(order).status, "stopped")
        self.assertFalse(AutomationRun.objects.filter(order=order).exists())

    def test_demo_mode_sends_nothing_outside(self):
        gateways = adapters.get_gateways()
        for gateway in (gateways.supplier, gateways.notifier, gateways.accounting, gateways.shipping):
            self.assertTrue(type(gateway).__name__.startswith("Mock"))
        order = self.make_order()
        with self.settings(DEMO_MODE=False):  # False にしても外部送信は始まらない
            services.process_order(order)
            self.assertTrue(type(adapters.get_gateways().supplier).__name__.startswith("Mock"))
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(SupplierOrder.objects.get(order=order).is_demo)

    def test_shipping_steps_and_cancel(self):
        order = self.make_order()
        services.process_order(order)
        self.client.post(reverse("orders:ship", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.SHIPPED)
        self.assertTrue(order.shipment.tracking_number.startswith("DEMO-"))
        self.client.post(reverse("orders:deliver", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        # 発送済みの注文はキャンセルできない
        self.client.post(reverse("orders:cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)

        other = self.make_order()
        services.process_order(other)
        services.cancel_order(other)
        self.assertFalse(InvoiceItem.objects.filter(order=other).exists())

    def test_new_customer_is_processed_by_the_same_flows(self):
        """新しく登録したお客様の注文も、同じ共通フローでそのまま処理できる。"""
        self.client.post(reverse("customers:create"), {
            "org_name": "新しい店", "store_name": "本店", "status": "active", "price_tier": "standard",
            "prefecture": "東京都", "city": "A市", "address": "1-1", "same_as_organization": "on",
            "closing_day": "31", "payment_due": "next_month_end", "payment_method": "bank"})
        from apps.customers.models import Store
        store = Store.objects.get(organization__name="新しい店")
        flows_before = AutomationFlow.objects.count()
        order = self.make_order(store=store)
        self.assertEqual(order.delivery_address, "東京都A市1-1")
        self.assertEqual(services.process_order(order).status, "success")
        self.assertEqual(AutomationFlow.objects.count(), flows_before)
