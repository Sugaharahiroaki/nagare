"""デモデータの作成・初期化。

ここで作るデータは、会社名・人名・住所・電話番号・金額を含めてすべて架空です。
日付は「実行した日」を基準に作るため、商談の当日に作り直すと自然な状態になります。
"""
import datetime as dt
import os
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.automation.models import AutomationFlow, AutomationRun, CustomerAutomationSetting, Notification
from apps.automation.services import ensure_flows, refresh_checks
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.billing.services import add_order_to_invoice, register_payment
from apps.core.utils import day_start
from apps.customers.models import Contact, Installation, LineAccount, Organization, Store, TradingCondition
from apps.orders import services as order_services
from apps.orders.models import Order, OrderItem, Shipment, SupplierOrder
from apps.products.models import CustomerPrice, Product
from apps.sales.models import FollowUpTask, SalesActivity

DEMO_NOTE = "デモ用の仮データです（実際の商品・価格ではありません）"

# (コード, 商品名, カテゴリ, 単位, 標準販売価格, 仕入価格)
PRODUCTS = [
    ("ECR-M01", "エコレ 本体 スタンダード", "machine", "台", 298000, 208000),
    ("ECR-M02", "エコレ 本体 ラージ", "machine", "台", 398000, 282000),
    ("ECR-F01", "専用フィルター レギュラー（30枚入）", "filter", "箱", 12800, 8300),
    ("ECR-F02", "専用フィルター ラージ（30枚入）", "filter", "箱", 16800, 11000),
    ("ECR-C01", "ろ過助剤パウダー（1kg）", "consumable", "袋", 4800, 3000),
    ("ECR-C02", "専用クリーナー（2L）", "consumable", "本", 3600, 2200),
    ("ECR-O01", "メンテナンス訪問点検", "other", "回", 8000, 3000),
]

A, T, N, P, C = "active", "trial", "negotiating", "paused", "cancelled"

# (法人名, フリガナ, 代表者, [(店舗名, 利用状況), ...])
ORGANIZATIONS = [
    ("株式会社みなと食堂グループ", "ミナトショクドウグループ", "港 一郎",
     [("本店", A), ("駅前店", A), ("北口店", A), ("港町店", A), ("中央通り店", A)]),
    ("有限会社あおば亭", "アオバテイ", "青葉 健", [("本店", A), ("西町店", A), ("東町店", A)]),
    ("株式会社とんかつ桜木", "トンカツサクラギ", "桜木 誠", [("本店", A), ("南店", A), ("国道店", A), ("新町店", A)]),
    ("からあげ本舗まるふく", "カラアゲホンポマルフク", "丸福 正", [("本店", A), ("駅ナカ店", A), ("公園通り店", A)]),
    ("天ぷら 松風", "テンプラマツカゼ", "松風 昇", [("本店", A)]),
    ("株式会社北浜フーズ", "キタハマフーズ", "北浜 恵子",
     [("セントラルキッチン", A), ("北浜食堂", A), ("北浜食堂 2号店", A), ("社員食堂 第一", A), ("社員食堂 第二", A)]),
    ("串カツ どんぐり", "クシカツドングリ", "栗山 大輔", [("本店", A), ("横丁店", T)]),
    ("定食屋 こもれび", "テイショクヤコモレビ", "森 陽子", [("本店", A)]),
    ("株式会社ひだまりダイニング", "ヒダマリダイニング", "日向 明",
     [("ひだまり食堂 本店", A), ("ひだまり食堂 東店", A), ("フライ工房", A), ("弁当センター", A)]),
    ("中華料理 龍泉", "チュウカリョウリリュウセン", "泉 龍二", [("本店", A), ("別館", T)]),
    ("弁当工房 さくら", "ベントウコウボウサクラ", "春野 さくら", [("本店工場", A), ("駅前売店", P)]),
    ("居酒屋 ほたる", "イザカヤホタル", "川辺 蛍", [("本店", A), ("2号店", T)]),
    ("コロッケの店 まめや", "コロッケノミセマメヤ", "豆田 実", [("本店", T)]),
    ("株式会社海風キッチン", "ウミカゼキッチン", "海野 渚", [("海風食堂", A), ("海風テラス", A), ("海風デリ", C)]),
    ("洋食 グリル山彦", "ヨウショクグリルヤマビコ", "山彦 徹", [("本店", T)]),
    ("そば処 つきあかり", "ソバドコロツキアカリ", "月岡 静", [("本店", T)]),
    ("惣菜 やまぶき", "ソウザイヤマブキ", "山吹 花", [("本店", A), ("商店街店", N)]),
    ("合同会社フライドキッチン空", "フライドキッチンソラ", "空野 翔", [("1号店", A), ("2号店", A), ("3号店", T)]),
    ("カフェ食堂 ことり", "カフェショクドウコトリ", "小鳥遊 鈴", [("本店", T)]),
    ("ホテルレストラン 白樺", "ホテルレストランシラカバ", "白井 樹", [("レストラン", N), ("宴会厨房", N)]),
]

