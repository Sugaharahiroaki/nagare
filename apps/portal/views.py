"""注文ページの画面。

ここの画面はログインなしで開ける。代わりに、次のどちらかでお客様を特定する。
  - 専用URL：URL に入っているトークン（店舗ごとに 1 つ。管理画面で再発行できる）
  - LINE（LIFF）：LINE が発行した IDトークンをサーバーから LINE に確かめ、そのユーザーIDを使う
"""
import json
import logging
import time
from dataclasses import dataclass
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.models import record
from apps.customers.models import LineAccount, Store
from apps.orders.models import Order

from . import line, services

logger = logging.getLogger(__name__)

# LINE の本人確認の結果を覚えておく場所と時間（過ぎたら、もう一度 LINE に確かめる）
LINE_SESSION_KEY = "portal_line"
LINE_SESSION_SECONDS = 12 * 60 * 60


@dataclass
class Visitor:
    """いま注文ページを開いているお客様。"""

    store: Store
    channel: str
    token: str | None = None  # 専用URLのトークン。LINE から開いたときは None
    line_user_id: str = ""

    @property
    def is_liff(self):
        return self.token is None

    def url(self, name, *args):
        if self.is_liff:
            return reverse(f"portal:liff_{name}", args=args)
        return reverse(f"portal:{name}", args=[self.token, *args])

    @property
    def urls(self):
        return {name: self.url(name) for name in ("form", "confirm", "submit")}


def _line_user_id(request):
    """このブラウザで本人確認が済んでいる LINE のユーザーID。済んでいなければ空文字。"""
    data = request.session.get(LINE_SESSION_KEY) or {}
    if not data.get("uid") or time.time() - data.get("at", 0) > LINE_SESSION_SECONDS:
        return ""
    return data["uid"]


def _line_account(user_id):
    return LineAccount.objects.select_related("store__organization").filter(line_user_id=user_id).first()


def _require_liff():
    if not (settings.LIFF_ID and settings.LINE_LOGIN_CHANNEL_ID):
        raise Http404("LINE 用の注文ページは設定されていません。")


def _resolve(request, order_token):
    """お客様を特定して Visitor を返す。特定できないときは、行き先（リダイレクト）を返す。"""
    if order_token is not None:
        store = Store.objects.select_related("organization").filter(order_token=order_token).first()
        if store is None or not store.can_order_online:
            raise Http404("この注文ページは使えません。")
        via = request.POST.get("via") or request.GET.get("via")
        channel = Order.Channel.EMAIL if via == "email" else Order.Channel.WEB
        return Visitor(store, channel, token=order_token)

    _require_liff()
    user_id = _line_user_id(request)
    if not user_id:
        return redirect("portal:liff_entry")
    account = _line_account(user_id)
    if account is None:
        return redirect("portal:liff_register")
    if not account.can_order:
        return redirect("portal:liff_pending")
    return Visitor(account.store, Order.Channel.LINE, line_user_id=user_id)


def portal_page(view):
    """注文ページの画面に共通の準備（ログイン不要・キャッシュ禁止・お客様の特定）。"""

    @login_not_required
    @never_cache
    @wraps(view)
    def wrapper(request, order_token=None, **kwargs):
        visitor = _resolve(request, order_token)
        if isinstance(visitor, HttpResponse):
            return visitor
        return view(request, visitor, **kwargs)

    return wrapper


def _render_form(request, visitor, cart, key, status=200):
    return render(request, "portal/form.html", {
        "store": visitor.store, "visitor": visitor, "urls": visitor.urls, "cart": cart, "key": key,
        "via": "email" if visitor.channel == Order.Channel.EMAIL else "",
        "today": timezone.localdate(), "max_quantity": services.MAX_QUANTITY,
        "max_note_length": services.MAX_NOTE_LENGTH,
    }, status=status)


