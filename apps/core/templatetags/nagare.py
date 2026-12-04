"""画面表示用の共通タグ・フィルター。"""
from decimal import Decimal, InvalidOperation

from django import template
from django.utils.html import format_html

register = template.Library()

# 状態コード → (色の種類, アイコン)。色だけに頼らず、必ずアイコンと文字を併記する。
BADGES = {
    # 店舗の利用状況
    "active": ("success", "circle-check"),
    "trial": ("info", "flask-conical"),
    "negotiating": ("warn", "messages-square"),
    "paused": ("muted", "circle-pause"),
    "cancelled": ("muted", "circle-x"),
    # 注文
    "received": ("info", "inbox"),
    "needs_check": ("warn", "triangle-alert"),
    "to_order": ("info", "clock"),
    "ordered": ("info", "factory"),
    "shipped": ("info", "truck"),
    "delivered": ("success", "circle-check"),
    # 請求
    "draft": ("muted", "file"),
    "issued": ("info", "send"),
    "partial": ("warn", "circle-dot"),
    "paid": ("success", "circle-check"),
    "overdue": ("danger", "circle-alert"),
    # 自動化の結果・ステップ
    "success": ("success", "circle-check"),
    "done": ("success", "circle-check"),
    "demo": ("info", "flask-conical"),
    "pending": ("warn", "triangle-alert"),
    "error": ("danger", "circle-x"),
    # 営業状況
    "inquiry": ("info", "mail-question"),
    "hearing": ("info", "ear"),
    "presentation": ("info", "presentation"),
    "quote": ("info", "file-text"),
    "installed": ("success", "circle-check"),
    "continuing": ("success", "repeat"),
    "lost": ("muted", "circle-x"),
    # 有効・無効
    "on": ("success", "circle-check"),
    "off": ("muted", "circle-pause"),
}

STEP_LABELS = {"done": "完了", "demo": "デモ設定済み", "pending": "確認待ち", "error": "エラー"}


@register.simple_tag
def badge(code, label=None):
    """状態を「アイコン＋文字」のラベルで表示する。"""
    tone, icon = BADGES.get(str(code), ("muted", "circle"))
    return format_html(
        '<span class="status status-{}"><i data-lucide="{}" aria-hidden="true"></i>{}</span>',
        tone, icon, label if label is not None else code,
    )


@register.filter
def step_label(code):
    return STEP_LABELS.get(code, code)


@register.filter
def yen(value):
    """金額を「12,345円」の形にする。"""
    if value is None or value == "":
        return "—"
    try:
        return f"{int(Decimal(value)):,}円"
    except (InvalidOperation, ValueError, TypeError):
        return value


@register.filter
def num(value):
    if value is None or value == "":
        return "—"
    try:
        return f"{int(Decimal(value)):,}"
    except (InvalidOperation, ValueError, TypeError):
        return value


@register.filter
def dash(value):
    """空の値を「—」で表示する。"""
    return value if value not in (None, "") else "—"


@register.simple_tag(takes_context=True)
def nav_active(context, *names):
    """現在の画面がメニュー項目に該当すれば 'active' を返す。"""
    match = getattr(context.get("request"), "resolver_match", None)
    if match is None:
        return ""
    current = match.namespace or match.url_name
    return "active" if current in names else ""


@register.inclusion_tag("partials/field.html")
def field(bound_field, hint="", col="col-md-6", required=False):
    """フォームの入力欄を、ラベル・補足・エラー付きで表示する。"""
    widget = bound_field.field.widget
    return {
        "field": bound_field,
        "hint": hint or bound_field.help_text,
        "col": col,
        "required": required or bound_field.field.required,
        "is_checkbox": widget.__class__.__name__ == "CheckboxInput",
    }
