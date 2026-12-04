from django.contrib import messages
from django.db.models import Count, Exists, Max, OuterRef, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.models import record
from apps.automation.models import AutomationFlow, AutomationRun, CustomerAutomationSetting, Notification
from apps.billing.models import Invoice
from apps.core.utils import day_start, month_start, paginate
from apps.orders.models import Order
from apps.products.models import CustomerPrice

from . import services
from .forms import ActivityForm, CustomerForm
from .models import Organization, Store

NOT_CANCELLED = ~Q(orders__status=Order.Status.CANCELLED)


def _organization_options():
    """「登録済みの法人に店舗を追加」用の選択肢。"""
    organizations = Organization.objects.filter(is_active=True).annotate(
        store_count=Count("stores", filter=Q(stores__is_deleted=False)))
    return [
        {"id": o.id, "label": o.name, "sub": f"{o.code}　{o.full_address or '所在地未登録'}　店舗数 {o.store_count}",
         "keywords": f"{o.name_kana} {o.code} {o.phone}"}
        for o in organizations
    ]


def customer_list(request):
    today = timezone.localdate()
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")

    base = Store.objects.filter(is_deleted=False)
    open_note = Notification.objects.filter(store=OuterRef("pk"), is_resolved=False)
    follow_filter = Q(needs_follow=True) | Q(has_open_note=True)

    stores = base.select_related("organization", "installation").annotate(
        has_open_note=Exists(open_note),
        last_order=Max("orders__ordered_at", filter=NOT_CANCELLED),
        month_total=Sum("orders__subtotal",
                        filter=NOT_CANCELLED & Q(orders__ordered_at__gte=day_start(month_start(today)))),
    )
    if query:
        stores = stores.filter(
            Q(name__icontains=query) | Q(code__icontains=query) | Q(contact_name__icontains=query)
            | Q(phone__icontains=query) | Q(organization__name__icontains=query)
            | Q(organization__name_kana__icontains=query) | Q(organization__code__icontains=query)
            | Q(organization__phone__icontains=query)
        )
    if status == "follow":
        stores = stores.filter(follow_filter)
    elif status in Store.Status.values:
        stores = stores.filter(status=status)

    counts = dict(base.order_by().values_list("status").annotate(n=Count("id")))
    filters = [("", "すべて", base.count())]
    filters += [(value, label, counts.get(value, 0)) for value, label in Store.Status.choices]
    filters.append(("follow", "要フォロー", base.annotate(has_open_note=Exists(open_note)).filter(follow_filter).count()))

    return render(request, "customers/list.html", {
        "page": paginate(request, stores.order_by("organization__code", "code"), 20),
        "query": query, "status": status, "filters": filters, "total": stores.count(),
    })


def customer_create(request):
    initial = {}
    preset = request.GET.get("organization")
    if preset and preset.isdigit():
        initial = {"organization_id": int(preset), "same_as_organization": False}
    form = CustomerForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        store, _ = services.register_customer(form.cleaned_data, organization=form.organization)
        record(request.user, "お客様を登録", store)
        return redirect("customers:registered", pk=store.pk)

    selected_id = form["organization_id"].value()
    selected = Organization.objects.filter(pk=selected_id).first() if str(selected_id or "").isdigit() else None
    return render(request, "customers/form.html", {
        "form": form, "mode": "create", "organizations": _organization_options(),
        "selected_organization": selected,
    })


def customer_registered(request, pk):
    store = get_object_or_404(Store.objects.select_related("organization"), pk=pk)
    run = AutomationRun.objects.filter(
        flow__code=AutomationFlow.CUSTOMER_ONBOARDING, store=store).order_by("-executed_at", "-id").first()
    return render(request, "customers/registered.html", {
        "store": store, "run": run, "missing": services.missing_info(store),
    })


