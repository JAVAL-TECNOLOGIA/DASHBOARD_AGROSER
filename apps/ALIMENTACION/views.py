import uuid

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.decorators.http import require_POST

from apps.boletas.models import FoodConcessionaire, MealConsumption, MealVoucher
from apps.user.models import User

from .forms import ConcessionaireForm, RucAccessForm


def _is_admin(user):
    return bool(user.is_authenticated and (user.admin or user.has_perm("boletas.gestionar_alimentacion")))


def _current_concessionaire(user, active_only=True):
    if not user.is_authenticated:
        return None
    queryset = FoodConcessionaire.objects.select_related("user").filter(user=user)
    if active_only:
        queryset = queryset.filter(active=True)
    return queryset.first()


def _allowed(user):
    return _is_admin(user) or _current_concessionaire(user) is not None


class ConcessionaireLoginView(View):
    template_name = "ALIMENTACION/login.html"

    def get(self, request):
        if _allowed(request.user):
            return redirect("alimentacion_dashboard")
        return render(request, self.template_name, {"form": RucAccessForm()})

    def post(self, request):
        form = RucAccessForm(request.POST)
        if form.is_valid():
            concessionaire = FoodConcessionaire.objects.select_related("user").filter(
                ruc=form.cleaned_data["ruc"], active=True, user__active=True
            ).first()
            if concessionaire:
                login(request, concessionaire.user, backend="django.contrib.auth.backends.ModelBackend")
                request.session["food_concessionaire_id"] = concessionaire.pk
                return redirect("alimentacion_dashboard")
            form.add_error(None, "El RUC no está registrado o el concesionario se encuentra inactivo.")
        return render(request, self.template_name, {"form": form})


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")) or None


@login_required
def dashboard(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("No tiene acceso activo al módulo de Alimentación.")

    today = timezone.localdate()
    MealVoucher.cleanup_expired(today)
    admin_mode = _is_admin(request.user)
    current_concessionaire = _current_concessionaire(request.user)
    concessionaires = FoodConcessionaire.objects.select_related("user").all() if admin_mode else FoodConcessionaire.objects.filter(pk=current_concessionaire.pk)
    active_concessionaires = concessionaires.filter(active=True)

    selected_concessionaire = None
    selected_id = str(request.GET.get("concesionario") or "").strip()
    if current_concessionaire:
        selected_concessionaire = current_concessionaire
    elif selected_id.isdigit():
        selected_concessionaire = concessionaires.filter(pk=int(selected_id)).first()

    consumptions = MealConsumption.objects.select_related(
        "voucher", "scanned_by", "concessionaire"
    ).filter(voucher__service_date=today)
    if current_concessionaire:
        consumptions = consumptions.filter(concessionaire=current_concessionaire)
    elif selected_concessionaire:
        consumptions = consumptions.filter(concessionaire=selected_concessionaire)

    meal_type = request.GET.get("tipo", "ALL").upper()
    search = request.GET.get("buscar", "").strip()
    if meal_type in {"LUNCH", "DINNER"}:
        consumptions = consumptions.filter(voucher__meal_type=meal_type)
    if search:
        consumptions = consumptions.filter(
            Q(voucher__worker_document__icontains=search) | Q(voucher__worker_name__icontains=search)
        )
    rows = list(consumptions[:1000])
    scanner_concessionaire = current_concessionaire or selected_concessionaire or active_concessionaires.first()
    return render(request, "ALIMENTACION/dashboard.html", {
        "rows": rows,
        "date_from": today,
        "date_to": today,
        "meal_type": meal_type,
        "search": search,
        "total": len(rows),
        "lunch_total": sum(1 for row in rows if row.voucher.meal_type == "LUNCH"),
        "dinner_total": sum(1 for row in rows if row.voucher.meal_type == "DINNER"),
        "workers_total": len({row.voucher.worker_document for row in rows}),
        "admin_mode": admin_mode,
        "current_concessionaire": current_concessionaire,
        "concessionaires": concessionaires,
        "active_concessionaires": active_concessionaires,
        "selected_concessionaire": selected_concessionaire,
        "scanner_concessionaire": scanner_concessionaire,
        "concessionaire_form": ConcessionaireForm(),
    })


@login_required
@require_POST
def scan_voucher(request):
    if not _allowed(request.user):
        return JsonResponse({"ok": False, "message": "No tiene permiso para registrar consumos."}, status=403)
    concessionaire = _current_concessionaire(request.user)
    if not concessionaire and _is_admin(request.user):
        raw_id = str(request.POST.get("concessionaire") or "").strip()
        if raw_id.isdigit():
            concessionaire = FoodConcessionaire.objects.filter(pk=int(raw_id), active=True).first()
    if not concessionaire:
        return JsonResponse({"ok": False, "message": "Seleccione un concesionario activo antes de escanear."}, status=409)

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
                "concessionaire": concessionaire,
                "scanner_ip": _client_ip(request),
                "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
            },
        )
        if not created:
            return JsonResponse({
                "ok": False,
                "message": "QR ya utilizado a las %s por %s." % (
                    timezone.localtime(consumption.scanned_at).strftime("%H:%M"),
                    consumption.concessionaire.business_name if consumption.concessionaire else consumption.scanned_by.username,
                ),
            }, status=409)
    return JsonResponse({
        "ok": True,
        "message": "%s registrado correctamente." % voucher.get_meal_type_display(),
        "worker": voucher.worker_name or voucher.worker_document,
        "document": voucher.worker_document,
        "meal": voucher.get_meal_type_display(),
        "time": timezone.localtime(consumption.scanned_at).strftime("%H:%M"),
        "concessionaire": concessionaire.business_name,
    })


@login_required
@require_POST
def save_concessionaire(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden("Solo un administrador puede gestionar concesionarios.")
    form = ConcessionaireForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revise el RUC y la razón social ingresados.")
        return redirect("alimentacion_dashboard")

    ruc = form.cleaned_data["ruc"]
    business_name = form.cleaned_data["business_name"]
    concessionaire = FoodConcessionaire.objects.filter(ruc=ruc).first()
    if concessionaire:
        concessionaire.business_name = business_name
        concessionaire.save(update_fields=["business_name", "updated_at"])
        messages.success(request, "Concesionario actualizado correctamente.")
    else:
        username = "ALIM%s" % ruc
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": "%s@alimentacion.local" % username.lower(),
                "first_name": "Concesionario",
                "last_name": business_name[:50],
                "active": True,
                "admin": False,
            },
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
        FoodConcessionaire.objects.create(ruc=ruc, business_name=business_name, active=True, user=user)
        messages.success(request, "Concesionario agregado y habilitado.")
    return redirect("alimentacion_dashboard")


@login_required
@require_POST
def toggle_concessionaire(request, pk):
    if not _is_admin(request.user):
        return HttpResponseForbidden("Solo un administrador puede gestionar concesionarios.")
    concessionaire = get_object_or_404(FoodConcessionaire, pk=pk)
    concessionaire.active = not concessionaire.active
    concessionaire.save(update_fields=["active", "updated_at"])
    messages.success(
        request,
        "%s quedó %s." % (concessionaire.business_name, "activo" if concessionaire.active else "inactivo"),
    )
    return redirect(reverse("alimentacion_dashboard"))
