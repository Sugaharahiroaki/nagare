"""Django 管理サイトへの登録（保守用。通常業務では使いません）。"""
from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from apps.audit.models import AuditLog, record
from apps.automation.models import AutomationFlow, AutomationRun, CustomerAutomationSetting, Notification
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.customers.models import Contact, Installation, LineAccount, Organization, Store, TradingCondition
from apps.orders.models import Order, OrderItem, Shipment, SupplierOrder
from apps.products.models import CustomerPrice, Product
from apps.push.models import PushSettings, PushSubscription
from apps.sales.models import FollowUpTask, SalesActivity

from apps.core.models import CompanyProfile  # noqa: E402

admin.site.register(CompanyProfile)
admin.site.register(PushSettings)


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ["user", "device", "created_at", "last_sent_at"]
    readonly_fields = ["endpoint", "p256dh", "auth"]
admin.site.site_header = "NAGARE 保守用管理サイト"
admin.site.site_title = "NAGARE"


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "is_active")
    search_fields = ("code", "name", "name_kana")


# 専用URLの表示。アドレスの前半（https://…）とコピーの動きは static/js/admin_order_url.js が付ける
COPY_URL_HTML = (
    '<input type="text" readonly value="{}" data-order-url size="70" style="max-width:100%"> '
    '<button type="button" class="button" data-copy-order-url>専用URLをコピー</button>'
)


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("code", "organization", "name", "status", "sales_stage", "order_page_enabled", "is_deleted")
    list_filter = ("status", "sales_stage", "order_page_enabled", "is_deleted")
    search_fields = ("code", "name", "organization__name")
    readonly_fields = ("order_page_url", "order_page_url_email")
    actions = ["reissue_order_tokens"]

    class Media:
        js = ("js/admin_order_url.js",)

    def _order_url(self, store, query=""):
        if store is None or store.pk is None:
            return "保存すると表示されます。"
        if not store.can_order_online:
            return "この店舗は、いま注文ページを使えない状態です（受け付けオフ・解約済み・削除済みのいずれか）。"
        return format_html(COPY_URL_HTML, reverse("portal:form", args=[store.order_token]) + query)

    @admin.display(description="注文ページの専用URL")
    def order_page_url(self, store):
        return self._order_url(store)

    @admin.display(description="専用URL（メールで案内するとき用）")
    def order_page_url_email(self, store):
        """このURLから入った注文は、受付経路が「メール」として残る。"""
        return self._order_url(store, "?via=email")

    @admin.action(description="専用URLを再発行する（いまのURLは使えなくなります）")
    def reissue_order_tokens(self, request, queryset):
        count = 0
        for store in queryset:
            store.reissue_order_token()
            record(request.user, "注文ページの専用URLを再発行", store)
            count += 1
        self.message_user(
            request, f"{count} 件の専用URLを再発行しました。新しいURLをお客様にお知らせください。", messages.SUCCESS)


@admin.register(LineAccount)
class LineAccountAdmin(admin.ModelAdmin):
    """LINE から初回登録した人。店舗を選んで「承認済み」にすると、その店舗として注文できる。"""

    list_display = ("name", "store", "is_active", "created_at", "line_user_id")
    list_filter = ("is_active",)
    search_fields = ("name", "line_user_id", "store__name", "store__organization__name")
    autocomplete_fields = ("store",)
    readonly_fields = ("line_user_id", "created_at")
    fields = ("name", "store", "is_active", "line_user_id", "created_at")

    def has_add_permission(self, request):
        return False  # LINE のユーザーIDは本人確認でしか分からないため、手では作らない


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = ("product", "product_name", "quantity", "unit_price", "amount")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("number", "store", "channel", "status", "total", "ordered_at", "receipt_status")
    list_filter = ("status", "channel", "receipt_status", "ordered_at")
    date_hierarchy = "ordered_at"
    search_fields = ("number", "store__name", "store__organization__name")
    list_select_related = ("store__organization",)
    readonly_fields = ("receipt_sent_at", "receipt_error")
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("order", "product_name", "quantity", "unit_price", "amount")
    search_fields = ("order__number", "product_name")
    list_select_related = ("order",)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "organization", "period_start", "period_end", "status", "total", "paid_amount")
    list_filter = ("status",)


@admin.register(AutomationRun)
class AutomationRunAdmin(admin.ModelAdmin):
    list_display = ("executed_at", "flow", "store", "order", "result", "is_demo")
    list_filter = ("flow", "result")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "action", "target_label")


for model in (Contact, TradingCondition, Installation, Product, CustomerPrice, SupplierOrder, Shipment,
              InvoiceItem, Payment, SalesActivity, FollowUpTask, AutomationFlow,
              CustomerAutomationSetting, Notification):
    admin.site.register(model)
