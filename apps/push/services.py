"""プッシュ通知の送信。

ブラウザの「Web Push」という仕組みを使う。端末（ブラウザ）ごとに送信先 URL があり、
そこへ暗号化したお知らせを送ると、アプリを開いていなくても端末に通知が出る。
送信に使う鍵（VAPID）は .env から読む。鍵が未設定の間は、何も送らない。
"""
import json
import logging
import threading
from urllib.parse import urlsplit

from django.conf import settings
from django.db import connection, transaction
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from .models import PushSettings, PushSubscription

logger = logging.getLogger(__name__)

# 送信先として受け付けるホスト（各ブラウザの通知サービス）。
# 端末から届いた URL をそのまま信用して、関係のないサーバーへ送信しないようにする。
ALLOWED_HOST_SUFFIXES = (
    "fcm.googleapis.com",                   # Chrome・Edge・Android
    "push.apple.com",                       # iPhone・iPad・Mac の Safari
    "push.services.mozilla.com",            # Firefox
    "notify.windows.com",                   # Windows の Edge
)
SEND_TIMEOUT = 10          # 秒
KEEP_SECONDS = 24 * 3600   # 端末の電源が切れていたとき、通知サービスが預かっておく時間


class PushError(Exception):
    """利用者に見せてよい文面のエラー。"""


def is_configured():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def allowed_endpoint(url):
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES)


def device_name(user_agent):
    """ブラウザの名乗り（User-Agent）から、一覧に出す端末の呼び名を作る。"""
    ua = user_agent or ""
    if "iPhone" in ua:
        return "iPhone"
    if "iPad" in ua:
        return "iPad"
    if "Android" in ua:
        return "Android"
    if "Windows" in ua:
        return "Windows パソコン"
    if "Macintosh" in ua:
        return "Mac"
    return "端末"


def save_subscription(user, data, user_agent=""):
    """端末を登録する。同じ端末がすでにあれば、持ち主と鍵を更新する。"""
    endpoint = str(data.get("endpoint") or "")
    keys = data.get("keys") or {}
    p256dh, auth = str(keys.get("p256dh") or ""), str(keys.get("auth") or "")
    if not allowed_endpoint(endpoint) or len(endpoint) > 1000:
        raise PushError("このブラウザの通知サービスには対応していません。")
    if not p256dh or not auth or len(p256dh) > 200 or len(auth) > 100:
        raise PushError("通知の登録情報を読み取れませんでした。もう一度お試しください。")
    subscription, _ = PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": user, "p256dh": p256dh, "auth": auth, "device": device_name(user_agent)})
    return subscription


def remove_subscription(user, endpoint):
    return PushSubscription.objects.filter(user=user, endpoint=endpoint).delete()[0]


def _deliver(subscription_info, body):
    """1 台の端末へ送る。戻り値は HTTP の状態コード。テストではここを差し替える。"""
    from pywebpush import WebPushException, webpush

    try:
        response = webpush(
            subscription_info=subscription_info, data=body,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=KEEP_SECONDS, timeout=SEND_TIMEOUT, headers={"Urgency": "high"})
        return response.status_code
    except WebPushException as error:
        if error.response is not None:
            return error.response.status_code
        raise


def send_to(subscription, payload):
    """1 台の端末へ通知を送る。届いたら True。使えなくなった端末は登録から外す。"""
    try:
        status = _deliver(subscription.as_info(), json.dumps(payload, ensure_ascii=False))
    except Exception:  # 通信エラーなど。通知が出せなくても、業務の処理は止めない
        logger.exception("プッシュ通知を送れませんでした（端末 %s）", subscription.pk)
        return False
    if status in (404, 410):
        # ブラウザ側で通知を止めた・アプリを消したなどで、送信先がなくなっている
        subscription.delete()
        return False
    if status >= 400:
        logger.error("プッシュ通知が断られました（端末 %s、HTTP %s）", subscription.pk, status)
        return False
    PushSubscription.objects.filter(pk=subscription.pk).update(last_sent_at=timezone.now())
    return True


def send_to_all(payload):
    """登録されているすべての端末へ送り、届いた台数を返す。"""
    if not is_configured():
        return 0
    return sum(1 for subscription in PushSubscription.objects.all() if send_to(subscription, payload))


def _in_background(payload):
    def work():
        try:
            send_to_all(payload)
        finally:
            connection.close()

    threading.Thread(target=work, name="push-send", daemon=True).start()


def broadcast(payload):
    """いまの保存処理が確定したあとで、全端末へ通知する。

    通知サービスとの通信を待つと画面の応答が遅くなるので、本番では裏で送る。
    """
    if not is_configured():
        return

    def send():
        if not PushSubscription.objects.exists():
            return
        if settings.PUSH_IN_BACKGROUND:
            _in_background(payload)
        else:
            send_to_all(payload)

    transaction.on_commit(send)


def _payload(title, body, url, tag):
    return {
        "title": title, "body": body, "url": url, "tag": tag,
        "icon": static("images/icon-192.png"),
    }


def _yen(value):
    return f"{int(value):,}円"


def test_payload():
    return _payload("通知のテストです", "この端末に通知が届くようになりました。", reverse("settings"), "test")


def notify_order_received(order):
    """お客様が注文ページから注文したとき。"""
    if not PushSettings.load().on_order_received:
        return
    broadcast(_payload(
        "新しい注文が入りました",
        f"{order.store.display_name}　{_yen(order.total)}（{order.number}）",
        reverse("orders:detail", args=[order.pk]), f"order-{order.pk}"))


def notify_order_completed(order):
    """注文の自動処理（受付・本部への発注・請求の準備）がすべて済んだとき。"""
    if not PushSettings.load().on_order_completed:
        return
    broadcast(_payload(
        "注文の処理が完了しました",
        f"{order.store.display_name}　{order.number}（発注・請求の準備まで完了）",
        reverse("orders:detail", args=[order.pk]), f"order-done-{order.pk}"))
