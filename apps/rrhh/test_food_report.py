from datetime import timedelta
from io import BytesIO
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.boletas.models import (
    FoodConcessionaire, MealConsumption, MealVoucher, WorkerIdentityProfile,
)


def image_bytes():
    output = BytesIO()
    Image.new('RGB', (120, 80), 'white').save(output, format='PNG')
    return output.getvalue()


class RRHHFoodReportTests(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            username='JALCANTARA',
            email='admin-food-report@example.test',
            first_name='Javier',
            last_name='Alcantara',
            password='test-password',
        )
        self.admin.admin = True
        self.admin.save(update_fields=['admin'])
        self.operator = user_model.objects.create_user(
            username='ALIM_TEST',
            email='operator-food-report@example.test',
            first_name='Operador',
            last_name='Prueba',
            password='test-password',
        )
        self.vendor, _ = FoodConcessionaire.objects.update_or_create(
            ruc='20535072800',
            defaults={
                'business_name': 'CORPORACION SMP S.A.C.',
                'user': self.operator,
                'active': True,
            },
        )
        WorkerIdentityProfile.objects.create(
            user=self.operator,
            worker_document='12345678',
            photo=SimpleUploadedFile('foto.png', image_bytes(), content_type='image/png'),
            signature=SimpleUploadedFile('firma.png', image_bytes(), content_type='image/png'),
            consent_accepted=True,
        )
        today = timezone.localdate()
        lunch = MealVoucher.objects.create(
            worker_document='12345678', worker_name='ANA PRUEBA',
            meal_type='LUNCH', service_date=today, generated_by=self.admin,
        )
        old_dinner = MealVoucher.objects.create(
            worker_document='87654321', worker_name='LUIS PRUEBA',
            meal_type='DINNER', service_date=today - timedelta(days=1),
            generated_by=self.admin,
        )
        MealConsumption.objects.create(
            voucher=lunch, scanned_by=self.operator, concessionaire=self.vendor,
        )
        MealConsumption.objects.create(
            voucher=old_dinner, scanned_by=self.operator, concessionaire=self.vendor,
        )
        self.client.force_login(self.admin)

    def test_filters_consumptions_by_date_and_concessionaire(self):
        today = timezone.localdate()
        response = self.client.get(reverse('rrhh_reporte_alimentacion'), {
            'desde': today.isoformat(),
            'hasta': today.isoformat(),
            'concesionario': self.vendor.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_services'], 1)
        self.assertEqual(response.context['total_lunches'], 1)
        self.assertEqual(response.context['total_dinners'], 0)
        self.assertEqual(response.context['total_snacks'], 0)
        self.assertContains(response, 'ANA PRUEBA')
        self.assertNotContains(response, 'LUIS PRUEBA')

    def test_builds_didactic_coverage_from_assigned_services(self):
        today = timezone.localdate()
        MealVoucher.objects.create(
            worker_document='12345678', worker_name='ANA PRUEBA',
            meal_type='DINNER', service_date=today, generated_by=self.admin,
        )
        MealVoucher.objects.create(
            worker_document='87654321', worker_name='LUIS PRUEBA',
            meal_type='SNACK', service_date=today, generated_by=self.admin,
        )
        response = self.client.get(reverse('rrhh_reporte_alimentacion'), {
            'tab': 'cobertura',
            'desde': today.isoformat(),
            'hasta': today.isoformat(),
            'concesionario': self.vendor.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['active_tab'], 'cobertura')
        self.assertEqual(response.context['attendance_total'], 2)
        self.assertEqual(response.context['coverage']['lunch']['assigned'], 1)
        self.assertEqual(response.context['coverage']['lunch']['attended'], 1)
        self.assertEqual(response.context['coverage']['lunch']['pending'], 0)
        self.assertEqual(response.context['coverage']['dinner']['assigned'], 1)
        self.assertEqual(response.context['coverage']['dinner']['pending'], 1)
        self.assertEqual(response.context['coverage']['snack']['assigned'], 1)
        self.assertEqual(response.context['coverage']['snack']['pending'], 1)
        self.assertContains(response, 'Cobertura diaria')
        self.assertContains(response, 'Sin almuerzo')
        self.assertContains(response, 'Pendiente')

    def test_downloads_pdf_with_worker_identity_columns(self):
        today = timezone.localdate()
        response = self.client.get(reverse('rrhh_reporte_alimentacion_pdf'), {
            'desde': today.isoformat(),
            'hasta': today.isoformat(),
            'concesionario': self.vendor.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('attachment;', response['Content-Disposition'])
        self.assertTrue(response.content.startswith(b'%PDF'))
