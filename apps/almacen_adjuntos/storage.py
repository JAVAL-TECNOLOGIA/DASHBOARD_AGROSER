from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath
import re
import tempfile
import uuid

from django.conf import settings
from django.utils import timezone


class AttachmentStorageBackend(ABC):
    """Interfaz común para almacenar adjuntos"""

    backend_name = ''

    @abstractmethod
    def save(self, relative_path: str, data: bytes) -> int:
        raise NotImplementedError

    @abstractmethod
    def open_read(self, relative_path: str):
        raise NotImplementedError

    @abstractmethod
    def exists(self, relative_path: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def delete(self, relative_path: str) -> None:
        raise NotImplementedError


class LocalFolderAttachmentStorage(AttachmentStorageBackend):
    """Almacenamiento en carpeta local con escritura atómica."""

    backend_name = 'local'

    def __init__(self, root=None):
        configured = root if root is not None else getattr(
            settings,
            'ALMACEN_ATTACHMENTS_ROOT',
            Path(settings.BASE_DIR) / 'runtime_storage' / 'almacen_adjuntos',
        )
        self.root = Path(configured).resolve()

    def _resolve(self, relative_path: str) -> Path:
        raw = str(relative_path or '').replace('\\', '/').strip()
        if not raw or raw.startswith('/'):
            raise ValueError('Ruta relativa de adjunto inválida.')
        posix = PurePosixPath(raw)
        if any(part in ('', '.', '..') for part in posix.parts):
            raise ValueError('Ruta relativa de adjunto no permitida.')
        target = self.root.joinpath(*posix.parts).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise ValueError('La ruta del adjunto sale del directorio permitido.') from exc
        return target

    def save(self, relative_path: str, data: bytes) -> int:
        target = self._resolve(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='wb',
                prefix='.tmp_',
                suffix=target.suffix,
                dir=str(target.parent),
                delete=False,
            ) as tmp:
                tmp.write(data)
                temp_path = Path(tmp.name)
            temp_path.replace(target)
        except Exception:
            if temp_path and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            raise
        return len(data)

    def open_read(self, relative_path: str):
        target = self._resolve(relative_path)
        if not target.is_file():
            raise FileNotFoundError(f'Adjunto no encontrado en disco: {relative_path}')
        return target.open('rb')

    def exists(self, relative_path: str) -> bool:
        try:
            target = self._resolve(relative_path)
        except ValueError:
            return False
        return target.is_file()

    def delete(self, relative_path: str) -> None:
        target = self._resolve(relative_path)
        if target.is_file():
            target.unlink()


def sanitize_segment(value, fallback='SIN_NUMERO') -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_-]+', '_', str(value or '').strip()).strip('_-')
    return (cleaned or fallback)[:40]


def build_relative_path(order_type, order_number, order_id, attachment_type, captured_at, extension):
    """Genera ruta relativa legible y segura para Windows"""
    local_dt = timezone.localtime(captured_at) if timezone.is_aware(captured_at) else captured_at
    folder = 'evidencias' if attachment_type == 'EVIDENCIA' else 'guias_remision'
    doc_folder = sanitize_segment(order_number or order_id)
    ext = (extension or '').lower()
    if ext and not ext.startswith('.'):
        ext = '.' + ext
    filename = f'{local_dt.strftime("%Y%m%d_%H%M%S")}_{uuid.uuid4().hex[:6]}{ext}'
    rel_path = f'{local_dt.year}/{local_dt.month:02d}/{order_type}/{doc_folder}/{folder}/{filename}'
    return rel_path, filename


def get_attachment_storage() -> AttachmentStorageBackend:
    backend = str(getattr(settings, 'ALMACEN_STORAGE_BACKEND', 'local') or 'local').strip().lower()
    if backend == 'local':
        return LocalFolderAttachmentStorage()
    raise ValueError(f'Backend de almacenamiento no soportado: {backend}')
