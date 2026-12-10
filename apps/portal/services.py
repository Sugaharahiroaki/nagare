"""注文ページ（お客様が専用URLや LINE から自分で注文する画面）の業務処理。

注文そのものは、社内の注文登録と同じ orders.services.create_order で保存する。
ここで足しているのは、入力の検証・二重送信の防止・回数制限・受付の返信（メール／LINE）。
"""
import datetime as dt
import logging
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import CompanyProfile
from apps.orders.models import Order
from apps.orders.services import calculate_totals, create_order
from apps.products.models import Product
from apps.products.services import price_table_for_store
from apps.push import services as push_services

from . import line

logger = logging.getLogger(__name__)

MAX_QUANTITY = 9999
MAX_NOTE_LENGTH = 500
# 同じお客様から、この秒数のあいだに受け付ける注文の数（いたずら・誤操作の連続送信を止める）
ORDER_LIMIT = 5
ORDER_LIMIT_SECONDS = 60
# 注文番号の重複（同時に注文が入ったとき）で番号を取り直す回数
NUMBER_RETRIES = 3

# LINE のトークに届く「注文しました（注文番号：ORD-000001）」から注文番号を読み取る
ORDER_MESSAGE = re.compile(r"注文番号\s*[：:]\s*([A-Za-z0-9][A-Za-z0-9-]{2,19})")


class TooManyOrders(Exception):
    """短い時間に注文が続いたため、受け付けを止めた。"""


def order_message(number):
    """注文のあと、お客様のトークから送ってもらうメッセージ。"""
    return f"注文しました（注文番号：{number}）"


# ---------------------------------------------------------------
# 入力の読み取りと検証
# ---------------------------------------------------------------
@dataclass
class Cart:
    """注文ページの入力内容。"""

    rows: list = field(default_factory=list)  # 画面に並べる全商品（数量 0 を含む）
    note: str = ""
    desired_date: dt.date | None = None
    desired_date_raw: str = ""
    errors: list = field(default_factory=list)

    @property
    def chosen(self):
        """数量が 1 以上の行。"""
        return [row for row in self.rows if row["quantity"] > 0]

    @property
    def lines(self):
        """create_order に渡す明細。単価は、いまこのお客様に適用される価格。"""
        return [{"product": r["product"], "quantity": r["quantity"], "unit_price": r["price"]} for r in self.chosen]

    @property
    def totals(self):
        return calculate_totals(
            [(r["quantity"], r["price"], r["product"].tax_rate, r["product"].cost_price) for r in self.chosen])

    @property
    def total_quantity(self):
        return sum(r["quantity"] for r in self.chosen)


def _quantity(value):
    """数量の入力値を (整数, 正しいか) にして返す。空欄は 0 として扱う。"""
    text = str(value if value is not None else "").strip()
    if text == "":
        return 0, True
    if not text.isascii() or not text.isdigit():
        return 0, False
    number = int(text)
    return (number, True) if number <= MAX_QUANTITY else (0, False)


def read_cart(store, data=None, *, strict=True):
    """画面の入力（数量・希望日・備考）を読み取って検証する。

    販売中の商品だけを対象にする。data が None のときは、数量がすべて 0 の状態を返す。
    strict=False は入力し直してもらう画面用で、「1つも選ばれていない」をエラーにしない。
    """
    cart = Cart()
    data = data if data is not None else {}
    prices = {row["id"]: Decimal(row["price"]) for row in price_table_for_store(store)}
    products = [p for p in Product.objects.filter(is_active=True) if p.id in prices]

    for product in products:
        quantity, ok = _quantity(data.get(f"qty_{product.id}"))
        if not ok:
            cart.errors.append(f"「{product.name}」の数量は、0〜{MAX_QUANTITY:,} の数字で入力してください。")
        price = prices[product.id]
        cart.rows.append({"product": product, "price": price, "quantity": quantity, "amount": price * quantity})

    # 画面を開いたあとで販売をやめた商品が、送信内容に入っていないかを確かめる
    listed = {product.id for product in products}
    stale = set()
    for name in data:
        if not name.startswith("qty_") or not name[4:].isascii() or not name[4:].isdigit():
            continue
        product_id = int(name[4:])
        if product_id not in listed and _quantity(data.get(name)) != (0, True):
            stale.add(product_id)
    if stale:
        names = list(Product.objects.filter(pk__in=stale).values_list("name", flat=True))
        for name in names:
            cart.errors.append(f"「{name}」は現在販売していないため、注文から外しました。内容をご確認ください。")
        if len(names) < len(stale):
            cart.errors.append("注文できない商品が含まれていました。内容をご確認ください。")

    cart.note = str(data.get("note", "")).replace("\r\n", "\n").strip()
    if len(cart.note) > MAX_NOTE_LENGTH:
        cart.errors.append(f"備考は {MAX_NOTE_LENGTH} 文字までで入力してください。")

    cart.desired_date_raw = str(data.get("desired_date", "")).strip()
    if cart.desired_date_raw:
        try:
            cart.desired_date = dt.date.fromisoformat(cart.desired_date_raw)
        except ValueError:
            cart.errors.append("お届け希望日を選び直してください。")
        else:
            if cart.desired_date < timezone.localdate():
                cart.errors.append("お届け希望日は、今日以降の日付にしてください。")

    if strict and not cart.errors and not cart.chosen:
        cart.errors.append("商品を1つ以上選んでください。")
    return cart


