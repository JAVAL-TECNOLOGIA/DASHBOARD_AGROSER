from django.conf import settings
from django.db import models
from django.utils import timezone


class OrderAttachment(models.Model):
    ORDER_TYPE_OC = 'OC'
    ORDER_TYPE_OS = 'OS'
    ORDER_TYPE_CHOICES = (
        (ORDER_TYPE_OC, 'Orden de compra'),
        (ORDER_TYPE_OS, 'Orden de servicio'),
    )

    TYPE_EVIDENCIA = 'EVIDENCIA'
    TYPE_GUIA_REMISION = 'GUIA_REMISION'
    ATTACHMENT_TYPE_CHOICES = (
        (TYPE_EVIDENCIA, 'Evidencias'),
        (TYPE_GUIA_REMISION, 'Guía de remisión'),
    )

    order_type = models.CharField(max_length=4, choices=ORDER_TYPE_CHOICES, db_index=True)
    order_id = models.CharField(max_length=40, db_index=True)
    order_number = models.CharField(max_length=30, blank=True)
    attachment_type = models.CharField(max_length=20, choices=ATTACHMENT_TYPE_CHOICES, db_index=True)
    storage_backend = models.CharField(max_length=20, default='local')
    relative_path = models.CharField(max_length=400)
    original_name = models.CharField(max_length=255)
    stored_name = models.CharField(max_length=120)
    mime_type = models.CharField(max_length=100)
    size_bytes = models.BigIntegerField(default=0)
    watermarked = models.BooleanField(default=False)
    captured_at = models.DateTimeField(default=timezone.now)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='almacen_attachments_uploaded',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='almacen_attachments_deleted',
    )

    class Meta:
        ordering = ('-created_at', '-id')
        verbose_name = 'Adjunto de orden de almacén'
        verbose_name_plural = 'Adjuntos de órdenes de almacén'
        indexes = [
            models.Index(
                fields=['order_type', 'order_id', 'attachment_type', 'is_active'],
                name='alm_adj_lookup_idx',
            ),
        ]

    @property
    def is_image(self):
        return (self.mime_type or '').startswith('image/')

    @property
    def is_pdf(self):
        return (self.mime_type or '') == 'application/pdf'

    def __str__(self):
        return f'{self.order_type} {self.order_number or self.order_id} - {self.attachment_type} ({self.original_name})'
