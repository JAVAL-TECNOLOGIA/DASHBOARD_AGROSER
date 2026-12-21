from datetime import time
from unittest.mock import patch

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

    @patch("apps.ALIMENTACION.views._active_worker_name", return_value="TRABAJADOR PRUEBA")
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.list", return_value=[{
        "entry_date": timezone.localdate(), "entry_time": time(8, 0),
        "exit_date": None, "exit_time": None,
    }])
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.meal_eligibility_from_shifts", return_value={"LUNCH": True, "DINNER": False})
    def test_scan_registers_consumption_for_logged_concessionaire(self, _eligibility, _shifts, _worker):
        payload = {"code": "12345678", "meal_type": "LUNCH"}
        response = self.client.post(reverse("alimentacion_scan"), payload)
        self.assertEqual(response.status_code, 200)
        consumption = MealConsumption.objects.get()
        self.assertEqual(consumption.concessionaire, self.vendor)
        repeated = self.client.post(reverse("alimentacion_scan"), payload)
        self.assertEqual(repeated.status_code, 409)

    @patch("apps.ALIMENTACION.views._active_worker_name", return_value="TRABAJADOR PRUEBA")
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.list", return_value=[])
    def test_rejects_worker_without_attendance_today(self, _shifts, _worker):
        response = self.client.post(reverse("alimentacion_scan"), {
            "code": "12345678", "meal_type": "LUNCH",
        })
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "sin marcación", status_code=409)
        self.assertEqual(MealConsumption.objects.count(), 0)

    @patch("apps.ALIMENTACION.views._active_worker_name", return_value="TRABAJADOR PRUEBA")
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.list", return_value=[{
        "entry_date": timezone.localdate(), "entry_time": time(8, 0),
        "exit_date": None, "exit_time": None,
    }])
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.meal_eligibility_from_shifts", return_value={"LUNCH": True, "DINNER": False})
    def test_rejects_worker_without_meal_assignment(self, _eligibility, _shifts, _worker):
        self.voucher.delete()
        response = self.client.post(reverse("alimentacion_scan"), {
            "code": "12345678", "meal_type": "LUNCH",
        })
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "no autorizado", status_code=409)
        self.assertEqual(MealConsumption.objects.count(), 0)

    def test_rejects_barcode_without_eight_digit_dni(self):
        response = self.client.post(reverse("alimentacion_scan"), {
            "code": "1234", "meal_type": "LUNCH",
        })
        self.assertEqual(response.status_code, 400)

    @patch("apps.ALIMENTACION.views._active_worker_name", return_value="TRABAJADOR PRUEBA")
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.list", return_value=[{
        "entry_date": timezone.localdate(), "entry_time": time(8, 0),
        "exit_date": None, "exit_time": None,
    }])
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.meal_eligibility_from_shifts", return_value={"LUNCH": False, "DINNER": False})
    def test_accepts_late_lunch_when_it_was_manually_authorized(self, _eligibility, _shifts, _worker):
        response = self.client.post(reverse("alimentacion_scan"), {
            "code": "12345678", "meal_type": "LUNCH",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MealConsumption.objects.count(), 1)

    @patch("apps.ALIMENTACION.views._active_worker_name", return_value="TRABAJADOR PRUEBA")
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.list", return_value=[{
        "entry_date": timezone.localdate(), "entry_time": time(8, 0),
        "exit_date": None, "exit_time": None,
    }])
    @patch("apps.ALIMENTACION.views.WorkerAttendanceService.meal_eligibility_from_shifts", return_value={"LUNCH": True, "DINNER": True, "SNACK": True})
    def test_scan_registers_snack_as_an_independent_service(self, _eligibility, _shifts, _worker):
        MealVoucher.objects.create(
            worker_document="12345678", worker_name="TRABAJADOR PRUEBA",
            meal_type="SNACK", service_date=timezone.localdate(), generated_by=self.admin,
        )
        response = self.client.post(reverse("alimentacion_scan"), {
            "code": "12345678", "meal_type": "SNACK",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["meal"], "Lonche")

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
