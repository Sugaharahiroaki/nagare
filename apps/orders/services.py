"""注文の業務処理（登録・疑似自動処理・配送更新・キャンセル）。"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.automation.models import AutomationFlow, Notification
from apps.automation.services import DEMO, resolve_notifications, run_flow
from apps.billing.services import add_order_to_invoice, remove_order_from_invoice
from apps.core.utils import next_code, round_yen
from apps.customers.models import Store
from apps.products.services import get_price
from apps.push import services as push_services

from .models import Order, OrderItem, Shipment, SupplierOrder

ORDER_PROBLEM_KINDS = [
    Notification.Kind.ADDRESS, Notification.Kind.ORDER_CHECK,
    Notification.Kind.CUSTOMER_INFO, Notification.Kind.SUPPLIER_ERROR,
]


def calculate_totals(lines):
    """明細 [(数量, 単価, 税率, 仕入単価)] から 小計・消費税・合計・原価 を計算する。

    消費税は税率ごとに合算してから1円未満を四捨五入する。
    """
    by_rate = defaultdict(Decimal)
    cost_total = Decimal("0")
    for quantity, unit_price, tax_rate, cost_price in lines:
        by_rate[Decimal(tax_rate)] += Decimal(unit_price) * quantity
        cost_total += Decimal(cost_price) * quantity
    subtotal = sum(by_rate.values(), Decimal("0"))
    tax = sum((round_yen(amount * rate / Decimal("100")) for rate, amount in by_rate.items()), Decimal("0"))
    return {"subtotal": subtotal, "tax": tax, "total": subtotal + tax, "cost_total": cost_total}


def recalc_order(order):
    items = list(order.items.all())
    totals = calculate_totals([(i.quantity, i.unit_price, i.tax_rate, i.cost_price) for i in items])
    for key, value in totals.items():
        setattr(order, key, value)
    return order


@transaction.atomic
def create_order(store, lines, *, channel=Order.Channel.PHONE, delivery=None, note="", ordered_at=None,
                 desired_date=None, idempotency_key=None, line_user_id="",
                 receipt_status=Order.Receipt.NOT_NEEDED):
    """注文を登録する。

    lines: [{"product": Product, "quantity": int, "unit_price": Decimal|None}]
    unit_price を省略すると、価格の優先順位（店舗別→法人別→標準）で自動取得する。
    delivery を省略すると、顧客台帳の配送先を自動取得する。
    desired_date 以降は、お客様が注文ページから注文したときに使う（apps/portal/services.py）。
    """
    if not lines:
        raise ValidationError("商品を1つ以上選んでください。")
    if delivery is None:
        delivery = {
            "postal_code": store.delivery_parts["postal_code"],
            "address": store.delivery_full_address,
            "contact": store.delivery_contact_display,
            "phone": store.delivery_phone_display,
        }
    order = Order.objects.create(
        number=next_code(Order, "number", "ORD-", 6), store=store, channel=channel, note=note,
        ordered_at=ordered_at or timezone.now(),
        delivery_postal_code=delivery.get("postal_code", ""), delivery_address=delivery.get("address", ""),
        delivery_contact=delivery.get("contact", ""), delivery_phone=delivery.get("phone", ""),
        desired_date=desired_date, idempotency_key=idempotency_key, line_user_id=line_user_id,
        receipt_status=receipt_status,
    )
    for line in lines:
        product, quantity = line["product"], int(line["quantity"])
        unit_price = line.get("unit_price")
        if unit_price is None:
            unit_price, _ = get_price(store, product)
        unit_price = Decimal(unit_price)
        OrderItem.objects.create(
            order=order, product=product, product_name=product.name, quantity=quantity, unit_price=unit_price,
            cost_price=product.cost_price, tax_rate=product.tax_rate, amount=unit_price * quantity,
        )
    recalc_order(order).save()
    return order


@dataclass
class ProcessResult:
    status: str  # success / pending / error / already / stopped
    message: str
    runs: list = field(default_factory=list)


def _validate_order(ctx):
    """注文受付フローの必須情報検証。"""
    order, store, terms = ctx.order, ctx.store, ctx.terms
    items = list(order.items.select_related("product"))
    if not items or any(i.quantity < 1 for i in items):
        ctx.problem(Notification.Kind.ORDER_CHECK, "注文内容の確認", "商品または数量が正しく登録されていません。")
    else:
        ctx.step("注文内容の検証", f"商品 {len(items)}点・数量 {sum(i.quantity for i in items)}")

    if store.status in (Store.Status.CANCELLED, Store.Status.PAUSED) or store.is_deleted:
        ctx.problem(Notification.Kind.ORDER_CHECK, "注文内容の確認",
                    f"「{store.get_status_display()}」のお客様からの注文です。受けてよいか確認してください。")
    if not order.delivery_address.strip():
        ctx.problem(Notification.Kind.ADDRESS, "配送先住所の確認",
                    "配送先の住所が登録されていません。住所を入力してから、もう一度自動処理を実行してください。")
    if terms is None or not terms.is_complete:
        ctx.problem(Notification.Kind.CUSTOMER_INFO, "お客様情報の不足",
                    "請求条件（締め日・支払期限・支払方法）が未設定です。お客様情報を編集してください。")
    if not ctx.problems:
        ctx.step("顧客情報の確認", f"{store.display_name}／配送先・取引条件ともに登録済み")

    if items and any(i.unit_price <= 0 for i in items):
        ctx.problem(Notification.Kind.ORDER_CHECK, "注文内容の確認", "販売単価が0円の商品があります。")
    elif items:
        ctx.step("販売価格の取得", "、".join(f"{i.product.name} {int(i.unit_price):,}円" for i in items))


@transaction.atomic
def process_order(order):
    """注文の疑似自動処理。何度実行しても、発注データ・請求対象データは重複しない。"""
    order = Order.objects.select_for_update().select_related("store__organization").get(pk=order.pk)

    if order.status == Order.Status.CANCELLED:
        return ProcessResult("stopped", "キャンセル済みの注文のため、自動処理は行いません。")
    if order.is_processed and hasattr(order, "invoice_item"):
        return ProcessResult("already", "この注文はすでに自動処理が完了しています。発注や請求が二重に作られることはありません。")

    runs = []

    # --- 1. 注文受付：検証 → 金額計算 → 受付通知 ---
    if order.verified_at is None:
        def intake(ctx):
            recalc_order(order)
            ctx.step("注文金額の計算",
                     f"小計 {int(order.subtotal):,}円＋消費税 {int(order.tax):,}円＝合計 {int(order.total):,}円")
            result = ctx.gateways.notifier.send_order_received(order)
            ctx.step("お客様への受付通知", result.message, DEMO)
            order.verified_at = timezone.now()
            order.status = Order.Status.TO_ORDER
            order.save()

        run = run_flow(AutomationFlow.ORDER_INTAKE, order=order, validate=_validate_order, process=intake,
                       success_message=f"注文 {order.number} を受け付けました（{order.store.display_name}）")
        if run is None:
            return ProcessResult("stopped", "「注文受付」の自動化が停止中のため、処理を行いませんでした。")
        runs.append(run)
        if run.result != run.Result.SUCCESS:
            order.status = Order.Status.NEEDS_CHECK
            order.save(update_fields=["status", "updated_at"])
            return ProcessResult(run.result, "確認が必要な点があるため、自動処理を止めました。ホーム画面の「確認が必要な業務」に追加しました。", runs)

    # --- 2. メーカー発注：発注データ作成 → 発注（疑似） ---
    if order.supplier_ordered_at is None:
        def supplier(ctx):
            supplier_order, created = SupplierOrder.objects.get_or_create(
                order=order, defaults={"number": next_code(SupplierOrder, "number", "PO-", 6)})
            supplier_order.payload = {
                "delivery": {"address": order.delivery_address, "contact": order.delivery_contact,
                             "phone": order.delivery_phone},
                "items": [{"code": i.product.code, "name": i.product.name, "quantity": i.quantity}
                          for i in order.items.select_related("product")],
            }
            ctx.step("メーカー発注データの作成",
                     f"発注番号 {supplier_order.number}" + ("" if created else "（作成済みのデータを使用）"))
            result = ctx.gateways.supplier.submit(supplier_order)
            if not result.ok:
                raise RuntimeError(result.message)
            supplier_order.status = SupplierOrder.Status.SENT
            supplier_order.sent_at = timezone.now()
            supplier_order.save()
            ctx.step("発注処理", result.message, DEMO)
            Shipment.objects.get_or_create(order=order)
            order.supplier_ordered_at = supplier_order.sent_at
            order.status = Order.Status.ORDERED
            order.save()

        run = run_flow(AutomationFlow.SUPPLIER_ORDER, order=order, process=supplier,
                       success_message=f"注文 {order.number} のメーカー発注データを作成しました（疑似発注）")
        if run is not None:
            runs.append(run)
            if run.result != run.Result.SUCCESS:
                return ProcessResult("error", "メーカー発注でエラーが発生しました。確認事項に追加しました。", runs)

    # --- 3. 請求：請求対象データの作成 ---
    if not hasattr(order, "invoice_item"):
        def billing(ctx):
            item, created = add_order_to_invoice(order)
            ctx.step("請求対象データの作成",
                     f"{item.invoice.organization.billing_display} 宛の請求（{item.invoice.period_start:%m/%d}〜"
                     f"{item.invoice.period_end:%m/%d}分）に追加")

        run = run_flow(AutomationFlow.INVOICE_CREATE, order=order, process=billing,
                       success_message=f"注文 {order.number} を請求対象に追加しました")
        if run is not None:
            runs.append(run)

    resolve_notifications(kinds=ORDER_PROBLEM_KINDS, order=order)
    if order.supplier_ordered_at is None:
        return ProcessResult("success", "注文を受け付けました。「メーカー発注」の自動化が停止中のため、発注待ちです。", runs)
    push_services.notify_order_completed(order)
    return ProcessResult("success", "自動処理が完了しました。", runs)


@transaction.atomic
def update_delivery(order, *, postal_code, address, contact, phone):
    """注文の配送先を修正する（確認待ちの解消用）。"""
    order.delivery_postal_code, order.delivery_address = postal_code, address
    order.delivery_contact, order.delivery_phone = contact, phone
    order.save()
    return order


@transaction.atomic
def mark_shipped(order):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Order.Status.ORDERED:
        raise ValidationError("メーカー発注が済んだ注文だけ、発送済みにできます。")

    now = timezone.now()
    shipment, _ = Shipment.objects.get_or_create(order=order)

    def process(ctx):
        result = ctx.gateways.shipping.request_tracking(order)
        shipment.status, shipment.shipped_at = Shipment.Status.SHIPPED, now
        shipment.carrier, shipment.tracking_number = "デモ運輸", result.reference
        shipment.save()
        ctx.step("発送情報の反映", f"お問い合わせ番号 {result.reference}（デモ用の番号です）", DEMO)

    run_flow(AutomationFlow.SHIPMENT_UPDATE, order=order, process=process,
             success_message=f"注文 {order.number} を発送済みにしました")
    order.status, order.shipped_at = Order.Status.SHIPPED, now
    order.save()
    return order


@transaction.atomic
def mark_delivered(order):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Order.Status.SHIPPED:
        raise ValidationError("発送済みの注文だけ、配送完了にできます。")
    now = timezone.now()

    def process(ctx):
        Shipment.objects.filter(order=order).update(status=Shipment.Status.DELIVERED, delivered_at=now)
        ctx.step("配送完了の反映", "お届けが完了しました", DEMO)

    run_flow(AutomationFlow.SHIPMENT_UPDATE, order=order, process=process,
             success_message=f"注文 {order.number} の配送が完了しました")
    order.status, order.delivered_at = Order.Status.DELIVERED, now
    order.save()
    return order


@transaction.atomic
def cancel_order(order):
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status in (Order.Status.SHIPPED, Order.Status.DELIVERED):
        raise ValidationError("発送済みの注文はキャンセルできません。")
    if order.status == Order.Status.CANCELLED:
        return order
    remove_order_from_invoice(order)
    order.status, order.cancelled_at = Order.Status.CANCELLED, timezone.now()
    order.save()
    resolve_notifications(kinds=ORDER_PROBLEM_KINDS, order=order)
    return order
