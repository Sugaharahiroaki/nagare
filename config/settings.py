"""NAGARE 設定ファイル。

会社名・ロゴなどの表示情報は環境変数（.env）で差し替えられます。
"""
import os
import subprocess
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


DEBUG = env_bool("DEBUG", False)

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "SECRET_KEY が設定されていません。.env.example を .env にコピーして設定してください。"
    )

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# デモモード：外部への送信・書き込みを行わない（疑似処理のみ）。
# メーカー発注・請求書の送付などの外部連携は実装されていないため、
# False にしても外部送信が始まることはありません。
# 例外は注文ページの「受付の返信」で、下のメール・LINE の設定を .env に入れたときだけ
# 実際に送られます（DEMO_MODE とは別に切り替わります）。
DEMO_MODE = env_bool("DEMO_MODE", True)
# reset_demo などデモ専用コマンドの実行を許可する環境かどうか
DEMO_ENVIRONMENT = env_bool("DEMO_ENVIRONMENT", True)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "apps.core",
    "apps.accounts",
    "apps.audit",
    "apps.customers",
    "apps.products",
    "apps.orders",
    "apps.portal",
    "apps.push",
    "apps.billing",
    "apps.sales",
    "apps.automation",
    "apps.dashboard",
    "apps.analytics",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # 本番で CSS・画像を配信（開発時は何もしない）
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # すべての画面でログインを必須にする
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.branding",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# データベース：デモは SQLite。本番は環境変数で PostgreSQL に切り替える。
if os.environ.get("DB_ENGINE", "sqlite") == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "nagare"),
            "USER": os.environ.get("DB_USER", ""),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "ja"
TIME_ZONE = "Asia/Tokyo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


def git_commit():
    """起動した時点のコミット番号。/version/ で返し、本番への反映確認に使う。"""
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=BASE_DIR, capture_output=True,
                              text=True, timeout=5, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


RELEASE_COMMIT = git_commit()

# ---------------------------------------------------------------
# メール（注文ページの受付メール）
# 何も設定しなければコンソールに出力するだけで、実際には送らない。
# 実際に送るときは、.env に EMAIL_BACKEND と SMTP の情報を設定する（ソースコードには書かない）。
# ---------------------------------------------------------------
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", not EMAIL_USE_SSL)
# 送信に時間がかかっても、お客様の画面を待たせすぎない
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "sugahara@tomoni-lab.com")

# ---------------------------------------------------------------
# LINE（注文ページを LINE から開くとき）
# LIFF_ID と LINE_LOGIN_CHANNEL_ID が空の間は、LINE 用の注文ページは開けない。
# ---------------------------------------------------------------
LIFF_ID = os.environ.get("LIFF_ID", "").strip()
# LIFF アプリを追加した「LINEログイン」チャネルのチャネルID（IDトークンの検証に使う）
LINE_LOGIN_CHANNEL_ID = os.environ.get("LINE_LOGIN_CHANNEL_ID", "").strip()
# 公式アカウント（Messaging API チャネル）のチャネルシークレットとアクセストークン（webhook と返信に使う）
LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "").strip()
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()

# --- プッシュ通知（スマホやパソコンに出るお知らせ） ---
# 送信に使う鍵。「python manage.py generate_vapid_keys」で作り、.env に書く（ソースコードには書かない）。
# 未設定の間は、通知は送られない。
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
# 通知サービスに伝える連絡先。このサイトのアドレスを使う。
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "").strip() or f"https://{ALLOWED_HOSTS[0]}"
# 通知サービスとの通信を待たずに、裏で送る（自動テストでは False にして、その場で送る）。
PUSH_IN_BACKGROUND = env_bool("PUSH_IN_BACKGROUND", True)

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT
    CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))

# ---------------------------------------------------------------
# 表示情報（ブランド・導入先企業）。他社へ展開する際はここを環境変数で変更する。
# ---------------------------------------------------------------
BRAND = {
    "service_name": os.environ.get("SERVICE_NAME", "NAGARE"),
    "service_kana": os.environ.get("SERVICE_NAME_KANA", "ナガレ"),
    "tagline": os.environ.get("SERVICE_TAGLINE", "業務をつなぎ、経営を前へ。"),
    "vendor_name": os.environ.get("VENDOR_NAME", "TOMONI"),
    "logo": os.environ.get("SERVICE_LOGO", "images/logo.png"),
    # メニューに表示する小さなマーク（正方形の画像）
    "logo_mark": os.environ.get("SERVICE_LOGO_MARK", "images/logo-mark.png"),
    "client_name": os.environ.get("CLIENT_COMPANY_NAME", "有限会社蔵屋"),
    "client_short_name": os.environ.get("CLIENT_SHORT_NAME", "蔵屋"),
    "client_postal_code": os.environ.get("CLIENT_POSTAL_CODE", "000-0000"),
    "client_address": os.environ.get("CLIENT_ADDRESS", "（デモ用の住所です）"),
    "client_phone": os.environ.get("CLIENT_PHONE", "000-0000-0000"),
    "client_bank_info": os.environ.get("CLIENT_BANK_INFO", "（デモ用：振込先は未設定です）"),
    "main_product_name": os.environ.get("MAIN_PRODUCT_NAME", "エコレ"),
}
