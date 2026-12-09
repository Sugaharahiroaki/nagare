# システム構成

対象：NAGARE を保守・拡張する開発者。

## 1. 全体像

```
ブラウザ（PC・iPad・スマートフォン）
   │  HTML（Django Templates + Bootstrap 5）
   ▼
views.py        画面の入出力だけを担当（入力の検証、サービスの呼び出し、画面の表示）
   ▼
services.py     業務ロジック（登録・注文処理・請求・集計）。トランザクションはここで張る
   ├── automation/services.py   共通フローの実行エンジン（run_flow）
   └── automation/adapters.py   外部サービスの接続口（デモでは Mock のみ）
   ▼
models.py       Django ORM（SQLite／PostgreSQL）
```

- 画面を持たない処理（n8n や定期実行）からも、同じ `services.py` の関数を呼べます。
- 会社名・ロゴなどの表示情報は `settings.BRAND`（`.env`）に集約し、テンプレートには直接書いていません。マルチテナントではなく、**導入先ごとに1環境**を立てる前提です。

## 2. データベース設計

```
Organization（法人・請求の単位）
 ├─< Store（店舗・注文と配送の単位）
 │     ├── TradingCondition（取引条件）1:1
 │     ├── Installation（導入情報）1:1
 │     ├─< Contact（担当者）
 │     ├─< LineAccount（LINE連携。LINE から注文する人）
 │     ├─< Order（注文）─< OrderItem ── Product
 │     │      ├── SupplierOrder（メーカー発注）1:1
 │     │      ├── Shipment（配送）1:1
 │     │      └── InvoiceItem（請求明細）1:1
 │     ├─< SalesActivity（対応履歴）／ FollowUpTask（フォロー予定）
 │     ├─< CustomerAutomationSetting ── AutomationFlow
 │     └─< AutomationRun（実行記録）／ Notification（確認事項）
 ├─< Invoice（請求）─< InvoiceItem ／ Payment（入金）
 └─< CustomerPrice（法人別価格）      Store ─< CustomerPrice（店舗別価格）
AuditLog（操作履歴）
```

設計上の要点：

| 目的 | 実現方法 |
| --- | --- |
| 法人・店舗・請求先の区別 | 請求は `Organization` 単位、注文・配送は `Store` 単位。請求先名は `Organization.billing_name` |
| 発注・請求の二重作成防止 | `SupplierOrder.order`・`Shipment.order`・`InvoiceItem.order` を OneToOne にし、データベースで保証 |
| 価格の優先順位 | `CustomerPrice` は店舗か法人のどちらか一方（CheckConstraint）。`products.services.get_price` が 店舗 → 法人 → 標準 の順に決定 |
| 過去の注文を変えない | 注文明細に、その時点の販売単価・仕入単価・税率を写す。配送先も注文に写す |
| 金額の誤差防止 | すべて `DecimalField`（円単位）。計算も `Decimal` |
| 削除 | 店舗は `is_deleted` による論理削除。注文・請求のある法人や店舗は `PROTECT` で物理削除できない |
| 採番 | `core.utils.next_code`（トランザクション内で発行、列は unique） |

全主要モデルが `created_at`・`updated_at` を持ちます（`core.models.TimeStampedModel`）。SQLite 固有の機能は使っていません。

## 3. 自動化フローの構造

### 共通フロー

`AutomationFlow` は全顧客共通で 8 種類だけです。顧客が増えても増えません。

| コード | 名称 | 起点 |
| --- | --- | --- |
| `customer_onboarding` | 新規顧客登録 | `customers.services.register_customer` |
| `order_intake` | 注文受付 | `orders.services.process_order` |
| `supplier_order` | メーカー発注 | 同上 |
| `invoice_create` | 請求書作成 | 同上、`billing.services.issue_invoice` |
| `shipment_update` | 配送情報更新 | `orders.services.mark_shipped / mark_delivered` |
| `payment_check` | 入金確認 | `billing.services.register_payment` |
| `reorder_reminder` | 再注文案内 | `automation.services.refresh_checks` |
| `trial_follow` | お試し終了フォロー | 同上 |

### 実行エンジン `run_flow`

```
イベント発生
 → 顧客・店舗情報の取得（store / organization）
 → 取引条件の取得（trading_condition）
 → 必須情報の検証（validate：問題があれば ctx.problem）
 → 業務処理（process：外部とのやり取りは ctx.gateways 経由）
 → 処理結果の保存（AutomationRun：成功／確認待ち／エラー、ステップの内訳）
 → 必要に応じて確認事項を作成（Notification）
```

- フローが停止中（`AutomationFlow.is_enabled`）、または店舗が対象外（`CustomerAutomationSetting.is_enabled`）のときは何もしません。
- 検証で問題があれば業務処理に進まず「確認待ち」。同じ対象・同じ種類の確認事項は重複して作りません。
- 業務処理中の例外は「エラー」として記録し、確認事項に載せます。
- `process_order` は「受付 → 発注 → 請求」を済んだ段階から再開するため、何度実行しても結果は同じです（冪等）。
- 新しい店舗は `enroll_store` で全フローの対象になります。**顧客ごとの処理コードは存在しません。**

### 日付にもとづく確認

`refresh_checks` が、支払期限超過・お試し終了・長期間注文なし・商談の対応予定日超過を調べ、確認事項を最新にします。デモではホーム画面と確認事項一覧の表示時に実行しています。

## 4. 外部サービスとの将来的な接続方法

外部とのやり取りは `apps/automation/adapters.py` の接続口（抽象クラス）に限定しています。

| 接続口 | 役割 | 本番での接続先の例 |
| --- | --- | --- |
| `SupplierOrderGateway.submit` | メーカー発注 | メール／FAX 送信サービス、メーカーの受注システム、n8n の Webhook |
| `CustomerNotifier.send_order_received` | お客様への通知 | メール API、LINE Messaging API |
| `AccountingGateway.publish_invoice` | 請求書の発行・送付 | 会計ソフト API |
| `ShippingGateway.request_tracking` | 配送情報 | 配送会社 API |

接続の手順：

1. 接続口を継承した実装クラスを追加する（例：`N8nSupplierOrderGateway`）。
2. `get_gateways()` で、設定に応じて実装を切り替える。
3. API キーなどは環境変数で渡す（ソースコードに書かない）。

`DEMO_MODE=False` にするだけでは外部送信は始まりません。実装クラスを追加し、`get_gateways()` を書き換えて初めて接続されます。

外部から NAGARE を動かす方向（LINE や注文フォームで受けた注文の登録、銀行入金データの取り込み、毎朝の定期確認）は、`orders.services.create_order`・`process_order`、`billing.services.register_payment`、`automation.services.refresh_checks` を呼ぶ入口（認証つきの API または管理コマンド）を追加して実現します。n8n や GAS は、その入口を呼ぶ側として使えます。

## 5. セキュリティ

- 全画面ログイン必須（`LoginRequiredMiddleware`）。変更系の操作は POST のみ・CSRF 対策あり。
- 例外は、お客様が自分で注文する注文ページ（`/order/…`）と LINE の webhook（`/line/webhook/`）。ログインの代わりに、専用URLのトークン・LINE の本人確認・webhook の署名で守る（[ORDER_PAGE.md](ORDER_PAGE.md)）。
- 入力はフォームまたはビューで検証。テンプレートは自動エスケープ、JavaScript で差し込む文字列もエスケープ。
- `SECRET_KEY`・デモ用パスワードは環境変数。`DEBUG=False` のとき HTTPS へのリダイレクトと Secure Cookie を有効化。
- 登録・変更・自動処理の実行は `AuditLog` に記録。
