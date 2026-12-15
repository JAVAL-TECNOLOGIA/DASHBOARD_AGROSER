from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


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

    def test_bulk_qr_generation_is_gone(self):
        response = self.client.post(
            reverse("generar_qr_alimentacion_masivo"),
            data={"meal_type": "LUNCH"},
        )
        self.assertEqual(response.status_code, 410)
        self.assertIn("fotocheck", response.json()["message"].lower())
