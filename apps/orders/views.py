from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.audit.models import record
from apps.core.utils import paginate
from apps.customers.models import Store
from apps.customers.services import missing_info
from apps.products.models import Product
from apps.products.services import price_table_for_store

from . import services
from .models import Order


def order_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    orders = Order.objects.select_related("store__organization").prefetch_related("items__product")
    if query:
        orders = orders.filter(
            Q(number__icontains=query) | Q(store__name__icontains=query)
            | Q(store__organization__name__icontains=query)
            | Q(store__organization__name_kana__icontains=query)
        )
    counts = dict(Order.objects.order_by().values_list("status").annotate(n=Count("id")))
    filters = [("", "すべて", sum(counts.values()))]
    filters += [(value, label, counts.get(value, 0)) for value, label in Order.Status.choices]
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    return render(request, "orders/list.html", {
        "page": paginate(request, orders, 20), "query": query, "status": status,
        "filters": filters, "total": orders.count(),
    })


def _store_options():
    stores = Store.objects.filter(is_deleted=False).exclude(status=Store.Status.CANCELLED).select_related("organization")
    return [
        {"id": s.id, "label": s.display_name,
         "sub": f"{s.code}　{s.get_status_display()}　{s.delivery_full_address or '配送先未登録'}",
         "keywords": f"{s.organization.name_kana} {s.organization.code} {s.phone} {s.contact_name}"}
        for s in stores
    ]


def _store_payload(store):
    """注文画面に自動反映する、店舗の配送先・取引条件・販売単価。"""
    terms = getattr(store, "trading_condition", None)
    return {
        "id": store.id, "name": store.display_name, "code": store.code,
        "status": store.get_status_display(),
        "delivery": {
            "postal_code": store.delivery_parts["postal_code"], "address": store.delivery_full_address,
            "contact": store.delivery_contact_display, "phone": store.delivery_phone_display,
        },
        "terms": {
            "closing": terms.get_closing_day_display() if terms and terms.closing_day else "未設定",
            "due": terms.get_payment_due_display() if terms and terms.payment_due else "未設定",
            "method": terms.get_payment_method_display() if terms and terms.payment_method else "未設定",
            "shipping": terms.get_shipping_terms_display() if terms and terms.shipping_terms else "未設定",
            "price_tier": terms.get_price_tier_display() if terms else "標準価格",
        },
        "prices": price_table_for_store(store),
        "missing": missing_info(store),
    }


@require_GET
def store_info(request, store_id):
    store = get_object_or_404(Store.objects.select_related("organization"), pk=store_id, is_deleted=False)
    return JsonResponse(_store_payload(store))


def _parse_lines(post):
    """注文明細の入力値を検証して (明細, エラー) を返す。"""
    products = {str(p.id): p for p in Product.objects.filter(is_active=True)}
    lines, errors = [], []
    rows = zip(post.getlist("product"), post.getlist("quantity"), post.getlist("unit_price"))
    for index, (product_id, quantity, unit_price) in enumerate(rows, start=1):
        if not product_id:
            continue
        product = products.get(product_id)
        if product is None:
            errors.append(f"{index}行目：商品を選び直してください。")
            continue
        try:
            quantity = int(quantity)
            if not 1 <= quantity <= 9999:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"{index}行目：数量は1以上の数字で入力してください。")
            continue
        price = None
        if str(unit_price).strip():
            try:
                price = Decimal(str(unit_price).replace(",", "").strip())
                if price < 0 or price != price.to_integral_value() or price > Decimal("99999999"):
                    raise InvalidOperation
            except InvalidOperation:
                errors.append(f"{index}行目：販売単価は0以上の整数で入力してください。")
                continue
        lines.append({"product": product, "quantity": quantity, "unit_price": price})
    if not lines and not errors:
        errors.append("商品を1つ以上選んでください。")
    return lines, errors


def order_create(request):
    errors, state = [], {"store_id": None, "lines": []}
    preset = request.GET.get("store", "")
    if preset.isdigit() and Store.objects.filter(pk=preset, is_deleted=False).exists():
        state["store_id"] = int(preset)

    if request.method == "POST":
        post = request.POST
        store = Store.objects.filter(pk=post.get("store") or 0, is_deleted=False).select_related("organization").first()
        if store is None:
            errors.append("お客様（店舗）を選んでください。")
        lines, line_errors = _parse_lines(post)
        errors += line_errors
        channel = post.get("channel")
        if channel not in Order.Channel.values:
            channel = Order.Channel.PHONE
        delivery = {
            "postal_code": post.get("delivery_postal_code", "").strip()[:8],
            "address": post.get("delivery_address", "").strip()[:255],
            "contact": post.get("delivery_contact", "").strip()[:60],
            "phone": post.get("delivery_phone", "").strip()[:20],
        }
        if not errors:
            order = services.create_order(store, lines, channel=channel, delivery=delivery,
                                          note=post.get("note", "").strip())
            record(request.user, "注文を登録", order, store.display_name)
            messages.success(request, f"注文 {order.number} を登録しました。「自動処理を実行する」を押すと、発注から請求の準備まで進みます。")
            return redirect("orders:detail", pk=order.pk)
        state = {
            "store_id": store.id if store else None, "delivery": delivery, "channel": channel,
            "note": post.get("note", ""),
            "lines": [{"product": p, "quantity": q, "unit_price": u} for p, q, u in zip(
                post.getlist("product"), post.getlist("quantity"), post.getlist("unit_price"))],
        }

    return render(request, "orders/form.html", {
        "errors": errors, "state": state, "stores": _store_options(),
        "channels": Order.Channel.choices,
    })


