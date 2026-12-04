"""お客様の登録・更新の業務処理。

「一度登録するだけで、その後の業務が自動的に回る」ための入口です。
登録された店舗は、その時点ですべての共通自動化フローの処理対象になります。
"""
import datetime as dt

from django.db import transaction
from django.utils import timezone

from apps.automation.models import AutomationFlow, Notification
from apps.automation.services import DEMO, PENDING, add_notification, enroll_store, run_flow
from apps.core.utils import next_code
from apps.products.models import CustomerPrice
from apps.sales.models import FollowUpTask

from .models import Contact, Installation, Organization, Store, TradingCondition

STAGE_BY_STATUS = {
    Store.Status.ACTIVE: Store.SalesStage.INSTALLED,
    Store.Status.TRIAL: Store.SalesStage.TRIAL,
    Store.Status.NEGOTIATING: Store.SalesStage.INQUIRY,
    Store.Status.PAUSED: Store.SalesStage.CONTINUING,
    Store.Status.CANCELLED: Store.SalesStage.LOST,
}

ORG_FIELDS = {
    "name": "org_name", "name_kana": "org_name_kana", "representative": "representative",
    "phone": "phone", "mobile": "mobile", "email": "email", "postal_code": "postal_code",
    "prefecture": "prefecture", "city": "city", "address": "address", "building": "building",
    "billing_name": "billing_name", "referral_source": "referral_source",
    "is_tomoni_referral": "is_tomoni_referral",
}
STORE_FIELDS = [
    "status", "contact_name", "phone", "same_as_organization", "delivery_postal_code",
    "delivery_prefecture", "delivery_city", "delivery_address", "delivery_building",
    "delivery_contact", "delivery_phone", "note",
]
TERMS_FIELDS = ["price_tier", "closing_day", "payment_due", "payment_method", "shipping_terms"]
INSTALL_FIELDS = [
    "installed_on", "trial_start", "trial_end", "fryer_count", "fryer_oil_liters", "product",
    "filter_product", "monthly_usage", "reorder_cycle_days",
]


def missing_info(store):
    """注文の自動処理に必要なのに、まだ登録されていない情報の一覧。"""
    missing = []
    if not store.delivery_full_address:
        missing.append("配送先の住所")
    terms = getattr(store, "trading_condition", None)
    if terms is None or not terms.is_complete:
        missing.append("請求条件（締め日・支払期限・支払方法）")
    return missing


def sync_info_notification(store):
    """利用中・お試し中の店舗に不足情報があれば確認事項に載せ、解消されたら消す。"""
    missing = missing_info(store)
    in_use = store.status in (Store.Status.ACTIVE, Store.Status.TRIAL) and not store.is_deleted
    if missing and in_use:
        add_notification(
            Notification.Kind.CUSTOMER_INFO, f"お客様情報の不足：{store.display_name}",
            f"{'、'.join(missing)}が未登録です。登録するまで、注文の自動処理は確認待ちになります。"[:255],
            store=store,
        )
    else:
        Notification.objects.filter(
            kind=Notification.Kind.CUSTOMER_INFO, store=store, order__isnull=True, is_resolved=False
        ).update(is_resolved=True, resolved_at=timezone.now())
    return missing


def create_follow_ups(store, installation, today):
    """導入状況に合わせて、今後のフォロー予定を作る。"""
    plans = []
    if store.status == Store.Status.ACTIVE:
        base = installation.installed_on or today
        plans.append((FollowUpTask.Kind.ONBOARDING, "導入1週間後のご様子うかがい", base + dt.timedelta(days=7)))
        plans.append((FollowUpTask.Kind.ONBOARDING, "導入1ヶ月後のフォロー", base + dt.timedelta(days=30)))
        if installation.reorder_cycle_days:
            plans.append((FollowUpTask.Kind.REORDER, "再注文のご案内",
                          base + dt.timedelta(days=installation.reorder_cycle_days)))
    elif store.status == Store.Status.TRIAL:
        end = installation.trial_end or today + dt.timedelta(days=14)
        plans.append((FollowUpTask.Kind.TRIAL, "お試し期間中のご様子うかがい", today + dt.timedelta(days=5)))
        plans.append((FollowUpTask.Kind.TRIAL, "お試し終了前のご連絡（正式導入のご相談）", end - dt.timedelta(days=3)))
    elif store.status == Store.Status.NEGOTIATING:
        plans.append((FollowUpTask.Kind.SALES, "商談のフォロー連絡", today + dt.timedelta(days=7)))
    tasks = []
    for kind, title, due in plans:
        tasks.append(FollowUpTask.objects.create(store=store, kind=kind, title=title, due_date=max(due, today)))
    return tasks


