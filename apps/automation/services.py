"""共通自動化フローの実行エンジン。

すべてのフローは、顧客ごとの個別コードを持たず、次の共通の流れで動きます。

    イベント発生
      → 顧客・店舗情報の取得
      → 取引条件の取得
      → 必須情報の検証（validate）
      → 業務処理（process）
      → 処理結果の保存（AutomationRun）
      → 必要に応じて確認事項（Notification）を作成

新しいお客様は、登録された時点でこの共通フローの処理対象になります。
"""
import datetime as dt
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from .adapters import get_gateways
from .models import AutomationFlow, AutomationRun, CustomerAutomationSetting, Notification

DONE, DEMO, PENDING, ERROR = "done", "demo", "pending", "error"


@dataclass
class FlowContext:
    flow: AutomationFlow
    store: object = None
    organization: object = None
    terms: object = None
    order: object = None
    invoice: object = None
    steps: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    gateways: object = None

    def step(self, label, detail="", status=DONE):
        self.steps.append({"label": label, "detail": detail, "status": status})

    def problem(self, kind, label, detail):
        """必須情報の不足など、人の確認が必要な点を記録する。"""
        self.problems.append({"kind": kind, "label": label, "detail": detail})
        self.step(label, detail, PENDING)


def ensure_flows():
    """共通フローの定義をデータベースに用意する（何度呼んでも同じ結果）。"""
    for index, (code, name, icon, description) in enumerate(AutomationFlow.DEFAULTS):
        AutomationFlow.objects.get_or_create(
            code=code, defaults={"name": name, "icon": icon, "description": description, "sort_order": index}
        )


def get_flow(code):
    flow = AutomationFlow.objects.filter(code=code).first()
    if flow is None:
        ensure_flows()
        flow = AutomationFlow.objects.get(code=code)
    return flow


def enroll_store(store):
    """店舗をすべての共通フローの処理対象にする。"""
    ensure_flows()
    for flow in AutomationFlow.objects.all():
        CustomerAutomationSetting.objects.get_or_create(store=store, flow=flow)


def is_flow_active(flow, store=None):
    if not flow.is_enabled:
        return False
    if store is not None:
        setting = CustomerAutomationSetting.objects.filter(store=store, flow=flow).first()
        if setting is not None and not setting.is_enabled:
            return False
    return True


def add_notification(kind, title, message="", *, store=None, order=None, invoice=None):
    """確認事項を作成する。同じ対象・同じ種類の未対応が既にあれば増やさない。"""
    existing = Notification.objects.filter(
        kind=kind, store=store, order=order, invoice=invoice, is_resolved=False
    ).first()
    if existing:
        if existing.message != message or existing.title != title:
            existing.title, existing.message = title, message
            existing.save(update_fields=["title", "message", "updated_at"])
        return existing
    return Notification.objects.create(
        kind=kind, title=title, message=message, store=store, order=order, invoice=invoice
    )


def resolve_notifications(*, kinds=None, store=None, order=None, invoice=None):
    queryset = Notification.objects.filter(is_resolved=False)
    if kinds:
        queryset = queryset.filter(kind__in=kinds)
    if order is not None:
        queryset = queryset.filter(order=order)
    elif invoice is not None:
        queryset = queryset.filter(invoice=invoice)
    elif store is not None:
        queryset = queryset.filter(store=store)
    else:
        return 0
    return queryset.update(is_resolved=True, resolved_at=timezone.now())


def run_flow(code, *, store=None, order=None, invoice=None, validate=None, process=None,
             success_message="", executed_at=None):
    """共通フローを1回実行し、実行記録（AutomationRun）を返す。

    フローが無効、または店舗が対象外の場合は None を返す（何もしない）。
    """
    flow = get_flow(code)
    if order is not None and store is None:
        store = order.store
    if not is_flow_active(flow, store):
        return None

    ctx = FlowContext(flow=flow, store=store, order=order, invoice=invoice, gateways=get_gateways())
    if store is not None:
        # 顧客・店舗情報、取引条件の取得（全フロー共通）
        ctx.organization = store.organization
        ctx.terms = getattr(store, "trading_condition", None)

    run = AutomationRun(flow=flow, store=store, order=order, invoice=invoice,
                        executed_at=executed_at or timezone.now(), is_demo=True)

    if validate is not None:
        validate(ctx)
    if ctx.problems:
        run.result = AutomationRun.Result.PENDING
        run.message = "確認待ち：" + "、".join(p["label"] for p in ctx.problems)
        run.can_retry = True
        for p in ctx.problems:
            target = f"{order.number}（{store.display_name}）" if order is not None else str(store or "")
            add_notification(p["kind"], f"{p['label']}：{target}", p["detail"], store=store, order=order)
    else:
        try:
            with transaction.atomic():
                if process is not None:
                    process(ctx)
            run.result = AutomationRun.Result.SUCCESS
            run.message = success_message or f"{flow.name}が完了しました"
        except Exception as exc:  # 業務処理の失敗はログに残し、人が確認できるようにする
            run.result = AutomationRun.Result.ERROR
            run.message = f"{flow.name}でエラーが発生しました"
            run.error_detail = str(exc)
            run.can_retry = True
            ctx.step("処理中にエラーが発生しました", str(exc), ERROR)
            add_notification(
                Notification.Kind.SUPPLIER_ERROR if code == AutomationFlow.SUPPLIER_ORDER
                else Notification.Kind.ORDER_CHECK,
                f"{flow.name}エラー：{order.number if order else (store or '')}",
                "内容を確認し、自動化ログから再実行してください。", store=store, order=order,
            )
    run.steps = ctx.steps
    run.save()
    return run


