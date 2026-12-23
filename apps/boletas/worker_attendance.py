from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.utils import timezone


DINNER_ELIGIBILITY_TIME = time(15, 30)
LUNCH_ELIGIBILITY_TIME = time(11, 0)


class WorkerAttendanceService:
    """Consulta las jornadas del trabajador directamente desde Marcadores."""

    def __init__(self, query_runner=None):
        self.query_runner = query_runner or self._query

    def list(self, document, start_date, end_date):
        document = str(document or "").strip()
        if not document:
            return []
        rows = self._demo_rows() if self._is_local_demo(document) else self.query_runner(document, start_date, end_date)
        shifts = []
        for row in rows:
            attendance_id, entry_time, exit_time, log_date, site_name = row
            work_date = self._date(log_date)
            if work_date is None:
                continue
            entry_date = work_date if entry_time else None
            exit_date = work_date if exit_time else None
            overnight = bool(entry_time and exit_time and exit_time < entry_time)
            if overnight:
                exit_date = work_date + timedelta(days=1)

            visible = any(
                value is not None and start_date <= value <= end_date
                for value in (entry_date, exit_date)
            )
            if not visible:
                continue

            duration = None
            if entry_time and exit_time:
                entry_at = datetime.combine(entry_date, entry_time)
                exit_at = datetime.combine(exit_date, exit_time)
                minutes = max(0, int((exit_at - entry_at).total_seconds() // 60))
                duration = "{} h {:02d} min".format(minutes // 60, minutes % 60)

            shifts.append({
                "id": attendance_id,
                "entry_date": entry_date,
                "entry_time": entry_time,
                "exit_date": exit_date,
                "exit_time": exit_time,
                "overnight": overnight,
                "complete": bool(entry_time and exit_time),
                "duration": duration,
                "site": str(site_name or "AGROSERVICE").strip(),
            })

        shifts.sort(key=self._sort_key, reverse=True)
        return shifts

    @staticmethod
    def _is_local_demo(document):
        try:
            return bool(settings.WORKER_PORTAL_DEMO_ENABLED and document == "99999999")
        except ImproperlyConfigured:
            return False

    @staticmethod
    def _demo_rows():
        return [
            ("DEMO-20261201", time(7, 56), time(17, 18), date(2026, 12, 1), "PLANTA AGROSERVICE"),
            ("DEMO-20261202", time(21, 2), time(2, 8), date(2026, 12, 2), "PLANTA AGROSERVICE"),
        ]

    @staticmethod
    def summary(shifts):
        return {
            "total": len(shifts),
            "complete": sum(item["complete"] for item in shifts),
            "pending": sum(not item["complete"] for item in shifts),
            "overnight": sum(item["overnight"] for item in shifts),
        }

    def meal_eligibility(self, document, service_date, current_at=None):
        shifts = self.list(document, service_date, service_date + timedelta(days=1))
        return self.meal_eligibility_from_shifts(shifts, service_date, current_at=current_at)

    @staticmethod
    def meal_eligibility_from_shifts(shifts, service_date, current_at=None):
        """Calcula alimentación usando jornadas ya consultadas, sin repetir SQL."""
        workday_shifts = [item for item in shifts if item["entry_date"] == service_date]
        now = current_at or timezone.localtime()
        # lunch = any(
        #     item["entry_time"] is not None and item["entry_time"] <= LUNCH_ELIGIBILITY_TIME
        #     for item in workday_shifts
        # )
        lunch = bool(
            service_date == now.date()
            and now.time() >= LUNCH_ELIGIBILITY_TIME
            and any(
                item["entry_time"] is not None and item["entry_time"] <= LUNCH_ELIGIBILITY_TIME
                for item in workday_shifts
            )
        )
        dinner_limit = datetime.combine(service_date, DINNER_ELIGIBILITY_TIME)
        dinner = bool(
            service_date == now.date()
            and now.time() >= DINNER_ELIGIBILITY_TIME
            and any(
                item["entry_time"] is not None
                and (
                    item["exit_date"] is None
                    or item["exit_time"] is None
                    or datetime.combine(item["exit_date"], item["exit_time"]) >= dinner_limit
                )
                for item in workday_shifts
            )
        )
        return {"LUNCH": lunch, "DINNER": dinner, "SNACK": dinner}

    @staticmethod
    def _date(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return None

    @staticmethod
    def _sort_key(item):
        event_date = item["entry_date"] or item["exit_date"] or date.min
        event_time = item["entry_time"] or item["exit_time"] or time.min
        return datetime.combine(event_date, event_time)

    @staticmethod
    def _query(document, start_date, end_date):
        sql = """
            SELECT a.ID_ASISTENCIA,
                   a.HORA_INGRESO,
                   a.HORA_SALIDA,
                   a.LOG_FECHA,
                   s.NOMBRE_SEDE
            FROM ASISTENCIA a WITH (NOLOCK)
            INNER JOIN PERSONAL p WITH (NOLOCK)
                ON p.ID_PERSONAL = a.ID_PERSONAL
            LEFT JOIN SEDES_MARCACIONES s WITH (NOLOCK)
                ON s.ID_SEDE = a.ID_SEDE
            WHERE LTRIM(RTRIM(p.CODIGO_PERSONAL)) = %s
              AND CAST(a.LOG_FECHA AS DATE) BETWEEN DATEADD(DAY, -1, %s) AND %s
            ORDER BY a.LOG_FECHA DESC, a.HORA_INGRESO DESC
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [document, start_date, end_date])
            return cursor.fetchall()
