from django.shortcuts import render
from django.views.generic import TemplateView
from django.utils.decorators import method_decorator
from django.views import View
from django.http import JsonResponse
from apps.connection.connect_portalaei import connection_portalaei
from django.views.decorators.csrf import csrf_exempt
from django.db import DatabaseError
from django.db.models import Count
from django.utils import timezone
from datetime import timedelta

from apps.boletas.models import MealConsumption, WorkerIdentityProfile


class HomeView(TemplateView):
    template_name = 'home/home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        can_food = bool(
            getattr(user, 'admin', False)
            or user.has_perm('boletas.gestionar_alimentacion')
        )
        can_boletas = bool(
            getattr(user, 'admin', False)
            or user.has_perm('boletas.visualizar_boletas')
            or user.has_perm('boletas.administrar_boletas')
        )
        can_reports = bool(
            getattr(user, 'admin', False)
            or user.has_perm('RRHH.ver_reportes_rrhh')
            or user.has_perm('rrhh.ver_reportes_rrhh')
        )
        daily_activity = []
        recent_consumptions = []
        today_meals = 0
        identity_count = 0
        try:
            if can_food:
                start_date = today - timedelta(days=6)
                totals = {
                    item['voucher__service_date']: item['total']
                    for item in MealConsumption.objects.filter(
                        voucher__service_date__range=(start_date, today),
                    ).values('voucher__service_date').annotate(total=Count('pk'))
                }
                maximum = max(totals.values()) if totals else 1
                for offset in range(7):
                    current = start_date + timedelta(days=offset)
                    total = totals.get(current, 0)
                    daily_activity.append({
                        'label': current.strftime('%d/%m'),
                        'total': total,
                        'height': max(8, int((total / maximum) * 100)) if total else 5,
                    })
                today_meals = totals.get(today, 0)
                recent_consumptions = list(MealConsumption.objects.select_related(
                    'voucher', 'concessionaire', 'scanned_by'
                ).order_by('-scanned_at')[:4])
            if can_boletas:
                identity_count = WorkerIdentityProfile.objects.filter(
                    consent_accepted=True,
                ).count()
        except DatabaseError:
            daily_activity = []
            recent_consumptions = []

        context.update({
            'today': today,
            'can_food_dashboard': can_food,
            'can_boletas_dashboard': can_boletas,
            'can_reports_dashboard': can_reports,
            'today_meals': today_meals,
            'identity_count': identity_count,
            'reports_count': 2 if can_reports else 0,
            'daily_activity': daily_activity,
            'recent_consumptions': recent_consumptions,
        })
        return context

class Error403(TemplateView):
    template_name = 'home/error-403.html'


@method_decorator(csrf_exempt, name='dispatch')
class UsuariosPortalView(View):
    def get(self, request, *args, **kwargs):
        try:
            cursor = connection_portalaei.cursor()
            
            # Ejecutar la consulta para obtener los usuarios
            cursor.execute("""
                SELECT [id]
                      ,[password]
                      ,[last_login]
                      ,[username]
                      ,[first_name]
                      ,[last_name]
                      ,[email]
                      ,[admin]
                      ,[active]
                      ,[is_superuser]
                FROM [PORTAL_AEI].[dbo].[user_user]
            """)
            
            # Obtener los nombres de las columnas
            columns = [col[0] for col in cursor.description]
            
            # Convertir los resultados a una lista de diccionarios
            usuarios = []
            for row in cursor.fetchall():
                usuario = dict(zip(columns, row))
                # Convertir fechas a formato string para JSON si es necesario
                if 'last_login' in usuario and usuario['last_login']:
                    usuario['last_login'] = usuario['last_login'].strftime('%Y-%m-%d %H:%M:%S')
                usuarios.append(usuario)

            return JsonResponse({
                'status': 'success',
                'data': usuarios
            })

        except Exception as e:
            return JsonResponse({
                'status': 'error',
                'message': str(e)
            }, status=500)

        finally:
            if cursor:
                cursor.close()



