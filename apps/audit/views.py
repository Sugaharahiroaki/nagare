from django.shortcuts import render

from apps.core.utils import paginate

from .models import AuditLog


def audit_list(request):
    logs = AuditLog.objects.select_related("user")
    return render(request, "audit/list.html", {"page": paginate(request, logs, 30), "total": logs.count()})