CITIES = ["みどり野市", "さくら台市", "みなと浜市", "あさひ丘市", "ひかり野市", "かえで町"]
TOWNS = ["中央", "本町", "栄町", "緑町", "港町", "旭町", "東町", "若葉"]
SURNAMES = ["佐藤", "鈴木", "高橋", "田中", "伊藤", "渡辺", "山本", "中村", "小林", "加藤", "吉田", "山田"]
GIVEN = ["太郎", "花子", "健一", "美咲", "大輔", "由美", "直樹", "恵", "翔太", "彩"]
REFERRALS = ["", "", "既存のお客様からのご紹介", "TOMONI", "展示会", "ホームページ"]
TRIAL_END_OFFSETS = [4, 11, 13, 16, 18, 21, 24, 27]
ACTIVITY_TEXTS = [
    ("phone", "お電話でご様子をうかがいました。ろ過は毎日行っているとのことで、油の持ちが良くなったと好評です。"),
    ("visit", "訪問して使い方を再度ご説明しました。フィルター交換の手順を厨房の皆様と確認。"),
    ("line", "LINE でフィルターの在庫を確認。来週あたり追加のご注文をいただけそうです。"),
    ("phone", "次回の納品日についてお電話でご連絡しました。"),
    ("email", "請求書の宛名についてメールでお問い合わせがあり、回答しました。"),
    ("visit", "定期訪問。フライヤーまわりの清掃状況も良好でした。"),
]
SALES_TEXTS = {
    "hearing": "現在の油の使用量と交換頻度をうかがいました。油代の削減に関心が高いご様子です。",
    "presentation": "厨房で実機を使ってご説明。料理長にも同席いただきました。",
    "quote": "見積書をお渡ししました。月内にお返事をいただける予定です。",
    "trial": "お試し導入中。週に一度、ご様子をうかがっています。",
}


def wipe():
    """業務データをすべて消す（利用者アカウントは残す）。"""
    for model in (Notification, AutomationRun, CustomerAutomationSetting, Payment, InvoiceItem, Invoice,
                  Shipment, SupplierOrder, OrderItem, Order, FollowUpTask, SalesActivity, CustomerPrice,
                  Installation, TradingCondition, Contact, LineAccount, Store, Organization, Product,
                  AuditLog):
        model.objects.all().delete()
    AutomationFlow.objects.update(is_enabled=True)


def ensure_demo_user(password=None, stdout=None):
    """デモ用の管理者アカウントを作る。パスワードは環境変数か引数で受け取る。"""
    username = os.environ.get("DEMO_USER_NAME", "kuraya")
    password = password or os.environ.get("DEMO_USER_PASSWORD", "")
    user_model = get_user_model()
    user = user_model.objects.filter(username=username).first()
    if user is None and not password:
        raise CommandError(
            "デモ用アカウントのパスワードが設定されていません。"
            ".env の DEMO_USER_PASSWORD を設定するか、create_demo_user --password で指定してください。")
    if user is None:
        user = user_model(username=username)
    user.is_staff = user.is_superuser = user.is_active = True
    user.last_name = os.environ.get("DEMO_USER_LAST_NAME", user.last_name or "")
    if password:
        user.set_password(password)
    user.save()
    if stdout:
        stdout.write(f"デモ用アカウント「{username}」を準備しました。")
    return user


def _at(day, hour, minute=0):
    return timezone.make_aware(dt.datetime.combine(day, dt.time(hour, minute)))


