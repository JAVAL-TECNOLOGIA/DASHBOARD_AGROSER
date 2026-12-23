from datetime import timedelta
from io import BytesIO
from pathlib import Path
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import OrderAttachment
from .storage import LocalFolderAttachmentStorage


def _make_image_bytes(size=(600, 400), color=(40, 120, 80), fmt='JPEG', orientation=None):
    img = Image.new('RGB', size, color=color)
    buf = BytesIO()
    if fmt == 'JPEG' and orientation is not None:
        exif = img.getexif()
        exif[274] = orientation
        img.save(buf, format=fmt, exif=exif.tobytes())
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def _make_pdf_bytes(text=b'Guia de remision de prueba'):
    return b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%' + text + b'\n%%EOF\n'


class OrderAttachmentTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.override = override_settings(
            ALMACEN_ATTACHMENTS_ROOT=self.tmpdir.name,
            ALMACEN_STORAGE_BACKEND='local',
            ALMACEN_ATTACHMENT_MAX_BYTES=2 * 1024 * 1024,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)

        User = get_user_model()
        self.admin_user = User.objects.create_user(
            username='almacen_admin',
            email='almacen_admin@example.com',
            first_name='Admin',
            last_name='Almacen',
            password='secret',
        )
        self.admin_user.admin = True
        self.admin_user.save(update_fields=['admin'])

        self.basic_user = User.objects.create_user(
            username='sin_permiso',
            email='sin_permiso@example.com',
            first_name='Sin',
            last_name='Permiso',
            password='secret',
        )

    def test_oc_evidencia_image_is_watermarked_and_exif_upright(self):
        self.client.force_login(self.admin_user)
        # 600x400 with EXIF orientation=6 should become portrait (400x600)
        raw = _make_image_bytes(size=(600, 400), orientation=6)
        upload = SimpleUploadedFile('recepcion.jpg', raw, content_type='image/jpeg')

        resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG001',
            'order_number': '0001-0001677',
            'attachment_type': 'EVIDENCIA',
            'files': upload,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['success'])
        self.assertEqual(len(data['uploaded']), 1)

        att = OrderAttachment.objects.get()
        self.assertTrue(att.watermarked)
        self.assertIn('/OC/0001-0001677/evidencias/', att.relative_path)
        stored_path = Path(self.tmpdir.name) / Path(*att.relative_path.split('/'))
        self.assertTrue(stored_path.is_file())
        stored_bytes = stored_path.read_bytes()
        self.assertNotEqual(stored_bytes, raw)
        with Image.open(BytesIO(stored_bytes)) as result_img:
            self.assertGreater(result_img.size[1], result_img.size[0])

    def test_oc_evidencia_rejects_pdf(self):
        self.client.force_login(self.admin_user)
        upload = SimpleUploadedFile('doc.pdf', _make_pdf_bytes(), content_type='application/pdf')
        resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG001',
            'order_number': '0001-0001677',
            'attachment_type': 'EVIDENCIA',
            'files': upload,
        })
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(OrderAttachment.objects.count(), 0)

    def test_oc_guia_remision_image_and_pdf_are_byte_identical_no_watermark(self):
        self.client.force_login(self.admin_user)
        raw_img = _make_image_bytes(size=(500, 300), fmt='PNG')
        raw_pdf = _make_pdf_bytes(b'Guia T001-000123')
        resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG002',
            'order_number': '0001-0001680',
            'attachment_type': 'GUIA_REMISION',
            'files': [
                SimpleUploadedFile('guia_foto.png', raw_img, content_type='image/png'),
                SimpleUploadedFile('guia_pdf.pdf', raw_pdf, content_type='application/pdf'),
            ],
        })
        self.assertEqual(resp.status_code, 200)
        atts = list(OrderAttachment.objects.order_by('id'))
        self.assertEqual(len(atts), 2)

        img_att, pdf_att = atts
        self.assertFalse(img_att.watermarked)
        self.assertFalse(pdf_att.watermarked)
        self.assertIn('/OC/0001-0001680/guias_remision/', img_att.relative_path)
        self.assertIn('/OC/0001-0001680/guias_remision/', pdf_att.relative_path)
        self.assertEqual((Path(self.tmpdir.name) / Path(*img_att.relative_path.split('/'))).read_bytes(), raw_img)
        self.assertEqual((Path(self.tmpdir.name) / Path(*pdf_att.relative_path.split('/'))).read_bytes(), raw_pdf)

    def test_os_evidencia_allows_image_watermarked_and_pdf_untouched(self):
        self.client.force_login(self.admin_user)
        raw_img = _make_image_bytes()
        raw_pdf = _make_pdf_bytes(b'Acta de conformidad OS')
        resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OS',
            'order_id': '_7OS001',
            'order_number': '0001-0003025',
            'attachment_type': 'EVIDENCIA',
            'files': [
                SimpleUploadedFile('evidencia.jpg', raw_img, content_type='image/jpeg'),
                SimpleUploadedFile('acta.pdf', raw_pdf, content_type='application/pdf'),
            ],
        })
        self.assertEqual(resp.status_code, 200)
        atts = list(OrderAttachment.objects.order_by('id'))
        self.assertTrue(atts[0].watermarked)
        self.assertFalse(atts[1].watermarked)
        self.assertIn('/OS/0001-0003025/evidencias/', atts[0].relative_path)
        self.assertEqual((Path(self.tmpdir.name) / Path(*atts[1].relative_path.split('/'))).read_bytes(), raw_pdf)

    def test_os_rejects_guia_remision(self):
        self.client.force_login(self.admin_user)
        resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OS',
            'order_id': '_7OS001',
            'order_number': '0001-0003025',
            'attachment_type': 'GUIA_REMISION',
            'files': SimpleUploadedFile('guia.pdf', _make_pdf_bytes(), content_type='application/pdf'),
        })
        self.assertEqual(resp.status_code, 400)

    def test_summary_list_file_and_soft_delete(self):
        self.client.force_login(self.admin_user)
        self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG003',
            'order_number': '0001-0001681',
            'attachment_type': 'EVIDENCIA',
            'files': [
                SimpleUploadedFile('a.jpg', _make_image_bytes(), content_type='image/jpeg'),
                SimpleUploadedFile('b.jpg', _make_image_bytes(), content_type='image/jpeg'),
            ],
        })
        self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG003',
            'order_number': '0001-0001681',
            'attachment_type': 'GUIA_REMISION',
            'files': SimpleUploadedFile('g.pdf', _make_pdf_bytes(), content_type='application/pdf'),
        })

        resumen = self.client.get(reverse('almacen_adjuntos_resumen'), {'order_type': 'OC', 'ids': '_7MG003,OTRA'})
        self.assertEqual(resumen.status_code, 200)
        self.assertEqual(resumen.json()['counts']['_7MG003'], {'EVIDENCIA': 2, 'GUIA_REMISION': 1})

        listar = self.client.get(reverse('almacen_adjuntos_listar'), {
            'order_type': 'OC', 'order_id': '_7MG003', 'attachment_type': 'EVIDENCIA',
        })
        self.assertEqual(listar.status_code, 200)
        items = listar.json()['items']
        self.assertEqual(len(items), 2)

        first_id = items[0]['id']
        file_resp = self.client.get(reverse('almacen_adjuntos_archivo', kwargs={'pk': first_id}))
        self.assertEqual(file_resp.status_code, 200)
        self.assertEqual(file_resp['Content-Type'], 'image/jpeg')
        file_resp.close()

        dl_resp = self.client.get(reverse('almacen_adjuntos_archivo', kwargs={'pk': first_id}) + '?download=1')
        self.assertEqual(dl_resp.status_code, 200)
        self.assertIn('attachment;', dl_resp['Content-Disposition'])
        dl_resp.close()

        del_resp = self.client.post(reverse('almacen_adjuntos_eliminar', kwargs={'pk': first_id}))
        self.assertEqual(del_resp.status_code, 200)
        deleted_obj = OrderAttachment.objects.get(pk=first_id)
        self.assertFalse(deleted_obj.is_active)
        self.assertIsNotNone(deleted_obj.deleted_at)
        self.assertEqual(deleted_obj.deleted_by, self.admin_user)

        resumen2 = self.client.get(reverse('almacen_adjuntos_resumen'), {'order_type': 'OC', 'ids': '_7MG003'})
        self.assertEqual(resumen2.json()['counts']['_7MG003'], {'EVIDENCIA': 1, 'GUIA_REMISION': 1})

    def test_permissions_validation_and_path_traversal(self):
        # Anonymous -> 401
        resp_anon = self.client.get(reverse('almacen_adjuntos_resumen'), {'order_type': 'OC', 'ids': '1'})
        self.assertEqual(resp_anon.status_code, 401)

        # Authenticated without permission -> 403
        self.client.force_login(self.basic_user)
        resp_denied = self.client.get(reverse('almacen_adjuntos_resumen'), {'order_type': 'OC', 'ids': '1'})
        self.assertEqual(resp_denied.status_code, 403)

        # Corrupt image, fake PDF, oversized file -> 400
        self.client.force_login(self.admin_user)
        r_bad_img = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC', 'order_id': '1', 'attachment_type': 'EVIDENCIA',
            'files': SimpleUploadedFile('bad.jpg', b'not-an-image', content_type='image/jpeg'),
        })
        self.assertEqual(r_bad_img.status_code, 400)

        r_fake_pdf = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC', 'order_id': '1', 'attachment_type': 'GUIA_REMISION',
            'files': SimpleUploadedFile('fake.pdf', b'not-a-pdf', content_type='application/pdf'),
        })
        self.assertEqual(r_fake_pdf.status_code, 400)

        r_big = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC', 'order_id': '1', 'attachment_type': 'GUIA_REMISION',
            'files': SimpleUploadedFile('big.pdf', b'%PDF-1.4' + b'x' * (3 * 1024 * 1024), content_type='application/pdf'),
        })
        self.assertEqual(r_big.status_code, 400)

        # Path traversal blocked in storage
        storage = LocalFolderAttachmentStorage(self.tmpdir.name)
        with self.assertRaises(ValueError):
            storage.save('../escape.txt', b'boom')

    def test_delete_permissions_admin_and_uploader_window(self):
        User = get_user_model()
        ct, _ = ContentType.objects.get_or_create(app_label='ALMACEN', model='almacenpermission')
        perm, _ = Permission.objects.get_or_create(
            codename='almacen_orden_compra',
            content_type=ct,
            defaults={'name': 'Almacen OC'},
        )

        operario_a = User.objects.create_user(
            username='operario_a',
            email='operario_a@example.com',
            first_name='Operario',
            last_name='A',
            password='secret',
        )
        operario_a.user_permissions.add(perm)

        operario_b = User.objects.create_user(
            username='operario_b',
            email='operario_b@example.com',
            first_name='Operario',
            last_name='B',
            password='secret',
        )
        operario_b.user_permissions.add(perm)

        # 1. operario_a sube 2 evidencias -> ve can_delete=True y puede eliminar la primera
        self.client.force_login(operario_a)
        upload_resp = self.client.post(reverse('almacen_adjuntos_subir'), {
            'order_type': 'OC',
            'order_id': '_7MG010',
            'order_number': '0001-0001690',
            'attachment_type': 'EVIDENCIA',
            'files': [
                SimpleUploadedFile('ev1.jpg', _make_image_bytes(), content_type='image/jpeg'),
                SimpleUploadedFile('ev2.jpg', _make_image_bytes(), content_type='image/jpeg'),
            ],
        })
        self.assertEqual(upload_resp.status_code, 200)
        uploaded = upload_resp.json()['uploaded']
        self.assertEqual(len(uploaded), 2)
        self.assertTrue(all(item['can_delete'] for item in uploaded))

        list_a = self.client.get(reverse('almacen_adjuntos_listar'), {
            'order_type': 'OC', 'order_id': '_7MG010', 'attachment_type': 'EVIDENCIA',
        })
        self.assertEqual(list_a.status_code, 200)
        items_a = list_a.json()['items']
        self.assertTrue(all(item['can_delete'] for item in items_a))

        first_id = items_a[0]['id']
        second_id = items_a[1]['id']
        del_own = self.client.post(reverse('almacen_adjuntos_eliminar', kwargs={'pk': first_id}))
        self.assertEqual(del_own.status_code, 200)
        self.assertFalse(OrderAttachment.objects.get(pk=first_id).is_active)

        # 2. operario_b no puede ver can_delete ni eliminar evidencia de operario_a
        self.client.force_login(operario_b)
        list_b = self.client.get(reverse('almacen_adjuntos_listar'), {
            'order_type': 'OC', 'order_id': '_7MG010', 'attachment_type': 'EVIDENCIA',
        })
        self.assertEqual(list_b.status_code, 200)
        items_b = list_b.json()['items']
        self.assertEqual(len(items_b), 1)
        self.assertFalse(items_b[0]['can_delete'])

        del_other = self.client.post(reverse('almacen_adjuntos_eliminar', kwargs={'pk': second_id}))
        self.assertEqual(del_other.status_code, 403)
        self.assertTrue(OrderAttachment.objects.get(pk=second_id).is_active)

        # 3. Pasados 31 minutos, operario_a ya no puede eliminar su propia evidencia
        old_time = timezone.now() - timedelta(minutes=31)
        OrderAttachment.objects.filter(pk=second_id).update(created_at=old_time, captured_at=old_time)

        self.client.force_login(operario_a)
        list_a_old = self.client.get(reverse('almacen_adjuntos_listar'), {
            'order_type': 'OC', 'order_id': '_7MG010', 'attachment_type': 'EVIDENCIA',
        })
        self.assertEqual(list_a_old.status_code, 200)
        self.assertFalse(list_a_old.json()['items'][0]['can_delete'])

        del_expired = self.client.post(reverse('almacen_adjuntos_eliminar', kwargs={'pk': second_id}))
        self.assertEqual(del_expired.status_code, 403)
        self.assertTrue(OrderAttachment.objects.get(pk=second_id).is_active)

        # 4. Un administrador siempre puede eliminar incluso vencida la ventana
        self.client.force_login(self.admin_user)
        list_admin = self.client.get(reverse('almacen_adjuntos_listar'), {
            'order_type': 'OC', 'order_id': '_7MG010', 'attachment_type': 'EVIDENCIA',
        })
        self.assertEqual(list_admin.status_code, 200)
        self.assertTrue(list_admin.json()['items'][0]['can_delete'])

        del_admin = self.client.post(reverse('almacen_adjuntos_eliminar', kwargs={'pk': second_id}))
        self.assertEqual(del_admin.status_code, 200)
        deleted_obj = OrderAttachment.objects.get(pk=second_id)
        self.assertFalse(deleted_obj.is_active)
        self.assertEqual(deleted_obj.deleted_by, self.admin_user)
