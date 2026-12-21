from unittest.mock import patch
from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.boletas.models import MealConsumption, MealVoucher


class RetiredMealQrEndpointsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="JALCANTARA",
            email="admin@example.test",
            password="test-password",
            first_name="JAVIER",
            last_name="ADMIN",
        )
        self.client.force_login(self.user)

    def test_individual_qr_generation_is_gone(self):
        response = self.client.post(reverse("generar_qr_alimentacion"), {
            "document": "12345678",
            "meal_type": "LUNCH",
            "service_date": "2026-12-15",
        })
        self.assertEqual(response.status_code, 410)
        self.assertIn("fotocheck", response.json()["message"].lower())


class MealAssignmentTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="JALCANTARA",
            email="admin@example.test",
            password="test-password",
            first_name="JAVIER",
            last_name="ADMIN",
        )
        self.client.force_login(self.user)

    @patch("apps.MARCADORES.views._run_portalaei_query", return_value=("ANA", "PRUEBA"))
    @patch("apps.MARCADORES.views.WorkerAttendanceService.meal_eligibility", return_value={"LUNCH": True, "DINNER": True})
    def test_assigns_and_removes_lunch(self, _eligibility, _worker):
        payload = {
            "document": "12345678",
            "meal_type": "LUNCH",
            "service_date": timezone.localdate().isoformat(),
            "selected": True,
        }
        response = self.client.post(
            reverse("actualizar_asignacion_alimentacion"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        voucher = MealVoucher.objects.get(worker_document="12345678")
        self.assertTrue(voucher.active)

        payload["selected"] = False
        response = self.client.post(
            reverse("actualizar_asignacion_alimentacion"),
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        voucher.refresh_from_db()
        self.assertFalse(voucher.active)

    def test_bulk_qr_generation_is_gone(self):
        response = self.client.post(
            reverse("generar_qr_alimentacion_masivo"),
            data={"meal_type": "LUNCH"},
        )
        self.assertEqual(response.status_code, 410)
        self.assertIn("fotocheck", response.json()["message"].lower())

    @patch("apps.MARCADORES.views._run_portalaei_query")
    def test_attendance_cards_count_real_missing_consumptions(self, run_query):
        today = timezone.localdate()
        run_query.return_value = [(
            1, 10, 1, time(8, 0), None,
            datetime.combine(today, time(8, 0)), 1,
            "12345678", "ANA", "PRUEBA", 1,
            "AGROSERVICE ICA SUR S.A.C.", "PLANTA AGROSERVICE",
        )]
        voucher = MealVoucher.objects.create(
            worker_document="12345678",
            worker_name="ANA PRUEBA",
            meal_type="LUNCH",
            service_date=today,
            generated_by=self.user,
        )
        MealConsumption.objects.create(voucher=voucher, scanned_by=self.user)
        MealVoucher.objects.create(
            worker_document="12345678",
            worker_name="ANA PRUEBA",
            meal_type="DINNER",
            service_date=today,
            generated_by=self.user,
        )
        MealVoucher.objects.create(
            worker_document="12345678",
            worker_name="ANA PRUEBA",
            meal_type="SNACK",
            service_date=today,
            generated_by=self.user,
        )

        response = self.client.get(reverse("obtener_asistencias"), {
            "fecha_inicio": today.isoformat(),
            "fecha_fin": today.isoformat(),
            "sede": "1",
        })
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["data"][0]["ALMUERZO_CONSUMIDO"])
        self.assertFalse(payload["data"][0]["CENA_CONSUMIDA"])
        self.assertEqual(payload["meal_summary"]["lunch_requested"], 1)
        self.assertEqual(payload["meal_summary"]["dinner_requested"], 1)
        self.assertEqual(payload["meal_summary"]["snack_requested"], 1)
        self.assertEqual(payload["meal_summary"]["lunch_not_consumed"], 0)
        self.assertEqual(payload["meal_summary"]["dinner_not_consumed"], 1)
        self.assertEqual(payload["meal_summary"]["snack_not_consumed"], 1)

    @patch("apps.MARCADORES.views._run_portalaei_query", side_effect=[
        (datetime.strptime("11:15:00", "%H:%M:%S").time(), 1),
        ("ANA", "PRUEBA"),
    ])
    @patch("apps.MARCADORES.views.WorkerAttendanceService.meal_eligibility", return_value={"LUNCH": False, "DINNER": False})
    def test_authorizes_late_lunch_for_allowed_user(self, _eligibility, _queries):
        response = self.client.post(
            reverse("actualizar_asignacion_alimentacion"),
            data={
                "document": "12345678",
                "meal_type": "LUNCH",
                "service_date": timezone.localdate().isoformat(),
                "selected": True,
                "late_lunch_authorization": True,
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["late_lunch_authorized"])
        self.assertEqual(response.json()["authorized_by"], "JALCANTARA")
        voucher = MealVoucher.objects.get(worker_document="12345678")
        self.assertEqual(voucher.generated_by, self.user)

    @patch("apps.MARCADORES.views._eligible_meal_workers", return_value={
        "12345678": "ANA PRUEBA",
        "87654321": "LUIS PRUEBA",
    })
    def test_assigns_lunch_in_bulk(self, _eligible):
        response = self.client.post(
            reverse("actualizar_asignacion_alimentacion_masiva"),
            data={
                "documents": ["12345678", "87654321"],
                "meal_type": "LUNCH",
                "service_date": timezone.localdate().isoformat(),
                "selected": True,
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updated"], 2)
        self.assertEqual(MealVoucher.objects.filter(active=True).count(), 2)

    @patch("apps.MARCADORES.views._eligible_meal_workers", return_value={
        "12345678": "ANA PRUEBA",
    })
    def test_assigns_snack_independently_from_dinner(self, _eligible):
        response = self.client.post(
            reverse("actualizar_asignacion_alimentacion_masiva"),
            data={
                "documents": ["12345678"],
                "meal_type": "SNACK",
                "service_date": timezone.localdate().isoformat(),
                "selected": True,
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(MealVoucher.objects.filter(
            worker_document="12345678", meal_type="SNACK", active=True
        ).exists())
