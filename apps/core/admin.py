"""Django 管理サイトへの登録（保守用。通常業務では使いません）。"""
from django.contrib import admin

from apps.audit.models import AuditLog
from apps.automation.models import AutomationFlow, AutomationRun, CustomerAutomationSetting, Notification
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.customers.models import Contact, Installation, Organization, Store, TradingCondition
from apps.orders.models import Order, OrderItem, Shipment, SupplierOrder
from apps.products.models import CustomerPrice, Product
from apps.sales.models import FollowUpTask, SalesActivity

admin.site.site_header = "NAGARE 保守用管理サイト"
admin.site.site_title = "NAGARE"


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "is_active")
    search_fields = ("code", "name", "name_kana")


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("code", "organization", "name", "status", "sales_stage", "is_deleted")
    list_filter = ("status", "sales_stage", "is_deleted")
    search_fields = ("code", "name", "organization__name")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("number", "store", "ordered_at", "status", "total")
    list_filter = ("status", "channel")
    search_fields = ("number", "store__name", "store__organization__name")
    inlines = [OrderItemInline]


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
