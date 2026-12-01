from unittest.mock import patch
import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.boletas.models import MealVoucher


class MealQrGenerationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="JALCANTARA",
            email="admin@example.test",
            password="test-password",
            first_name="JAVIER",
            last_name="ADMIN",
        )
        self.client.force_login(self.user)

    @patch("apps.MARCADORES.views.WorkerAttendanceService.meal_eligibility", return_value={"LUNCH": True, "DINNER": False})
    @patch("apps.MARCADORES.views._run_portalaei_query", return_value=("ANA", "PRUEBA"))
    def test_generates_lunch_qr_for_worker(self, unused_query, unused_eligibility):
        response = self.client.post(reverse("generar_qr_alimentacion"), {
            "document": "12345678",
            "meal_type": "LUNCH",
            "service_date": "2026-12-01",
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(MealVoucher.objects.filter(
            worker_document="12345678", meal_type="LUNCH", service_date="2026-12-01"
        ).exists())

    def test_rejects_invalid_meal_type(self):
        response = self.client.post(reverse("generar_qr_alimentacion"), {
            "document": "12345678",
            "meal_type": "BREAKFAST",
            "service_date": "2026-12-01",
        })
        self.assertEqual(response.status_code, 400)

    @patch("apps.MARCADORES.views.WorkerAttendanceService.meal_eligibility", return_value={"LUNCH": True, "DINNER": False})
    @patch("apps.MARCADORES.views._run_portalaei_query", return_value=("ANA", "PRUEBA"))
    def test_blocks_qr_after_first_generation(self, unused_query, unused_eligibility):
        payload = {"document": "12345678", "meal_type": "LUNCH", "service_date": "2026-12-01"}
        self.assertEqual(self.client.post(reverse("generar_qr_alimentacion"), payload).status_code, 200)
        self.assertEqual(self.client.post(reverse("generar_qr_alimentacion"), payload).status_code, 409)
        self.assertEqual(MealVoucher.objects.count(), 1)

    @patch("apps.MARCADORES.views.WorkerAttendanceService.meal_eligibility", return_value={"LUNCH": True, "DINNER": False})
    @patch("apps.MARCADORES.views._run_portalaei_query", return_value=("ANA", "PRUEBA"))
    def test_generates_bulk_lunch_qr(self, unused_query, unused_eligibility):
        response = self.client.post(
            reverse("generar_qr_alimentacion_masivo"),
            data=json.dumps({
                "meal_type": "LUNCH",
                "items": [
                    {"document": "12345678", "service_date": "2026-12-01"},
                    {"document": "87654321", "service_date": "2026-12-01"},
                ],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["created"], 2)
        self.assertEqual(MealVoucher.objects.count(), 2)
