from django.contrib import messages
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.models import record
from apps.core.utils import paginate
from apps.customers.models import Store

from . import services
from .models import AutomationFlow, AutomationRun, Notification


def flow_list(request):
    services.ensure_flows()
    flows = AutomationFlow.objects.annotate(
        last_run=Max("runs__executed_at"),
        success_count=Count("runs", filter=Q(runs__result=AutomationRun.Result.SUCCESS)),
        pending_count=Count("runs", filter=Q(runs__result=AutomationRun.Result.PENDING)),
        error_count=Count("runs", filter=Q(runs__result=AutomationRun.Result.ERROR)),
    )
    return render(request, "automation/index.html", {
        "flows": flows,
        "store_count": Store.objects.filter(is_deleted=False).count(),
        "recent_runs": AutomationRun.objects.select_related("flow", "store__organization", "order")[:8],
    })


@require_POST
def flow_toggle(request, pk):
    flow = get_object_or_404(AutomationFlow, pk=pk)
    flow.is_enabled = not flow.is_enabled
    flow.save(update_fields=["is_enabled", "updated_at"])
    state = "動かしました" if flow.is_enabled else "止めました"
    record(request.user, "自動化フローを切り替え", detail=f"{flow.name}：{state}")
    messages.success(request, f"「{flow.name}」の自動化を{state}。")
    return redirect("automation:index")


def run_list(request):
    flow_code = request.GET.get("flow", "")
    result = request.GET.get("result", "")
    runs = AutomationRun.objects.select_related("flow", "store__organization", "order", "invoice")
    if flow_code:
        runs = runs.filter(flow__code=flow_code)
    if result in AutomationRun.Result.values:
        runs = runs.filter(result=result)
    return render(request, "automation/logs.html", {
        "page": paginate(request, runs, 25), "flows": AutomationFlow.objects.all(),
        "flow_code": flow_code, "result": result, "results": AutomationRun.Result.choices,
        "total": runs.count(),
    })


@require_POST
def run_retry(request, pk):
    """確認待ち・エラーになった処理をもう一度実行する。"""
    run = get_object_or_404(AutomationRun.objects.select_related("order"), pk=pk)
    if not run.can_retry or run.order is None:
        messages.info(request, "この記録は再実行の対象ではありません。")
        return redirect("automation:logs")
    from apps.orders.services import process_order

    outcome = process_order(run.order)
    if outcome.status in ("success", "already"):
        AutomationRun.objects.filter(order=run.order, can_retry=True).update(can_retry=False)
        messages.success(request, f"注文 {run.order.number}：{outcome.message}")
    else:
        messages.warning(request, f"注文 {run.order.number}：{outcome.message}")
    record(request.user, "自動処理を再実行", run.order, outcome.message)
    return redirect(run.order)


def task_list(request):
    """確認が必要な業務の一覧。"""
    services.refresh_checks()
    show = request.GET.get("show", "open")
    tasks = Notification.objects.select_related("store__organization", "order", "invoice")
    tasks = tasks.filter(is_resolved=(show == "done"))
    if show == "done":
        tasks = tasks.order_by("-resolved_at")
    return render(request, "automation/tasks.html", {
        "page": paginate(request, tasks, 20), "show": show,
        "open_count": Notification.objects.filter(is_resolved=False).count(),
    })


@require_POST
def task_resolve(request, pk):
    task = get_object_or_404(Notification, pk=pk)
    if not task.is_resolved:
        task.is_resolved, task.resolved_at = True, timezone.now()
        task.save(update_fields=["is_resolved", "resolved_at", "updated_at"])
        record(request.user, "確認事項を対応済みに変更", detail=task.title)
        messages.success(request, "「対応済み」にしました。")
    return redirect("automation:tasks")