# ---------------------------------------------------------------
# 注文の保存（二重送信の防止・回数制限つき）
# ---------------------------------------------------------------
def new_key():
    return str(uuid.uuid4())


def clean_key(value):
    """画面に埋め込んだ二重送信防止キー（UUID）を確かめる。正しくなければ None。"""
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def find_order(store, key):
    """同じキーで、このお客様がすでに送った注文。"""
    if not key:
        return None
    return Order.objects.filter(idempotency_key=key, store=store).first()


def _over_limit(store):
    since = timezone.now() - dt.timedelta(seconds=ORDER_LIMIT_SECONDS)
    recent = Order.objects.filter(store=store, idempotency_key__isnull=False, created_at__gte=since).count()
    return recent >= ORDER_LIMIT


def place_order(store, cart, *, channel, key, line_user_id=""):
    """注文ページからの注文を保存し、(注文, 新しく作ったか) を返す。

    同じキーで 2 回呼ばれても、注文は 1 件しか作らない（2 回目は 1 回目の注文を返す）。
    """
    existing = find_order(store, key)
    if existing:
        return existing, False
    if cart.errors or not cart.chosen:
        raise ValidationError(cart.errors or ["商品を1つ以上選んでください。"])
    if _over_limit(store):
        raise TooManyOrders

    by_line = channel == Order.Channel.LINE
    receipt = Order.Receipt.PENDING if by_line or store.order_reply_email else Order.Receipt.NOT_NEEDED
    for _ in range(NUMBER_RETRIES):
        try:
            with transaction.atomic():
                order = create_order(
                    store, cart.lines, channel=channel, note=cart.note, desired_date=cart.desired_date,
                    idempotency_key=key, line_user_id=line_user_id if by_line else "", receipt_status=receipt)
            push_services.notify_order_received(order)
            return order, True
        except IntegrityError:
            # 同じキーの注文が同時に保存された（二重送信）なら、その注文を返す
            existing = Order.objects.filter(idempotency_key=key).first()
            if existing is not None:
                if existing.store_id != store.id:
                    raise ValidationError("画面の有効期限が切れました。もう一度お試しください。") from None
                return existing, False
            # そうでなければ注文番号が重なっただけなので、番号を取り直してやり直す
    raise ValidationError("ただいま注文が混み合っています。少し待ってから、もう一度お試しください。")


# ---------------------------------------------------------------
# 受付の返信
# ---------------------------------------------------------------
def _yen(value):
    return f"{int(value):,}円"


def _item_lines(order, with_amount=False):
    lines = []
    for item in order.items.select_related("product"):
        text = f"・{item.display_name} × {item.quantity}{item.product.unit}"
        lines.append(f"{text}　{_yen(item.amount)}" if with_amount else text)
    return lines


def _mark_receipt(order, status, error=""):
    order.receipt_status, order.receipt_error = status, error[:255]
    order.receipt_sent_at = timezone.now() if status == Order.Receipt.SENT else order.receipt_sent_at
    order.save(update_fields=["receipt_status", "receipt_error", "receipt_sent_at", "updated_at"])


