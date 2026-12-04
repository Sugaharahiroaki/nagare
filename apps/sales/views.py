from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.audit.models import record
from apps.core.forms import StyledFormMixin, date_field
from apps.core.utils import paginate
from apps.customers.models import Installation, Store
from apps.customers.services import sync_info_notification

from .models import FollowUpTask

STAGE_ICONS = {
    "inquiry": "mail-question", "hearing": "ear", "presentation": "presentation", "quote": "file-text",
    "trial": "flask-conical", "installed": "circle-check", "continuing": "repeat", "lost": "circle-x",
}
IN_PROGRESS = [Store.SalesStage.INQUIRY, Store.SalesStage.HEARING, Store.SalesStage.PRESENTATION,
               Store.SalesStage.QUOTE, Store.SalesStage.TRIAL]


class SalesForm(StyledFormMixin, forms.Form):
    sales_stage = forms.ChoiceField(label="営業状況", choices=Store.SalesStage.choices)
    first_inquiry_on = date_field("初回問い合わせ日")
    last_contact_on = date_field("最終対応日")
    next_action_on = date_field("次回対応予定日")
    trial_start = date_field("お試し開始日")
    trial_end = date_field("お試し終了日")
    installed_on = date_field("正式導入日")
    referral_source = forms.CharField(label="紹介元", max_length=120, required=False)
    sales_memo = forms.CharField(label="商談メモ", required=False, widget=forms.Textarea(attrs={"rows": 5}))

    def clean(self):
        data = super().clean()
        start, end = data.get("trial_start"), data.get("trial_end")
        if start and end and end < start:
            self.add_error("trial_end", "お試し終了日は、開始日より後の日付にしてください。")
        return data


@transaction.atomic
def update_sales(store, data, today=None):
    """営業状況を更新する。段階が進むと、お客様の利用状況も合わせて切り替える。"""
    today = today or timezone.localdate()
    installation, _ = Installation.objects.get_or_create(store=store)
    stage = data["sales_stage"]
    for name in ("sales_stage", "first_inquiry_on", "last_contact_on", "next_action_on", "sales_memo"):
        setattr(store, name, data.get(name) or (None if name.endswith("_on") else ""))
    installation.trial_start, installation.trial_end = data.get("trial_start"), data.get("trial_end")
    installation.installed_on = data.get("installed_on")

    if stage == Store.SalesStage.TRIAL and store.status == Store.Status.NEGOTIATING:
        store.status = Store.Status.TRIAL
        installation.trial_start = installation.trial_start or today
    elif stage in (Store.SalesStage.INSTALLED, Store.SalesStage.CONTINUING) and store.status in (
            Store.Status.NEGOTIATING, Store.Status.TRIAL):
        store.status = Store.Status.ACTIVE
        installation.installed_on = installation.installed_on or today
    installation.save()
    store.save()

    organization = store.organization
    organization.referral_source = data.get("referral_source", "")
    organization.save(update_fields=["referral_source", "updated_at"])
    sync_info_notification(store)
    return store


def sales_list(request):
    today = timezone.localdate()
    stage = request.GET.get("stage", "progress")
    base = Store.objects.filter(is_deleted=False)
    counts = dict(base.order_by().values_list("sales_stage").annotate(n=Count("id")))
    stages = [
        {"value": value, "label": label, "count": counts.get(value, 0), "icon": STAGE_ICONS[value],
         "number": index}
        for index, (value, label) in enumerate(Store.SalesStage.choices, start=1)
    ]
    stores = base.select_related("organization", "installation")
    if stage == "progress":
        stores = stores.filter(sales_stage__in=IN_PROGRESS)
    elif stage in Store.SalesStage.values:
        stores = stores.filter(sales_stage=stage)
    else:
        stage = "all"
    stores = stores.order_by("next_action_on", "code")

    follow_ups = FollowUpTask.objects.filter(is_done=False, store__is_deleted=False).select_related(
        "store__organization")[:8]
    return render(request, "sales/list.html", {
        "stages": stages, "stage": stage, "page": paginate(request, stores, 20), "today": today,
        "progress_count": sum(counts.get(s, 0) for s in IN_PROGRESS), "all_count": sum(counts.values()),
        "follow_ups": follow_ups,
        "overdue_count": base.filter(next_action_on__lt=today, sales_stage__in=IN_PROGRESS).count(),
    })


def sales_edit(request, pk):
    store = get_object_or_404(Store.objects.select_related("organization"), pk=pk, is_deleted=False)
    installation = getattr(store, "installation", None)
    initial = {
        "sales_stage": store.sales_stage, "first_inquiry_on": store.first_inquiry_on,
        "last_contact_on": store.last_contact_on, "next_action_on": store.next_action_on,
        "sales_memo": store.sales_memo, "referral_source": store.organization.referral_source,
        "trial_start": getattr(installation, "trial_start", None),
        "trial_end": getattr(installation, "trial_end", None),
        "installed_on": getattr(installation, "installed_on", None),
    }
    form = SalesForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        update_sales(store, form.cleaned_data)
        record(request.user, "営業状況を変更", store, store.get_sales_stage_display())
        messages.success(request, "営業状況を保存しました。")
        return redirect("sales:list")
    return render(request, "sales/form.html", {
        "form": form, "store": store, "activities": store.activities.all()[:8],
    })


@require_POST
def follow_up_done(request, pk):
    task = get_object_or_404(FollowUpTask.objects.select_related("store"), pk=pk)
    task.is_done, task.done_at = True, timezone.now()
    task.save(update_fields=["is_done", "done_at", "updated_at"])
    record(request.user, "フォロー予定を完了", task.store, task.title)
    messages.success(request, f"「{task.title}」を完了にしました。")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("sales:list")