# ---------------------------------------------------------------
# 定期チェック（期限超過・お試し終了・長期間注文なし・商談フォロー）
# ---------------------------------------------------------------
NO_ORDER_DAYS = 60       # この日数を超えて注文がない利用中店舗をお知らせ
TRIAL_NOTICE_DAYS = 7    # お試し終了の何日前からお知らせするか
SNOOZE_DAYS = 30         # 手動で対応済みにした件を再表示しない日数


def _sync(kind, targets, field_name, flow_code=None):
    """種類ごとに確認事項を最新の状態に合わせる。targets = {対象ID: (件名, 内容, store, 追加引数)}"""
    open_items = {getattr(n, f"{field_name}_id"): n
                  for n in Notification.objects.filter(kind=kind, is_resolved=False, order__isnull=True)}
    for target_id, note in open_items.items():
        if target_id not in targets:
            note.is_resolved, note.resolved_at = True, timezone.now()
            note.save(update_fields=["is_resolved", "resolved_at", "updated_at"])
    snooze_from = timezone.now() - dt.timedelta(days=SNOOZE_DAYS)
    snoozed = set(Notification.objects.filter(
        kind=kind, is_resolved=True, resolved_at__gte=snooze_from, order__isnull=True
    ).values_list(f"{field_name}_id", flat=True))
    for target_id, (title, message, kwargs) in targets.items():
        if target_id in open_items or target_id in snoozed:
            continue
        add_notification(kind, title, message, **kwargs)
        if flow_code and kwargs.get("store") is not None:
            run_flow(flow_code, store=kwargs["store"],
                     process=lambda ctx, t=title: ctx.step("対象のお客様を検出", t),
                     success_message=f"フォロー対象として確認事項に追加：{title}")


@transaction.atomic
def refresh_checks(today=None):
    """日付にもとづく確認事項を作り直す。ホーム画面の表示時に呼ばれる。"""
    from apps.billing.models import Invoice
    from apps.billing.services import refresh_overdue
    from apps.customers.models import Store
    from apps.orders.models import Order
    from django.db.models import Max

    today = today or timezone.localdate()
    refresh_overdue(today)

    overdue = {
        inv.id: (f"支払期限を過ぎた請求：{inv.organization.billing_display}",
                 f"請求番号 {inv.number}／支払期限 {inv.due_date:%Y/%m/%d}／未入金 {int(inv.balance):,}円",
                 {"invoice": inv})
        for inv in Invoice.objects.filter(status=Invoice.Status.OVERDUE).select_related("organization")
    }
    _sync(Notification.Kind.OVERDUE, overdue, "invoice")

    stores = Store.objects.filter(is_deleted=False).select_related("organization")
    limit = today + dt.timedelta(days=TRIAL_NOTICE_DAYS)
    trials = {}
    for store in stores.filter(status=Store.Status.TRIAL, installation__trial_end__lte=limit):
        end = store.installation.trial_end
        text = "お試し期間が終了しています" if end < today else f"お試し期間が {end:%m/%d} に終了します"
        trials[store.id] = (f"お試し期間の終了：{store.display_name}",
                            f"{text}。正式導入のご意向を確認してください。", {"store": store})
    _sync(Notification.Kind.TRIAL_END, trials, "store", AutomationFlow.TRIAL_FOLLOW)

    threshold = today - dt.timedelta(days=NO_ORDER_DAYS)
    quiet = {}
    active = stores.filter(status=Store.Status.ACTIVE).annotate(
        last_order=Max("orders__ordered_at", filter=~_cancelled(Order)))
    for store in active:
        installed = getattr(getattr(store, "installation", None), "installed_on", None)
        last = timezone.localtime(store.last_order).date() if store.last_order else installed
        if last and last < threshold:
            quiet[store.id] = (f"長期間注文のない店舗：{store.display_name}",
                               f"最後のご注文から{(today - last).days}日が経過しています。", {"store": store})
    _sync(Notification.Kind.NO_ORDER, quiet, "store", AutomationFlow.REORDER_REMINDER)

    follow = {}
    closed = [Store.SalesStage.LOST, Store.SalesStage.CONTINUING]
    for store in stores.filter(next_action_on__lt=today).exclude(sales_stage__in=closed):
        follow[store.id] = (f"対応予定日を過ぎた商談：{store.display_name}",
                            f"次回対応予定日（{store.next_action_on:%m/%d}）を過ぎています。",
                            {"store": store})
    _sync(Notification.Kind.SALES_FOLLOW, follow, "store")


def _cancelled(order_model):
    from django.db.models import Q
    return Q(orders__status=order_model.Status.CANCELLED)
