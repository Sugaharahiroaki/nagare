"""プッシュ通知（設定 → スマホへの通知）のテスト。"""
import base64
import json
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.orders import services as order_services
from apps.orders.models import Order
from apps.portal import services as portal_services
from apps.push import services
from apps.push.models import PushSettings, PushSubscription

from .base import NagareTestCase


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def make_keys():
    """(公開鍵, 秘密鍵) を、.env に書く形（generate_vapid_keys と同じ形）で作る。"""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64(public), b64(key.private_numbers().private_value.to_bytes(32, "big"))


PUBLIC_KEY, PRIVATE_KEY = make_keys()
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"
PUSH_ON = override_settings(VAPID_PUBLIC_KEY=PUBLIC_KEY, VAPID_PRIVATE_KEY=PRIVATE_KEY,
                            VAPID_SUBJECT="https://nagare.example.com", PUSH_IN_BACKGROUND=False)


def browser_subscription(endpoint=ENDPOINT):
    """ブラウザが作る登録情報と同じ形のもの。"""
    return {"endpoint": endpoint, "keys": {"p256dh": make_keys()[0], "auth": b64(b"0123456789abcdef")}}


@PUSH_ON
class PushTestCase(NagareTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(services, "_deliver", return_value=201)
        self.deliver = patcher.start()
        self.addCleanup(patcher.stop)

    def subscribe(self, endpoint=ENDPOINT, user=None):
        return services.save_subscription(user or self.user, browser_subscription(endpoint), "Mozilla/5.0 (iPhone)")

    def sent(self):
        """送った通知の中身（1 回につき 1 件）。"""
        return [json.loads(call.args[1]) for call in self.deliver.call_args_list]

    def portal_order(self):
        cart = portal_services.read_cart(self.store, {f"qty_{self.filter.pk}": "2"})
        with self.captureOnCommitCallbacks(execute=True):
            order, created = portal_services.place_order(
                self.store, cart, channel=Order.Channel.WEB, key=portal_services.new_key())
        self.assertTrue(created)
        return order


class SettingsScreenTests(PushTestCase):
    def test_settings_page_shows_the_notification_card(self):
        page = self.client.get(reverse("settings"))
        self.assertContains(page, "スマホへの通知")
        self.assertContains(page, "お客様から注文が入ったとき")
        self.assertContains(page, "注文の処理がすべて完了したとき")
        self.assertContains(page, f'data-key="{PUBLIC_KEY}"')
        self.assertContains(page, "js/push.js")
        self.assertNotContains(page, PRIVATE_KEY)

    def test_both_scenes_are_on_until_changed(self):
        settings = PushSettings.load()
        self.assertTrue(settings.on_order_received)
        self.assertTrue(settings.on_order_completed)
        self.assertEqual(PushSettings.objects.count(), 0)

    def test_saving_scenes(self):
        response = self.client.post(reverse("push:settings"), {"on_order_completed": "on"})
        self.assertRedirects(response, reverse("settings"))
        settings = PushSettings.objects.get()
        self.assertFalse(settings.on_order_received)
        self.assertTrue(settings.on_order_completed)
        log = AuditLog.objects.get(action="通知の設定を変更")
        self.assertIn("注文の処理がすべて完了したとき", log.detail)
        self.assertNotIn("注文が入ったとき", log.detail)
        # 保存し直しても 1 件のまま
        self.client.post(reverse("push:settings"), {})
        self.assertEqual(PushSettings.objects.count(), 1)
        self.assertFalse(PushSettings.load().on_order_completed)

    def test_registered_devices_are_listed(self):
        self.subscribe()
        self.assertContains(self.client.get(reverse("settings")), "iPhone（植田")

    def test_login_is_required(self):
        self.client.logout()
        for name in ("push:settings", "push:subscribe", "push:unsubscribe", "push:test"):
            response = self.client.post(reverse(name), "{}", content_type="application/json")
            self.assertEqual(response.status_code, 302, name)
            self.assertIn(reverse("login"), response.url)
        self.assertEqual(PushSubscription.objects.count(), 0)


class ServiceWorkerTests(PushTestCase):
    def test_service_worker_is_served_from_the_top_without_login(self):
        self.client.logout()
        response = self.client.get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response["Content-Type"])
        self.assertEqual(response["Cache-Control"], "no-cache")
        self.assertIn("showNotification", response.content.decode())
        self.assertIn("notificationclick", response.content.decode())