def _save_related(store, data):
    """取引条件・導入情報・担当者・特別価格を保存する（登録・編集で共通）。"""
    terms, _ = TradingCondition.objects.get_or_create(store=store)
    for name in TERMS_FIELDS:
        setattr(terms, name, data.get(name) or ("" if name != "closing_day" else None))
    if not terms.price_tier:
        terms.price_tier = TradingCondition.PriceTier.STANDARD

    special_product, special_price = data.get("special_product"), data.get("special_price")
    if special_product and special_price is not None:
        CustomerPrice.objects.update_or_create(
            product=special_product, store=store, defaults={"price": special_price}
        )
        terms.price_tier = TradingCondition.PriceTier.SPECIAL
    terms.save()

    installation, _ = Installation.objects.get_or_create(store=store)
    for name in INSTALL_FIELDS:
        setattr(installation, name, data.get(name))
    installation.save()

    contact_name = (data.get("contact_name") or "").strip()
    if contact_name:
        contact = Contact.objects.filter(store=store, is_primary=True).first() or Contact(
            organization=store.organization, store=store, is_primary=True)
        contact.name, contact.role = contact_name, contact.role or "店舗担当"
        contact.phone, contact.mobile = data.get("phone", ""), data.get("mobile", "")
        contact.email = data.get("email", "")
        contact.save()
    return terms, installation


def _terms_summary(terms):
    return "・".join(filter(None, [
        terms.get_closing_day_display() if terms.closing_day else "",
        terms.get_payment_due_display() if terms.payment_due else "",
        terms.get_payment_method_display() if terms.payment_method else "",
    ]))


@transaction.atomic
def register_customer(data, organization=None, today=None):
    """お客様（法人＋店舗）を登録し、その後の業務が自動で回る状態にする。

    organization を渡すと、登録済みの法人に店舗を追加する。
    戻り値：(店舗, 自動化の実行記録 または None)
    """
    today = today or timezone.localdate()
    is_new_org = organization is None

    # 1. 法人情報を登録
    if is_new_org:
        organization = Organization(code=next_code(Organization, "code", "C-", 4))
        for model_field, form_field in ORG_FIELDS.items():
            setattr(organization, model_field, data.get(form_field) or ("" if model_field != "is_tomoni_referral" else False))
        organization.save()

    # 2〜3. 店舗情報を登録し、店舗番号を発行
    store = Store(organization=organization, code=next_code(Store, "code", "S-", 4), name=data["store_name"].strip())
    for name in STORE_FIELDS:
        setattr(store, name, data.get(name) or ("" if name != "same_as_organization" else False))
    store.status = data.get("status") or Store.Status.NEGOTIATING
    store.sales_stage = STAGE_BY_STATUS[store.status]
    store.first_inquiry_on = store.last_contact_on = today
    store.save()

    # 4. 取引条件・導入情報を保存
    terms, installation = _save_related(store, data)
    if store.status == Store.Status.ACTIVE and not installation.installed_on:
        installation.installed_on = today
        installation.save(update_fields=["installed_on", "updated_at"])

    # 5〜6. 注文受付設定・自動化フロー設定（全共通フローの対象にする）
    enroll_store(store)
    flow_count = store.automation_settings.count()

    # 7. 必要情報の不足を確認
    missing = sync_info_notification(store)

    # 8. フォロー予定を作成
    tasks = create_follow_ups(store, installation, today)

    # 9. 自動化ログを保存
    def process(ctx):
        if is_new_org:
            ctx.step("顧客台帳への登録", f"法人「{organization.name}」と店舗「{store.name}」を登録しました")
        else:
            ctx.step("顧客台帳への登録", f"登録済みの法人「{organization.name}」に店舗「{store.name}」を追加しました")
        ctx.step("顧客番号の発行", f"顧客番号 {organization.code}／店舗番号 {store.code}")
        ctx.step("注文受付設定", "この店舗の注文を受け付けられる状態にしました（LINE・メールなど外部の受付窓口は未接続）", DEMO)
        if terms.is_complete:
            ctx.step("請求条件の設定", _terms_summary(terms))
        else:
            ctx.step("請求条件の設定", "締め日・支払期限・支払方法が未入力です。お客様情報の編集から、あとで登録できます。", PENDING)
        if store.delivery_full_address:
            ctx.step("配送先の確認", store.delivery_full_address)
        else:
            ctx.step("配送先の確認", "配送先の住所が未入力です。登録するまで、注文の自動処理は確認待ちになります。", PENDING)
        ctx.step("自動化フローの設定", f"{flow_count}種類の共通フローの対象にしました")
        if tasks:
            ctx.step("フォロー予定の登録", f"{len(tasks)}件（{'、'.join(t.title for t in tasks)}）")
        else:
            ctx.step("フォロー予定の登録", "現在の導入状況では、自動で作成する予定はありません")

    run = run_flow(AutomationFlow.CUSTOMER_ONBOARDING, store=store, process=process,
                   success_message=f"新しいお客様を登録しました：{store.display_name}")
    if run is not None and missing:
        run.message += "（一部の情報が確認待ち）"
        run.save(update_fields=["message", "updated_at"])
    return store, run


