import datetime as dt
from io import StringIO

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.automation.models import Notification
from apps.customers.models import Organization, Store
from apps.orders import services as order_services
from apps.orders.models import Order
from apps.products.models import Product

from .base import NagareTestCase

PAGES = [
    "home", "customers:list", "customers:create", "orders:list", "orders:create", "products:list",
    "products:create", "billing:list", "sales:list", "analytics:index", "automation:index",
    "automation:logs", "automation:tasks", "audit:list", "settings",
]


class AccessTests(TestCase):
    def test_login_required_everywhere(self):
        for name in PAGES:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn(reverse("login"), response["Location"], name)

    @override_settings(RELEASE_COMMIT="0123abc")
    def test_version_is_public_and_returns_only_the_commit(self):
        response = self.client.get(reverse("version"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), "0123abc")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.post(reverse("version")).status_code, 405)

    def test_home_screen_icons_are_offered_before_login(self):
        login_page = self.client.get(reverse("login")).content.decode()
        self.assertIn('rel="apple-touch-icon"', login_page)
        self.assertIn(reverse("manifest"), login_page)

        manifest = self.client.get(reverse("manifest"))
        self.assertEqual(manifest.status_code, 200)
        for icon in manifest.json()["icons"]:
            self.assertIsNotNone(finders.find(icon["src"].removeprefix(settings.STATIC_URL).lstrip("/")), icon["src"])

    def test_admin_requires_login(self):
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])

    def test_login_and_logout(self):
        from django.contrib.auth import get_user_model
        get_user_model().objects.create_user("kuraya", password="correct-horse-123", last_name="植田")
        page = self.client.get(reverse("login"))
        self.assertContains(page, "ログインする")
        bad = self.client.post(reverse("login"), {"username": "kuraya", "password": "wrong"})
        self.assertContains(bad, "正しくありません")
        good = self.client.post(reverse("login"), {"username": "kuraya", "password": "correct-horse-123"})
        self.assertRedirects(good, reverse("home"))
        self.assertContains(self.client.get(reverse("home")), "植田様")
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("home")).status_code, 302)


class PageTests(NagareTestCase):
    def test_logout_and_changes_require_post(self):
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertEqual(self.client.get(reverse("customers:deactivate", args=[self.store.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("automation:toggle", args=[1])).status_code, 405)

    def test_all_pages_render(self):
        order = order_services.create_order(self.store, [{"product": self.filter, "quantity": 1}])
        order_services.process_order(order)
        for name in PAGES:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)
            self.assertContains(response, "デモ版")
            self.assertContains(response, "Powered by TOMONI")
        detail_pages = [
            self.store.get_absolute_url(), reverse("customers:edit", args=[self.store.pk]),
            order.get_absolute_url(), order.invoice_item.invoice.get_absolute_url(),
            reverse("sales:edit", args=[self.store.pk]), reverse("products:edit", args=[self.filter.pk]),
        ]
        for url in detail_pages:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for period in ("this_month", "last_month", "3m", "6m", "12m", "unknown"):
            self.assertEqual(self.client.get(reverse("analytics:index"), {"period": period}).status_code, 200)

    def test_home_reflects_orders(self):
        home = self.client.get(reverse("home"))
        self.assertEqual(home.context["today_orders"], 0)
        self.assertEqual(home.context["active_stores"], 1)
        order = order_services.create_order(self.store, [{"product": self.filter, "quantity": 2}])
        order_services.process_order(order)
        home = self.client.get(reverse("home"))
        self.assertEqual(home.context["today_orders"], 1)
        self.assertEqual(home.context["month"]["sales"], 25600)
        self.assertEqual(home.context["month"]["profit"], 9000)
        self.assertEqual(home.context["automation"]["total"], 3)
        # キャンセルした注文は売上に含めない
        order_services.cancel_order(order)
        self.assertEqual(self.client.get(reverse("home")).context["month"]["sales"], 0)

    def test_date_based_checks(self):
        today = timezone.localdate()
        trial = self.make_store("お試し店", "S-0002", status=Store.Status.TRIAL)
        trial.installation.trial_end = today + dt.timedelta(days=3)
        trial.installation.save()
        prospect = self.make_store("商談店", "S-0003", status=Store.Status.NEGOTIATING,
                                   next_action_on=today - dt.timedelta(days=1))
        self.store.installation.installed_on = today - dt.timedelta(days=100)
        self.store.installation.save()
        self.client.get(reverse("home"))
        kinds = set(Notification.objects.filter(is_resolved=False).values_list("kind", flat=True))
        self.assertEqual(kinds, {"trial_end", "sales_follow", "no_order"})
        # 何度表示しても増えない
        self.client.get(reverse("home"))
        self.assertEqual(Notification.objects.filter(is_resolved=False).count(), 3)
        # 営業状況を進めると確認事項が消える
        self.client.post(reverse("sales:edit", args=[prospect.pk]), {
            "sales_stage": "trial", "next_action_on": (today + dt.timedelta(days=7)).isoformat()})
        prospect.refresh_from_db()
        self.assertEqual(prospect.status, Store.Status.TRIAL)
        self.client.get(reverse("home"))
        self.assertFalse(Notification.objects.filter(kind="sales_follow", is_resolved=False).exists())

    def test_product_master_and_special_price(self):
        response = self.client.post(reverse("products:create"), {
            "code": "X01", "name": "新商品", "category": "other", "unit": "個", "list_price": "1000",
            "cost_price": "600", "tax_rate": "10.0", "is_active": "on"})
        self.assertRedirects(response, reverse("products:list"))
        product = Product.objects.get(code="X01")
        self.client.post(reverse("products:price_add", args=[product.pk]), {"store": self.store.pk, "price": "900"})
        self.assertEqual(product.customer_prices.get().price, 900)

    def test_user_input_is_escaped(self):
        organization = Organization.objects.create(code="C-0099", name="<script>alert(1)</script>")
        self.make_store("本店", "S-0099", organization=organization)
        response = self.client.get(reverse("customers:list"))
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")


class DemoCommandTests(TestCase):
    def test_reset_requires_confirmation_and_demo_environment(self):
        with self.assertRaises(CommandError):
            call_command("reset_demo", stdout=StringIO())
        with override_settings(DEMO_ENVIRONMENT=False), self.assertRaises(CommandError):
            call_command("reset_demo", "--yes", stdout=StringIO())

    def test_seed_and_reset(self):
        call_command("seed_demo", "--skip-user", stdout=StringIO())
        self.assertEqual(Organization.objects.count(), 20)
        self.assertEqual(Store.objects.count(), 48)
        self.assertEqual(Store.objects.filter(status="active").count(), 35)
        self.assertEqual(Store.objects.filter(status="trial").count(), 8)
        self.assertTrue(5 <= Product.objects.count() <= 8)
        open_tasks = Notification.objects.filter(is_resolved=False).count()
        self.assertTrue(3 <= open_tasks <= 5, open_tasks)
        self.assertTrue(Order.objects.filter(status="needs_check").exists())
        # 実在の連絡先を使わない
        self.assertFalse(Organization.objects.exclude(email__endswith=".example.com").exists())
        self.assertFalse(Organization.objects.exclude(phone__startswith="000-").exists())
        # 二重投入はできない
        with self.assertRaises(CommandError):
            call_command("seed_demo", "--skip-user", stdout=StringIO())

        self.assertTrue(settings.DEMO_ENVIRONMENT)
        call_command("reset_demo", "--yes", stdout=StringIO())
        self.assertEqual(Organization.objects.count(), 0)
        self.assertEqual(Order.objects.count(), 0)
