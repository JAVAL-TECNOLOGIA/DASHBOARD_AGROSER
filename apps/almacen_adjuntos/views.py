from datetime import timedelta
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.db import OperationalError, ProgrammingError
from django.db.models import Count
from django.http import FileResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views import View
from PIL import Image, UnidentifiedImageError

from .models import OrderAttachment
from .storage import build_relative_path, get_attachment_storage
from .watermark import apply_timestamp_watermark


IMAGE_EXTENSIONS = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.webp': 'image/webp',
}
PDF_EXTENSIONS = {
    '.pdf': 'application/pdf',
}
VALID_ORDER_TYPES = {OrderAttachment.ORDER_TYPE_OC, OrderAttachment.ORDER_TYPE_OS}
VALID_ATTACHMENT_TYPES = {OrderAttachment.TYPE_EVIDENCIA, OrderAttachment.TYPE_GUIA_REMISION}

PENDING_MIGRATION_MSG = (
    'La tabla de adjuntos aún no fue migrada en PORTAL_AEI '
    '(ejecute: python manage.py migrate almacen_adjuntos).'
)


def _max_bytes() -> int:
    return int(getattr(settings, 'ALMACEN_ATTACHMENT_MAX_BYTES', 15 * 1024 * 1024))


def _is_almacen_admin(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (
            getattr(user, 'admin', False)
            or getattr(user, 'is_superuser', False)
        )
    )


def _delete_window_minutes() -> int:
    return max(0, int(getattr(settings, 'ALMACEN_ATTACHMENT_DELETE_WINDOW_MINUTES', 30)))


def _can_delete_attachment(user, att: OrderAttachment, now=None) -> bool:
    if not _has_almacen_permission(user):
        return False
    if _is_almacen_admin(user):
        return True
    if not att.uploaded_by_id or att.uploaded_by_id != user.id:
        return False
    ref_time = att.created_at or att.captured_at
    if not ref_time:
        return False
    current = now or timezone.now()
    if timezone.is_aware(current) and timezone.is_naive(ref_time):
        ref_time = timezone.make_aware(ref_time, timezone.get_current_timezone())
    elif timezone.is_naive(current) and timezone.is_aware(ref_time):
        current = timezone.make_aware(current, ref_time.tzinfo)
    return (current - ref_time) <= timedelta(minutes=_delete_window_minutes())


def _has_almacen_permission(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (
            _is_almacen_admin(user)
            or user.has_perm('ALMACEN.almacen_orden_compra')
        )
    )


def _allowed_extensions(order_type: str, attachment_type: str) -> dict:
    if order_type == OrderAttachment.ORDER_TYPE_OC and attachment_type == OrderAttachment.TYPE_EVIDENCIA:
        return dict(IMAGE_EXTENSIONS)
    return {**IMAGE_EXTENSIONS, **PDF_EXTENSIONS}


def _validate_order_combo(order_type: str, attachment_type: str):
    if order_type not in VALID_ORDER_TYPES:
        return 'Tipo de orden inválido. Use OC u OS.'
    if attachment_type not in VALID_ATTACHMENT_TYPES:
        return 'Tipo de adjunto inválido.'
    if order_type == OrderAttachment.ORDER_TYPE_OS and attachment_type == OrderAttachment.TYPE_GUIA_REMISION:
        return 'Las órdenes de servicio solo admiten evidencias.'
    return None


def _validate_file_content(raw_bytes: bytes, ext: str):
    if ext in PDF_EXTENSIONS:
        if not raw_bytes.startswith(b'%PDF-'):
            return 'El archivo PDF no tiene una cabecera válida.'
        return None
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return 'El archivo de imagen está dañado o no es válido.'
    return None


def _display_user(user) -> str:
    if not user:
        return ''
    full = f'{getattr(user, "first_name", "") or ""} {getattr(user, "last_name", "") or ""}'.strip()
    return full or getattr(user, 'username', '') or ''


def _serialize_attachment(att: OrderAttachment, user=None) -> dict:
    captured = timezone.localtime(att.captured_at) if timezone.is_aware(att.captured_at) else att.captured_at
    file_url = reverse('almacen_adjuntos_archivo', kwargs={'pk': att.pk})
    return {
        'id': att.pk,
        'order_type': att.order_type,
        'order_id': att.order_id,
        'order_number': att.order_number,
        'attachment_type': att.attachment_type,
        'original_name': att.original_name,
        'mime_type': att.mime_type,
        'is_image': att.is_image,
        'is_pdf': att.is_pdf,
        'size_bytes': att.size_bytes,
        'watermarked': att.watermarked,
        'captured_at': captured.strftime('%d/%m/%Y %H:%M:%S'),
        'uploaded_by': _display_user(att.uploaded_by),
        'view_url': file_url,
        'download_url': f'{file_url}?download=1',
        'can_delete': _can_delete_attachment(user, att) if user is not None else False,
    }


