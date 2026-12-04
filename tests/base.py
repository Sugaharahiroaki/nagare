"""テスト共通の準備。"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.automation.services import enroll_store
from apps.customers.models import Installation, Organization, Store, TradingCondition
from apps.products.models import Product


class NagareTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("tester", password="test-pass-12345", last_name="植田")
        cls.filter = Product.objects.create(
            code="F01", name="専用フィルター", category="filter", unit="箱",
            list_price=Decimal("12800"), cost_price=Decimal("8300"))
        cls.powder = Product.objects.create(
            code="C01", name="ろ過助剤", category="consumable", unit="袋",
            list_price=Decimal("4800"), cost_price=Decimal("3000"))
        cls.machine = Product.objects.create(
            code="M01", name="エコレ本体", category="machine", unit="台",
            list_price=Decimal("298000"), cost_price=Decimal("208000"))
        cls.organization = Organization.objects.create(
            code="C-0001", name="テスト食堂", postal_code="000-0000", prefecture="東京都",
            city="みどり野市", address="中央1-2-3", phone="000-0000-0001")
        cls.store = cls.make_store("本店", "S-0001")

    @classmethod
    def make_store(cls, name, code, organization=None, complete=True, **kwargs):
        store = Store.objects.create(
            organization=organization or cls.organization, code=code, name=name,
            status=kwargs.pop("status", Store.Status.ACTIVE),
            same_as_organization=kwargs.pop("same_as_organization", complete),
            contact_name="担当 太郎", phone="000-0000-0002", **kwargs)
        if complete:
            TradingCondition.objects.create(
                store=store, closing_day=31, payment_due="next_month_end", payment_method="bank")
        else:
            TradingCondition.objects.create(store=store)
        Installation.objects.create(store=store)
        enroll_store(store)
        return store

    def setUp(self):
        self.client.force_login(self.user)