@transaction.atomic
def seed(today=None, stdout=None):
    if Organization.objects.exists() or Product.objects.exists():
        raise CommandError(
            "すでにデータが登録されています。作り直す場合は、先に "
            "「python manage.py reset_demo --yes」を実行してください。")

    rng = random.Random(20261208)
    now = timezone.now()
    today = today or timezone.localdate()
    ensure_flows()
    flows = {flow.code: flow for flow in AutomationFlow.objects.all()}
    runs = []

    def log(code, when, message, steps, store=None, order=None, invoice=None, result="success"):
        runs.append(AutomationRun(
            flow=flows[code], store=store, order=order, invoice=invoice, executed_at=min(when, now),
            result=result, message=message, steps=steps, is_demo=True))

    def step(label, detail="", status="done"):
        return {"label": label, "detail": detail, "status": status}

    # ---------------- 商品 ----------------
    products = {}
    for code, name, category, unit, price, cost in PRODUCTS:
        products[code] = Product.objects.create(
            code=code, name=name, category=category, unit=unit, list_price=Decimal(price),
            cost_price=Decimal(cost), maker="エコレ製造元（デモ）", note=DEMO_NOTE)

    # ---------------- 法人・店舗 ----------------
    stores, active_index, trial_index = [], 0, 0
    for org_no, (name, kana, representative, store_defs) in enumerate(ORGANIZATIONS, start=1):
        referral = rng.choice(REFERRALS)
        city = rng.choice(CITIES)
        organization = Organization.objects.create(
            code=f"C-{org_no:04d}", name=name, name_kana=kana, representative=representative,
            phone=f"000-01{org_no:02d}-0000", email=f"info@shop{org_no:02d}.example.com",
            postal_code=f"000-{org_no:02d}00", prefecture="東京都", city=city,
            address=f"{rng.choice(TOWNS)}{rng.randint(1, 5)}-{rng.randint(1, 20)}-{rng.randint(1, 15)}",
            referral_source=referral, is_tomoni_referral=referral == "TOMONI",
            note="デモ用の架空のお客様です。")
        closing = 20 if org_no in (3, 9) else 31
        payment_due = "next_month_10" if org_no in (4, 14) else "next_month_end"
        method = "debit" if org_no in (1, 6) else "bank"

        for store_no, (store_name, status) in enumerate(store_defs, start=1):
            same = store_no == 1
            contact = f"{rng.choice(SURNAMES)} {rng.choice(GIVEN)}"
            store = Store(
                organization=organization, code=f"S-{len(stores) + 1:04d}", name=store_name, status=status,
                contact_name=contact, phone=f"000-01{org_no:02d}-00{store_no:02d}", same_as_organization=same)
            if not same:
                store.delivery_postal_code = f"000-{org_no:02d}{store_no:02d}"
                store.delivery_prefecture, store.delivery_city = "東京都", rng.choice(CITIES)
                store.delivery_address = f"{rng.choice(TOWNS)}{rng.randint(1, 5)}-{rng.randint(1, 20)}-{rng.randint(1, 15)}"

            installation = Installation(fryer_count=rng.randint(1, 4), fryer_oil_liters=Decimal(rng.choice([18, 23, 27])))
            large = installation.fryer_count >= 3
            installation.product = products["ECR-M02" if large else "ECR-M01"]
            installation.filter_product = products["ECR-F02" if large else "ECR-F01"]
            cycle = rng.choice([21, 28, 28, 30, 35])
            installation.reorder_cycle_days, installation.monthly_usage = cycle, rng.randint(2, 6)

            if status == A:
                installed = today - dt.timedelta(days=430 - active_index * 12 + rng.randint(-3, 3))
                active_index += 1
                installation.installed_on = installed
                store.first_inquiry_on = installed - dt.timedelta(days=rng.randint(20, 60))
                recent = (today - installed).days <= 120
                store.sales_stage = Store.SalesStage.INSTALLED if recent else Store.SalesStage.CONTINUING
            elif status == T:
                end = today + dt.timedelta(days=TRIAL_END_OFFSETS[trial_index])
                trial_index += 1
                installation.trial_start, installation.trial_end = end - dt.timedelta(days=30), end
                store.first_inquiry_on = installation.trial_start - dt.timedelta(days=rng.randint(10, 30))
                store.sales_stage = Store.SalesStage.TRIAL
                store.next_action_on = max(end - dt.timedelta(days=3), today + dt.timedelta(days=1))
            elif status == N:
                store.first_inquiry_on = today - dt.timedelta(days=rng.randint(12, 40))
            elif status == P:
                installation.installed_on = today - dt.timedelta(days=300)
                store.first_inquiry_on = today - dt.timedelta(days=340)
                store.sales_stage = Store.SalesStage.CONTINUING
                store.note = "店舗改装のため、一時的に休止中。"
            else:
                installation.installed_on = today - dt.timedelta(days=400)
                store.first_inquiry_on = today - dt.timedelta(days=440)
                store.sales_stage = Store.SalesStage.LOST
                store.note = "閉店のため解約。"
            store.save()
            installation.store = store
            installation.save()
            TradingCondition.objects.create(
                store=store, closing_day=closing, payment_due=payment_due, payment_method=method,
                shipping_terms="free_over" if org_no % 3 else "seller")
            Contact.objects.create(
                organization=organization, store=store, name=contact, role="店舗担当", phone=store.phone,
                email=f"store{len(stores) + 1:02d}@shop{org_no:02d}.example.com", is_primary=True)
            store.cycle = cycle
            stores.append(store)

    # 商談中の3店舗（うち1件は対応予定日を過ぎている）
    negotiating = [s for s in stores if s.status == N]
    for store, (stage, offset) in zip(negotiating, [("hearing", 9), ("quote", 4), ("presentation", -2)]):
        store.sales_stage = stage
        store.next_action_on = today + dt.timedelta(days=offset)
        store.sales_memo = SALES_TEXTS[stage]
        store.save()

    # 特別価格（店舗別 → 法人別 → 標準 の優先順位を確認できるように）
    minato, kitahama = stores[0].organization, next(s.organization for s in stores if "北浜" in s.organization.name)
    CustomerPrice.objects.create(product=products["ECR-F01"], organization=minato, price=Decimal(11800))
    CustomerPrice.objects.create(product=products["ECR-F01"], store=stores[0], price=Decimal(11200))
    CustomerPrice.objects.create(product=products["ECR-F02"], organization=kitahama, price=Decimal(15500))
    TradingCondition.objects.filter(store__organization__in=[minato, kitahama]).update(price_tier="special")

    # 全店舗を共通フローの対象にする
    CustomerAutomationSetting.objects.bulk_create(
        [CustomerAutomationSetting(store=store, flow=flow) for store in stores for flow in flows.values()])
    for store in stores:
        log(AutomationFlow.CUSTOMER_ONBOARDING, _at(store.first_inquiry_on, 10, rng.randint(0, 59)),
            f"新しいお客様を登録しました：{store.display_name}",
            [step("顧客台帳への登録", f"{store.display_name} を登録しました"),
             step("顧客番号の発行", f"顧客番号 {store.organization.code}／店舗番号 {store.code}"),
             step("注文受付設定", "この店舗の注文を受け付けられる状態にしました", "demo"),
             step("自動化フローの設定", f"{len(flows)}種類の共通フローの対象にしました")], store=store)

    # ---------------- 注文（直近12ヶ月の分析もできるよう、約13ヶ月分） ----------------
    window_start = today - dt.timedelta(days=400)
    quiet_store = next(s for s in stores if s.organization.name == "天ぷら 松風")
    quiet_store.needs_follow = True
    quiet_store.save(update_fields=["needs_follow"])
    channels = ["phone"] * 8 + ["line"] * 5 + ["fax"] * 3 + ["web"] * 2 + ["auto"] * 2
    specs = []

    def consumables(store):
        installation = store.installation
        lines = [{"product": installation.filter_product, "quantity": rng.randint(1, 3)}]
        if rng.random() < 0.5:
            lines.append({"product": products["ECR-C01"], "quantity": rng.randint(1, 2)})
        if rng.random() < 0.25:
            lines.append({"product": products["ECR-C02"], "quantity": 1})
        if rng.random() < 0.06:
            lines.append({"product": products["ECR-O01"], "quantity": 1})
        return lines

    def add_spec(store, day, lines, cancelled=False):
        when = _at(day, rng.randint(9, 17), rng.randint(0, 59))
        specs.append({"store": store, "when": when, "lines": lines, "channel": rng.choice(channels),
                      "cancelled": cancelled})

    for store in stores:
        installation = store.installation
        if store.status == T:
            add_spec(store, installation.trial_start + dt.timedelta(days=1),
                     [{"product": installation.filter_product, "quantity": 1}])
            continue
        if store.status == N:
            continue
        last_day = today - dt.timedelta(days=1)
        if store is quiet_store:
            last_day = today - dt.timedelta(days=75)
        elif store.status == P:
            last_day = today - dt.timedelta(days=90)
        elif store.status == C:
            last_day = today - dt.timedelta(days=150)
        if installation.installed_on >= window_start:
            day = installation.installed_on
            add_spec(store, day, [{"product": installation.product, "quantity": 1},
                                  {"product": installation.filter_product, "quantity": 2}])
            day += dt.timedelta(days=store.cycle + rng.randint(-3, 3))
        else:
            day = window_start + dt.timedelta(days=rng.randint(0, store.cycle))
        while day <= last_day:
            add_spec(store, day, consumables(store))
            day += dt.timedelta(days=store.cycle + rng.randint(-3, 3))

    # 直近の動きを確実に見せるための注文（昨日2件・4日前1件）と、キャンセル例
    actives = [s for s in stores if s.status == A and s is not quiet_store]
    add_spec(actives[6], today - dt.timedelta(days=1), consumables(actives[6]))
    add_spec(actives[12], today - dt.timedelta(days=1), consumables(actives[12]))
    add_spec(actives[20], today - dt.timedelta(days=4), consumables(actives[20]))
    for index, days_ago in ((3, 25), (15, 62), (27, 110)):
        add_spec(actives[index], today - dt.timedelta(days=days_ago), consumables(actives[index]), cancelled=True)

    specs.sort(key=lambda spec: spec["when"])
    minute = dt.timedelta(minutes=1)
    for number, spec in enumerate(specs, start=1):
        store, when = spec["store"], spec["when"]
        order = order_services.create_order(store, spec["lines"], channel=spec["channel"], ordered_at=when)
        if spec["cancelled"]:
            order.status, order.cancelled_at = Order.Status.CANCELLED, when + dt.timedelta(hours=3)
            order.save()
            continue
        age = (today - timezone.localtime(when).date()).days
        order.verified_at, order.supplier_ordered_at = when + minute, when + 2 * minute
        SupplierOrder.objects.create(
            order=order, number=f"PO-{number:06d}", status=SupplierOrder.Status.SENT,
            sent_at=order.supplier_ordered_at,
            payload={"items": [{"code": line["product"].code, "quantity": line["quantity"]} for line in spec["lines"]]})
        shipment = Shipment(order=order)
        order.status = Order.Status.ORDERED
        order_day = timezone.localtime(when).date()
        if age >= 3:
            order.shipped_at = shipment.shipped_at = _at(order_day + dt.timedelta(days=2), 10, 30)
            shipment.status, shipment.carrier = Shipment.Status.SHIPPED, "デモ運輸"
            shipment.tracking_number = f"DEMO-{order.pk:08d}"
            order.status = Order.Status.SHIPPED
        if age >= 6:
            order.delivered_at = shipment.delivered_at = _at(order_day + dt.timedelta(days=4), 14, 0)
            shipment.status, order.status = Shipment.Status.DELIVERED, Order.Status.DELIVERED
        shipment.save()
        order.save()
        item, _ = add_order_to_invoice(order)

        log(AutomationFlow.ORDER_INTAKE, when + minute, f"注文 {order.number} を受け付けました（{store.display_name}）",
            [step("注文内容の検証", f"商品 {len(spec['lines'])}点"),
             step("顧客情報の確認", "配送先・取引条件ともに登録済み"),
             step("注文金額の計算", f"合計 {int(order.total):,}円"),
             step("お客様への受付通知", "受付通知を疑似送信しました（実際の送信は行っていません）", "demo")],
            store=store, order=order)
        log(AutomationFlow.SUPPLIER_ORDER, when + 2 * minute, f"注文 {order.number} のメーカー発注データを作成しました（疑似発注）",
            [step("メーカー発注データの作成", f"発注番号 PO-{number:06d}"),
             step("発注処理", "メーカー発注を疑似実行しました（実際の発注は行っていません）", "demo")],
            store=store, order=order)
        log(AutomationFlow.INVOICE_CREATE, when + 3 * minute, f"注文 {order.number} を請求対象に追加しました",
            [step("請求対象データの作成", f"請求 {item.invoice.number} に追加")], store=store, order=order)
        if order.shipped_at:
            log(AutomationFlow.SHIPMENT_UPDATE, order.shipped_at, f"注文 {order.number} を発送済みにしました",
                [step("発送情報の反映", f"お問い合わせ番号 {shipment.tracking_number}（デモ用の番号です）", "demo")],
                store=store, order=order)
        if order.delivered_at:
            log(AutomationFlow.SHIPMENT_UPDATE, order.delivered_at, f"注文 {order.number} の配送が完了しました",
                [step("配送完了の反映", "お届けが完了しました", "demo")], store=store, order=order)

    # 過去に「確認待ち」「エラー」になり、その後解決した例（記録として残す）
    solved = list(Order.objects.filter(status=Order.Status.DELIVERED).order_by("ordered_at")[10:120:27])
    for index, order in enumerate(solved):
        if index == 0:
            log(AutomationFlow.SUPPLIER_ORDER, order.ordered_at + minute, "メーカー発注でエラーが発生しました",
                [step("処理中にエラーが発生しました", "発注データの送信に失敗しました（デモ用の記録）。再実行して解決済みです。", "error")],
                store=order.store, order=order, result="error")
        else:
            log(AutomationFlow.ORDER_INTAKE, order.ordered_at + dt.timedelta(seconds=30), "確認待ち：配送先住所の確認",
                [step("配送先住所の確認", "配送先の住所が登録されていませんでした。住所を登録して解決済みです。", "pending")],
                store=order.store, order=order, result="pending")

    # ---------------- 請求・入金 ----------------
    hotaru = next(s.organization for s in stores if s.organization.name == "居酒屋 ほたる")
    overdue_target = Invoice.objects.filter(organization=hotaru, due_date__lt=today).order_by("-period_end").first()
    partial_done = False
    for invoice in Invoice.objects.select_related("organization").order_by("period_end", "id"):
        if invoice.period_end >= today:
            continue  # 今月分はまだ集計中（未発行）
        invoice.issue_date = min(invoice.period_end + dt.timedelta(days=1), today)
        invoice.status = Invoice.Status.ISSUED
        name = invoice.organization.billing_display
        log(AutomationFlow.INVOICE_CREATE, _at(invoice.issue_date, 9, 0), f"請求書 {invoice.number} を疑似発行しました（{name}）",
            [step("請求金額の確定", f"{int(invoice.total):,}円（税込）"),
             step("請求書の発行・送付", "請求書を疑似発行しました（会計ソフト連携・送付は行っていません）", "demo")],
            invoice=invoice)
        paid_on, amount = None, invoice.total
        if invoice.due_date < today:
            if overdue_target and invoice.pk == overdue_target.pk:
                invoice.status = Invoice.Status.OVERDUE
            else:
                paid_on = invoice.due_date - dt.timedelta(days=rng.randint(0, 6))
        elif (today - invoice.issue_date).days >= 2 and invoice.organization_id != hotaru.id:
            roll = rng.random()
            if not partial_done and roll < 0.2 and invoice.total > 20000:
                paid_on, amount, partial_done = today - dt.timedelta(days=1), Decimal(10000), True
            elif roll < 0.4:
                paid_on = today - dt.timedelta(days=rng.randint(1, min(5, (today - invoice.issue_date).days)))
        if paid_on:
            Payment.objects.create(invoice=invoice, paid_on=paid_on, amount=amount, method="銀行振込")
            invoice.paid_amount = amount
            invoice.status = Invoice.Status.PAID if amount >= invoice.total else Invoice.Status.PARTIAL
            log(AutomationFlow.PAYMENT_CHECK, _at(paid_on, 15, 0), f"入金 {int(amount):,}円を確認しました（{name}）",
                [step("入金の照合", f"{int(amount):,}円を請求 {invoice.number} に充当"),
                 step("未入金残高の更新", f"残高 {int(invoice.total - amount):,}円")], invoice=invoice)
        invoice.save()

    # ---------------- 対応履歴・フォロー予定 ----------------
    for store in stores:
        start = store.first_inquiry_on
        span = max((today - start).days - 1, 1)
        days = sorted({start + dt.timedelta(days=rng.randint(0, span)) for _ in range(rng.randint(2, 4))})
        for day in days:
            kind, text = rng.choice(ACTIVITY_TEXTS)
            if store.sales_stage in SALES_TEXTS and day == days[-1]:
                kind, text = "visit", SALES_TEXTS[store.sales_stage]
            SalesActivity.objects.create(store=store, activity_date=day, kind=kind, summary=text, staff="植田")
        store.last_contact_on = days[-1]
        store.save(update_fields=["last_contact_on"])

        installation = store.installation
        if store.status == T:
            FollowUpTask.objects.create(store=store, kind="trial", title="お試し終了前のご連絡（正式導入のご相談）",
                                        due_date=store.next_action_on)
        elif store.status == N:
            FollowUpTask.objects.create(store=store, kind="sales", title="商談のフォロー連絡", due_date=store.next_action_on)
        elif store.status == A:
            done_day = installation.installed_on + dt.timedelta(days=30)
            FollowUpTask.objects.create(store=store, kind="onboarding", title="導入1ヶ月後のフォロー", due_date=done_day,
                                        is_done=True, done_at=_at(done_day, 16, 0))
            if (today - installation.installed_on).days <= 100:
                FollowUpTask.objects.create(
                    store=store, kind="onboarding", title="導入3ヶ月後のフォロー",
                    due_date=max(installation.installed_on + dt.timedelta(days=90), today + dt.timedelta(days=2)))

    AutomationRun.objects.bulk_create(runs)

    # ---------------- 本日の動き（実際の業務処理を通して作る） ----------------
    def today_time(minutes_ago):
        return max(now - dt.timedelta(minutes=minutes_ago), day_start(today) + minute)

    for store, minutes_ago in ((stores[0], 190), (actives[9], 120)):
        order = order_services.create_order(store, consumables(store), channel="line", ordered_at=today_time(minutes_ago))
        order_services.process_order(order)

    # 配送先が空欄の注文 → 自動処理が「確認待ち」で止まる例
    blank = {"postal_code": "", "address": "", "contact": actives[10].contact_name, "phone": actives[10].phone}
    order = order_services.create_order(actives[10], consumables(actives[10]), channel="fax", delivery=blank,
                                        ordered_at=today_time(75), note="FAX の住所欄が読み取れず（デモ用の例）")
    order_services.process_order(order)

    # 受付だけ済んでいる注文 → 画面で「自動処理を実行する」を試せる
    order_services.create_order(actives[16], consumables(actives[16]), channel="phone", ordered_at=today_time(20))

    for order in Order.objects.filter(status=Order.Status.ORDERED, ordered_at__lt=day_start(today)).order_by("ordered_at")[:2]:
        order_services.mark_shipped(order)
    shipped = Order.objects.filter(status=Order.Status.SHIPPED, shipped_at__lt=day_start(today)).order_by("ordered_at").first()
    if shipped:
        order_services.mark_delivered(shipped)

    payable = Invoice.objects.filter(status=Invoice.Status.ISSUED).exclude(organization=hotaru).order_by("id").first()
    if payable:
        register_payment(payable, payable.balance, today, note="デモ用の入金データ")

    refresh_checks(today)

    summary = {
        "法人": Organization.objects.count(), "店舗": Store.objects.count(),
        "利用中": Store.objects.filter(status=A).count(), "お試し中": Store.objects.filter(status=T).count(),
        "商品": Product.objects.count(), "注文": Order.objects.count(), "請求": Invoice.objects.count(),
        "入金": Payment.objects.count(), "対応履歴": SalesActivity.objects.count(),
        "自動化ログ": AutomationRun.objects.count(),
        "確認が必要な業務": Notification.objects.filter(is_resolved=False).count(),
    }
    if stdout:
        stdout.write("デモデータを作成しました： " + "、".join(f"{k} {v}件" for k, v in summary.items()))
    return summary