@transaction.atomic
def update_customer(store, data):
    """お客様情報（法人・店舗・取引条件・導入情報）を更新する。"""
    organization = store.organization
    has_siblings = organization.stores.exclude(pk=store.pk).exists()
    for model_field, form_field in ORG_FIELDS.items():
        if model_field == "phone" and has_siblings:
            continue  # 複数店舗の法人では、店舗の電話番号で法人の代表番号を上書きしない
        setattr(organization, model_field, data.get(form_field) or ("" if model_field != "is_tomoni_referral" else False))
    organization.save()

    old_status = store.status
    store.name = data["store_name"].strip()
    for name in STORE_FIELDS:
        setattr(store, name, data.get(name) or ("" if name != "same_as_organization" else False))
    if store.status != old_status:
        store.sales_stage = STAGE_BY_STATUS[store.status]
    store.save()

    _, installation = _save_related(store, data)
    if store.status == Store.Status.ACTIVE and not installation.installed_on:
        installation.installed_on = timezone.localdate()
        installation.save(update_fields=["installed_on", "updated_at"])
    enroll_store(store)
    # 同じ法人のほかの店舗も、所在地の変更で不足が解消される場合がある
    for sibling in organization.stores.filter(is_deleted=False):
        sync_info_notification(sibling)
    return store


def initial_for(store):
    """編集画面の初期値。"""
    organization = store.organization
    initial = {form_field: getattr(organization, model_field) for model_field, form_field in ORG_FIELDS.items()}
    initial.update({name: getattr(store, name) for name in STORE_FIELDS})
    initial["store_name"] = store.name
    initial["phone"] = store.phone or organization.phone
    terms = getattr(store, "trading_condition", None)
    if terms:
        initial.update({name: getattr(terms, name) for name in TERMS_FIELDS})
    installation = getattr(store, "installation", None)
    if installation:
        initial.update({name: getattr(installation, name) for name in INSTALL_FIELDS})
    return initial


@transaction.atomic
def pause_store(store):
    store.status = Store.Status.PAUSED
    store.save(update_fields=["status", "updated_at"])
    sync_info_notification(store)
    return store


@transaction.atomic
def soft_delete_store(store):
    """論理削除。データは残し、一覧と自動処理の対象から外す。"""
    store.is_deleted = True
    store.save(update_fields=["is_deleted", "updated_at"])
    store.automation_settings.update(is_enabled=False)
    Notification.objects.filter(store=store, order__isnull=True, is_resolved=False).update(
        is_resolved=True, resolved_at=timezone.now())
    return store
