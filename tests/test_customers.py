from django.urls import reverse

from apps.audit.models import AuditLog
from apps.automation.models import AutomationFlow, AutomationRun, Notification
from apps.customers.models import Organization, Store
from apps.products.models import CustomerPrice
from apps.sales.models import FollowUpTask

from .base import NagareTestCase


def form_data(**overrides):
    data = {
        "org_name": "新規からあげ店", "org_name_kana": "シンキカラアゲテン", "store_name": "本店",
        "contact_name": "山田 花子", "phone": "000-1111-2222", "email": "test@example.com",
        "postal_code": "000-0001", "prefecture": "東京都", "city": "さくら台市", "address": "本町1-1-1",
        "same_as_organization": "on", "status": "active", "price_tier": "standard",
        "closing_day": "31", "payment_due": "next_month_end", "payment_method": "bank",
    }
    data.update(overrides)
    return data


class CustomerRegistrationTests(NagareTestCase):
    def test_register_new_customer_prepares_everything(self):
        response = self.client.post(reverse("customers:create"), form_data(reorder_cycle_days="28"))
        store = Store.objects.get(name="本店", organization__name="新規からあげ店")
        self.assertRedirects(response, reverse("customers:registered", args=[store.pk]))

        # 顧客番号・店舗番号の自動発行
        self.assertEqual(store.organization.code, "C-0002")
        self.assertEqual(store.code, "S-0002")
        # 取引条件・導入情報の保存
        self.assertTrue(store.trading_condition.is_complete)
        self.assertIsNotNone(store.installation.installed_on)
        # 全共通フローの対象になる（顧客ごとの個別フローは作らない）
        self.assertEqual(store.automation_settings.count(), len(AutomationFlow.DEFAULTS))
        self.assertEqual(AutomationFlow.objects.count(), len(AutomationFlow.DEFAULTS))
        # フォロー予定・自動化ログ・操作履歴
        self.assertEqual(FollowUpTask.objects.filter(store=store).count(), 3)
        run = AutomationRun.objects.get(flow__code=AutomationFlow.CUSTOMER_ONBOARDING, store=store)
        self.assertEqual(run.result, "success")
        self.assertTrue(run.is_demo)
        self.assertTrue(AuditLog.objects.filter(action="お客様を登録").exists())
        # 情報がそろっていれば確認事項は作られない
        self.assertFalse(Notification.objects.filter(store=store).exists())

        page = self.client.get(reverse("customers:registered", args=[store.pk]))
        self.assertContains(page, "お客様の登録が完了しました")
        self.assertContains(page, "デモ設定済み")

    def test_only_name_fields_are_required_and_missing_info_becomes_pending(self):
        response = self.client.post(reverse("customers:create"), {
            "org_name": "最小限の店", "store_name": "本店", "status": "active", "price_tier": "standard"})
        store = Store.objects.get(organization__name="最小限の店")
        self.assertEqual(response.status_code, 302)
        note = Notification.objects.get(store=store, kind=Notification.Kind.CUSTOMER_INFO)
        self.assertFalse(note.is_resolved)
        page = self.client.get(reverse("customers:registered", args=[store.pk]))
        self.assertContains(page, "確認待ち")

        # 情報を補うと確認事項が消える
        self.client.post(reverse("customers:edit", args=[store.pk]), form_data(org_name="最小限の店"))
        note.refresh_from_db()
        self.assertTrue(note.is_resolved)

    def test_required_fields(self):
        response = self.client.post(reverse("customers:create"), {"status": "active", "price_tier": "standard"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "法人名または屋号を入力してください。")

    def test_single_account_customer_needs_no_store_name(self):
        """店舗が1つだけのお客様は、店舗名なしで登録でき、法人名だけで表示される。"""
        data = {"org_name": "有限会社ひとつ屋", "store_name": "", "status": "active", "price_tier": "standard"}
        self.client.post(reverse("customers:create"), data)
        store = Store.objects.get(organization__name="有限会社ひとつ屋")
        self.assertEqual((store.name, store.display_name, str(store)), ("", "有限会社ひとつ屋", "有限会社ひとつ屋"))
        self.assertContains(self.client.get(reverse("portal:form", args=[store.order_token])), "有限会社ひとつ屋 様")
        # 同じ法人に、店舗名のない登録をもう1つは作れない
        response = self.client.post(reverse("customers:create"), {**data, "organization_id": store.organization_id, "org_name": ""})
        self.assertContains(response, "この法人には店舗名のない登録がすでにあります。")
        self.assertEqual(Store.objects.filter(organization=store.organization).count(), 1)

    def test_add_store_to_existing_organization(self):
        before = Organization.objects.count()
        response = self.client.post(reverse("customers:create"), form_data(
            organization_id=self.organization.pk, org_name="", store_name="駅前店", same_as_organization="",
            delivery_prefecture="東京都", delivery_city="みなと浜市", delivery_address="港町2-2-2"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Organization.objects.count(), before)
        store = Store.objects.get(name="駅前店")
        self.assertEqual(store.organization, self.organization)
        self.assertEqual(store.delivery_full_address, "東京都みなと浜市港町2-2-2")

    def test_duplicate_organization_and_store_are_rejected(self):
        response = self.client.post(reverse("customers:create"), form_data(org_name="テスト食堂"))
        self.assertContains(response, "同じ名前の法人がすでに登録されています")
        response = self.client.post(reverse("customers:create"), form_data(
            organization_id=self.organization.pk, store_name="本店"))
        self.assertContains(response, "同じ名前の店舗がすでに登録されています")
        self.assertEqual(Organization.objects.filter(name="テスト食堂").count(), 1)

    def test_edit_customer(self):
        response = self.client.post(reverse("customers:edit", args=[self.store.pk]), form_data(
            org_name="テスト食堂", store_name="本店（改装後）", contact_name="新しい 担当",
            special_product=self.filter.pk, special_price="11000"))
        self.assertRedirects(response, self.store.get_absolute_url())
        self.store.refresh_from_db()
        self.assertEqual(self.store.name, "本店（改装後）")
        self.assertEqual(self.store.contact_name, "新しい 担当")
        self.assertEqual(self.store.organization.city, "さくら台市")
        self.assertEqual(CustomerPrice.objects.get(store=self.store).price, 11000)

    def test_search_and_filter(self):
        other = Organization.objects.create(code="C-0009", name="海風キッチン", name_kana="ウミカゼ")
        self.make_store("テラス店", "S-0009", organization=other, status=Store.Status.TRIAL, complete=False)
        url = reverse("customers:list")
        self.assertContains(self.client.get(url, {"q": "海風"}), "テラス店")
        self.assertNotContains(self.client.get(url, {"q": "海風"}), "テスト食堂")
        self.assertContains(self.client.get(url, {"q": "ウミカゼ"}), "テラス店")
        self.assertContains(self.client.get(url, {"q": "C-0001"}), "テスト食堂")
        self.assertContains(self.client.get(url, {"q": "000-0000-0002"}), "テスト食堂")
        self.assertNotContains(self.client.get(url, {"status": "trial"}), "テスト食堂")
        self.assertContains(self.client.get(url, {"q": "存在しない名前"}), "見つかりませんでした")

    def test_detail_and_soft_delete(self):
        self.assertContains(self.client.get(self.store.get_absolute_url()), "自動化設定")
        self.client.post(reverse("customers:deactivate", args=[self.store.pk]), {"action": "pause"})
        self.store.refresh_from_db()
        self.assertEqual(self.store.status, Store.Status.PAUSED)
        self.client.post(reverse("customers:deactivate", args=[self.store.pk]), {"action": "delete"})
        self.store.refresh_from_db()
        self.assertTrue(self.store.is_deleted)  # 物理削除はしない
        self.assertEqual(self.client.get(reverse("customers:list")).context["total"], 0)