@require_http_methods(["GET", "POST"])
@portal_page
def order_form(request, visitor):
    """商品を選ぶ画面。POST は、確認画面の「戻って修正する」から入力内容を持って戻るとき。"""
    if request.method == "POST":
        cart = services.read_cart(visitor.store, request.POST, strict=False)
        key = services.clean_key(request.POST.get("idempotency_key"))
    else:
        cart, key = services.read_cart(visitor.store), None
    return _render_form(request, visitor, cart, key or services.new_key())


@require_POST
@portal_page
def order_confirm(request, visitor):
    """確認画面。ここではまだ保存しない。"""
    cart = services.read_cart(visitor.store, request.POST)
    key = services.clean_key(request.POST.get("idempotency_key")) or services.new_key()
    if cart.errors:
        return _render_form(request, visitor, cart, key)
    lines = [{"name": row["product"].name, "unit": row["product"].unit, "quantity": row["quantity"],
              "unit_price": row["price"], "amount": row["amount"]} for row in cart.chosen]
    return render(request, "portal/confirm.html", {
        "store": visitor.store, "visitor": visitor, "urls": visitor.urls, "cart": cart, "key": key,
        "lines": lines, "via": "email" if visitor.channel == Order.Channel.EMAIL else "",
    })


@require_POST
@portal_page
def order_submit(request, visitor):
    """注文を保存して、完了画面へ進む。確認画面の内容は信用せず、ここでもう一度すべて検証する。"""
    key = services.clean_key(request.POST.get("idempotency_key"))
    # 同じキーの注文がすでにあれば（ボタンの二度押し・再読み込み）、その注文の完了画面を出す
    existing = services.find_order(visitor.store, key)
    if existing:
        return redirect(visitor.url("done", existing.number))

    cart = services.read_cart(visitor.store, request.POST)
    if key is None:
        cart.errors.append("画面の有効期限が切れました。お手数ですが、もう一度「確認へ進む」からお進みください。")
    if cart.errors:
        return _render_form(request, visitor, cart, key or services.new_key())

    try:
        order, created = services.place_order(
            visitor.store, cart, channel=visitor.channel, key=key, line_user_id=visitor.line_user_id)
    except services.TooManyOrders:
        cart.errors.append("短い時間に注文が続いたため、受け付けを一時的に止めています。1分ほど待ってから、もう一度お試しください。")
        return _render_form(request, visitor, cart, key, status=429)
    except ValidationError as exc:
        cart.errors.extend(exc.messages)
        return _render_form(request, visitor, cart, services.new_key())

    if created:
        record(None, "注文ページから注文", order, f"{visitor.store.display_name}（{order.get_channel_display()}）")
        # LINE の人には、完了画面から LINE のトークで返信する（下の line_webhook）。それ以外の人にはメール
        if order.channel != Order.Channel.LINE:
            services.send_receipt_email(order)
    return redirect(visitor.url("done", order.number))


@require_GET
@portal_page
def order_done(request, visitor, number):
    """完了画面。注文番号と、保存された注文内容を出す。"""
    order = get_object_or_404(
        Order.objects.prefetch_related("items__product"),
        number=number, store=visitor.store, idempotency_key__isnull=False)
    # 商品名と単価は、注文した時点のもの（明細に保存した値）を出す
    lines = [{"name": item.display_name, "unit": item.product.unit, "quantity": item.quantity,
              "unit_price": item.unit_price, "amount": item.amount} for item in order.items.all()]
    context = {"store": visitor.store, "visitor": visitor, "urls": visitor.urls, "order": order, "lines": lines}
    if visitor.is_liff:
        context["liff_id"] = settings.LIFF_ID
        # まだ LINE で返信していない本人の注文だけ、トークに「注文しました」を送ってもらう
        if (order.channel == Order.Channel.LINE and order.line_user_id == visitor.line_user_id
                and order.receipt_status != Order.Receipt.SENT and order.status != Order.Status.CANCELLED):
            context["line_message"] = services.order_message(order.number)
    return render(request, "portal/done.html", context)


