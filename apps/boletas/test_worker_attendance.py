from datetime import date, datetime, time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .worker_attendance import WorkerAttendanceService


class WorkerAttendanceServiceTests(SimpleTestCase):
    @override_settings(LOCAL_DEVELOPMENT=True)
    def test_demo_has_december_regular_and_overnight_shifts(self):
        service = WorkerAttendanceService()

        shifts = service.list("99999999", date(2026, 12, 1), date(2026, 12, 31))

        self.assertEqual(len(shifts), 2)
        self.assertEqual(shifts[0]["entry_date"], date(2026, 12, 2))
        self.assertEqual(shifts[0]["exit_date"], date(2026, 12, 3))
        self.assertTrue(shifts[0]["overnight"])
        self.assertEqual(
            service.meal_eligibility(
                "99999999", date(2026, 12, 1), datetime(2026, 12, 1, 18)
            ),
            {"LUNCH": True, "DINNER": True, "SNACK": True},
        )
        self.assertEqual(
            service.meal_eligibility(
                "99999999", date(2026, 12, 2), datetime(2026, 12, 2, 18)
            ),
            {"LUNCH": False, "DINNER": True, "SNACK": True},
        )

    def test_builds_normal_and_overnight_shifts(self):
        rows = [
            (1, time(8), time(17, 30), date(2026, 11, 24), "PLANTA"),
            (2, time(21), time(1), date(2026, 11, 25), "PLANTA"),
        ]
        service = WorkerAttendanceService(query_runner=lambda *args: rows)

        shifts = service.list("12345678", date(2026, 11, 1), date(2026, 11, 30))

        self.assertEqual(len(shifts), 2)
        night = next(item for item in shifts if item["id"] == 2)
        self.assertTrue(night["overnight"])
        self.assertEqual(night["exit_date"], date(2026, 11, 26))
        self.assertEqual(night["duration"], "4 h 00 min")

    def test_includes_exit_from_previous_month_and_summarizes_pending(self):
        rows = [
            (1, time(21), time(1), date(2026, 10, 31), "PLANTA"),
            (2, time(8), None, date(2026, 11, 2), "PLANTA"),
        ]
        service = WorkerAttendanceService(query_runner=lambda *args: rows)

        shifts = service.list("12345678", date(2026, 11, 1), date(2026, 11, 30))

        self.assertEqual(len(shifts), 2)
        self.assertEqual(service.summary(shifts), {"total": 2, "complete": 1, "pending": 1, "overnight": 1})

    def test_dinner_is_available_from_1530(self):
        before_limit = [(1, time(8), time(15, 29), date(2026, 12, 12), "PLANTA")]
        open_shift = [(2, time(8), None, date(2026, 12, 12), "PLANTA")]

        self.assertFalse(
            WorkerAttendanceService(query_runner=lambda *args: before_limit)
            .meal_eligibility(
                "12345678", date(2026, 12, 12), datetime(2026, 12, 12, 17)
            )["DINNER"]
        )
        self.assertFalse(
            WorkerAttendanceService(query_runner=lambda *args: open_shift)
            .meal_eligibility(
                "12345678", date(2026, 12, 12), datetime(2026, 12, 12, 15, 29)
            )["DINNER"]
        )
        self.assertTrue(
            WorkerAttendanceService(query_runner=lambda *args: open_shift)
            .meal_eligibility(
                "12345678", date(2026, 12, 12), datetime(2026, 12, 12, 15, 30)
            )["DINNER"]
        )

    def test_lunch_after_1100_requires_manual_authorization(self):
        service = WorkerAttendanceService(query_runner=lambda *args: [
            (1, time(11, 1), None, date(2026, 12, 12), "PLANTA")
        ])

        eligibility = service.meal_eligibility(
            "12345678", date(2026, 12, 12), datetime(2026, 12, 12, 12)
        )

        self.assertFalse(eligibility["LUNCH"])
        self.assertFalse(eligibility["SNACK"])


class WorkerAttendanceViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="12345678", email="ana@example.test", password="test-password",
            first_name="ANA", last_name="PRUEBA",
        )
        self.client.force_login(self.user)

    @patch("apps.boletas.worker_portal.WorkerAttendanceService.list")
    @patch("apps.boletas.worker_portal.identity_complete", return_value=True)
    @patch("apps.boletas.worker_portal.WorkerIdentityService.get_active_worker")
    def test_renders_worker_attendance(self, active_worker, unused_complete, list_shifts):
        active_worker.return_value = {"document": "12345678", "cessation_date": None}
        list_shifts.return_value = [{
            "id": 1, "entry_date": date(2026, 11, 24), "entry_time": time(21),
            "exit_date": date(2026, 11, 25), "exit_time": time(1), "overnight": True,
            "complete": True, "duration": "4 h 00 min", "site": "PLANTA",
        }]

        response = self.client.get(reverse("boletas:worker_attendance"), {"month": "2026-11"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mis marcaciones")
        self.assertContains(response, "día siguiente")