def customer_edit(request, pk):
    store = get_object_or_404(Store.objects.select_related("organization"), pk=pk, is_deleted=False)
    form = CustomerForm(request.POST or None, store=store, initial=services.initial_for(store))
    if request.method == "POST" and form.is_valid():
        services.update_customer(store, form.cleaned_data)
        record(request.user, "お客様情報を変更", store)
        messages.success(request, "お客様情報を保存しました。")
        return redirect("customers:detail", pk=store.pk)
    return render(request, "customers/form.html", {
        "form": form, "mode": "edit", "store": store,
        "sibling_count": store.organization.stores.filter(is_deleted=False).exclude(pk=store.pk).count(),
    })


def customer_detail(request, pk):
    store = get_object_or_404(Store.objects.select_related("organization"), pk=pk)
    organization = store.organization
    services_missing = [] if store.is_deleted else services.missing_info(store)
    orders = store.orders.prefetch_related("items__product")
    totals = orders.exclude(status=Order.Status.CANCELLED).aggregate(n=Count("id"), amount=Sum("subtotal"),
                                                                    last=Max("ordered_at"))
    settings_list = list(store.automation_settings.select_related("flow"))
    if not settings_list and not store.is_deleted:
        from apps.automation.services import enroll_store
        enroll_store(store)
        settings_list = list(store.automation_settings.select_related("flow"))

    return render(request, "customers/detail.html", {
        "store": store, "organization": organization,
        "terms": getattr(store, "trading_condition", None),
        "installation": getattr(store, "installation", None),
        "contacts": store.contacts.all(),
        "siblings": organization.stores.filter(is_deleted=False).exclude(pk=store.pk),
        "missing": services_missing,
        "open_notes": store.notifications.filter(is_resolved=False),
        "orders": orders[:30], "order_totals": totals,
        "invoices": Invoice.objects.filter(organization=organization)[:12],
        "special_prices": CustomerPrice.objects.filter(
            Q(store=store) | Q(organization=organization)).select_related("product"),
        "activities": store.activities.all()[:30],
        "follow_ups": store.follow_ups.all()[:20],
        "activity_form": ActivityForm(initial={"activity_date": timezone.localdate(),
                                               "staff": request.user.last_name}),
        "automation_settings": settings_list,
        "runs": store.automation_runs.select_related("flow", "order")[:15],
    })


@require_POST
def activity_add(request, pk):
    store = get_object_or_404(Store, pk=pk)
    form = ActivityForm(request.POST)
    if form.is_valid():
        activity = form.save(commit=False)
        activity.store = store
        activity.save()
        if not store.last_contact_on or activity.activity_date > store.last_contact_on:
            store.last_contact_on = activity.activity_date
            store.save(update_fields=["last_contact_on", "updated_at"])
        record(request.user, "対応履歴を記録", store)
        messages.success(request, "対応内容を記録しました。")
    else:
        messages.error(request, "対応日と対応内容を入力してください。")
    return redirect(f"{store.get_absolute_url()}#tab-activities")


@require_POST
def customer_deactivate(request, pk):
    store = get_object_or_404(Store, pk=pk)
    action = request.POST.get("action")
    if action == "pause":
        services.pause_store(store)
        record(request.user, "お客様を休止中に変更", store)
        messages.success(request, f"{store.display_name} を「休止中」にしました。データはそのまま残っています。")
        return redirect("customers:detail", pk=store.pk)
    if action == "delete":
        services.soft_delete_store(store)
        record(request.user, "お客様を一覧から削除", store)
        messages.success(request, f"{store.display_name} を一覧から外しました。過去の注文・請求の記録は残っています。")
        return redirect("customers:list")
    return redirect("customers:detail", pk=store.pk)


@require_POST
def automation_toggle(request, pk, setting_id):
    setting = get_object_or_404(CustomerAutomationSetting.objects.select_related("flow", "store"),
                                pk=setting_id, store_id=pk)
    setting.is_enabled = not setting.is_enabled
    setting.save(update_fields=["is_enabled", "updated_at"])
    state = "対象にしました" if setting.is_enabled else "対象から外しました"
    record(request.user, "店舗の自動化設定を変更", setting.store, f"{setting.flow.name}：{state}")
    messages.success(request, f"「{setting.flow.name}」の自動処理を{state}。")
    return redirect(f"{setting.store.get_absolute_url()}#tab-automation")