class SubscriptionTests(PushTestCase):
    def post(self, name, data):
        return self.client.post(reverse(name), json.dumps(data), content_type="application/json")

    def test_subscribe_registers_this_device(self):
        response = self.post("push:subscribe", browser_subscription())
        self.assertEqual(response.json(), {"ok": True, "count": 1})
        subscription = PushSubscription.objects.get()
        self.assertEqual(subscription.user, self.user)
        self.assertEqual(subscription.endpoint, ENDPOINT)

    def test_subscribing_twice_keeps_one_record_and_updates_the_keys(self):
        self.post("push:subscribe", browser_subscription())
        again = browser_subscription()
        self.post("push:subscribe", again)
        self.assertEqual(PushSubscription.objects.get().p256dh, again["keys"]["p256dh"])

    def test_other_servers_are_not_accepted_as_destination(self):
        for endpoint in ("https://evil.example.com/push", "http://fcm.googleapis.com/fcm/send/x",
                         "https://fcm.googleapis.com.evil.example.com/x", "http://127.0.0.1:5432/", ""):
            response = self.post("push:subscribe", browser_subscription(endpoint))
            self.assertEqual(response.status_code, 400, endpoint)
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_known_browser_services_are_accepted(self):
        for endpoint in ("https://fcm.googleapis.com/fcm/send/a", "https://web.push.apple.com/QAbc",
                         "https://updates.push.services.mozilla.com/wpush/v2/a",
                         "https://wns2-par02p.notify.windows.com/w/?token=a"):
            self.assertTrue(services.allowed_endpoint(endpoint), endpoint)

    def test_broken_requests_are_refused(self):
        self.assertEqual(self.post("push:subscribe", {"endpoint": ENDPOINT}).status_code, 400)
        response = self.client.post(reverse("push:subscribe"), "not json", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(reverse("push:subscribe")).status_code, 405)

    def test_unsubscribe_removes_only_my_device(self):
        other = get_user_model().objects.create_user("other", password="test-pass-12345")
        self.subscribe()
        self.subscribe("https://fcm.googleapis.com/fcm/send/other", user=other)
        self.post("push:unsubscribe", {"endpoint": "https://fcm.googleapis.com/fcm/send/other"})
        self.assertEqual(PushSubscription.objects.count(), 2)
        self.post("push:unsubscribe", {"endpoint": ENDPOINT})
        self.assertEqual(list(PushSubscription.objects.values_list("user__username", flat=True)), ["other"])

    def test_test_button_sends_to_this_device_only(self):
        self.subscribe()
        self.subscribe("https://fcm.googleapis.com/fcm/send/second")
        response = self.post("push:test", {"endpoint": ENDPOINT})
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(self.deliver.call_count, 1)
        self.assertEqual(self.deliver.call_args.args[0]["endpoint"], ENDPOINT)
        self.assertEqual(self.sent()[0]["title"], "通知のテストです")
        self.assertIsNotNone(PushSubscription.objects.get(endpoint=ENDPOINT).last_sent_at)

    def test_test_button_reports_failures(self):
        self.assertEqual(self.post("push:test", {"endpoint": ENDPOINT}).status_code, 400)
        self.subscribe()
        self.deliver.return_value = 500
        self.assertEqual(self.post("push:test", {"endpoint": ENDPOINT}).status_code, 502)
        with override_settings(VAPID_PRIVATE_KEY=""):
            self.assertEqual(self.post("push:test", {"endpoint": ENDPOINT}).status_code, 400)


class OrderNotificationTests(PushTestCase):
    def test_customer_order_notifies_every_device(self):
        self.subscribe()
        self.subscribe("https://web.push.apple.com/second")
        order = self.portal_order()
        self.assertEqual(self.deliver.call_count, 2)
        message = self.sent()[0]
        self.assertEqual(message["title"], "新しい注文が入りました")
        self.assertIn("テスト食堂", message["body"])
        self.assertIn(order.number, message["body"])
        self.assertIn("28,160円", message["body"])
        self.assertEqual(message["url"], reverse("orders:detail", args=[order.pk]))

    def test_no_notification_when_that_scene_is_off(self):
        self.subscribe()
        PushSettings(on_order_received=False, on_order_completed=True).save()
        order = self.portal_order()
        self.deliver.assert_not_called()
        with self.captureOnCommitCallbacks(execute=True):
            order_services.process_order(order)
        self.assertEqual([m["title"] for m in self.sent()], ["注文の処理が完了しました"])

    def test_the_same_order_sent_twice_notifies_once(self):
        self.subscribe()
        cart = portal_services.read_cart(self.store, {f"qty_{self.filter.pk}": "1"})
        key = portal_services.new_key()
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                portal_services.place_order(self.store, cart, channel=Order.Channel.WEB, key=key)
        self.assertEqual(self.deliver.call_count, 1)

    def test_order_entered_by_staff_does_not_notify_as_new_order(self):
        self.subscribe()
        with self.captureOnCommitCallbacks(execute=True):
            order_services.create_order(self.store, [{"product": self.filter, "quantity": 1}])
        self.deliver.assert_not_called()

    def test_completed_processing_notifies_once(self):
        self.subscribe()
        order = order_services.create_order(self.store, [{"product": self.filter, "quantity": 1}])
        with self.captureOnCommitCallbacks(execute=True):
            result = order_services.process_order(order)
        self.assertEqual(result.message, "自動処理が完了しました。")
        message = self.sent()[0]
        self.assertEqual(message["title"], "注文の処理が完了しました")
        self.assertIn(order.number, message["body"])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(order_services.process_order(order).status, "already")
        self.assertEqual(self.deliver.call_count, 1)

    def test_no_completion_notice_when_processing_stops(self):
        self.subscribe()
        incomplete = self.make_store("駅前店", "S-0002", complete=False)
        order = order_services.create_order(incomplete, [{"product": self.filter, "quantity": 1}])
        with self.captureOnCommitCallbacks(execute=True):
            result = order_services.process_order(order)
        self.assertNotEqual(result.message, "自動処理が完了しました。")
        self.deliver.assert_not_called()

    def test_completion_scene_can_be_turned_off(self):
        self.subscribe()
        PushSettings(on_order_received=True, on_order_completed=False).save()
        order = order_services.create_order(self.store, [{"product": self.filter, "quantity": 1}])
        with self.captureOnCommitCallbacks(execute=True):
            order_services.process_order(order)
        self.deliver.assert_not_called()


