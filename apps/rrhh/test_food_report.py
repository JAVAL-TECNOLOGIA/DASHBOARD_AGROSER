from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.boletas.models import FoodConcessionaire, MealConsumption, MealVoucher


class RRHHFoodReportTests(TestCase):
    def setUp(self):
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
        operator = user_model.objects.create_user(
            username='ALIM_TEST',
            email='operator-food-report@example.test',
            first_name='Operador',
            last_name='Prueba',
            password='test-password',
        )
        self.vendor = FoodConcessionaire.objects.create(
            ruc='20535072800',
            business_name='CORPORACION SMP S.A.C.',
            user=operator,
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
            voucher=lunch, scanned_by=operator, concessionaire=self.vendor,
        )
        MealConsumption.objects.create(
            voucher=old_dinner, scanned_by=operator, concessionaire=self.vendor,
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
        self.assertContains(response, 'ANA PRUEBA')
        self.assertNotContains(response, 'LUIS PRUEBA')