def receipt_mail_body(order):
    store, company = order.store, CompanyProfile.load()
    lines = [
        f"{store.display_name} 様", "",
        "ご注文ありがとうございます。下記の内容で受け付けました。", "",
        f"注文番号：{order.number}",
        f"注文日時：{timezone.localtime(order.ordered_at):%Y年%m月%d日 %H:%M}", "",
        "■ ご注文内容", *_item_lines(order, with_amount=True), "",
        f"小計（税抜）：{_yen(order.subtotal)}",
        f"消費税：{_yen(order.tax)}",
        f"合計（税込）：{_yen(order.total)}",
    ]
    if order.desired_date:
        lines += ["", f"お届け希望日：{order.desired_date:%Y年%m月%d日}"]
    if order.note:
        lines += ["", "■ 備考", order.note]
    lines += [
        "", "内容に誤りがある場合は、お手数ですが下記までご連絡ください。", "",
        company.name, *([f"電話：{company.phone}"] if company.phone else []),
        *([f"メール：{company.email}"] if company.email else []),
    ]
    return "\n".join(lines)


def send_receipt_email(order):
    """受付メールを送る。送れなくても注文は取り消さず、状態を「送信失敗」にして残す。"""
    to = order.store.order_reply_email
    if not to:
        _mark_receipt(order, Order.Receipt.NOT_NEEDED)
        return False
    company = CompanyProfile.load()
    subject = f"【{company.short_name or company.name}】ご注文を受け付けました（{order.number}）"
    try:
        send_mail(subject, receipt_mail_body(order), settings.DEFAULT_FROM_EMAIL, [to])
    except Exception as exc:  # noqa: BLE001  メールの失敗でお客様の注文を失わないよう、すべて受け止める
        logger.exception("受付メールを送れませんでした（注文 %s）", order.number)
        _mark_receipt(order, Order.Receipt.FAILED, f"{type(exc).__name__}: {exc}")
        return False
    _mark_receipt(order, Order.Receipt.SENT)
    return True


def line_receipt_texts(order):
    """LINE で返す受付メッセージ（吹き出しは最大 5 つ）。注文番号・商品と数量・合計を入れる。"""
    if order.status == Order.Status.CANCELLED:
        return [f"注文番号：{order.number}\nこのご注文はキャンセル済みです。"]
    items = _item_lines(order)
    head = f"ご注文を受け付けました。\n注文番号：{order.number}"
    foot = f"合計：{_yen(order.total)}（税込）"

    chunks, current = [], ""
    for item in items:
        if current and len(current) + len(item) + 1 > line.MAX_BUBBLE_CHARS:
            chunks.append(current)
            current = item
        else:
            current = f"{current}\n{item}" if current else item
    if current:
        chunks.append(current)

    single = "\n\n".join([head, *chunks, foot])
    if len(single) <= line.MAX_BUBBLE_CHARS:
        return [single]
    room = line.MAX_BUBBLES - 2  # 最初（注文番号）と最後（合計）の吹き出しを除いた残り
    if len(chunks) > room:
        chunks = chunks[:room]
        hidden = len(items) - sum(chunk.count("\n") + 1 for chunk in chunks)
        chunks[-1] += f"\n…ほか {hidden} 点"
    return [head, *chunks, foot]


def handle_line_event(event):
    """LINE の webhook のイベント 1 件を処理する。返信したら True。

    お客様のトークから届いた「注文しました（注文番号：…）」にだけ、リプライで受付内容を返す。
    注文した本人（同じ LINE ユーザー）からのメッセージでなければ、何も返さない。
    """
    if not isinstance(event, dict) or event.get("type") != "message":
        return False
    message, source = event.get("message") or {}, event.get("source") or {}
    if message.get("type") != "text" or source.get("type") != "user":
        return False
    match = ORDER_MESSAGE.search(str(message.get("text") or ""))
    user_id, reply_token = source.get("userId"), event.get("replyToken")
    if not (match and user_id and reply_token):
        return False

    order = Order.objects.filter(
        number=match.group(1), channel=Order.Channel.LINE, line_user_id=user_id).select_related("store").first()
    if order is None:
        logger.warning("LINE で届いた注文番号 %s は、この LINE ユーザーの注文ではありません。", match.group(1))
        return False
    try:
        line.reply(reply_token, line_receipt_texts(order))
    except line.LineError as exc:
        logger.error("LINE で受付を返信できませんでした（注文 %s）：%s", order.number, exc)
        if order.receipt_status != Order.Receipt.SENT:
            _mark_receipt(order, Order.Receipt.FAILED, str(exc))
        return False
    if order.receipt_status != Order.Receipt.SENT:
        _mark_receipt(order, Order.Receipt.SENT)
    return True