class DeliveryTests(PushTestCase):
    def test_gone_devices_are_removed(self):
        self.subscribe()
        self.subscribe("https://fcm.googleapis.com/fcm/send/gone")
        self.deliver.side_effect = lambda info, body: 410 if info["endpoint"].endswith("gone") else 201
        self.assertEqual(services.send_to_all({"title": "x"}), 1)
        self.assertEqual(list(PushSubscription.objects.values_list("endpoint", flat=True)), [ENDPOINT])

    def test_a_failing_device_does_not_stop_the_others_or_the_order(self):
        self.subscribe()
        self.subscribe("https://fcm.googleapis.com/fcm/send/broken")
        self.deliver.side_effect = [OSError("network down"), 201]
        with self.assertLogs("apps.push.services", level="ERROR"):
            order = self.portal_order()
        self.assertEqual(self.deliver.call_count, 2)
        self.assertEqual(PushSubscription.objects.count(), 2)
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())

    def test_nothing_is_sent_without_keys(self):
        self.subscribe()
        with override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY=""):
            self.portal_order()
            self.assertEqual(services.send_to_all({"title": "x"}), 0)
            page = self.client.get(reverse("settings"))
        self.deliver.assert_not_called()
        self.assertContains(page, 'data-key=""')

    def test_background_sending_is_used_in_production(self):
        self.subscribe()
        with override_settings(PUSH_IN_BACKGROUND=True), mock.patch.object(services, "_in_background") as background:
            self.portal_order()
        background.assert_called_once()
        self.deliver.assert_not_called()


@PUSH_ON
class RealEncryptionTests(NagareTestCase):
    """差し替えなしで、実際の暗号化と署名まで通す（通信だけ止める）。"""

    def test_request_is_encrypted_and_signed_for_the_device(self):
        subscription = services.save_subscription(self.user, browser_subscription(), "Android")
        reply = mock.Mock(status_code=201)
        with mock.patch("pywebpush.requests.post", return_value=reply) as post:
            self.assertTrue(services.send_to(subscription, {"title": "新しい注文が入りました"}))
        args, kwargs = post.call_args
        self.assertEqual(args[0], ENDPOINT)
        headers = {name.lower(): value for name, value in kwargs["headers"].items()}
        self.assertEqual(headers["content-encoding"], "aes128gcm")
        self.assertIn(f"k={PUBLIC_KEY}", headers["authorization"])
        self.assertTrue(headers["authorization"].startswith("vapid t="))
        self.assertEqual(headers["ttl"], str(services.KEEP_SECONDS))
        self.assertNotIn("新しい注文".encode(), kwargs["data"])   # 中身は暗号化されている
        token = headers["authorization"].split("t=")[1].split(",")[0]
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        self.assertEqual(claims["aud"], "https://fcm.googleapis.com")
        self.assertEqual(claims["sub"], "https://nagare.example.com")

    def test_refusal_by_the_push_service_removes_the_device(self):
        subscription = services.save_subscription(self.user, browser_subscription(), "Android")
        with mock.patch("pywebpush.requests.post", return_value=mock.Mock(status_code=410, text="gone")):
            self.assertFalse(services.send_to(subscription, {"title": "x"}))
        self.assertEqual(PushSubscription.objects.count(), 0)


class KeyCommandTests(NagareTestCase):
    def test_generate_vapid_keys_prints_two_env_lines(self):
        from io import StringIO
        out = StringIO()
        call_command("generate_vapid_keys", stdout=out)
        lines = dict(line.split("=", 1) for line in out.getvalue().split())
        self.assertEqual(len(base64.urlsafe_b64decode(lines["VAPID_PUBLIC_KEY"] + "=")), 65)
        self.assertEqual(len(base64.urlsafe_b64decode(lines["VAPID_PRIVATE_KEY"] + "=")), 32)
