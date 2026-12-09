"""注文ページ（専用URL・LINE）のテスト。LINE の API には実際には接続しない。"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import uuid
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.customers.models import LineAccount, Store
from apps.orders.models import Order
from apps.portal import line, services
from apps.products.models import CustomerPrice, Product

from .base import NagareTestCase

LINE_SETTINGS = {
    "LIFF_ID": "1234567890-AbCdEfGh", "LINE_LOGIN_CHANNEL_ID": "1234567890",
    "LINE_CHANNEL_SECRET": "test-channel-secret", "LINE_CHANNEL_ACCESS_TOKEN": "test-access-token",
}
ID_TOKEN = "header.payload.signature"
LINE_USER = "U0123456789abcdef0123456789abcdef"


class PortalTestCase(NagareTestCase):
    """注文ページはログインなしで使うので、テストでもログインしない。"""

    def setUp(self):
        self.token = self.store.order_token

    def url(self, name, *args):
        return reverse(f"portal:{name}", args=[self.token, *args])

    def cart(self, key=None, **extra):
        data = {"idempotency_key": key or str(uuid.uuid4()),
                f"qty_{self.filter.pk}": "2", f"qty_{self.powder.pk}": "1", f"qty_{self.machine.pk}": "0"}
        data.update(extra)
        return data

    def submit(self, data=None):
        return self.client.post(self.url("submit"), data or self.cart())


class OrderPageTests(PortalTestCase):
    def test_invalid_token_is_404(self):
        self.assertEqual(self.client.get(reverse("portal:form", args=["no-such-token"])).status_code, 404)
        self.assertEqual(self.client.post(reverse("portal:submit", args=["no-such-token"]), self.cart()).status_code, 404)
        self.assertEqual(Order.objects.count(), 0)

    def test_store_that_cannot_order_is_404(self):
        for change in ({"order_page_enabled": False}, {"is_deleted": True}, {"status": Store.Status.CANCELLED}):
            with self.subTest(change=change):
                Store.objects.filter(pk=self.store.pk).update(**change)
                self.assertEqual(self.client.get(self.url("form")).status_code, 404)
                self.assertEqual(self.submit().status_code, 404)
                Store.objects.filter(pk=self.store.pk).update(
                    order_page_enabled=True, is_deleted=False, status=Store.Status.ACTIVE)
        self.assertEqual(Order.objects.count(), 0)

    def test_form_is_public_and_lists_only_products_on_sale(self):
        self.powder.is_active = False
        self.powder.save()
        CustomerPrice.objects.create(product=self.filter, store=self.store, price=Decimal("11200"))
        response = self.client.get(self.url("form"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "テスト食堂　本店 様")
        self.assertContains(response, "専用フィルター")
        self.assertContains(response, "11,200円")  # このお客様の特別価格
        self.assertNotContains(response, "ろ過助剤")
        self.assertContains(response, f'name="qty_{self.filter.pk}" value="0"')
        self.assertIn("no-store", response["Cache-Control"])
        # 社内の画面は、これまでどおりログインが必要
        self.assertEqual(self.client.get(reverse("orders:list")).status_code, 302)

    def test_confirm_shows_total_and_does_not_save(self):
        response = self.client.post(self.url("confirm"), self.cart(note="裏口に置いてください"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ご注文内容の確認")
        self.assertContains(response, "専用フィルター")
        self.assertContains(response, "30,400円")  # 12,800×2＋4,800
        self.assertContains(response, "33,440円")  # 税込
        self.assertContains(response, "裏口に置いてください")
        self.assertNotContains(response, "エコレ本体")  # 数量 0 の商品は出さない
        self.assertEqual(Order.objects.count(), 0)

    def test_submit_saves_order_and_shows_number(self):
        day = timezone.localdate() + dt.timedelta(days=3)
        response = self.submit(self.cart(note="午前中希望", desired_date=day.isoformat()))
        order = Order.objects.get()
        self.assertRedirects(response, self.url("done", order.number))
        self.assertEqual((order.store, order.channel, order.status), (self.store, "web", Order.Status.RECEIVED))
        self.assertEqual((order.note, order.desired_date), ("午前中希望", day))
        self.assertEqual(order.items.count(), 2)
        self.assertEqual((order.subtotal, order.tax, order.total), (Decimal("30400"), Decimal("3040"), Decimal("33440")))
        self.assertEqual(order.delivery_address, "東京都みどり野市中央1-2-3")  # 配送先は顧客台帳から
        done = self.client.get(self.url("done", order.number))
        self.assertContains(done, order.number)
        self.assertContains(done, "専用フィルター")
        self.assertContains(done, "33,440円")
        self.assertTrue(AuditLog.objects.filter(action="注文ページから注文", target_id=str(order.pk)).exists())

    def test_order_from_mail_link_is_recorded_as_email(self):
        self.assertContains(self.client.get(self.url("form") + "?via=email"), 'name="via" value="email"')
        self.submit(self.cart(via="email"))
        self.assertEqual(Order.objects.get().channel, "email")

    def test_all_zero_cannot_be_sent(self):
        zero = {"idempotency_key": str(uuid.uuid4()), f"qty_{self.filter.pk}": "0", f"qty_{self.powder.pk}": ""}
        for name in ("confirm", "submit"):
            response = self.client.post(self.url(name), zero)
            self.assertContains(response, "商品を1つ以上選んでください。")
        self.assertEqual(Order.objects.count(), 0)

    def test_quantity_must_be_whole_number(self):
        for bad in ("-1", "1.5", "abc", "10000", "１"):
            with self.subTest(quantity=bad):
                response = self.submit(self.cart(**{f"qty_{self.filter.pk}": bad}))
                self.assertContains(response, "「専用フィルター」の数量は、0〜9,999 の数字で入力してください。")
        self.assertEqual(Order.objects.count(), 0)

    def test_product_taken_off_sale_cannot_be_ordered(self):
        data = self.cart()  # 画面を開いた時点では販売中だった
        self.powder.is_active = False
        self.powder.save()
        response = self.submit(data)
        self.assertContains(response, "「ろ過助剤」は現在販売していないため、注文から外しました。")
        self.assertEqual(Order.objects.count(), 0)
        # 確かめ直して送ると、販売中の商品だけで注文できる
        data.pop(f"qty_{self.powder.pk}")
        self.submit(data)
        self.assertEqual([i.product for i in Order.objects.get().items.all()], [self.filter])

    def test_same_idempotency_key_makes_one_order(self):
        data = self.cart()
        first = self.submit(data)
        second = self.submit(data)
        order = Order.objects.get()
        self.assertRedirects(first, self.url("done", order.number))
        self.assertRedirects(second, self.url("done", order.number))
        # 2回目の内容が違っていても、増えたり書き換わったりしない
        self.submit({**data, f"qty_{self.filter.pk}": "9"})
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(order.items.get(product=self.filter).quantity, 2)
        self.assertEqual(len(mail.outbox), 0)

    def test_missing_idempotency_key_is_rejected(self):
        data = self.cart()
        data["idempotency_key"] = "not-a-uuid"
        self.assertContains(self.submit(data), "画面の有効期限が切れました。")
        self.assertEqual(Order.objects.count(), 0)

    def test_item_keeps_name_and_price_at_order_time(self):
        CustomerPrice.objects.create(product=self.filter, store=self.store, price=Decimal("11200"))
        self.submit()
        Product.objects.filter(pk=self.filter.pk).update(name="新・専用フィルター", list_price=Decimal("15000"))
        CustomerPrice.objects.all().delete()
        order = Order.objects.get()
        item = order.items.get(product=self.filter)
        self.assertEqual((item.product_name, item.unit_price, item.amount), ("専用フィルター", Decimal("11200"), Decimal("22400")))
        done = self.client.get(self.url("done", order.number))
        self.assertContains(done, "専用フィルター")
        self.assertNotContains(done, "新・専用フィルター")
        self.assertContains(done, "11,200円")

    def test_past_desired_date_is_rejected(self):
        yesterday = (timezone.localdate() - dt.timedelta(days=1)).isoformat()
        self.assertContains(self.submit(self.cart(desired_date=yesterday)), "お届け希望日は、今日以降の日付にしてください。")
        self.assertEqual(Order.objects.count(), 0)

    def test_rate_limit_five_orders_per_minute(self):
        for _ in range(services.ORDER_LIMIT):
            self.assertEqual(self.submit().status_code, 302)
        response = self.submit()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "受け付けを一時的に止めています", status_code=429)
        self.assertEqual(Order.objects.count(), services.ORDER_LIMIT)
        # 1分たてば、また注文できる
        Order.objects.update(created_at=timezone.now() - dt.timedelta(seconds=services.ORDER_LIMIT_SECONDS + 1))
        self.assertEqual(self.submit().status_code, 302)

    def test_back_from_confirm_keeps_input(self):
        data = self.cart(note="メモ")
        response = self.client.post(self.url("form"), data)
        self.assertContains(response, f'name="qty_{self.filter.pk}" value="2"')
        self.assertContains(response, f'value="{data["idempotency_key"]}"')
        self.assertContains(response, "メモ")
        self.assertEqual(Order.objects.count(), 0)

    def test_done_page_is_limited_to_own_orders(self):
        other = self.make_store("駅前店", "S-0002")
        self.submit()
        order = Order.objects.get()
        self.assertEqual(self.client.get(reverse("portal:done", args=[other.order_token, order.number])).status_code, 404)
        # 社内で登録した注文（電話など）は、注文ページからは見えない
        phone = Order.objects.create(number="ORD-999999", store=self.store)
        self.assertEqual(self.client.get(self.url("done", phone.number)).status_code, 404)

    def test_reissued_token_disables_old_url(self):
        old = self.url("form")
        self.store.reissue_order_token()
        self.assertEqual(self.client.get(old).status_code, 404)
        self.assertEqual(self.client.get(reverse("portal:form", args=[self.store.order_token])).status_code, 200)


class ReceiptMailTests(PortalTestCase):
    @override_settings(DEFAULT_FROM_EMAIL="orders@example.com")
    def test_mail_is_sent_to_store_address(self):
        Store.objects.filter(pk=self.store.pk).update(email="honten@example.com")
        self.submit()
        order = Order.objects.get()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["honten@example.com"])
        self.assertEqual(message.from_email, "orders@example.com")  # 送信元は設定（環境変数）から
        self.assertIn(order.number, message.subject)
        for text in (order.number, "専用フィルター × 2箱", "ろ過助剤 × 1袋", "合計（税込）：33,440円"):
            self.assertIn(text, message.body)
        self.assertEqual(order.receipt_status, Order.Receipt.SENT)
        self.assertIsNotNone(order.receipt_sent_at)
        self.assertContains(self.client.get(self.url("done", order.number)), "メールでもお送りしました")

    def test_mail_falls_back_to_organization_address(self):
        self.organization.email = "info@example.com"
        self.organization.save()
        self.submit()
        self.assertEqual(mail.outbox[0].to, ["info@example.com"])

    def test_no_address_means_no_mail(self):
        self.submit()
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(Order.objects.get().receipt_status, Order.Receipt.NOT_NEEDED)

    def test_mail_failure_keeps_order_and_is_visible(self):
        Store.objects.filter(pk=self.store.pk).update(email="honten@example.com")
        with mock.patch.object(services, "send_mail", side_effect=OSError("smtp down")), \
                self.assertLogs("apps.portal.services", level="ERROR"):
            response = self.submit()
        order = Order.objects.get()  # 注文は取り消さない
        self.assertRedirects(response, self.url("done", order.number))
        self.assertEqual(order.receipt_status, Order.Receipt.FAILED)
        self.assertIn("smtp down", order.receipt_error)
        # 管理画面の一覧で「送信失敗」と分かり、絞り込める
        admin = get_user_model().objects.create_superuser("admin", password="admin-pass-12345")
        self.client.force_login(admin)
        page = self.client.get("/admin/orders/order/?receipt_status__exact=failed")
        self.assertContains(page, order.number)
        self.assertContains(page, "送信失敗")


@override_settings(**LINE_SETTINGS)
class LiffTests(PortalTestCase):
    def verify(self, payload=None, error=None, token=ID_TOKEN):
        """IDトークンの検証（LINE の検証API）を差し替えて、liff_verify を呼ぶ。"""
        payload = payload if payload is not None else {"aud": "1234567890", "sub": LINE_USER}
        with mock.patch.object(line, "_post", return_value=payload, side_effect=error) as post:
            response = self.client.post(reverse("portal:liff_verify"), json.dumps({"id_token": token}),
                                        content_type="application/json")
        return response, post

    def link(self, **kwargs):
        defaults = {"line_user_id": LINE_USER, "name": "テスト食堂 本店", "store": self.store, "is_active": True}
        return LineAccount.objects.create(**{**defaults, **kwargs})

    def test_entry_page_carries_liff_id(self):
        response = self.client.get(reverse("portal:liff_entry"))
        self.assertContains(response, 'data-liff-id="1234567890-AbCdEfGh"')
        self.assertContains(response, reverse("portal:liff_verify"))

    def test_verified_customer_reaches_order_form(self):
        self.link()
        response, post = self.verify()
        self.assertEqual(response.json(), {"ok": True, "next": reverse("portal:liff_form")})
        # LINE には、IDトークンとチャネルIDを送って確かめている
        self.assertEqual(post.call_args.args[0], line.VERIFY_URL)
        self.assertIn(b"client_id=1234567890", post.call_args.kwargs["body"])
        form = self.client.get(reverse("portal:liff_form"))
        self.assertContains(form, "テスト食堂　本店 様")
        self.assertContains(form, reverse("portal:liff_confirm"))

    def test_failed_verification_cannot_reach_order_form(self):
        self.link()
        with self.assertLogs("apps.portal.views", level="WARNING"):
            response, _ = self.verify(error=line.LineError("LINE が 400 を返しました"))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.json()["ok"])
        for name in ("liff_form", "liff_register", "liff_pending"):
            self.assertRedirects(self.client.get(reverse(f"portal:{name}")), reverse("portal:liff_entry"))
        self.assertRedirects(self.client.post(reverse("portal:liff_submit"), self.cart()), reverse("portal:liff_entry"))
        self.assertEqual(Order.objects.count(), 0)

    def test_token_for_another_channel_is_rejected(self):
        self.link()
        with self.assertLogs("apps.portal.views", level="WARNING"):
            response, _ = self.verify(payload={"aud": "9999999999", "sub": LINE_USER})
        self.assertEqual(response.status_code, 403)
        self.assertRedirects(self.client.get(reverse("portal:liff_form")), reverse("portal:liff_entry"))

    def test_user_id_from_client_is_not_trusted(self):
        self.link()
        with mock.patch.object(line, "_post") as post, self.assertLogs("apps.portal.views", level="WARNING"):
            response = self.client.post(
                reverse("portal:liff_verify"), json.dumps({"user_id": LINE_USER, "sub": LINE_USER}),
                content_type="application/json")
        self.assertEqual(response.status_code, 403)
        post.assert_not_called()
        self.assertRedirects(self.client.get(reverse("portal:liff_form")), reverse("portal:liff_entry"))

    def test_order_from_line_is_saved_with_line_user(self):
        Store.objects.filter(pk=self.store.pk).update(email="honten@example.com")
        self.link()
        self.verify()
        response = self.client.post(reverse("portal:liff_submit"), self.cart())
        order = Order.objects.get()
        self.assertRedirects(response, reverse("portal:liff_done", args=[order.number]))
        self.assertEqual((order.channel, order.line_user_id, order.store), ("line", LINE_USER, self.store))
        # LINE の人にはメールではなく LINE で返す。返すまでは「未送信」
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(order.receipt_status, Order.Receipt.PENDING)
        done = self.client.get(reverse("portal:liff_done", args=[order.number]))
        self.assertContains(done, f'data-message="注文しました（注文番号：{order.number}）"')
        self.assertContains(done, "static.line-scdn.net/liff/edge/2/sdk.js")

    def test_first_visit_registers_and_waits_for_approval(self):
        response, _ = self.verify()
        self.assertEqual(response.json()["next"], reverse("portal:liff_register"))
        self.assertContains(self.client.post(reverse("portal:liff_register"), {"name": "  "}), "お店の名前を入力してください。")
        response = self.client.post(reverse("portal:liff_register"), {"name": "テスト食堂  本店"})
        self.assertRedirects(response, reverse("portal:liff_pending"))
        account = LineAccount.objects.get()
        self.assertEqual((account.line_user_id, account.name, account.is_active, account.store), (LINE_USER, "テスト食堂 本店", False, None))
        # 承認されるまでは注文できない
        self.assertRedirects(self.client.get(reverse("portal:liff_form")), reverse("portal:liff_pending"))
        self.assertRedirects(self.client.post(reverse("portal:liff_submit"), self.cart()), reverse("portal:liff_pending"))
        self.assertEqual(Order.objects.count(), 0)
        # 管理画面で店舗を選んで承認すると、注文画面に進める
        account.store, account.is_active = self.store, True
        account.full_clean()
        account.save()
        self.assertRedirects(self.client.get(reverse("portal:liff_pending")), reverse("portal:liff_form"))
        self.assertEqual(self.client.get(reverse("portal:liff_form")).status_code, 200)

    def test_approval_needs_a_store(self):
        from django.core.exceptions import ValidationError
        account = self.link(store=None, is_active=True)
        with self.assertRaises(ValidationError):
            account.full_clean()
        self.verify()
        self.assertRedirects(self.client.get(reverse("portal:liff_form")), reverse("portal:liff_pending"))

    @override_settings(LIFF_ID="")
    def test_liff_pages_are_404_until_configured(self):
        for name in ("liff_entry", "liff_form", "liff_register", "liff_pending"):
            self.assertEqual(self.client.get(reverse(f"portal:{name}")).status_code, 404, name)
        self.assertEqual(self.client.post(reverse("portal:liff_verify"), "{}", content_type="application/json").status_code, 404)


@override_settings(**LINE_SETTINGS)
class LineWebhookTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        cart = services.read_cart(self.store, {f"qty_{self.filter.pk}": "2", f"qty_{self.powder.pk}": "1"})
        self.order, _ = services.place_order(
            self.store, cart, channel=Order.Channel.LINE, key=services.new_key(), line_user_id=LINE_USER)

    def post(self, events, signature=None, secret="test-channel-secret"):
        body = json.dumps({"destination": "Uxxxx", "events": events}).encode()
        if signature is None:
            signature = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        return self.client.post(reverse("line_webhook"), body, content_type="application/json",
                                headers={"X-Line-Signature": signature})

    def event(self, text, user=LINE_USER):
        return {"type": "message", "replyToken": "reply-token-1", "source": {"type": "user", "userId": user},
                "message": {"type": "text", "id": "1", "text": text}}

    def test_bad_signature_is_400(self):
        message = self.event(services.order_message(self.order.number))
        with mock.patch.object(line, "_post") as post:
            self.assertEqual(self.post([message], signature="AAAA").status_code, 400)
            self.assertEqual(self.post([message], secret="another-secret").status_code, 400)
            self.assertEqual(self.client.post(reverse("line_webhook"), b"{}", content_type="application/json").status_code, 400)
        post.assert_not_called()
        self.assertEqual(Order.objects.get().receipt_status, Order.Receipt.PENDING)

    @override_settings(LINE_CHANNEL_SECRET="")
    def test_webhook_is_closed_until_secret_is_set(self):
        self.assertEqual(self.post([], secret="").status_code, 400)

    def test_connection_check_from_line_is_ok(self):
        self.assertEqual(self.post([]).status_code, 200)  # LINE Developers の「検証」ボタン

    def test_order_message_gets_reply_with_contents(self):
        with mock.patch.object(line, "_post", return_value={}) as post:
            response = self.post([self.event(services.order_message(self.order.number))])
        self.assertEqual(response.status_code, 200)
        url = post.call_args.args[0]
        sent = json.loads(post.call_args.kwargs["body"])
        self.assertEqual(url, line.REPLY_URL)  # プッシュではなくリプライ
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-access-token")
        self.assertEqual(sent["replyToken"], "reply-token-1")
        self.assertLessEqual(len(sent["messages"]), 5)
        text = "\n".join(m["text"] for m in sent["messages"])
        for part in (self.order.number, "専用フィルター × 2箱", "ろ過助剤 × 1袋", "合計：33,440円（税込）"):
            self.assertIn(part, text)
        order = Order.objects.get()
        self.assertEqual(order.receipt_status, Order.Receipt.SENT)
        self.assertIsNotNone(order.receipt_sent_at)

    def test_message_from_another_user_gets_no_reply(self):
        with mock.patch.object(line, "_post") as post, self.assertLogs("apps.portal.services", level="WARNING"):
            response = self.post([self.event(services.order_message(self.order.number), user="Uanother")])
        self.assertEqual(response.status_code, 200)
        post.assert_not_called()
        self.assertEqual(Order.objects.get().receipt_status, Order.Receipt.PENDING)

    def test_other_messages_are_ignored(self):
        with mock.patch.object(line, "_post") as post:
            self.post([self.event("こんにちは"), {"type": "follow", "source": {"type": "user", "userId": LINE_USER}}])
        post.assert_not_called()

    def test_reply_failure_is_recorded(self):
        with mock.patch.object(line, "_post", side_effect=line.LineError("LINE が 400 を返しました")), \
                self.assertLogs("apps.portal.services", level="ERROR"):
            response = self.post([self.event(services.order_message(self.order.number))])
        self.assertEqual(response.status_code, 200)
        order = Order.objects.get()
        self.assertEqual(order.receipt_status, Order.Receipt.FAILED)
        self.assertIn("400", order.receipt_error)

    def test_reply_never_exceeds_five_bubbles(self):
        with mock.patch.object(line, "MAX_BUBBLE_CHARS", 30):
            texts = services.line_receipt_texts(self.order)
        self.assertGreater(len(texts), 1)
        self.assertLessEqual(len(texts), line.MAX_BUBBLES)
        self.assertIn(self.order.number, texts[0])
        self.assertIn("合計：33,440円（税込）", texts[-1])


class AdminTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        self.admin = get_user_model().objects.create_superuser("admin", password="admin-pass-12345")
        self.client.force_login(self.admin)

    def test_order_list_shows_channel_status_total_and_filters(self):
        cart = services.read_cart(self.store, {f"qty_{self.filter.pk}": "1"})
        order, _ = services.place_order(self.store, cart, channel=Order.Channel.WEB, key=services.new_key())
        page = self.client.get("/admin/orders/order/")
        for text in (order.number, "注文フォーム", "受付済み", "14080"):
            self.assertContains(page, text)
        today = timezone.localdate()
        self.assertContains(self.client.get(
            f"/admin/orders/order/?status__exact=received&ordered_at__year={today.year}&ordered_at__month={today.month}"),
            order.number)
        self.assertNotContains(self.client.get("/admin/orders/order/?status__exact=cancelled"), order.number)
        self.assertContains(self.client.get(f"/admin/orders/order/{order.pk}/change/"), "専用フィルター")
        self.assertContains(self.client.get("/admin/orders/orderitem/"), "専用フィルター")

    def test_store_page_shows_url_to_copy(self):
        page = self.client.get(f"/admin/customers/store/{self.store.pk}/change/")
        self.assertContains(page, f'value="/order/{self.token}/"')
        self.assertContains(page, f'value="/order/{self.token}/?via=email"')
        self.assertContains(page, "専用URLをコピー")

    def test_reissue_action_changes_token(self):
        response = self.client.post("/admin/customers/store/", {
            "action": "reissue_order_tokens", "_selected_action": [self.store.pk]}, follow=True)
        self.assertContains(response, "1 件の専用URLを再発行しました。")
        self.store.refresh_from_db()
        self.assertNotEqual(self.store.order_token, self.token)
        self.client.logout()
        self.assertEqual(self.client.get(self.url("form")).status_code, 404)

    def test_line_account_can_be_approved(self):
        account = LineAccount.objects.create(line_user_id=LINE_USER, name="テスト食堂 本店")
        self.assertContains(self.client.get("/admin/customers/lineaccount/?is_active__exact=0"), "テスト食堂 本店")
        url = f"/admin/customers/lineaccount/{account.pk}/change/"
        # 店舗を選ばずに承認はできない
        response = self.client.post(url, {"name": account.name, "store": "", "is_active": "on"})
        self.assertContains(response, "承認するには、どの店舗のお客様かを選んでください。")
        self.client.post(url, {"name": account.name, "store": self.store.pk, "is_active": "on"})
        account.refresh_from_db()
        self.assertTrue(account.can_order)
