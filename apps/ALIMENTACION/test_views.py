from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.boletas.models import FoodConcessionaire, MealConsumption, MealVoucher
from apps.user.models import User


class AlimentacionViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "ALIM20999999991", "smp@test.local", "Concesionario", "SMP", None
        )
        self.vendor = FoodConcessionaire.objects.create(
            ruc="20999999991", business_name="CONCESIONARIO PRUEBA S.A.C.", user=self.user
        )
        self.admin = User.objects.create_user(
            "admin-food", "admin-food@test.local", "Admin", "Food", "Demo2026*"
        )
        self.admin.admin = True
        self.admin.save(update_fields=["admin"])
        self.client = Client()
        self.client.force_login(self.user)
        self.voucher = MealVoucher.objects.create(
            worker_document="12345678", worker_name="TRABAJADOR PRUEBA",
            meal_type="LUNCH", service_date=timezone.localdate(), generated_by=self.admin,
        )

    def test_scan_registers_consumption_for_logged_concessionaire(self):
        response = self.client.post(reverse("alimentacion_scan"), {"code": str(self.voucher.token)})
        self.assertEqual(response.status_code, 200)
        consumption = MealConsumption.objects.get()
        self.assertEqual(consumption.concessionaire, self.vendor)
        repeated = self.client.post(reverse("alimentacion_scan"), {"code": str(self.voucher.token)})
        self.assertEqual(repeated.status_code, 409)

    def test_rejects_voucher_from_other_date(self):
        self.voucher.service_date = timezone.localdate() - timedelta(days=1)
        self.voucher.save(update_fields=["service_date"])
        response = self.client.post(reverse("alimentacion_scan"), {"code": str(self.voucher.token)})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(MealVoucher.objects.filter(pk=self.voucher.pk).exists())

    def test_vendor_dashboard_only_shows_its_own_consumptions(self):
        MealConsumption.objects.create(
            voucher=self.voucher, scanned_by=self.user, concessionaire=self.vendor
        )
        response = self.client.get(reverse("alimentacion_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TRABAJADOR PRUEBA")
        self.assertContains(response, "CONCESIONARIO PRUEBA S.A.C.")

    def test_ruc_login_accepts_active_vendor(self):
        self.client.logout()
        response = self.client.post(reverse("alimentacion_login"), {"ruc": self.vendor.ruc})
        self.assertRedirects(response, reverse("alimentacion_dashboard"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_ruc_login_rejects_inactive_vendor(self):
        self.vendor.active = False
        self.vendor.save(update_fields=["active"])
        self.client.logout()
        response = self.client.post(reverse("alimentacion_login"), {"ruc": self.vendor.ruc})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "inactivo")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_can_add_and_disable_concessionaire(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("alimentacion_concesionario_guardar"), {
            "ruc": "20999999992", "business_name": "NUEVO CONCESIONARIO PRUEBA",
        })
        self.assertRedirects(response, reverse("alimentacion_dashboard"))
        created = FoodConcessionaire.objects.get(ruc="20999999992")
        response = self.client.post(reverse("alimentacion_concesionario_estado", args=[created.pk]))
        self.assertRedirects(response, reverse("alimentacion_dashboard"))
        created.refresh_from_db()
        self.assertFalse(created.active)
