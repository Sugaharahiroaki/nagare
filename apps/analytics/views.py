from django.shortcuts import render
from django.utils import timezone

from . import services


def index(request):
    today = timezone.localdate()
    report = services.period_report(request.GET.get("period", "this_month"), today)
    series = report["series"]
    return render(request, "analytics/index.html", {
        **report, "periods": services.PERIODS, "basis_note": services.BASIS_NOTE,
        "chart_data": {
            "labels": [row["chart_label"] for row in series],
            "sales": [row["sales"] for row in series],
            "profit": [row["profit"] for row in series],
            "installed_total": [row["installed_total"] for row in series],
            "installed_new": [row["installed_new"] for row in series],
            "category_labels": [row["label"] for row in report["categories"]],
            "category_values": [row["amount"] for row in report["categories"]],
        },
    })