class ApiAttachmentPermissionMixin:
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'success': False, 'message': 'Debe iniciar sesión.'}, status=401)
        if not _has_almacen_permission(request.user):
            return JsonResponse({'success': False, 'message': 'No tiene permiso para gestionar adjuntos de almacén.'}, status=403)
        return super().dispatch(request, *args, **kwargs)


class FileAttachmentPermissionMixin:
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not _has_almacen_permission(request.user):
            return HttpResponseForbidden('No tiene permiso para acceder a este adjunto.')
        return super().dispatch(request, *args, **kwargs)


class AttachmentSummaryView(ApiAttachmentPermissionMixin, View):
    """Conteos batch de adjuntos activos para pintar badges en listados OC/OS."""

    def get(self, request, *args, **kwargs):
        order_type = str(request.GET.get('order_type') or '').strip().upper()
        if order_type not in VALID_ORDER_TYPES:
            return JsonResponse({'success': False, 'message': 'Tipo de orden inválido.'}, status=400)
        raw_ids = str(request.GET.get('ids') or '')
        ids = [item.strip() for item in raw_ids.split(',') if item.strip()][:500]
        if not ids:
            return JsonResponse({'success': True, 'counts': {}})
        try:
            rows = (
                OrderAttachment.objects
                .filter(order_type=order_type, order_id__in=ids, is_active=True)
                .values('order_id', 'attachment_type')
                .annotate(total=Count('id'))
            )
            counts = {}
            for row in rows:
                oid = row['order_id']
                entry = counts.setdefault(oid, {
                    OrderAttachment.TYPE_EVIDENCIA: 0,
                    OrderAttachment.TYPE_GUIA_REMISION: 0,
                })
                entry[row['attachment_type']] = row['total']
        except (OperationalError, ProgrammingError):
            return JsonResponse({'success': True, 'counts': {}, 'pending_migration': True})
        return JsonResponse({'success': True, 'counts': counts})


class AttachmentListView(ApiAttachmentPermissionMixin, View):
    """Lista adjuntos activos de una orden y tipo específico."""

    def get(self, request, *args, **kwargs):
        order_type = str(request.GET.get('order_type') or '').strip().upper()
        order_id = str(request.GET.get('order_id') or '').strip()
        attachment_type = str(request.GET.get('attachment_type') or '').strip().upper()

        error = _validate_order_combo(order_type, attachment_type)
        if error:
            return JsonResponse({'success': False, 'message': error}, status=400)
        if not order_id:
            return JsonResponse({'success': False, 'message': 'Falta el identificador de la orden.'}, status=400)

        try:
            qs = (
                OrderAttachment.objects
                .select_related('uploaded_by')
                .filter(
                    order_type=order_type,
                    order_id=order_id,
                    attachment_type=attachment_type,
                    is_active=True,
                )
            )
            items = [_serialize_attachment(item, user=request.user) for item in qs]
        except (OperationalError, ProgrammingError):
            return JsonResponse({'success': False, 'message': PENDING_MIGRATION_MSG}, status=503)

        return JsonResponse({'success': True, 'items': items})


