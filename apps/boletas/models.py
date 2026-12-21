from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class BoletaPermission(models.Model):
    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("visualizar_boletas", "Puede visualizar boletas"),
            ("gestionar_publicacion_boletas", "Puede validar y autorizar boletas"),
            ("ver_marcaciones", "Puede ver marcaciones"),
            ("administrar_boletas", "Puede administrar completamente las boletas"),
            ("gestionar_alimentacion", "Puede gestionar el módulo de alimentación"),
        ]
        verbose_name = "Permiso de boletas"
        verbose_name_plural = "Permisos de boletas"


class MealVoucher(models.Model):
    MEAL_CHOICES = (("LUNCH", "Almuerzo"), ("DINNER", "Cena"), ("SNACK", "Lonche"))

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    worker_document = models.CharField(max_length=20, db_index=True)
    worker_name = models.CharField(max_length=180, blank=True)
    meal_type = models.CharField(max_length=10, choices=MEAL_CHOICES)
    service_date = models.DateField(db_index=True)
    active = models.BooleanField(default=True)
    generated_at = models.DateTimeField(auto_now=True)
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="generated_meal_vouchers",
    )

    @classmethod
    def cleanup_expired(cls, today=None):
        """Retira QR antiguos sin perder consumos ya registrados."""
        current_date = today or timezone.localdate()
        expired = cls.objects.filter(service_date__lt=current_date)
        deactivated = expired.filter(consumption__isnull=False, active=True).update(active=False)
        deleted, unused_details = expired.filter(consumption__isnull=True).delete()
        return {
            "deleted": deleted,
            "deactivated": deactivated,
            "details": unused_details,
        }

    class Meta:
        ordering = ("-service_date", "meal_type")
        constraints = [
            models.UniqueConstraint(
                fields=("worker_document", "meal_type", "service_date"),
                name="boletas_meal_worker_type_date_unique",
            )
        ]
        verbose_name = "QR de alimentación"
        verbose_name_plural = "QR de alimentación"


class FoodConcessionaire(models.Model):
    ruc = models.CharField(max_length=11, unique=True, db_index=True)
    business_name = models.CharField(max_length=180)
    active = models.BooleanField(default=True, db_index=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="food_concessionaire",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("business_name",)
        verbose_name = "Concesionario de alimentación"
        verbose_name_plural = "Concesionarios de alimentación"

    def __str__(self):
        return "%s - %s" % (self.ruc, self.business_name)


class MealConsumption(models.Model):
    id = models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")
    voucher = models.OneToOneField(
        MealVoucher,
        on_delete=models.PROTECT,
        related_name="consumption",
    )
    scanned_at = models.DateTimeField(auto_now_add=True, db_index=True)
    scanned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="meal_consumptions",
    )
    concessionaire = models.ForeignKey(
        FoodConcessionaire,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="consumptions",
    )
    scanner_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ("-scanned_at",)
        verbose_name = "Consumo de alimentación"
        verbose_name_plural = "Consumos de alimentación"


class PayslipAcknowledgement(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payslip_acknowledgements",
    )
    worker_document = models.CharField(max_length=20, db_index=True)
    period_start = models.DateField()
    period_end = models.DateField()
    payroll_code = models.CharField(max_length=20, blank=True)
    payslip_hash = models.CharField(max_length=64, unique=True)
    signer_name = models.CharField(max_length=160)
    confirmed_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ("-confirmed_at",)
        verbose_name = "Conformidad de boleta"
        verbose_name_plural = "Conformidades de boletas"


class PayrollRelease(models.Model):
    payroll_type = models.CharField(max_length=10)
    period_start = models.DateField()
    period_end = models.DateField()
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="validated_payroll_releases",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="released_payroll_releases",
    )

    @property
    def status(self):
        if self.released_at:
            return "authorized"
        if self.validated_at:
            return "validated"
        return "pending"

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("payroll_type", "period_start", "period_end"),
                name="boletas_release_scope_unique",
            )
        ]
        verbose_name = "Publicación de boleta"
        verbose_name_plural = "Publicaciones de boletas"


class WorkerIdentityProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="worker_identity_profile",
    )
    worker_document = models.CharField(max_length=20, unique=True, db_index=True)
    signature = models.FileField(upload_to="boletas/identidad/firmas/")
    photo = models.FileField(upload_to="boletas/identidad/fotos/")
    consent_accepted = models.BooleanField(default=False)
    consent_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "Identidad del trabajador"
        verbose_name_plural = "Identidades de trabajadores"


class PayslipView(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payslip_views",
    )
    worker_document = models.CharField(max_length=20, db_index=True)
    period_start = models.DateField()
    period_end = models.DateField()
    payslip_hash = models.CharField(max_length=64, unique=True)
    first_viewed_at = models.DateTimeField(auto_now_add=True)
    last_viewed_at = models.DateTimeField(auto_now=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ("-last_viewed_at",)
        verbose_name = "Visualización de boleta"
        verbose_name_plural = "Visualizaciones de boletas"


class WorkerAccessRestriction(models.Model):
    worker_document = models.CharField(max_length=20, unique=True, db_index=True)
    disabled = models.BooleanField(default=True)
    reason = models.CharField(max_length=200, blank=True)
    disabled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="worker_access_updates",
    )

    class Meta:
        verbose_name = "Restricción de acceso del trabajador"
        verbose_name_plural = "Restricciones de acceso de trabajadores"


class PortalContent(models.Model):
    KIND_RIT = "RIT"
    KIND_NOTICE = "NOTICE"
    kind = models.CharField(max_length=10, unique=True)
    title = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    file = models.FileField(upload_to="boletas/portal/", blank=True)
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)


class AttendanceMark(models.Model):
    worker_document = models.CharField(max_length=20, db_index=True)
    marked_at = models.DateTimeField(auto_now_add=True)
    client_event_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    action = models.CharField(max_length=10, choices=(("IN", "Ingreso"), ("OUT", "Salida")), default="IN")
    source = models.CharField(max_length=20, default="BARCODE")
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ("-marked_at",)
