# NAGARE（ナガレ）

**業務をつなぎ、経営を前へ。**

卸売業者・販売代理店向けの業務自動化・顧客管理 Web アプリケーションです（開発・提供：TOMONI）。
このリポジトリは、有限会社蔵屋さま向けの **商談用デモ版**（表示名「NAGARE − 有限会社蔵屋」）です。

> 中心となる考え方：**新しいお客様を一度登録するだけで、その後の業務が自動的に回る。**
> 顧客ごとに個別の自動化を作らず、全顧客が同じ「共通フロー」で処理されます。

デモ版のため、メーカー発注・メール／LINE 送信・請求書送付・会計ソフト連携などの外部処理は**一切行いません**（すべて疑似実行）。表示される顧客・金額・商品はすべて架空のデータです。

## 技術構成

| 項目 | 内容 |
| --- | --- |
| 言語・フレームワーク | Python 3.12 ／ Django 5.2 LTS（Django Templates・Django ORM・標準認証） |
| 画面 | Bootstrap 5、カスタム CSS、JavaScript、Chart.js、Lucide Icons（すべて `static/vendor` に同梱） |
| データベース | SQLite（環境変数で PostgreSQL に切り替え可能） |
| 設定 | `.env`（python-dotenv）。会社名・ロゴなどの表示情報も `.env` で変更 |

```
nagare/
├── config/        設定・URL
├── apps/
│   ├── core/        共通部品、デモデータ（demo.py）、管理コマンド
│   ├── accounts/    ログイン
│   ├── dashboard/   ホーム画面
│   ├── customers/   お客様管理（法人・店舗・取引条件・導入情報）
│   ├── products/    商品・特別価格
│   ├── orders/      注文・メーカー発注・配送
│   ├── billing/     請求・入金
│   ├── sales/       営業管理・対応履歴・フォロー予定
│   ├── automation/  共通自動化フロー・実行ログ・確認事項・外部連携の接続口
│   ├── analytics/   売上・経営分析
│   └── audit/       操作履歴
├── templates/     画面テンプレート
├── static/        CSS・JavaScript・画像
├── tests/         自動テスト、ブラウザ確認スクリプト
└── docs/          設計・デモ手順・ヒアリング項目・本番化ロードマップ
```

業務ロジックは各アプリの `services.py` にあり、`views.py` は画面の入出力だけを担当します。

## セットアップ（Windows PowerShell）

```powershell
# 1. 仮想環境の作成と有効化
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 依存ライブラリのインストール
pip install -r requirements.txt

# 3. 環境変数の設定（.env を作成）
Copy-Item .env.example .env
#   SECRET_KEY 用の値を生成し、.env の SECRET_KEY= に貼り付ける
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
#   あわせて DEMO_USER_PASSWORD=（デモ用ログインのパスワード）を設定する

# 4. マイグレーション
python manage.py migrate

# 5. デモデータ投入（デモ用アカウントも同時に作成されます）
python manage.py seed_demo

# 6. サーバー起動 → http://127.0.0.1:8000/
python manage.py runserver
```

`Activate.ps1` が実行できない場合は、先に `Set-ExecutionPolicy -Scope Process RemoteSigned` を実行してください。

### ログイン

- 利用者名：`.env` の `DEMO_USER_NAME`（初期値 `kuraya`）
- パスワード：`.env` の `DEMO_USER_PASSWORD`

パスワードはソースコードには含めていません。変更する場合：

```powershell
python manage.py create_demo_user --password "新しいパスワード"   # または --ask で入力
```

別の管理者を追加する場合は `python manage.py createsuperuser` を使います。

### デモデータの初期化

日付は「投入した日」を基準に作られます。**商談の当日に作り直す**と、確認事項の件数などが想定どおりになります。

```powershell
python manage.py reset_demo --yes --seed    # 消去して作り直す
python manage.py reset_demo --yes           # 消去のみ
```

`reset_demo` は `--yes` が必須で、`DEMO_ENVIRONMENT=True` の環境でしか実行できません。

## テスト

```powershell
python manage.py check
python manage.py test
```

ブラウザでの通し確認（デモシナリオ 1〜7 と、パソコン・iPad・スマートフォン幅での表示確認）：

```powershell
pip install -r requirements-dev.txt
python manage.py runserver            # 別の画面で起動しておく
python tests/e2e_demo.py http://127.0.0.1:8000 test-results
python manage.py reset_demo --yes --seed   # 確認で登録されたデータを消す
```

Microsoft Edge を使うため、Playwright 用ブラウザのダウンロードは不要です。

## 主な環境変数

| 変数 | 内容 |
| --- | --- |
| `SECRET_KEY` | 必須。未設定では起動しません |
| `DEBUG` | 開発時のみ `True`。公開環境は必ず `False` |
| `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` | 公開するホスト名 |
| `DEMO_MODE` | `True` の間は画面に「デモ版」を表示。`False` にしても、メーカー発注や請求書の送付は始まりません（外部連携の実装が存在しないため） |
| `EMAIL_BACKEND` `EMAIL_HOST` ほか | 注文ページの受付メールを実際に送るときだけ設定（未設定ならログに出力するだけ） |
| `LIFF_ID` `LINE_LOGIN_CHANNEL_ID` `LINE_CHANNEL_SECRET` `LINE_CHANNEL_ACCESS_TOKEN` | LINE から注文できるようにするときだけ設定 |
| `DEMO_ENVIRONMENT` | `True` の環境でのみ `reset_demo` を実行可能 |
| `SERVICE_NAME` `CLIENT_COMPANY_NAME` `SERVICE_LOGO` など | 表示情報。他社へ展開する際はここを変更 |
| `DB_ENGINE=postgresql` ほか | PostgreSQL を使う場合（`psycopg` の追加インストールが必要） |

公開環境に置く場合は、`DEBUG=False`・HTTPS・`ALLOWED_HOSTS` の設定に加えて、`python manage.py collectstatic` と静的ファイルの配信設定（Web サーバーまたは WhiteNoise）が必要です。

## 関連文書

- [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) … 商談時の操作手順
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) … システム構成・データベース・自動化フロー
- [docs/PUSH.md](docs/PUSH.md) … スマホへのプッシュ通知の使い方と設定
- [docs/SERVER.md](docs/SERVER.md) … 本番サーバーの構成・バックアップ
- [docs/HEARING_CHECKLIST.md](docs/HEARING_CHECKLIST.md) … 12月8日のヒアリング項目
- [docs/PRODUCTION_ROADMAP.md](docs/PRODUCTION_ROADMAP.md) … 本番化のロードマップ
- [docs/DEPLOY.md](docs/DEPLOY.md) … VPS への設置手順
- [docs/ORDER_PAGE.md](docs/ORDER_PAGE.md) … お客様が専用URL・LINE から注文するページの設定と仕組み