class AttachmentUploadView(ApiAttachmentPermissionMixin, View):
    """Sube uno o varios archivos aplicando marca de agua solo a evidencias en imagen."""

    def post(self, request, *args, **kwargs):
        order_type = str(request.POST.get('order_type') or '').strip().upper()
        order_id = str(request.POST.get('order_id') or '').strip()[:40]
        order_number = str(request.POST.get('order_number') or '').strip()[:30]
        attachment_type = str(request.POST.get('attachment_type') or '').strip().upper()

        error = _validate_order_combo(order_type, attachment_type)
        if error:
            return JsonResponse({'success': False, 'message': error}, status=400)
        if not order_id:
            return JsonResponse({'success': False, 'message': 'Falta el identificador de la orden.'}, status=400)

        files = request.FILES.getlist('files') or request.FILES.getlist('file')
        if not files:
            return JsonResponse({'success': False, 'message': 'Seleccione al menos un archivo.'}, status=400)

        allowed = _allowed_extensions(order_type, attachment_type)
        max_bytes = _max_bytes()
        storage = get_attachment_storage()
        uploaded = []
        errors = []

        for upload in files:
            original_name = Path(str(upload.name or 'archivo')).name[:255]
            ext = Path(original_name).suffix.lower()
            if ext not in allowed:
                exts_label = ', '.join(sorted(allowed.keys()))
                errors.append(f'{original_name}: formato no permitido ({exts_label}).')
                continue
            if upload.size and upload.size > max_bytes:
                mb = max_bytes / (1024 * 1024)
                errors.append(f'{original_name}: supera el máximo permitido de {mb:.0f} MB.')
                continue

            raw_bytes = upload.read()
            if not raw_bytes:
                errors.append(f'{original_name}: el archivo está vacío.')
                continue
            if len(raw_bytes) > max_bytes:
                mb = max_bytes / (1024 * 1024)
                errors.append(f'{original_name}: supera el máximo permitido de {mb:.0f} MB.')
                continue

            content_error = _validate_file_content(raw_bytes, ext)
            if content_error:
                errors.append(f'{original_name}: {content_error}')
                continue

            captured_at = timezone.now()
            is_image = ext in IMAGE_EXTENSIONS
            should_watermark = (
                attachment_type == OrderAttachment.TYPE_EVIDENCIA and is_image
            )

            if should_watermark:
                label = f'{order_type} {order_number or order_id}'.strip()
                payload, mime_type, final_ext = apply_timestamp_watermark(
                    raw_bytes,
                    captured_at,
                    label=label,
                )
                watermarked = True
            else:
                # GUIA_REMISION y PDFs se almacenan intactos byte a byte.
                payload = raw_bytes
                mime_type = allowed[ext]
                final_ext = ext
                watermarked = False

            relative_path, stored_name = build_relative_path(
                order_type=order_type,
                order_number=order_number,
                order_id=order_id,
                attachment_type=attachment_type,
                captured_at=captured_at,
                extension=final_ext,
            )

            try:
                size_bytes = storage.save(relative_path, payload)
                att = OrderAttachment.objects.create(
                    order_type=order_type,
                    order_id=order_id,
                    order_number=order_number,
                    attachment_type=attachment_type,
                    storage_backend=storage.backend_name,
                    relative_path=relative_path,
                    original_name=original_name,
                    stored_name=stored_name,
                    mime_type=mime_type,
                    size_bytes=size_bytes,
                    watermarked=watermarked,
                    captured_at=captured_at,
                    uploaded_by=request.user,
                )
            except (OperationalError, ProgrammingError):
                try:
                    storage.delete(relative_path)
                except OSError:
                    pass
                return JsonResponse({'success': False, 'message': PENDING_MIGRATION_MSG}, status=503)
            except Exception:
                try:
                    storage.delete(relative_path)
                except OSError:
                    pass
                errors.append(f'{original_name}: no fue posible guardar el archivo en el servidor.')
                continue

            uploaded.append(_serialize_attachment(att, user=request.user))

        if not uploaded and errors:
            return JsonResponse({'success': False, 'message': ' '.join(errors), 'errors': errors}, status=400)
        return JsonResponse({'success': True, 'uploaded': uploaded, 'errors': errors})


class AttachmentFileView(FileAttachmentPermissionMixin, View):
    """Sirve un adjunto autenticado sin exponer directamente la carpeta en /media/."""

    def get(self, request, pk, *args, **kwargs):
        try:
            att = get_object_or_404(OrderAttachment, pk=pk, is_active=True)
        except (OperationalError, ProgrammingError):
            return JsonResponse({'success': False, 'message': PENDING_MIGRATION_MSG}, status=503)

        storage = get_attachment_storage()
        try:
            stream = storage.open_read(att.relative_path)
        except (FileNotFoundError, ValueError):
            return JsonResponse(
                {'success': False, 'message': 'El archivo físico no se encontró en el almacenamiento configurado.'},
                status=404,
            )

        as_attachment = str(request.GET.get('download') or '') == '1'
        response = FileResponse(
            stream,
            as_attachment=as_attachment,
            filename=att.original_name or att.stored_name,
            content_type=att.mime_type or 'application/octet-stream',
        )
        response['Cache-Control'] = 'private, max-age=300'
        return response


class AttachmentDeleteView(ApiAttachmentPermissionMixin, View):
    """Borrado lógico de adjunto para preservar trazabilidad de auditoría."""

    def post(self, request, pk, *args, **kwargs):
        try:
            att = get_object_or_404(OrderAttachment, pk=pk, is_active=True)
            if not _can_delete_attachment(request.user, att):
                if att.uploaded_by_id != request.user.id:
                    msg = 'Solo el usuario que subió este archivo o un administrador puede eliminarlo.'
                else:
                    msg = (
                        f'Solo puede eliminar sus archivos dentro de los primeros '
                        f'{_delete_window_minutes()} minutos. Solicite a un administrador si requiere retirarlo.'
                    )
                return JsonResponse({'success': False, 'message': msg}, status=403)
            att.is_active = False
            att.deleted_at = timezone.now()
            att.deleted_by = request.user
            att.save(update_fields=['is_active', 'deleted_at', 'deleted_by'])
        except (OperationalError, ProgrammingError):
            return JsonResponse({'success': False, 'message': PENDING_MIGRATION_MSG}, status=503)
        return JsonResponse({'success': True, 'id': att.pk})
