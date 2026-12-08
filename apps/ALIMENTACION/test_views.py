from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.boletas.models import MealConsumption, MealVoucher
from apps.user.models import User


class AlimentacionViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("concesionario", "concesionario@test.local", "Concesionario", "Prueba", "Demo2026*")
        self.user.admin = True
        self.user.save(update_fields=["admin"])
        self.client = Client()
        self.client.force_login(self.user)
        self.voucher = MealVoucher.objects.create(
            worker_document="12345678", worker_name="TRABAJADOR PRUEBA",
            meal_type="LUNCH", service_date=timezone.localdate(), generated_by=self.user,
        )

    def test_scan_registers_consumption_once(self):
        url = reverse("alimentacion_scan")
        response = self.client.post(url, {"code": "AGROSERVICE|LUNCH|%s|12345678|%s" % (timezone.localdate(), self.voucher.token)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MealConsumption.objects.count(), 1)
        repeated = self.client.post(url, {"code": str(self.voucher.token)})
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(MealConsumption.objects.count(), 1)

    def test_rejects_voucher_from_other_date(self):
        self.voucher.service_date = timezone.localdate() - timedelta(days=1)
        self.voucher.save(update_fields=["service_date"])
        response = self.client.post(reverse("alimentacion_scan"), {"code": str(self.voucher.token)})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(MealConsumption.objects.count(), 0)
        self.assertFalse(MealVoucher.objects.filter(pk=self.voucher.pk).exists())

    def test_dashboard_shows_consolidated_consumption(self):
        MealConsumption.objects.create(voucher=self.voucher, scanned_by=self.user)
        response = self.client.get(reverse("alimentacion_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TRABAJADOR PRUEBA")

    def test_dashboard_ignores_date_range_and_only_shows_today(self):
        yesterday = MealVoucher.objects.create(
            worker_document="87654321", worker_name="TRABAJADOR AYER",
            meal_type="DINNER", service_date=timezone.localdate() - timedelta(days=1), generated_by=self.user,
        )
        MealConsumption.objects.create(voucher=yesterday, scanned_by=self.user)
        response = self.client.get(reverse("alimentacion_dashboard"), {"desde": "2020-01-01", "hasta": "2030-01-01"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "TRABAJADOR AYER")
        self.assertEqual(response.context["date_from"], timezone.localdate())
        self.assertEqual(response.context["date_to"], timezone.localdate())

    def test_concessionaire_login_page_is_public(self):
        self.client.logout()
        response = self.client.get(reverse("alimentacion_login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Acceso para el concesionario")

    def test_login_rejects_user_without_food_permission(self):
        worker = User.objects.create_user("sinpermiso", "sinpermiso@test.local", "Sin", "Permiso", "Demo2026*")
        self.client.logout()
        response = self.client.post(reverse("alimentacion_login"), {"username": worker.username, "password": "Demo2026*"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no tiene acceso")
        self.assertNotIn("_auth_user_id", self.client.session)