# ---------------------------------------------------------------
# LINE（LIFF）から開いたとき
# ---------------------------------------------------------------
@login_not_required
@never_cache
@ensure_csrf_cookie
@require_GET
def liff_entry(request):
    """LIFF の入口。画面側で LIFF を初期化し、IDトークンを liff_verify に送る。"""
    _require_liff()
    return render(request, "portal/liff_entry.html", {"liff_id": settings.LIFF_ID})


@login_not_required
@never_cache
@require_POST
def liff_verify(request):
    """IDトークンを LINE に確かめ、本人と分かった LINE のユーザーIDをセッションに覚える。

    画面から送られてきたユーザーIDは使わない（IDトークンから取り出したものだけを信用する）。
    """
    _require_liff()
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        body = {}
    id_token = body.get("id_token") if isinstance(body, dict) else None
    try:
        user_id = line.verify_id_token(id_token)
    except line.LineError as exc:
        logger.warning("LINE の本人確認ができませんでした：%s", exc)
        request.session.pop(LINE_SESSION_KEY, None)
        return JsonResponse({
            "ok": False, "expired": exc.expired,
            "message": "LINE の本人確認ができませんでした。画面を閉じて、もう一度開いてください。",
        }, status=403)

    request.session.cycle_key()
    request.session[LINE_SESSION_KEY] = {"uid": user_id, "at": int(time.time())}
    account = _line_account(user_id)
    if account is None:
        target = "portal:liff_register"
    else:
        target = "portal:liff_form" if account.can_order else "portal:liff_pending"
    return JsonResponse({"ok": True, "next": reverse(target)})


@login_not_required
@never_cache
@require_http_methods(["GET", "POST"])
def liff_register(request):
    """初回登録。名前を入れてもらい、承認待ちの LINE連携として保存する。"""
    _require_liff()
    user_id = _line_user_id(request)
    if not user_id:
        return redirect("portal:liff_entry")
    account = _line_account(user_id)
    if account is not None:
        return redirect("portal:liff_form" if account.can_order else "portal:liff_pending")

    name, error = "", ""
    if request.method == "POST":
        name = " ".join(request.POST.get("name", "").split())
        if not name:
            error = "お店の名前を入力してください。"
        elif len(name) > 120:
            error = "お店の名前は 120 文字までで入力してください。"
        else:
            account, created = LineAccount.objects.get_or_create(line_user_id=user_id, defaults={"name": name})
            if created:
                record(None, "LINEから初回登録", account, "承認待ち。管理画面の「LINE連携」で店舗を選んで承認してください。")
            return redirect("portal:liff_pending")
    return render(request, "portal/liff_register.html", {"name": name, "error": error})


@login_not_required
@never_cache
@require_GET
def liff_pending(request):
    """承認待ちの案内。"""
    _require_liff()
    user_id = _line_user_id(request)
    if not user_id:
        return redirect("portal:liff_entry")
    account = _line_account(user_id)
    if account is None:
        return redirect("portal:liff_register")
    if account.can_order:
        return redirect("portal:liff_form")
    return render(request, "portal/liff_pending.html", {"account": account})


@csrf_exempt
@login_not_required
@require_POST
def line_webhook(request):
    """LINE 公式アカウントの webhook。署名が正しいものだけを受け付ける。"""
    if not line.valid_signature(request.body, request.headers.get("X-Line-Signature", "")):
        return HttpResponseBadRequest("invalid signature")
    try:
        payload = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest("invalid body")
    events = payload.get("events") if isinstance(payload, dict) else None
    for event in events if isinstance(events, list) else []:
        try:
            services.handle_line_event(event)
        except Exception:  # noqa: BLE001  1件の失敗で、ほかのイベントの処理を止めない
            logger.exception("LINE の webhook の処理に失敗しました。")
    return HttpResponse("OK")
