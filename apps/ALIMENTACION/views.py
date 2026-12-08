import uuid
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.boletas.models import MealConsumption, MealVoucher
from apps.login.forms import LoginForm
from apps.login.views import LoginView


def _allowed(user):
    return bool(user.is_authenticated and (user.admin or user.has_perm("boletas.gestionar_alimentacion")))


class ConcessionaireLoginView(LoginView):
    template_name = "ALIMENTACION/login.html"
    form_class = LoginForm
    success_url = reverse_lazy("alimentacion_dashboard")

    def form_valid(self, form):
        if not _allowed(form.get_user()):
            form.add_error(None, "El usuario no tiene acceso al módulo de Alimentación.")
            return self.form_invalid(form)
        return super().form_valid(form)


def _parse_date(value, fallback):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return fallback


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")) or None


@login_required
def dashboard(request):
    if not _allowed(request.user):
        return HttpResponseForbidden(
            "No tiene permiso para ingresar al módulo de Alimentación. "
            "Solicite al administrador el acceso de concesionario."
        )
    today = timezone.localdate()
    MealVoucher.cleanup_expired(today)
    # El concesionario opera y consolida únicamente el servicio del día actual.
    # No se acepta un rango enviado manualmente por URL.
    date_from = today
    date_to = today
    meal_type = request.GET.get("tipo", "ALL").upper()
    search = request.GET.get("buscar", "").strip()
    consumptions = MealConsumption.objects.select_related("voucher", "scanned_by").filter(
        voucher__service_date=today
    )
    if meal_type in {"LUNCH", "DINNER"}:
        consumptions = consumptions.filter(voucher__meal_type=meal_type)
    if search:
        consumptions = consumptions.filter(
            Q(voucher__worker_document__icontains=search) | Q(voucher__worker_name__icontains=search)
        )
    rows = list(consumptions[:1000])
    return render(request, "ALIMENTACION/dashboard.html", {
        "rows": rows,
        "date_from": date_from,
        "date_to": date_to,
        "meal_type": meal_type,
        "search": search,
        "total": len(rows),
        "lunch_total": sum(1 for row in rows if row.voucher.meal_type == "LUNCH"),
        "dinner_total": sum(1 for row in rows if row.voucher.meal_type == "DINNER"),
        "workers_total": len({row.voucher.worker_document for row in rows}),
    })


@login_required
@require_POST
def scan_voucher(request):
    if not _allowed(request.user):
        return JsonResponse({"ok": False, "message": "No tiene permiso para registrar consumos."}, status=403)
    raw = (request.POST.get("code") or "").strip()
    MealVoucher.cleanup_expired(timezone.localdate())
    parts = raw.split("|")
    token_text = parts[-1].strip() if parts else raw
    try:
        token = uuid.UUID(token_text)
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"ok": False, "message": "El código QR no es válido."}, status=400)
    with transaction.atomic():
        try:
            voucher = MealVoucher.objects.select_for_update().get(token=token)
        except MealVoucher.DoesNotExist:
            return JsonResponse({"ok": False, "message": "El QR no existe o no pertenece al sistema."}, status=404)
        if not voucher.active:
            return JsonResponse({"ok": False, "message": "El QR está deshabilitado."}, status=409)
        if voucher.service_date != timezone.localdate():
            return JsonResponse({"ok": False, "message": "El QR corresponde al %s y no puede consumirse hoy." % voucher.service_date.strftime("%d/%m/%Y")}, status=409)
        consumption, created = MealConsumption.objects.get_or_create(
            voucher=voucher,
            defaults={
                "scanned_by": request.user,
                "scanner_ip": _client_ip(request),
                "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
            },
        )
        if not created:
            return JsonResponse({
                "ok": False,
                "message": "QR ya utilizado a las %s por %s." % (
                    timezone.localtime(consumption.scanned_at).strftime("%H:%S"),
                    consumption.scanned_by.username,
                ),
            }, status=409)
    return JsonResponse({
        "ok": True,
        "message": "%s registrado correctamente." % voucher.get_meal_type_display(),
        "worker": voucher.worker_name or voucher.worker_document,
        "document": voucher.worker_document,
        "meal": voucher.get_meal_type_display(),
        "time": timezone.localtime(consumption.scanned_at).strftime("%H:%S"),
    })