def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("store__organization").prefetch_related("items__product"), pk=pk)
    cancelled = order.status == Order.Status.CANCELLED
    steps = [
        ("受付", "inbox", order.ordered_at, "注文を受け付けました"),
        ("確認", "clipboard-check", order.verified_at, "注文内容・配送先・価格を確認しました"),
        ("発注", "factory", order.supplier_ordered_at, "メーカー発注データを作成しました（疑似発注）"),
        ("発送", "truck", order.shipped_at, "商品を発送しました"),
        ("配送完了", "package-check", order.delivered_at, "お届けが完了しました"),
    ]
    progress, current_marked = [], False
    for label, icon, at, text in steps:
        if at:
            state = "done"
        elif not current_marked and not cancelled:
            state, current_marked = "current", True
        else:
            state = "todo"
        progress.append({"label": label, "icon": icon, "at": at, "text": text, "state": state})

    runs = list(order.automation_runs.select_related("flow").order_by("executed_at", "id"))
    return render(request, "orders/detail.html", {
        "order": order, "store": order.store, "progress": progress, "runs": runs,
        "just_ran": request.GET.get("ran") == "1",
        "problems": order.notifications.filter(is_resolved=False),
        "supplier_order": getattr(order, "supplier_order", None),
        "shipment": getattr(order, "shipment", None),
        "invoice_item": getattr(order, "invoice_item", None),
        "can_process": not cancelled and not (order.is_processed and hasattr(order, "invoice_item")),
        "can_cancel": order.status not in (Order.Status.SHIPPED, Order.Status.DELIVERED, Order.Status.CANCELLED),
    })


@require_POST
def order_process(request, pk):
    order = get_object_or_404(Order, pk=pk)
    result = services.process_order(order)
    record(request.user, "自動処理を実行", order, result.message)
    level = {"success": messages.SUCCESS, "already": messages.INFO, "stopped": messages.WARNING,
             "pending": messages.WARNING, "error": messages.ERROR}.get(result.status, messages.INFO)
    messages.add_message(request, level, result.message)
    return redirect(f"{order.get_absolute_url()}?ran=1" if result.runs else order.get_absolute_url())


@require_POST
def order_delivery_update(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.is_processed:
        messages.warning(request, "すでに発注済みのため、配送先は変更できません。")
        return redirect(order)
    address = request.POST.get("delivery_address", "").strip()[:255]
    if not address:
        messages.error(request, "配送先の住所を入力してください。")
        return redirect(order)
    services.update_delivery(
        order, postal_code=request.POST.get("delivery_postal_code", "").strip()[:8], address=address,
        contact=request.POST.get("delivery_contact", "").strip()[:60],
        phone=request.POST.get("delivery_phone", "").strip()[:20],
    )
    record(request.user, "注文の配送先を修正", order)
    result = services.process_order(order)
    messages.add_message(request, messages.SUCCESS if result.status == "success" else messages.WARNING,
                         f"配送先を保存しました。{result.message}")
    return redirect(f"{order.get_absolute_url()}?ran=1" if result.runs else order.get_absolute_url())


def _transition(request, pk, action, label, done_message):
    order = get_object_or_404(Order, pk=pk)
    try:
        action(order)
    except ValidationError as exc:
        messages.error(request, "、".join(exc.messages))
    else:
        record(request.user, label, order)
        messages.success(request, done_message.format(number=order.number))
    return redirect(order)


@require_POST
def order_ship(request, pk):
    return _transition(request, pk, services.mark_shipped, "発送済みに変更", "注文 {number} を「発送済み」にしました。")


@require_POST
def order_deliver(request, pk):
    return _transition(request, pk, services.mark_delivered, "配送完了に変更", "注文 {number} を「配送完了」にしました。")


@require_POST
def order_cancel(request, pk):
    return _transition(request, pk, services.cancel_order, "注文をキャンセル", "注文 {number} をキャンセルしました。")
