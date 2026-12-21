# views.py
import json
import threading
import pyodbc
from datetime import datetime, date, timedelta
from django.db import transaction
from django.core.cache import cache
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import TemplateView
from django.http import HttpResponse
from django.views.decorators.http import require_POST

import apps.connection.connect_portalaei as portalaei_db
from apps.connection.connect_donluis import connection_string as nisira_connection_string
from apps.connection.local_connection import open_connection
from apps.utils.permissions import es_admin
from django.http import JsonResponse
import traceback 

from .nisira_sync import synchronize_marks
from apps.boletas.models import MealConsumption, MealVoucher
from apps.boletas.worker_attendance import WorkerAttendanceService
from apps.boletas.worker_attendance import DINNER_ELIGIBILITY_TIME


connection_portalaei = getattr(portalaei_db, 'connection_portalaei', None)
_portalaei_reconnect_lock = threading.Lock()


MARKER_ENTRY_EDITORS = {'JALCANTARA', 'YGARCIA', 'LNEYRA'}
MARKER_HISTORY_ADMINS = {'JALCANTARA', 'YGARCIA'}
MARKER_MEAL_MANAGERS = {'JALCANTARA', 'YGARCIA', 'LNEYRA', 'ASISTENTERH'}
MARKER_ERP_SYNC_USERS = {'JALCANTARA', 'YGARCIA', 'LNEYRA', 'ASISTENTERH'}
MARKER_RESTRICTED_GENERAL_PAYROLL_USERS = {'ASISTENTERH'}
MARKER_GENERAL_PAYROLL_CODE = 'ERG'
MARKER_GENERAL_PAYROLL_CACHE_KEY = 'marcadores:planilla:erg:codigos:v1'
MARKER_ALLOWED_COMPANY = 'AGROSERVICE ICA SUR S.A.C.'
TRANSPORT_SITE_ID = 2
TRANSPORT_SITE_NAME = 'CONTROL DE TRANSPORTE'
TRANSPORT_SITE_COMPANY_ID = 1
MAX_OVERNIGHT_SHIFT_HOURS = 16
OVERNIGHT_EXIT_CUTOFF = datetime.strptime('06:00:00', '%H:%M:%S').time()
LUNCH_STANDARD_CUTOFF = datetime.strptime('11:00:00', '%H:%M:%S').time()


def _marker_username(user):
    return str(getattr(user, 'username', '') or '').strip().upper()


def _can_edit_marker_entry(user):
    """Usuarios autorizados para corregir exclusivamente la hora de ingreso."""
    return bool(
        getattr(user, 'is_authenticated', False)
        and _marker_username(user) in MARKER_ENTRY_EDITORS
    )


def _can_view_marker_history(user):
    """La auditoría queda restringida a los dos administradores designados."""
    return bool(
        getattr(user, 'is_authenticated', False)
        and _marker_username(user) in MARKER_HISTORY_ADMINS
    )


def _can_sync_marker_erp(user):
    return bool(
        getattr(user, 'is_authenticated', False)
        and _marker_username(user) in MARKER_ERP_SYNC_USERS
    )


def _can_manage_marker_meals(user):
    return bool(
        getattr(user, 'is_authenticated', False)
        and (es_admin(user) or _marker_username(user) in MARKER_MEAL_MANAGERS)
    )


def _eligible_meal_workers(documents, service_date, meal_type):
    """Resuelve en una sola consulta los trabajadores elegibles del lote."""
    documents = tuple(dict.fromkeys(
        str(value or '').strip() for value in documents if str(value or '').strip()
    ))[:500]
    if not documents:
        return {}
    current_time = timezone.localtime().time()
    if meal_type in {'DINNER', 'SNACK'} and current_time < DINNER_ELIGIBILITY_TIME:
        return {}
    placeholders = ','.join('?' for _ in documents)
    query = f"""
        SELECT LTRIM(RTRIM(p.CODIGO_PERSONAL)), p.NOMBRES, p.APELLIDOS,
               a.HORA_INGRESO, a.HORA_SALIDA, a.ID_SEDE
        FROM ASISTENCIA a
        INNER JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL
        WHERE CAST(a.LOG_FECHA AS DATE) = ?
          AND p.ESTADO = 1
          AND LTRIM(RTRIM(p.CODIGO_PERSONAL)) IN ({placeholders})
    """
    rows = _run_portalaei_query(
        lambda cursor: (
            cursor.execute(query, [service_date] + list(documents)),
            cursor.fetchall(),
        )[1]
    )
    eligible = {}
    for document, names, surnames, entry_time, exit_time, site_id in rows:
        if int(site_id or 0) == TRANSPORT_SITE_ID or not entry_time:
            continue
        applies = (
            entry_time <= LUNCH_STANDARD_CUTOFF
            if meal_type == 'LUNCH'
            else (
                not exit_time
                or exit_time >= DINNER_ELIGIBILITY_TIME
                or exit_time < entry_time
            )
        )
        if applies:
            eligible[str(document).strip()] = '{} {}'.format(
                names or '', surnames or ''
            ).strip()
    return eligible


def _must_hide_general_payroll(user):
    """Indica si el usuario no puede consultar Empleados Régimen General."""
    return bool(
        getattr(user, 'is_authenticated', False)
        and _marker_username(user) in MARKER_RESTRICTED_GENERAL_PAYROLL_USERS
    )


def _general_payroll_worker_codes():
    """DNI/códigos de trabajadores cuya planilla vigente en NISIRA es ERG."""
    cached_codes = cache.get(MARKER_GENERAL_PAYROLL_CACHE_KEY)
    if cached_codes is not None:
        return tuple(cached_codes)

    connection = None
    cursor = None
    try:
        connection = open_connection(nisira_connection_string)
        cursor = connection.cursor()
        cursor.execute("""
            SELECT DISTINCT codigo
            FROM (
                SELECT LTRIM(RTRIM(p.IDCODIGOGENERAL)) AS codigo
                FROM PERSONAL p WITH (NOLOCK)
                WHERE RTRIM(p.IDPLANILLA) = ?
                UNION
                SELECT LTRIM(RTRIM(pg.NRODOCUMENTO)) AS codigo
                FROM PERSONAL p WITH (NOLOCK)
                INNER JOIN PERSONAL_GENERAL pg WITH (NOLOCK)
                    ON pg.IDCODIGOGENERAL = p.IDCODIGOGENERAL
                WHERE RTRIM(p.IDPLANILLA) = ?
            ) codigos
            WHERE NULLIF(codigo, '') IS NOT NULL
        """, [MARKER_GENERAL_PAYROLL_CODE, MARKER_GENERAL_PAYROLL_CODE])
        codes = tuple(sorted({str(row[0]).strip() for row in cursor.fetchall() if row[0]}))
        if not codes:
            raise RuntimeError(
                'NISIRA no devolvió trabajadores de la planilla Empleados Régimen General.'
            )
        cache.set(MARKER_GENERAL_PAYROLL_CACHE_KEY, codes, 300)
        return codes
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def _marker_payroll_exclusion(user, column='p.CODIGO_PERSONAL'):
    """Devuelve cláusula SQL y parámetros para ocultar ERG desde el servidor."""
    if not _must_hide_general_payroll(user):
        return '', []
    codes = _general_payroll_worker_codes()
    placeholders = ','.join('?' for _ in codes)
    return (
        f" AND ISNULL(LTRIM(RTRIM({column})), '') NOT IN ({placeholders})",
        list(codes),
    )


def _is_overnight_exit(entry_date, entry_time, current_moment,
                       max_hours=MAX_OVERNIGHT_SHIFT_HOURS):
    """Indica si una marca del día siguiente cierra un turno aún abierto."""
    if not entry_date or not entry_time or not current_moment:
        return False
    if isinstance(entry_date, datetime):
        entry_date = entry_date.date()
    entry_moment = datetime.combine(entry_date, entry_time)
    elapsed = current_moment - entry_moment
    return (
        entry_date == current_moment.date() - timedelta(days=1)
        and current_moment.time() <= OVERNIGHT_EXIT_CUTOFF
        and timedelta(minutes=5) < elapsed <= timedelta(hours=max_hours)
    )


def _parse_attendance_time(value, field_name, required=False):
    value = str(value or '').strip()
    if not value:
        if required:
            raise ValueError(f'{field_name} es obligatorio.')
        return None
    for pattern in ('%H:%M:%S', '%H:%M'):
        try:
            return datetime.strptime(value, pattern).time()
        except ValueError:
            continue
    raise ValueError(f'{field_name} debe tener el formato HH:MM.')


def _lookup_nisira_person(document_number):
    """Busca la identidad vigente en NISIRA por DNI o código general."""
    document_number = str(document_number or '').strip()
    if not document_number:
        return None

    connection = None
    cursor = None
    try:
        connection = open_connection(nisira_connection_string)
        cursor = connection.cursor()
        cursor.execute("""
            SELECT TOP 1
                   LTRIM(RTRIM(ISNULL(NOMBRES, ''))),
                   LTRIM(RTRIM(CONCAT(ISNULL(A_PATERNO, ''), ' ', ISNULL(A_MATERNO, ''))))
            FROM PERSONAL_GENERAL
            WHERE LTRIM(RTRIM(NRODOCUMENTO)) = ?
               OR LTRIM(RTRIM(IDCODIGOGENERAL)) = ?
            ORDER BY CASE WHEN ESTADO = 1 THEN 0 ELSE 1 END
        """, [document_number, document_number])
        row = cursor.fetchone()
        if not row:
            return None
        names = str(row[0] or '').strip()
        surnames = ' '.join(str(row[1] or '').split())
        if not names and not surnames:
            return None
        return {'nombres': names or 'SIN NOMBRE', 'apellidos': surnames or 'SIN APELLIDO'}
    except Exception:
        # La marcación no debe bloquearse si NISIRA está temporalmente fuera de línea.
        traceback.print_exc()
        return None
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def _ensure_attendance_audit_table(cursor):
    cursor.execute("""
        IF OBJECT_ID('dbo.ASISTENCIA_MODIFICACION_LOG', 'U') IS NULL
        BEGIN
            CREATE TABLE dbo.ASISTENCIA_MODIFICACION_LOG (
                ID_LOG BIGINT IDENTITY(1,1) PRIMARY KEY,
                ID_ASISTENCIA INT NOT NULL,
                HORA_INGRESO_ANTERIOR TIME(0) NULL,
                HORA_SALIDA_ANTERIOR TIME(0) NULL,
                HORA_INGRESO_NUEVA TIME(0) NULL,
                HORA_SALIDA_NUEVA TIME(0) NULL,
                MOTIVO NVARCHAR(500) NOT NULL,
                USUARIO NVARCHAR(150) NOT NULL,
                IP_ORIGEN NVARCHAR(64) NULL,
                FECHA_MODIFICACION DATETIME2(0) NOT NULL
                    CONSTRAINT DF_ASISTENCIA_MOD_LOG_FECHA DEFAULT SYSDATETIME()
            );
            CREATE INDEX IX_ASISTENCIA_MOD_LOG_ASISTENCIA
                ON dbo.ASISTENCIA_MODIFICACION_LOG (ID_ASISTENCIA, FECHA_MODIFICACION DESC);
        END
    """)


def _close_portalaei_connection(connection):
    if connection is None:
        return

    try:
        connection.close()
    except Exception:
        pass


def _connection_is_alive(connection):
    if connection is None:
        return False

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute('SELECT 1')
        cursor.fetchone()
        return True
    except pyodbc.Error:
        return False
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


def _reconnect_portalaei(stale_connection=None):
    """Recrea la conexión compartida a PORTAL_AEI de forma segura."""
    global connection_portalaei

    with _portalaei_reconnect_lock:
        # Otro request pudo haber recuperado la conexión mientras esperaba el lock.
        if stale_connection is None and _connection_is_alive(connection_portalaei):
            return connection_portalaei

        if (
            stale_connection is not None
            and connection_portalaei is not stale_connection
            and _connection_is_alive(connection_portalaei)
        ):
            return connection_portalaei

        previous_connection = connection_portalaei
        _close_portalaei_connection(previous_connection)
        connection_portalaei = None
        portalaei_db.connection_portalaei = None

        new_connection = pyodbc.connect(
            portalaei_db.build_pyodbc_connection_string(
                portalaei_db.host,
                portalaei_db.name,
                portalaei_db.user,
                portalaei_db.password,
                mars=True
            )
        )

        # Mantener actualizada la referencia del módulo de conexión para los
        # consumidores que accedan a ella después de la reconexión.
        connection_portalaei = new_connection
        portalaei_db.connection_portalaei = connection_portalaei
        return connection_portalaei


def _get_portalaei_cursor(ensure_alive=True):
    """Obtiene un cursor y recupera la conexión si dejó de responder."""
    connection = connection_portalaei

    if connection is None:
        connection = _reconnect_portalaei()
    elif ensure_alive and not _connection_is_alive(connection):
        connection = _reconnect_portalaei(stale_connection=connection)

    return connection.cursor()


def _run_portalaei_query(operation):
    """Ejecuta una consulta aislada y reintenta si SQL Server corta el enlace.

    Las conexiones pyodbc no son seguras para compartirlas entre solicitudes del
    servidor de desarrollo. Una conexión propia evita los errores 08S01/08S02 y
    ``Unable to open a logical session`` cuando dos peticiones coinciden.
    """
    last_error = None
    for attempt in range(2):
        query_connection = None
        cursor = None
        try:
            query_connection = pyodbc.connect(
                portalaei_db.build_pyodbc_connection_string(
                    portalaei_db.host,
                    portalaei_db.name,
                    portalaei_db.user,
                    portalaei_db.password,
                    mars=False
                )
            )
            cursor = query_connection.cursor()
            return operation(cursor)
        except Exception as error:
            last_error = error
            if attempt == 0 and _is_portalaei_connection_error(error):
                continue
            raise
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass
            _close_portalaei_connection(query_connection)
    raise last_error


def _is_portalaei_connection_error(error):
    """Distingue errores de transporte/conexión de errores SQL funcionales."""
    if not isinstance(error, pyodbc.Error):
        return False

    sqlstate = str(error.args[0]).upper() if error.args else ''
    if sqlstate.startswith('08') or sqlstate in ('HYT00', 'HYT01'):
        return True

    message = str(error).lower()
    connection_messages = (
        'communication link failure',
        'connection is closed',
        'connection was closed',
        'closed connection',
        'server is not found',
        'server does not exist',
        'login timeout expired',
        'network-related',
        'transport-level error',
        'tcp provider',
    )
    return any(fragment in message for fragment in connection_messages)

# ===============================
# Vista del escáner con sede
# ===============================
from django.shortcuts import render


def _is_christmas_theme(current_date=None):
    current_date = current_date or timezone.localdate()
    return current_date.month == 12 and current_date.day <= 25


def marcador_escaner(request, id_sede):
    """Vista del escáner para una sede específica"""
    try:
        site_id = int(id_sede)
        if site_id == TRANSPORT_SITE_ID:
            _ensure_transport_marker_site()
        cursor = _get_portalaei_cursor(ensure_alive=True)
        cursor.execute("""
            SELECT ID_SEDE, NOMBRE_SEDE, IDEMPRESA
            FROM SEDES_MARCACIONES
            WHERE ID_SEDE = ?
        """, [site_id])
        
        sede = cursor.fetchone()
        cursor.close()
        
        if not sede:
            return render(request, 'MARCADORES/error.html', {'mensaje': 'Sede no encontrada'})
        
        context = {
            'id_sede': sede[0],
            'sede_nombre': sede[1],
            'sede_ubicacion': f'Empresa: {sede[2]}' if sede[2] else 'Sin empresa',
            'christmas_theme': _is_christmas_theme(),
            'camera_scanner': False,
            'pda_scanner': site_id == TRANSPORT_SITE_ID,
            'alimentacion_habilitada': site_id != TRANSPORT_SITE_ID,
        }
        
        return render(request, 'MARCADORES/escaner.html', context)
    except Exception as e:
        return render(request, 'MARCADORES/error.html', {'mensaje': str(e)})


# ===============================
# Procesar registro de entrada/salida
# ===============================
@csrf_exempt
def procesar_marcacion(request):
    if request.method == 'POST':
        cursor = None
        active_connection = None
        try:
            data = json.loads(request.body)
            codigo_personal = data.get('codigo_personal', '').strip()
            id_sede = int(data.get('id_sede', 1) or 1)
            
            if not codigo_personal:
                return JsonResponse({
                    'status': 'error',
                    'message': 'Por favor, ingrese su número de código de barras',
                    'tipo': 'danger'
                })
            
            momento_actual = datetime.now().replace(microsecond=0)
            fecha_actual = momento_actual.date()
            hora_actual = momento_actual.strftime('%H:%M:%S')
            
            cursor = _get_portalaei_cursor(ensure_alive=True)
            active_connection = connection_portalaei
            
            cursor.execute("""
                SELECT ID_PERSONAL, CODIGO_PERSONAL, NOMBRES, APELLIDOS, IDEMPRESA
                FROM PERSONAL
                WHERE CODIGO_PERSONAL = ? AND ESTADO = 1
            """, [codigo_personal])
            
            personal = cursor.fetchone()
            
            if not personal:
                nisira_person = _lookup_nisira_person(codigo_personal)
                if id_sede == TRANSPORT_SITE_ID and not nisira_person:
                    cursor.close()
                    return JsonResponse({
                        'status': 'error',
                        'message': 'El código leído no corresponde a un DNI registrado. Acerque nuevamente el fotocheck.',
                        'tipo': 'danger'
                    }, status=404)
                nombres = nisira_person['nombres'] if nisira_person else 'SIN NOMBRE'
                apellidos = nisira_person['apellidos'] if nisira_person else 'SIN APELLIDO'
                genero = 'Masculino'

                cursor.execute("""
                    INSERT INTO PERSONAL (CODIGO_PERSONAL, NOMBRES, APELLIDOS, GENERO, ESTADO, IDEMPRESA)
                    OUTPUT INSERTED.ID_PERSONAL
                    VALUES (?, ?, ?, ?, 1, 1)
                """, [codigo_personal, nombres, apellidos, genero])
                
                id_personal = cursor.fetchone()[0]
                connection_portalaei.commit()
                
                cursor.execute("""
                    INSERT INTO ASISTENCIA (ID_PERSONAL, ID_SEDE, HORA_INGRESO, LOG_FECHA, ESTADO)
                    VALUES (?, ?, ?, CAST(? AS DATE), 1)
                """, [id_personal, id_sede, hora_actual, fecha_actual])
                connection_portalaei.commit()
                cursor.close()
                
                return JsonResponse({
                    'status': 'success' if nisira_person else 'warning',
                    'message': (
                        f'{nombres} {apellidos} | {codigo_personal} | Ingreso: {hora_actual}'
                        if nisira_person else
                        f'DNI no encontrado en NISIRA; registrado para revisión | {codigo_personal} | Ingreso: {hora_actual}'
                    ),
                    'tipo': 'success' if nisira_person else 'warning'
                })
            
            id_personal = personal[0]
            nombres_personal = str(personal[2] or '').strip()
            apellidos_personal = str(personal[3] or '').strip()
            placeholder_identity = (
                not nombres_personal
                or nombres_personal.upper() == 'SIN NOMBRE'
                or not apellidos_personal
                or apellidos_personal.upper() == 'SIN APELLIDO'
            )
            if placeholder_identity:
                nisira_person = _lookup_nisira_person(codigo_personal)
                if nisira_person:
                    nombres_personal = nisira_person['nombres']
                    apellidos_personal = nisira_person['apellidos']
                    cursor.execute("""
                        UPDATE PERSONAL
                        SET NOMBRES = ?, APELLIDOS = ?
                        WHERE ID_PERSONAL = ?
                    """, [nombres_personal, apellidos_personal, id_personal])
                    connection_portalaei.commit()
            nombre_completo = f"{nombres_personal} {apellidos_personal}".strip()

            # 🔥 VALIDACIÓN GLOBAL ANTI-DUPLICADOS
            cursor.execute("""
                SELECT TOP 1 HORA_INGRESO, HORA_SALIDA, LOG_FECHA
                FROM ASISTENCIA
                WHERE ID_PERSONAL = ? AND ID_SEDE = ?
                ORDER BY ID_ASISTENCIA DESC
            """, [id_personal, id_sede])

            ultima = cursor.fetchone()

            if ultima:
                hora_ing = ultima[0]
                hora_sal = ultima[1]
                fecha_reg = ultima[2]

                ultima_hora = hora_sal if hora_sal else hora_ing

                if ultima_hora:
                    if isinstance(fecha_reg, datetime):
                        fecha_reg_dt = fecha_reg.date()
                    else:
                        fecha_reg_dt = fecha_reg

                    ultima_dt = datetime.combine(fecha_reg_dt, ultima_hora)
                    actual_dt = datetime.now()

                    diferencia = (actual_dt - ultima_dt).total_seconds()

                    if diferencia <= 300:
                        cursor.close()
                        return JsonResponse({
                            'status': 'error',
                            'message': 'Ya registraste una marcación hace unos segundos.',
                            'tipo': 'danger'
                        })

            # 🔍 Buscar registro actual
            cursor.execute("""
                SELECT ID_ASISTENCIA, HORA_INGRESO, HORA_SALIDA, LOG_FECHA
                FROM ASISTENCIA
                WHERE ID_PERSONAL = ? AND ID_SEDE = ? 
                AND (
                    CAST(LOG_FECHA AS DATE) = CAST(? AS DATE) OR
                    (CAST(LOG_FECHA AS DATE) = CAST(DATEADD(day, -1, ?) AS DATE) AND HORA_SALIDA IS NULL)
                )
                ORDER BY ID_ASISTENCIA DESC
            """, [id_personal, id_sede, fecha_actual, fecha_actual])
            
            registro_hoy = cursor.fetchone()
            
            if registro_hoy:
                id_asistencia, hora_ingreso, hora_salida, fecha_registro = registro_hoy

                if hora_salida:
                    # ✅ NUEVO INGRESO
                    cursor.execute("""
                        INSERT INTO ASISTENCIA (ID_PERSONAL, ID_SEDE, HORA_INGRESO, LOG_FECHA, ESTADO)
                        VALUES (?, ?, ?, CAST(? AS DATE), 1)
                    """, [id_personal, id_sede, hora_actual, fecha_actual])

                    connection_portalaei.commit()
                    cursor.close()

                    return JsonResponse({
                        'status': 'success',
                        'message': f'{nombre_completo} | {codigo_personal} | Ingreso: {hora_actual}',
                        'tipo': 'success'
                    })

                else:
                    # 🔥 VALIDAR SI ES OTRO DÍA
                    if isinstance(fecha_registro, datetime):
                        fecha_registro_dt = fecha_registro.date()
                    else:
                        fecha_registro_dt = fecha_registro

                    if fecha_registro_dt < fecha_actual and _is_overnight_exit(
                        fecha_registro_dt, hora_ingreso, momento_actual
                    ):
                        # Turno nocturno: la marca de madrugada cierra el ingreso anterior.
                        ingreso_dt = datetime.combine(fecha_registro_dt, hora_ingreso)
                        horas_turno = (momento_actual - ingreso_dt).total_seconds() / 3600
                        estado_turno = 2 if horas_turno >= 6 else 1
                        cursor.execute("""
                            UPDATE ASISTENCIA
                            SET HORA_SALIDA = ?, ESTADO = ?
                            WHERE ID_ASISTENCIA = ?
                        """, [hora_actual, estado_turno, id_asistencia])
                        connection_portalaei.commit()
                        cursor.close()

                        return JsonResponse({
                            'status': 'success',
                            'message': (
                                f'{nombre_completo} | {codigo_personal} | '
                                f'Salida nocturna: {hora_actual} '
                                f'(ingreso {fecha_registro_dt:%d/%m/%Y} {hora_ingreso})'
                            ),
                            'tipo': 'primary',
                            'turno_nocturno': True,
                        })

                    if fecha_registro_dt < fecha_actual:
                        # Entrada abierta demasiado antigua: iniciar una asistencia nueva.
                        cursor.execute("""
                            INSERT INTO ASISTENCIA (ID_PERSONAL, ID_SEDE, HORA_INGRESO, LOG_FECHA, ESTADO)
                            VALUES (?, ?, ?, CAST(? AS DATE), 1)
                        """, [id_personal, id_sede, hora_actual, fecha_actual])

                        connection_portalaei.commit()
                        cursor.close()

                        return JsonResponse({
                            'status': 'success',
                            'message': f'{nombre_completo} | {codigo_personal} | Ingreso: {hora_actual}',
                            'tipo': 'success'
                        })

                    else:
                        # ✅ MISMO DÍA → SALIDA
                        cursor.execute("""
                            UPDATE ASISTENCIA
                            SET HORA_SALIDA = ?
                            WHERE ID_ASISTENCIA = ?
                        """, [hora_actual, id_asistencia])

                        connection_portalaei.commit()
                        cursor.close()

                        return JsonResponse({
                            'status': 'success',
                            'message': f'{nombre_completo} | {codigo_personal} | Salida: {hora_actual}',
                            'tipo': 'primary'
                        })

            else:
                # ✅ PRIMER INGRESO DEL DÍA
                cursor.execute("""
                    INSERT INTO ASISTENCIA (ID_PERSONAL, ID_SEDE, HORA_INGRESO, LOG_FECHA, ESTADO)
                    VALUES (?, ?, ?, CAST(? AS DATE), 1)
                """, [id_personal, id_sede, hora_actual, fecha_actual])

                connection_portalaei.commit()
                cursor.close()
                
                return JsonResponse({
                    'status': 'success',
                    'message': f'{nombre_completo} | {codigo_personal} | Ingreso: {hora_actual}',
                    'tipo': 'success'
                })
                
        except Exception as e:
            traceback.print_exc()

            if _is_portalaei_connection_error(e):
                try:
                    _reconnect_portalaei(stale_connection=active_connection)
                    return JsonResponse({
                        'status': 'warning',
                        'message': 'Se restableció la conexión. Vuelva a escanear el código.',
                        'tipo': 'warning'
                    })
                except Exception:
                    traceback.print_exc()
                    return JsonResponse({
                        'status': 'error',
                        'message': 'No se pudo restablecer la conexión con SQL Server.',
                        'tipo': 'danger'
                    }, status=503)

            return JsonResponse({
                'status': 'error',
                'message': f'Error: {str(e)}',
                'tipo': 'danger'
            }, status=500)
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass
    
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)


def marcadores_health(request):
    """Comprueba que Django y SQL Server estén disponibles."""
    if request.method != 'GET':
        return JsonResponse({
            'status': 'error',
            'message': 'Método no permitido'
        }, status=405)

    cursor = None
    try:
        cursor = _get_portalaei_cursor(ensure_alive=True)
        return JsonResponse({
            'status': 'success',
            'message': 'Servidor y SQL Server disponibles.'
        })
    except Exception:
        traceback.print_exc()
        return JsonResponse({
            'status': 'error',
            'message': 'SQL Server no está disponible.'
        }, status=503)
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


def _ensure_transport_marker_site():
    """Crea de forma idempotente la sede móvil de control de transporte."""
    def ensure_site(cursor):
        cursor.execute(
            "SELECT ID_SEDE FROM SEDES_MARCACIONES WHERE ID_SEDE = ?",
            [TRANSPORT_SITE_ID],
        )
        exists = cursor.fetchone()

        if exists:
            cursor.execute(
                """
                UPDATE SEDES_MARCACIONES
                SET NOMBRE_SEDE = ?, IDEMPRESA = ?
                WHERE ID_SEDE = ?
                """,
                [TRANSPORT_SITE_NAME, TRANSPORT_SITE_COMPANY_ID, TRANSPORT_SITE_ID],
            )
        else:
            cursor.execute("""
                IF COLUMNPROPERTY(OBJECT_ID('SEDES_MARCACIONES'), 'ID_SEDE', 'IsIdentity') = 1
                BEGIN
                    SET IDENTITY_INSERT SEDES_MARCACIONES ON;
                    INSERT INTO SEDES_MARCACIONES (ID_SEDE, NOMBRE_SEDE, IDEMPRESA)
                    VALUES (?, ?, ?);
                    SET IDENTITY_INSERT SEDES_MARCACIONES OFF;
                END
                ELSE
                BEGIN
                    INSERT INTO SEDES_MARCACIONES (ID_SEDE, NOMBRE_SEDE, IDEMPRESA)
                    VALUES (?, ?, ?);
                END
            """, [
                TRANSPORT_SITE_ID, TRANSPORT_SITE_NAME, TRANSPORT_SITE_COMPANY_ID,
                TRANSPORT_SITE_ID, TRANSPORT_SITE_NAME, TRANSPORT_SITE_COMPANY_ID,
            ])

        cursor.connection.commit()
        return TRANSPORT_SITE_ID

    return _run_portalaei_query(ensure_site)



# ===============================
# Vista principal: Mostrar sedes en cards
# ===============================
class marcadores(TemplateView):
    template_name = 'MARCADORES/marcadores.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        try:
            _ensure_transport_marker_site()
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(self.request.user)

            def load_data(cursor):
                cursor.execute("""
                SELECT 
                    s.ID_SEDE, 
                    s.NOMBRE_SEDE,
                    s.IDEMPRESA,
                    COUNT(DISTINCT a.ID_ASISTENCIA) AS TOTAL_MARCACIONES
                FROM SEDES_MARCACIONES s
                LEFT JOIN ASISTENCIA a ON s.ID_SEDE = a.ID_SEDE
                LEFT JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                WHERE 1=1 {exclusion_sql}
                GROUP BY s.ID_SEDE, s.NOMBRE_SEDE, s.IDEMPRESA
                ORDER BY s.NOMBRE_SEDE
            """.format(exclusion_sql=exclusion_sql), exclusion_params)
            
                sedes = []
                for row in cursor.fetchall():
                    sedes.append({
                    'ID_SEDE': row[0],
                    'NOMBRE_SEDE': row[1],
                    'IDEMPRESA': row[2],
                    'TOTAL_MARCACIONES': row[3]
                    })
                cursor.execute(
                    "SELECT IDEMPRESA, DESCRIPCION FROM EMPRESA WHERE RTRIM(DESCRIPCION) = ? ORDER BY DESCRIPCION",
                    [MARKER_ALLOWED_COMPANY],
                )
                empresas = []
                for row in cursor.fetchall():
                    empresas.append({
                    'id': row[0],
                    'descripcion': row[1]
                    })
                return sedes, empresas

            sedes, empresas = _run_portalaei_query(load_data)
            context['sedes'] = sedes
            context['empresas'] = empresas
        except Exception as e:
            context['sedes'] = []
            context['empresas'] = []
            context['error'] = str(e)
            
        return context


# ===============================
# Vista de marcaciones por sede
# ===============================
class marcaciones_sede(TemplateView):
    template_name = 'MARCADORES/marcaciones_sede.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['puede_editar_ingreso'] = _can_edit_marker_entry(self.request.user)
        context['puede_ver_historial'] = _can_view_marker_history(self.request.user)
        context['puede_sincronizar_erp'] = _can_sync_marker_erp(self.request.user)
        context['puede_gestionar_alimentacion'] = _can_manage_marker_meals(self.request.user)
        id_sede = self.kwargs.get('id_sede')
        context['alimentacion_habilitada'] = id_sede != TRANSPORT_SITE_ID
        
        try:
            def load_data(cursor):
                cursor.execute("""
                SELECT ID_SEDE, NOMBRE_SEDE, IDEMPRESA
                FROM SEDES_MARCACIONES
                WHERE ID_SEDE = ?
            """, [id_sede])
            
                sede = cursor.fetchone()
                cursor.execute("SELECT IDEMPRESA, DESCRIPCION FROM EMPRESA ORDER BY DESCRIPCION")
                empresas = [
                    {'id': row[0], 'descripcion': row[1]}
                    for row in cursor.fetchall()
                ]
                return sede, empresas

            sede, empresas = _run_portalaei_query(load_data)
            if sede:
                context['sede'] = {
                    'ID_SEDE': sede[0],
                    'NOMBRE_SEDE': sede[1],
                    'IDEMPRESA': sede[2] 
                }
            else:
                context['error'] = 'Sede no encontrada'
            
            context['empresas'] = empresas
        except Exception as e:
            context['error'] = str(e)
            
        return context


# ===============================
# API: Obtener asistencias con filtros (incluye filtro por sede)
# ===============================
@csrf_exempt
@never_cache
def obtener_asistencias(request):
    if request.method == 'GET':
        try:
            fecha_inicio = request.GET.get('fecha_inicio', '')
            fecha_fin = request.GET.get('fecha_fin', '')
            empresa_filtro = MARKER_ALLOWED_COMPANY
            sede_filtro = request.GET.get('sede', '')
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(request.user)
            
            query = """
                SELECT a.ID_ASISTENCIA, a.ID_PERSONAL, a.ID_SEDE, a.HORA_INGRESO, a.HORA_SALIDA, 
                       a.LOG_FECHA, a.ESTADO,
                       p.CODIGO_PERSONAL, p.NOMBRES, p.APELLIDOS, p.IDEMPRESA,
                       e.DESCRIPCION as EMPRESA_NOMBRE,
                       s.NOMBRE_SEDE as SEDE_NOMBRE
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                LEFT JOIN EMPRESA e ON p.IDEMPRESA = e.IDEMPRESA
                LEFT JOIN SEDES_MARCACIONES s ON a.ID_SEDE = s.ID_SEDE
                WHERE 1=1
            """
            query += exclusion_sql
            params = list(exclusion_params)
            
            # Aplicar filtros de fecha solo si se proporcionan
            if fecha_inicio and fecha_fin:
                query += """ AND (
                    CAST(a.LOG_FECHA AS DATE) BETWEEN ? AND ?
                    OR (
                        a.HORA_INGRESO IS NOT NULL AND a.HORA_SALIDA IS NOT NULL
                        AND a.HORA_SALIDA < a.HORA_INGRESO
                        AND CAST(DATEADD(day, 1, a.LOG_FECHA) AS DATE) BETWEEN ? AND ?
                    )
                )"""
                params.extend([fecha_inicio, fecha_fin, fecha_inicio, fecha_fin])
            elif fecha_inicio:
                query += """ AND (
                    CAST(a.LOG_FECHA AS DATE) >= ?
                    OR (
                        a.HORA_INGRESO IS NOT NULL AND a.HORA_SALIDA IS NOT NULL
                        AND a.HORA_SALIDA < a.HORA_INGRESO
                        AND CAST(DATEADD(day, 1, a.LOG_FECHA) AS DATE) >= ?
                    )
                )"""
                params.extend([fecha_inicio, fecha_inicio])
            elif fecha_fin:
                query += """ AND (
                    CAST(a.LOG_FECHA AS DATE) <= ?
                    OR (
                        a.HORA_INGRESO IS NOT NULL AND a.HORA_SALIDA IS NOT NULL
                        AND a.HORA_SALIDA < a.HORA_INGRESO
                        AND CAST(DATEADD(day, 1, a.LOG_FECHA) AS DATE) <= ?
                    )
                )"""
                params.extend([fecha_fin, fecha_fin])
            
            query += " AND RTRIM(e.DESCRIPCION) = ?"
            params.append(empresa_filtro)
            
            if sede_filtro:
                query += " AND a.ID_SEDE = ?"
                params.append(sede_filtro)
            
            # Ordenar por fecha más reciente primero
            query += " ORDER BY a.LOG_FECHA DESC, a.HORA_INGRESO DESC"
            
            rows = _run_portalaei_query(
                lambda cursor: (cursor.execute(query, params), cursor.fetchall())[1]
            )
            today = timezone.localdate()
            current_time = timezone.localtime().time()
            MealVoucher.cleanup_expired(today)
            worker_documents = {
                str(row[7] or '').strip() for row in rows if row[7]
            }
            service_dates = {
                row[5].date() if isinstance(row[5], datetime) else row[5]
                for row in rows if row[5]
            }
            selected_meals = set()
            if worker_documents and service_dates:
                selected_meals = set(MealVoucher.objects.filter(
                    worker_document__in=worker_documents,
                    service_date__in=service_dates,
                    active=True,
                ).values_list('worker_document', 'service_date', 'meal_type'))
            fecha_unica = None
            if fecha_inicio and fecha_fin and fecha_inicio == fecha_fin:
                fecha_unica = date.fromisoformat(fecha_inicio)
            meal_summary_date = fecha_unica or today
            asistencias = []
            for row in rows:
               
                hora_ingreso = row[3].strftime('%H:%M:%S') if row[3] else None
                hora_salida = row[4].strftime('%H:%M:%S') if row[4] else None
                log_fecha = row[5].strftime('%Y-%m-%d') if row[5] else None
                es_turno_nocturno = bool(row[3] and row[4] and row[4] < row[3])
                fecha_salida = None
                if row[4] and row[5]:
                    salida_date = row[5].date() if isinstance(row[5], datetime) else row[5]
                    if es_turno_nocturno:
                        salida_date += timedelta(days=1)
                    fecha_salida = salida_date.strftime('%Y-%m-%d')
                
                # Calcular estado basado en marcaciones y horas trabajadas
                estado_numerico = row[6]  # El estado original de la BD
                
                if hora_ingreso and hora_salida:
                    try:
                        ingreso_dt = datetime.strptime(hora_ingreso, '%H:%M:%S')
                        salida_dt = datetime.strptime(hora_salida, '%H:%M:%S')
                        
                        # Si la salida es menor que el ingreso, asumimos que cruzó medianoche
                        if salida_dt < ingreso_dt:
                            salida_dt += timedelta(days=1)
                        
                        diferencia = salida_dt - ingreso_dt
                        horas = diferencia.total_seconds() / 3600
                        horas_trabajadas = f"{int(horas)}h {int((horas % 1) * 60)}m"
                        
                        # Determinar estado basado en el estado de la BD y horas trabajadas
                        if estado_numerico == 2:
                            estado_texto = 'Completado'
                        elif horas >= 6:
                            estado_texto = 'Completado'  # Debería ser actualizado por la función
                        else:
                            estado_texto = 'Completo'  # Tiene ambas marcaciones pero menos de 6 horas
                    except:
                        horas_trabajadas = "Error cálculo"
                        estado_texto = 'Completo'
                elif hora_ingreso and not hora_salida:
                    estado_texto = 'Incompleto'
                    horas_trabajadas = None
                else:
                    estado_texto = 'Sin datos'
                    horas_trabajadas = None

                # En la vista de un solo día, cada movimiento se muestra en su
                # fecha real. El registro sigue unido internamente para edición,
                # auditoría y cálculo de horas del turno nocturno.
                hora_ingreso_vista = hora_ingreso
                hora_salida_vista = hora_salida
                fecha_ingreso_vista = log_fecha
                fecha_salida_vista = fecha_salida
                tipo_movimiento_vista = 'JORNADA'
                if fecha_unica and es_turno_nocturno:
                    ingreso_date = row[5].date() if isinstance(row[5], datetime) else row[5]
                    salida_date = ingreso_date + timedelta(days=1)
                    if fecha_unica == ingreso_date:
                        hora_salida_vista = None
                        fecha_salida_vista = None
                        tipo_movimiento_vista = 'INGRESO'
                    elif fecha_unica == salida_date:
                        hora_ingreso_vista = None
                        fecha_ingreso_vista = None
                        tipo_movimiento_vista = 'SALIDA'

                row_date = row[5].date() if isinstance(row[5], datetime) else row[5]
                is_today = row_date == today
                meal_enabled = int(row[2] or 0) != TRANSPORT_SITE_ID
                meal_key = (str(row[7] or '').strip(), row_date)
                asistencias.append({
                    'ID_ASISTENCIA': row[0],
                    'ID_PERSONAL': row[1],
                    'ID_SEDE': row[2],
                    'HORA_INGRESO': hora_ingreso_vista,
                    'HORA_SALIDA': hora_salida_vista,
                    'HORA_INGRESO_REAL': hora_ingreso,
                    'HORA_SALIDA_REAL': hora_salida,
                    'LOG_FECHA': log_fecha,
                    'FECHA_INGRESO': fecha_ingreso_vista,
                    'FECHA_SALIDA': fecha_salida_vista,
                    'TIPO_MOVIMIENTO_VISTA': tipo_movimiento_vista,
                    'ESTADO': estado_texto,
                    'HORAS_TRABAJADAS': horas_trabajadas,
                    'CODIGO_PERSONAL': row[7],
                    'NOMBRES': row[8],
                    'APELLIDOS': row[9],
                    'NOMBRE_COMPLETO': f"{row[8]} {row[9]}",
                    'IDEMPRESA': row[10],
                    'EMPRESA_NOMBRE': row[11],
                    'SEDE_NOMBRE': row[12]
                    ,'ES_TURNO_NOCTURNO': es_turno_nocturno
                    ,'ALIMENTACION_HABILITADA': meal_enabled
                    ,'ALMUERZO_SELECCIONADO': meal_key + ('LUNCH',) in selected_meals
                    ,'CENA_SELECCIONADA': meal_key + ('DINNER',) in selected_meals
                    ,'LONCHE_SELECCIONADO': meal_key + ('SNACK',) in selected_meals
                    ,'SERVICIO_TARDE': (
                        'BOTH' if (
                            meal_key + ('DINNER',) in selected_meals
                            and meal_key + ('SNACK',) in selected_meals
                        ) else 'DINNER' if meal_key + ('DINNER',) in selected_meals
                        else 'SNACK' if meal_key + ('SNACK',) in selected_meals
                        else 'NONE'
                    )
                    ,'ALMUERZO_ELEGIBLE': bool(
                        meal_enabled and row_date == meal_summary_date
                        and row[3] and row[3] <= LUNCH_STANDARD_CUTOFF
                    )
                    ,'ALMUERZO_REQUIERE_AUTORIZACION': bool(
                        meal_enabled and row_date == meal_summary_date
                        and row[3] and row[3] > LUNCH_STANDARD_CUTOFF
                    )
                    ,'CENA_ELEGIBLE': bool(
                        meal_enabled and is_today and current_time >= DINNER_ELIGIBILITY_TIME
                        and row[3] and (
                            not row[4]
                            or row[4] >= DINNER_ELIGIBILITY_TIME
                            or row[4] < row[3]
                        )
                    )
                    ,'LONCHE_ELEGIBLE': bool(
                        meal_enabled and is_today and current_time >= DINNER_ELIGIBILITY_TIME
                        and row[3] and (
                            not row[4]
                            or row[4] >= DINNER_ELIGIBILITY_TIME
                            or row[4] < row[3]
                        )
                    )
                })
            
            # Actualizar estados en la base de datos para registros que califican como "Completado" - REMOVIDO
            # actualizar_estados_completados(cursor)  # Solo se ejecuta manualmente ahora
            
            attendance_ids = {
                item['ID_ASISTENCIA'] for item in asistencias
                if item.get('ID_ASISTENCIA') is not None
            }
            lunch_workers = {
                str(item.get('CODIGO_PERSONAL') or '').strip()
                for item in asistencias
                if item.get('ALMUERZO_SELECCIONADO') and item.get('CODIGO_PERSONAL')
            }
            dinner_workers = {
                str(item.get('CODIGO_PERSONAL') or '').strip()
                for item in asistencias
                if item.get('CENA_SELECCIONADA') and item.get('CODIGO_PERSONAL')
            }
            snack_workers = {
                str(item.get('CODIGO_PERSONAL') or '').strip()
                for item in asistencias
                if item.get('LONCHE_SELECCIONADO') and item.get('CODIGO_PERSONAL')
            }
            meal_summary = {
                'date': meal_summary_date.isoformat(),
                'attendance_total': len(attendance_ids),
                'lunch_requested': len(lunch_workers),
                'dinner_requested': len(dinner_workers),
                'snack_requested': len(snack_workers),
            }

            return JsonResponse({
                'status': 'success',
                'data': asistencias,
                'meal_summary': meal_summary,
            })
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@require_POST
def generar_qr_alimentacion(request):
    return JsonResponse({
        'status': 'error',
        'message': 'La generación de QR fue retirada. Use el código de barras del fotocheck.',
    }, status=410)


@require_POST
def generar_qr_alimentacion_masivo(request):
    return JsonResponse({
        'status': 'error',
        'message': 'La generación masiva de QR fue retirada. Use el código de barras del fotocheck.',
    }, status=410)


@require_POST
def actualizar_asignacion_alimentacion(request):
    if not _can_manage_marker_meals(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'No tiene permiso para asignar alimentación.',
        }, status=403)
    try:
        payload = json.loads(request.body or '{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'status': 'error', 'message': 'Solicitud inválida.'}, status=400)

    document = str(payload.get('document') or '').strip()
    meal_type = str(payload.get('meal_type') or '').strip().upper()
    selected = payload.get('selected') is True
    late_lunch_authorization = payload.get('late_lunch_authorization') is True
    service_date_raw = str(payload.get('service_date') or '').strip()
    if not document or meal_type not in {'LUNCH', 'DINNER', 'SNACK'}:
        return JsonResponse({'status': 'error', 'message': 'Trabajador o servicio inválido.'}, status=400)
    try:
        service_date = date.fromisoformat(service_date_raw)
    except ValueError:
        return JsonResponse({'status': 'error', 'message': 'Fecha inválida.'}, status=400)
    today = timezone.localdate()
    if service_date != today:
        return JsonResponse({
            'status': 'error',
            'message': 'La alimentación solo se puede asignar para el día actual.',
        }, status=409)

    try:
        with transaction.atomic():
            voucher = MealVoucher.objects.select_for_update().filter(
                worker_document=document,
                meal_type=meal_type,
                service_date=service_date,
            ).first()
            if not selected:
                if voucher and hasattr(voucher, 'consumption'):
                    return JsonResponse({
                        'status': 'error',
                        'message': 'No se puede retirar el check porque el consumo ya fue registrado.',
                    }, status=409)
                if voucher and voucher.active:
                    voucher.active = False
                    voucher.save(update_fields=['active', 'generated_at'])
                return JsonResponse({'status': 'success', 'selected': False})

            eligibility = WorkerAttendanceService().meal_eligibility(document, service_date)
            late_authorization_used = False
            if meal_type == 'LUNCH' and late_lunch_authorization:
                attendance = _run_portalaei_query(lambda cursor: (
                    cursor.execute(
                        "SELECT TOP 1 a.HORA_INGRESO, a.ID_SEDE "
                        "FROM ASISTENCIA a "
                        "INNER JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL "
                        "WHERE CAST(a.LOG_FECHA AS DATE) = ? "
                        "AND LTRIM(RTRIM(p.CODIGO_PERSONAL)) = ? "
                        "AND p.ESTADO = 1 ORDER BY a.ID_ASISTENCIA DESC",
                        [service_date, document],
                    ),
                    cursor.fetchone(),
                )[1])
                if not attendance or not attendance[0]:
                    return JsonResponse({
                        'status': 'error',
                        'message': 'No existe una marcación de ingreso para autorizar el almuerzo.',
                    }, status=409)
                if int(attendance[1] or 0) == TRANSPORT_SITE_ID:
                    return JsonResponse({
                        'status': 'error',
                        'message': 'La sede de transporte no gestiona alimentación.',
                    }, status=409)
                late_authorization_used = attendance[0] > LUNCH_STANDARD_CUTOFF
            if not eligibility.get(meal_type):
                if not (meal_type == 'LUNCH' and late_authorization_used):
                    message = (
                        'El ingreso fue posterior a las 11:00 a. m.; requiere autorización manual.'
                        if meal_type == 'LUNCH'
                        else '{} se habilita desde las 3:30 p. m. y requiere permanencia hasta esa hora.'.format(
                            'La cena' if meal_type == 'DINNER' else 'El lonche'
                        )
                    )
                    return JsonResponse({'status': 'error', 'message': message}, status=409)

            row = _run_portalaei_query(lambda cursor: (
                cursor.execute(
                    "SELECT TOP 1 NOMBRES, APELLIDOS FROM PERSONAL "
                    "WHERE LTRIM(RTRIM(CODIGO_PERSONAL)) = ? AND ESTADO = 1",
                    [document],
                ),
                cursor.fetchone(),
            )[1])
            if not row:
                return JsonResponse({
                    'status': 'error',
                    'message': 'El trabajador no está activo en Marcadores.',
                }, status=404)
            worker_name = '{} {}'.format(row[0] or '', row[1] or '').strip()
            if voucher:
                voucher.worker_name = worker_name
                voucher.active = True
                voucher.generated_by = request.user
                voucher.save(update_fields=['worker_name', 'active', 'generated_by', 'generated_at'])
            else:
                MealVoucher.objects.create(
                    worker_document=document,
                    worker_name=worker_name,
                    meal_type=meal_type,
                    service_date=service_date,
                    active=True,
                    generated_by=request.user,
                )
        return JsonResponse({
            'status': 'success',
            'selected': True,
            'late_lunch_authorized': late_authorization_used,
            'authorized_by': _marker_username(request.user),
        })
    except Exception as exc:
        return JsonResponse({'status': 'error', 'message': str(exc)}, status=500)


@require_POST
def actualizar_servicio_tarde(request):
    """Define de forma atómica si corresponde cena, lonche, ambos o ninguno."""
    if not _can_manage_marker_meals(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'No tiene permiso para asignar alimentación.',
        }, status=403)
    try:
        payload = json.loads(request.body or '{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'status': 'error', 'message': 'Solicitud inválida.'}, status=400)

    document = str(payload.get('document') or '').strip()
    choice = str(payload.get('choice') or '').strip().upper()
    choices = {
        'NONE': set(),
        'DINNER': {'DINNER'},
        'SNACK': {'SNACK'},
        'BOTH': {'DINNER', 'SNACK'},
    }
    try:
        service_date = date.fromisoformat(str(payload.get('service_date') or '').strip())
    except ValueError:
        return JsonResponse({'status': 'error', 'message': 'Fecha inválida.'}, status=400)
    if not document or choice not in choices:
        return JsonResponse({'status': 'error', 'message': 'Trabajador o selección inválida.'}, status=400)
    if service_date != timezone.localdate():
        return JsonResponse({
            'status': 'error',
            'message': 'La alimentación solo se puede asignar para el día actual.',
        }, status=409)

    desired_types = choices[choice]
    try:
        with transaction.atomic():
            vouchers = {
                voucher.meal_type: voucher
                for voucher in MealVoucher.objects.select_for_update().filter(
                    worker_document=document,
                    meal_type__in=('DINNER', 'SNACK'),
                    service_date=service_date,
                )
            }
            active_types = {
                meal_type for meal_type, voucher in vouchers.items() if voucher.active
            }
            types_to_remove = active_types - desired_types
            consumed_types = set(MealConsumption.objects.filter(
                voucher__in=[vouchers[item] for item in types_to_remove],
            ).values_list('voucher__meal_type', flat=True)) if types_to_remove else set()
            if consumed_types:
                labels = ', '.join(
                    'Cena' if item == 'DINNER' else 'Lonche'
                    for item in sorted(consumed_types)
                )
                return JsonResponse({
                    'status': 'error',
                    'message': 'No se puede retirar {} porque el consumo ya fue registrado.'.format(labels),
                }, status=409)

            types_to_add = desired_types - active_types
            worker_name = ''
            if types_to_add:
                eligibility = WorkerAttendanceService().meal_eligibility(document, service_date)
                if any(not eligibility.get(meal_type) for meal_type in types_to_add):
                    return JsonResponse({
                        'status': 'error',
                        'message': 'Cena y lonche se habilitan desde las 3:30 p. m. y requieren permanencia hasta esa hora.',
                    }, status=409)
                row = _run_portalaei_query(lambda cursor: (
                    cursor.execute(
                        "SELECT TOP 1 NOMBRES, APELLIDOS FROM PERSONAL "
                        "WHERE LTRIM(RTRIM(CODIGO_PERSONAL)) = ? AND ESTADO = 1",
                        [document],
                    ),
                    cursor.fetchone(),
                )[1])
                if not row:
                    return JsonResponse({
                        'status': 'error',
                        'message': 'El trabajador no está activo en Marcadores.',
                    }, status=404)
                worker_name = '{} {}'.format(row[0] or '', row[1] or '').strip()

            for meal_type in ('DINNER', 'SNACK'):
                voucher = vouchers.get(meal_type)
                if meal_type in desired_types:
                    if voucher:
                        voucher.active = True
                        if worker_name:
                            voucher.worker_name = worker_name
                        voucher.generated_by = request.user
                        voucher.save(update_fields=['active', 'worker_name', 'generated_by', 'generated_at'])
                    else:
                        MealVoucher.objects.create(
                            worker_document=document,
                            worker_name=worker_name,
                            meal_type=meal_type,
                            service_date=service_date,
                            active=True,
                            generated_by=request.user,
                        )
                elif voucher and voucher.active:
                    voucher.active = False
                    voucher.save(update_fields=['active', 'generated_at'])

        return JsonResponse({
            'status': 'success',
            'choice': choice,
            'dinner_selected': 'DINNER' in desired_types,
            'snack_selected': 'SNACK' in desired_types,
        })
    except Exception as exc:
        return JsonResponse({'status': 'error', 'message': str(exc)}, status=500)


@require_POST
def actualizar_asignacion_alimentacion_masiva(request):
    if not _can_manage_marker_meals(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'No tiene permiso para asignar alimentación.',
        }, status=403)
    try:
        payload = json.loads(request.body or '{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'status': 'error', 'message': 'Solicitud inválida.'}, status=400)

    meal_type = str(payload.get('meal_type') or '').strip().upper()
    selected = payload.get('selected') is True
    documents = tuple(dict.fromkeys(
        str(value or '').strip() for value in (payload.get('documents') or [])
        if str(value or '').strip()
    ))[:500]
    try:
        service_date = date.fromisoformat(str(payload.get('service_date') or '').strip())
    except ValueError:
        return JsonResponse({'status': 'error', 'message': 'Fecha inválida.'}, status=400)
    if meal_type not in {'LUNCH', 'DINNER', 'SNACK'} or not documents:
        return JsonResponse({
            'status': 'error',
            'message': 'No hay trabajadores para actualizar.',
        }, status=400)
    if service_date != timezone.localdate():
        return JsonResponse({
            'status': 'error',
            'message': 'La alimentación solo se puede asignar para el día actual.',
        }, status=409)

    try:
        with transaction.atomic():
            vouchers = {
                voucher.worker_document: voucher
                for voucher in MealVoucher.objects.select_for_update().filter(
                    worker_document__in=documents,
                    meal_type=meal_type,
                    service_date=service_date,
                )
            }
            if not selected:
                consumed_ids = set(MealConsumption.objects.filter(
                    voucher__in=list(vouchers.values()),
                ).values_list('voucher_id', flat=True))
                removable_ids = [
                    voucher.pk for voucher in vouchers.values()
                    if voucher.active and voucher.pk not in consumed_ids
                ]
                if removable_ids:
                    MealVoucher.objects.filter(pk__in=removable_ids).update(
                        active=False,
                        generated_at=timezone.now(),
                    )
                return JsonResponse({
                    'status': 'success',
                    'selected': False,
                    'updated': len(removable_ids),
                    'locked': len(consumed_ids),
                    'rejected': 0,
                })

            eligible = _eligible_meal_workers(documents, service_date, meal_type)
            now = timezone.now()
            to_update = []
            to_create = []
            unchanged = 0
            for document, worker_name in eligible.items():
                voucher = vouchers.get(document)
                if voucher:
                    if voucher.active and voucher.worker_name == worker_name:
                        unchanged += 1
                        continue
                    voucher.worker_name = worker_name
                    voucher.active = True
                    voucher.generated_by = request.user
                    voucher.generated_at = now
                    to_update.append(voucher)
                else:
                    to_create.append(MealVoucher(
                        worker_document=document,
                        worker_name=worker_name,
                        meal_type=meal_type,
                        service_date=service_date,
                        active=True,
                        generated_by=request.user,
                    ))
            if to_update:
                MealVoucher.objects.bulk_update(
                    to_update,
                    ['worker_name', 'active', 'generated_by', 'generated_at'],
                )
            if to_create:
                MealVoucher.objects.bulk_create(to_create)
            return JsonResponse({
                'status': 'success',
                'selected': True,
                'updated': len(to_update) + len(to_create),
                'unchanged': unchanged,
                'locked': 0,
                'rejected': len(documents) - len(eligible),
            })
    except Exception as exc:
        return JsonResponse({'status': 'error', 'message': str(exc)}, status=500)


def editar_asistencia(request):
    """Corrige ingreso y/o salida y registra una auditoría inmutable."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)
    if not _can_edit_marker_entry(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'El usuario no está autorizado para modificar la marcación.',
        }, status=403)

    cursor = None
    try:
        data = json.loads(request.body or '{}')
        attendance_id = int(data.get('id_asistencia') or 0)
        if attendance_id <= 0:
            raise ValueError('La marcación seleccionada no es válida.')
        entry_time = _parse_attendance_time(
            data.get('hora_ingreso'), 'La hora de ingreso', required=True
        )
        exit_time = _parse_attendance_time(
            data.get('hora_salida'), 'La hora de salida', required=False
        )
        reason = str(data.get('motivo') or '').strip()
        if len(reason) < 8:
            raise ValueError('Ingrese un motivo de al menos 8 caracteres.')

        cursor = _get_portalaei_cursor(ensure_alive=True)
        _ensure_attendance_audit_table(cursor)
        connection_portalaei.commit()
        cursor.execute("""
            SELECT a.HORA_INGRESO, a.HORA_SALIDA, a.LOG_FECHA,
                   p.CODIGO_PERSONAL, p.NOMBRES, p.APELLIDOS
            FROM ASISTENCIA a
            INNER JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL
            WHERE a.ID_ASISTENCIA = ?
        """, [attendance_id])
        current = cursor.fetchone()
        if not current:
            return JsonResponse({
                'status': 'error', 'message': 'La marcación ya no existe.'
            }, status=404)

        previous_entry, previous_exit = current[0], current[1]
        if previous_entry == entry_time and previous_exit == exit_time:
            raise ValueError('No hay cambios en la hora de ingreso o salida.')

        worked_hours = 0
        if exit_time:
            entry_dt = datetime.combine(date.today(), entry_time)
            exit_dt = datetime.combine(date.today(), exit_time)
            if exit_dt < entry_dt:
                exit_dt += timedelta(days=1)
            worked_hours = (exit_dt - entry_dt).total_seconds() / 3600
        new_status = 2 if exit_time and worked_hours >= 6 else 1

        cursor.execute("""
            UPDATE ASISTENCIA
            SET HORA_INGRESO = ?, HORA_SALIDA = ?, ESTADO = ?
            WHERE ID_ASISTENCIA = ?
        """, [entry_time, exit_time, new_status, attendance_id])
        cursor.execute("""
            INSERT INTO dbo.ASISTENCIA_MODIFICACION_LOG (
                ID_ASISTENCIA, HORA_INGRESO_ANTERIOR, HORA_SALIDA_ANTERIOR,
                HORA_INGRESO_NUEVA, HORA_SALIDA_NUEVA, MOTIVO,
                USUARIO, IP_ORIGEN
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            attendance_id, previous_entry, previous_exit, entry_time, exit_time,
            reason, request.user.username, request.META.get('REMOTE_ADDR', ''),
        ])
        connection_portalaei.commit()
        return JsonResponse({
            'status': 'success',
            'message': 'Horas de ingreso y salida actualizadas y registradas en el historial.',
            'data': {
                'id_asistencia': attendance_id,
                'estado': 'Completado' if new_status == 2 else (
                    'Completo' if exit_time else 'Incompleto'
                ),
            },
        })
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return JsonResponse({'status': 'error', 'message': str(error)}, status=400)
    except Exception as error:
        try:
            connection_portalaei.rollback()
        except Exception:
            pass
        traceback.print_exc()
        return JsonResponse({
            'status': 'error', 'message': f'No se pudo actualizar: {error}'
        }, status=500)
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


@require_POST
def actualizar_identidad_asistencia(request):
    """Actualiza nombres y apellidos de una marcación existente desde NISIRA."""
    if not _can_edit_marker_entry(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'El usuario no está autorizado para actualizar la identidad.',
        }, status=403)

    cursor = None
    try:
        data = json.loads(request.body or '{}')
        attendance_id = int(data.get('id_asistencia') or 0)
        if attendance_id <= 0:
            raise ValueError('La marcación seleccionada no es válida.')

        cursor = _get_portalaei_cursor(ensure_alive=True)
        cursor.execute("""
            SELECT p.ID_PERSONAL, LTRIM(RTRIM(p.CODIGO_PERSONAL))
            FROM ASISTENCIA a
            INNER JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL
            WHERE a.ID_ASISTENCIA = ?
        """, [attendance_id])
        current = cursor.fetchone()
        if not current:
            return JsonResponse({
                'status': 'error', 'message': 'La marcación ya no existe.'
            }, status=404)

        personal_id, document_number = current[0], str(current[1] or '').strip()
        identity = _lookup_nisira_person(document_number)
        if not identity:
            return JsonResponse({
                'status': 'error',
                'message': f'NISIRA no encontró nombres para el DNI o código {document_number}.',
            }, status=404)

        cursor.execute("""
            UPDATE PERSONAL
            SET NOMBRES = ?, APELLIDOS = ?
            WHERE ID_PERSONAL = ?
        """, [identity['nombres'], identity['apellidos'], personal_id])
        connection_portalaei.commit()
        return JsonResponse({
            'status': 'success',
            'message': 'Nombres y apellidos actualizados desde NISIRA.',
            'data': {
                'id_asistencia': attendance_id,
                'codigo_personal': document_number,
                'nombres': identity['nombres'],
                'apellidos': identity['apellidos'],
                'nombre_completo': f"{identity['nombres']} {identity['apellidos']}".strip(),
            },
        })
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return JsonResponse({'status': 'error', 'message': str(error)}, status=400)
    except Exception as error:
        try:
            connection_portalaei.rollback()
        except Exception:
            pass
        traceback.print_exc()
        return JsonResponse({
            'status': 'error', 'message': f'No se pudo actualizar la identidad: {error}'
        }, status=500)
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


def historial_modificaciones_asistencia(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)
    if not _can_view_marker_history(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'Solo un administrador puede consultar el historial.',
        }, status=403)

    cursor = None
    try:
        attendance_id = request.GET.get('id_asistencia', '').strip()
        cursor = _get_portalaei_cursor(ensure_alive=True)
        _ensure_attendance_audit_table(cursor)
        connection_portalaei.commit()
        query = """
            SELECT TOP 300 l.ID_LOG, l.ID_ASISTENCIA,
                   l.HORA_INGRESO_ANTERIOR, l.HORA_SALIDA_ANTERIOR,
                   l.HORA_INGRESO_NUEVA, l.HORA_SALIDA_NUEVA,
                   l.MOTIVO, l.USUARIO, l.IP_ORIGEN, l.FECHA_MODIFICACION,
                   p.CODIGO_PERSONAL, p.NOMBRES, p.APELLIDOS
            FROM dbo.ASISTENCIA_MODIFICACION_LOG l
            LEFT JOIN ASISTENCIA a ON a.ID_ASISTENCIA = l.ID_ASISTENCIA
            LEFT JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL
        """
        params = []
        if attendance_id:
            query += ' WHERE l.ID_ASISTENCIA = ?'
            params.append(int(attendance_id))
        query += ' ORDER BY l.FECHA_MODIFICACION DESC, l.ID_LOG DESC'
        cursor.execute(query, params)

        def time_text(value):
            return value.strftime('%H:%M:%S') if value else None

        rows = []
        for row in cursor.fetchall():
            rows.append({
                'id_log': row[0], 'id_asistencia': row[1],
                'ingreso_anterior': time_text(row[2]),
                'salida_anterior': time_text(row[3]),
                'ingreso_nuevo': time_text(row[4]),
                'salida_nueva': time_text(row[5]),
                'motivo': row[6], 'usuario': row[7], 'ip': row[8],
                'fecha_modificacion': row[9].strftime('%Y-%m-%d %H:%M:%S'),
                'codigo_personal': row[10],
                'nombre_completo': ' '.join(filter(None, [row[11], row[12]])),
            })
        return JsonResponse({'status': 'success', 'data': rows})
    except (ValueError, TypeError) as error:
        return JsonResponse({'status': 'error', 'message': str(error)}, status=400)
    except Exception as error:
        traceback.print_exc()
        return JsonResponse({'status': 'error', 'message': str(error)}, status=500)
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


@require_POST
def sincronizar_asistencias_nisira(request):
    if not _can_sync_marker_erp(request.user):
        return JsonResponse({
            'status': 'error',
            'message': 'El usuario no está autorizado para sincronizar con NISIRA ERP.',
        }, status=403)
    try:
        data = json.loads(request.body or '{}')
        start_date = datetime.strptime(str(data.get('fecha_inicio') or ''), '%Y-%m-%d').date()
        end_date = datetime.strptime(str(data.get('fecha_fin') or ''), '%Y-%m-%d').date()
        if end_date < start_date:
            raise ValueError('La fecha final no puede ser menor que la fecha inicial.')
        if (end_date - start_date).days > 31:
            raise ValueError('La sincronización permite un rango máximo de 32 días.')
        site_id = int(data.get('sede') or 0)
        if site_id <= 0:
            raise ValueError('Seleccione una sede válida.')
        company = str(data.get('empresa') or '').strip()

        def load_marks(cursor):
            query = """
                SELECT RTRIM(p.CODIGO_PERSONAL), p.NOMBRES, p.APELLIDOS,
                       CAST(a.LOG_FECHA AS date), a.HORA_INGRESO, a.HORA_SALIDA
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON p.ID_PERSONAL = a.ID_PERSONAL
                LEFT JOIN EMPRESA e ON e.IDEMPRESA = p.IDEMPRESA
                WHERE a.ID_SEDE = ?
                  AND CAST(a.LOG_FECHA AS date) BETWEEN DATEADD(day, -1, ?) AND ?
            """
            params = [site_id, start_date, end_date]
            if company:
                query += ' AND e.DESCRIPCION = ?'
                params.append(company)
            query += ' ORDER BY a.LOG_FECHA, p.CODIGO_PERSONAL'
            cursor.execute(query, params)
            marks = []
            for code, names, surnames, work_date, entry, exit_time in cursor.fetchall():
                code = str(code or '').strip()
                if not code:
                    continue
                display_name = ' '.join(filter(None, [str(names or '').strip(), str(surnames or '').strip()]))
                if entry:
                    entry_timestamp = datetime.combine(work_date, entry)
                    if start_date <= entry_timestamp.date() <= end_date:
                        marks.append({'code': code, 'name': display_name,
                                      'timestamp': entry_timestamp,
                                      'kind': 'I'})
                if exit_time:
                    exit_date = work_date + timedelta(days=1) if entry and exit_time < entry else work_date
                    exit_timestamp = datetime.combine(exit_date, exit_time)
                    if start_date <= exit_timestamp.date() <= end_date:
                        marks.append({'code': code, 'name': display_name,
                                      'timestamp': exit_timestamp,
                                      'kind': 'S'})
            return marks

        marks = _run_portalaei_query(load_marks)
        if not marks:
            return JsonResponse({
                'status': 'error', 'message': 'No hay marcaciones para sincronizar en el periodo.'
            }, status=400)
        result = synchronize_marks(
            marks,
            username=_marker_username(request.user),
            machine=request.META.get('REMOTE_ADDR', 'DASHBOARD'),
        )
        return JsonResponse({
            'status': 'success',
            'message': (
                f"Sincronización finalizada: {result['sent']} marcas enviadas, "
                f"{result['duplicates']} ya existentes y "
                f"{result['types_corrected']} tipos Ingreso/Salida corregidos."
            ),
            'data': result,
        })
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return JsonResponse({'status': 'error', 'message': str(error)}, status=400)
    except Exception as error:
        traceback.print_exc()
        return JsonResponse({
            'status': 'error', 'message': f'No se pudo sincronizar con NISIRA ERP: {error}'
        }, status=500)


# ===============================
# API: Listar todas las sedes
# ===============================
@csrf_exempt
def sedes_list_api(request):
    """Endpoint para obtener todas las sedes con conteo de marcaciones"""
    if request.method == 'GET':
        try:
            cursor = connection_portalaei.cursor()
            cursor.execute("""
                SELECT 
                    s.ID_SEDE, 
                    s.NOMBRE_SEDE,
                    s.IDEMPRESA,
                    COUNT(DISTINCT a.ID_ASISTENCIA) AS TOTAL_MARCACIONES
                FROM SEDES_MARCACIONES s
                LEFT JOIN ASISTENCIA a ON s.ID_SEDE = a.ID_SEDE
                GROUP BY s.ID_SEDE, s.NOMBRE_SEDE, s.IDEMPRESA
                ORDER BY s.NOMBRE_SEDE
            """)
            
            sedes = []
            for row in cursor.fetchall():
                sedes.append({
                    'ID_SEDE': row[0],
                    'NOMBRE_SEDE': row[1],
                    'IDEMPRESA': row[2],
                    'TOTAL_MARCACIONES': row[3]
                })
            
            cursor.close()
            return JsonResponse({'status': 'success', 'data': sedes})
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


# ===============================
# Exportar a TXT formato Nisira
# ===============================
@csrf_exempt
def exportar_txt_nisira(request):
    if request.method == 'GET':
        try:
            fecha_inicio = request.GET.get('fecha_inicio', '')
            fecha_final = request.GET.get('fecha_final', '')
            fecha_fin = request.GET.get('fecha_fin', '')  # Alternativa para compatibilidad
            empresa_filtro = request.GET.get('empresa', '')
            sede_filtro = request.GET.get('sede', '')
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(request.user)
            
            # Usar fecha_fin si fecha_final no está presente
            if not fecha_final and fecha_fin:
                fecha_final = fecha_fin
            
            cursor = connection_portalaei.cursor()
            
            query = """
                SELECT p.CODIGO_PERSONAL, 
                       a.HORA_INGRESO AS HORA,
                       a.LOG_FECHA
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                LEFT JOIN EMPRESA e ON p.IDEMPRESA = e.IDEMPRESA
                WHERE a.HORA_INGRESO IS NOT NULL
            """
            query += exclusion_sql
            params = list(exclusion_params)
            
            if fecha_inicio and fecha_final:
                query += " AND CAST(a.LOG_FECHA AS DATE) BETWEEN ? AND ?"
                params.append(fecha_inicio)
                params.append(fecha_final)
            elif fecha_inicio:
                query += " AND CAST(a.LOG_FECHA AS DATE) >= ?"
                params.append(fecha_inicio)
            elif fecha_final:
                query += " AND CAST(a.LOG_FECHA AS DATE) <= ?"
                params.append(fecha_final)
            
            if empresa_filtro:
                query += " AND e.DESCRIPCION = ?"
                params.append(empresa_filtro)
            
            if sede_filtro:
                query += " AND a.ID_SEDE = ?"
                params.append(sede_filtro)
            
            query += """
                UNION ALL
                SELECT p.CODIGO_PERSONAL, 
                       a.HORA_SALIDA AS HORA,
                       a.LOG_FECHA
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                LEFT JOIN EMPRESA e ON p.IDEMPRESA = e.IDEMPRESA
                WHERE a.HORA_SALIDA IS NOT NULL
            """
            query += exclusion_sql
            params.extend(exclusion_params)
            
            if fecha_inicio and fecha_final:
                query += " AND CAST(a.LOG_FECHA AS DATE) BETWEEN ? AND ?"
                params.append(fecha_inicio)
                params.append(fecha_final)
            elif fecha_inicio:
                query += " AND CAST(a.LOG_FECHA AS DATE) >= ?"
                params.append(fecha_inicio)
            elif fecha_final:
                query += " AND CAST(a.LOG_FECHA AS DATE) <= ?"
                params.append(fecha_final)
            
            if empresa_filtro:
                query += " AND e.DESCRIPCION = ?"
                params.append(empresa_filtro)
            
            if sede_filtro:
                query += " AND a.ID_SEDE = ?"
                params.append(sede_filtro)
            
            query += " ORDER BY LOG_FECHA, HORA"
            
            cursor.execute(query, params)
            
            lineas = []
            for row in cursor.fetchall():
                codigo = row[0] if row[0] else ''
                
                # Manejar diferentes tipos de datos para hora
                hora = ''
                if row[1]:
                    if isinstance(row[1], str):
                        # Si ya es string, parsearlo
                        try:
                            hora_obj = datetime.strptime(row[1], '%H:%M:%S')
                            hora = hora_obj.strftime('%H%M%S')
                        except:
                            hora = row[1].replace(':', '')[:6]
                    else:
                        # Si es datetime.time o datetime
                        try:
                            hora = row[1].strftime('%H%M%S')
                        except:
                            hora = str(row[1]).replace(':', '')[:6]
                
                # Manejar fecha
                fecha = ''
                if row[2]:
                    if isinstance(row[2], str):
                        try:
                            fecha_obj = datetime.strptime(row[2], '%Y-%m-%d')
                            fecha = fecha_obj.strftime('%d%m%y')
                        except:
                            fecha = row[2].replace('-', '')[-6:]
                    else:
                        try:
                            fecha = row[2].strftime('%d%m%y')
                        except:
                            fecha = str(row[2]).replace('-', '')[-6:]
                
                linea = f"{codigo}|{fecha}|{hora}"
                lineas.append(linea)
            
            cursor.close()
            
            contenido = '\n'.join(lineas)
            response = HttpResponse(contenido, content_type='text/plain; charset=utf-8')
            response['Content-Disposition'] = f'attachment; filename="asistencias_nisira_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt"'
            
            return response
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)




# ===============================
# API: Estadísticas por sede
# ===============================
@csrf_exempt
def estadisticas_sede(request):
    """Obtener estadísticas detalladas de una sede específica"""
    if request.method == 'GET':
        try:
            id_sede = request.GET.get('id_sede')
            fecha_inicio = request.GET.get('fecha_inicio', '')
            fecha_fin = request.GET.get('fecha_fin', '')
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(request.user)
            
            if not id_sede:
                return JsonResponse({'status': 'error', 'message': 'ID_SEDE requerido'}, status=400)
            
            cursor = connection_portalaei.cursor()
            
            # Query base
            query = """
                SELECT 
                    COUNT(DISTINCT a.ID_ASISTENCIA) AS TOTAL_REGISTROS,
                    COUNT(DISTINCT a.ID_PERSONAL) AS TOTAL_PERSONAL,
                    COUNT(DISTINCT CAST(a.LOG_FECHA AS DATE)) AS DIAS_ACTIVOS,
                    COUNT(CASE WHEN a.HORA_INGRESO IS NOT NULL THEN 1 END) AS TOTAL_INGRESOS,
                    COUNT(CASE WHEN a.HORA_SALIDA IS NOT NULL THEN 1 END) AS TOTAL_SALIDAS
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                WHERE a.ID_SEDE = ?
            """
            query += exclusion_sql
            params = [id_sede] + exclusion_params
            
            if fecha_inicio:
                query += " AND CAST(a.LOG_FECHA AS DATE) >= ?"
                params.append(fecha_inicio)
            
            if fecha_fin:
                query += " AND CAST(a.LOG_FECHA AS DATE) <= ?"
                params.append(fecha_fin)
            
            cursor.execute(query, params)
            row = cursor.fetchone()
            
            estadisticas = {
                'TOTAL_REGISTROS': row[0] if row[0] else 0,
                'TOTAL_PERSONAL': row[1] if row[1] else 0,
                'DIAS_ACTIVOS': row[2] if row[2] else 0,
                'TOTAL_INGRESOS': row[3] if row[3] else 0,
                'TOTAL_SALIDAS': row[4] if row[4] else 0
            }
            
            cursor.close()
            return JsonResponse({'status': 'success', 'data': estadisticas})
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


# ===============================
# API: CRUD de Sedes
# ===============================
@method_decorator(csrf_exempt, name='dispatch')
class SedesCRUDView(View):
    """Vista para gestionar sedes (crear, leer, actualizar)"""
    
    def get(self, request, *args, **kwargs):
        """Obtener información de una sede específica"""
        try:
            id_sede = request.GET.get('id_sede')
            
            if not id_sede:
                return JsonResponse({'status': 'error', 'message': 'ID_SEDE requerido'}, status=400)
            
            cursor = connection_portalaei.cursor()
            cursor.execute("""
                SELECT ID_SEDE, NOMBRE_SEDE, IDEMPRESA
                FROM SEDES_MARCACIONES
                WHERE ID_SEDE = ?
            """, [id_sede])
            
            row = cursor.fetchone()
            
            if not row:
                cursor.close()
                return JsonResponse({'status': 'error', 'message': 'Sede no encontrada'}, status=404)
            
            sede = {
                'ID_SEDE': row[0],
                'NOMBRE_SEDE': row[1],
                'IDEMPRESA': row[2],
            }
            
            cursor.close()
            return JsonResponse({'status': 'success', 'data': sede})
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
    
    def post(self, request, *args, **kwargs):
        """Crear o actualizar una sede"""
        try:
            data = json.loads(request.body)
            id_sede = data.get('ID_SEDE')
            descripcion = data.get('NOMBRE_SEDE', '').strip()
            ubicacion = data.get('IDEMPRESA', '').strip()
            
            if not descripcion:
                return JsonResponse({'status': 'error', 'message': 'Descripción requerida'}, status=400)
            
            cursor = connection_portalaei.cursor()
            
            if id_sede:
                # Actualizar sede existente
                cursor.execute("""
                    UPDATE SEDE
                    SET NOMBRE_SEDE = ?, IDEMPRESA = ?
                    WHERE ID_SEDE = ?
                """, [descripcion, ubicacion, id_sede])
                connection_portalaei.commit()
                cursor.close()
                
                return JsonResponse({
                    'status': 'success', 
                    'message': 'Sede actualizada correctamente',
                    'id_sede': id_sede
                })
            else:
                # Crear nueva sede
                cursor.execute("""
                    INSERT INTO SEDES_MARCACIONES (NOMBRE_SEDE, IDEMPRESA)
                    OUTPUT INSERTED.ID_SEDE
                    VALUES (?, ?)
                """, [descripcion, ubicacion])
                
                nuevo_id = cursor.fetchone()[0]
                connection_portalaei.commit()
                cursor.close()
                
                return JsonResponse({
                    'status': 'success', 
                    'message': 'Sede creada correctamente',
                    'id_sede': nuevo_id
                })
                
        except Exception as e:
            connection_portalaei.rollback()
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


# ===============================
# Vista de Administración de Marcadores
# ===============================
class administracion_marcadores(TemplateView):
    template_name = 'MARCADORES/administracion.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        try:
            cursor = connection_portalaei.cursor()
            
            # Obtener estadísticas generales
            cursor.execute("""
                SELECT 
                    COUNT(*) AS TOTAL_MARCACIONES,
                    COUNT(DISTINCT ID_PERSONAL) AS TOTAL_PERSONAL,
                    MIN(LOG_FECHA) AS FECHA_MAS_ANTIGUA,
                    MAX(LOG_FECHA) AS FECHA_MAS_RECIENTE
                FROM ASISTENCIA
            """)
            
            stats = cursor.fetchone()
            if stats:
                context['total_marcaciones'] = stats[0]
                context['total_personal'] = stats[1]
                context['fecha_mas_antigua'] = stats[2]
                context['fecha_mas_reciente'] = stats[3]
            
            cursor.close()
        except Exception as e:
            context['error'] = str(e)
            
        return context


# ===============================
# API: Eliminar marcaciones por rango de fechas
# ===============================
@csrf_exempt
def eliminar_marcaciones(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            fecha_inicio = data.get('fecha_inicio', '').strip()
            fecha_fin = data.get('fecha_fin', '').strip()
            
            if not fecha_inicio or not fecha_fin:
                return JsonResponse({
                    'status': 'error',
                    'message': 'Debe especificar fecha de inicio y fin'
                }, status=400)
            
            cursor = connection_portalaei.cursor()
            
            # Primero contar cuántos registros se eliminarán
            cursor.execute("""
                SELECT COUNT(*) 
                FROM ASISTENCIA 
                WHERE CAST(LOG_FECHA AS DATE) BETWEEN ? AND ?
            """, [fecha_inicio, fecha_fin])
            
            count = cursor.fetchone()[0]
            
            if count == 0:
                cursor.close()
                return JsonResponse({
                    'status': 'warning',
                    'message': 'No se encontraron marcaciones en el rango especificado'
                })
            
            # Eliminar las marcaciones
            cursor.execute("""
                DELETE FROM ASISTENCIA 
                WHERE CAST(LOG_FECHA AS DATE) BETWEEN ? AND ?
            """, [fecha_inicio, fecha_fin])
            
            connection_portalaei.commit()
            cursor.close()
            
            return JsonResponse({
                'status': 'success',
                'message': f'Se eliminaron {count} marcaciones correctamente',
                'count': count
            })
            
        except Exception as e:
            connection_portalaei.rollback()
            return JsonResponse({
                'status': 'error',
                'message': f'Error al eliminar marcaciones: {str(e)}'
            }, status=500)
    
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)


# ===============================
# API: Obtener estadísticas por rango de fechas
# ===============================
@csrf_exempt
def estadisticas_rango(request):
    if request.method == 'GET':
        try:
            fecha_inicio = request.GET.get('fecha_inicio', '')
            fecha_fin = request.GET.get('fecha_fin', '')
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(request.user)
            
            if not fecha_inicio or not fecha_fin:
                return JsonResponse({
                    'status': 'error',
                    'message': 'Debe especificar fecha de inicio y fin'
                }, status=400)
            
            cursor = connection_portalaei.cursor()
            
            query = """
                SELECT 
                    COUNT(*) AS TOTAL,
                    COUNT(DISTINCT a.ID_PERSONAL) AS PERSONAL,
                    COUNT(DISTINCT a.ID_SEDE) AS SEDES
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                WHERE CAST(a.LOG_FECHA AS DATE) BETWEEN ? AND ?
            """
            query += exclusion_sql
            cursor.execute(query, [fecha_inicio, fecha_fin] + exclusion_params)
            
            stats = cursor.fetchone()
            cursor.close()
            
            return JsonResponse({
                'status': 'success',
                'data': {
                    'total_marcaciones': stats[0],
                    'total_personal': stats[1],
                    'total_sedes': stats[2]
                }
            })
            
        except Exception as e:
            return JsonResponse({
                'status': 'error',
                'message': str(e)
            }, status=500)

# ===============================
# Exportar a Excel
# ===============================
@csrf_exempt
def exportar_excel(request):
    if request.method == 'GET':
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment
            from django.http import HttpResponse
            
            
            fecha_inicio = request.GET.get('fecha_inicio', '')
            fecha_fin = request.GET.get('fecha_fin', '')
            empresa_filtro = request.GET.get('empresa', '')
            sede_filtro = request.GET.get('sede', '')
            exclusion_sql, exclusion_params = _marker_payroll_exclusion(request.user)
            
            cursor = connection_portalaei.cursor()
            
            query = """
                SELECT a.ID_ASISTENCIA, a.ID_PERSONAL, a.ID_SEDE, a.HORA_INGRESO, a.HORA_SALIDA, 
                       a.LOG_FECHA, a.ESTADO,
                       p.CODIGO_PERSONAL, p.NOMBRES, p.APELLIDOS, p.IDEMPRESA,
                       e.DESCRIPCION as EMPRESA_NOMBRE,
                       s.NOMBRE_SEDE as SEDE_NOMBRE
                FROM ASISTENCIA a
                INNER JOIN PERSONAL p ON a.ID_PERSONAL = p.ID_PERSONAL
                LEFT JOIN EMPRESA e ON p.IDEMPRESA = e.IDEMPRESA
                LEFT JOIN SEDES_MARCACIONES s ON a.ID_SEDE = s.ID_SEDE
                WHERE 1=1
            """
            query += exclusion_sql
            params = list(exclusion_params)
            
            if fecha_inicio and fecha_fin:
                query += " AND CAST(a.LOG_FECHA AS DATE) BETWEEN ? AND ?"
                params.append(fecha_inicio)
                params.append(fecha_fin)
            elif fecha_inicio:
                query += " AND CAST(a.LOG_FECHA AS DATE) >= ?"
                params.append(fecha_inicio)
            elif fecha_fin:
                query += " AND CAST(a.LOG_FECHA AS DATE) <= ?"
                params.append(fecha_fin)
            
            if empresa_filtro:
                query += " AND e.DESCRIPCION = ?"
                params.append(empresa_filtro)
            
            if sede_filtro:
                query += " AND a.ID_SEDE = ?"
                params.append(sede_filtro)
            
            query += " ORDER BY a.LOG_FECHA DESC, a.HORA_INGRESO DESC"
            
            cursor.execute(query, params)
            
            # Crear workbook
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Marcaciones"
            
            # Estilos
            header_font = Font(bold=True, color="FFFFFF")
            header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            center_alignment = Alignment(horizontal="center")
            
            # Headers
            headers = [
                'ID', 'Código', 'Nombres', 'Apellidos', 'Empresa', 'Sede',
                'Hora Ingreso', 'Hora Salida', 'Horas Trabajadas', 'Fecha', 'Estado'
            ]
            
            for col, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col, value=header)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = center_alignment
            
            # Datos
            row_num = 2
            for row in cursor.fetchall():
                hora_ingreso = row[3].strftime('%H:%M:%S') if row[3] else None
                hora_salida = row[4].strftime('%H:%M:%S') if row[4] else None
                log_fecha = row[5].strftime('%Y-%m-%d') if row[5] else None
                
                # Calcular estado y horas
                if hora_ingreso and hora_salida:
                    estado_texto = 'Completo'
                    try:
                        from datetime import datetime, timedelta
                        ingreso_dt = datetime.strptime(hora_ingreso, '%H:%M:%S')
                        salida_dt = datetime.strptime(hora_salida, '%H:%M:%S')
                        
                        if salida_dt < ingreso_dt:
                            salida_dt += timedelta(days=1)
                        
                        diferencia = salida_dt - ingreso_dt
                        horas = diferencia.total_seconds() / 3600
                        horas_trabajadas = f"{int(horas)}h {int((horas % 1) * 60)}m"
                    except:
                        horas_trabajadas = "Error"
                elif hora_ingreso and not hora_salida:
                    estado_texto = 'Incompleto'
                    horas_trabajadas = '-'
                else:
                    estado_texto = 'Sin datos'
                    horas_trabajadas = '-'
                
                data_row = [
                    row[0], row[7], row[8], row[9], row[11] or '-', row[12] or '-',
                    hora_ingreso or '-', hora_salida or '-', horas_trabajadas,
                    log_fecha, estado_texto
                ]
                
                for col, value in enumerate(data_row, 1):
                    ws.cell(row=row_num, column=col, value=value)
                
                row_num += 1
            
            # Ajustar ancho de columnas
            for column in ws.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except:
                        pass
                adjusted_width = min(max_length + 2, 50)
                ws.column_dimensions[column_letter].width = adjusted_width
            
            cursor.close()
            
            # Preparar respuesta
            response = HttpResponse(
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            )
            response['Content-Disposition'] = f'attachment; filename="marcaciones_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx"'
            
            wb.save(response)
            return response
            
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

# ===============================
# Función para actualizar estados basado en horas trabajadas
# ===============================
def actualizar_estados_completados(cursor):
    """
    Actualiza el estado de los registros de asistencia basado en las horas trabajadas.
    Marca como estado 2 (Completado) los registros con 6+ horas trabajadas.
    """
    try:
        # Obtener todos los registros con ingreso y salida que no estén marcados como completados
        cursor.execute("""
            SELECT ID_ASISTENCIA, HORA_INGRESO, HORA_SALIDA, ESTADO
            FROM ASISTENCIA 
            WHERE HORA_INGRESO IS NOT NULL 
            AND HORA_SALIDA IS NOT NULL 
            AND (ESTADO != 2 OR ESTADO IS NULL OR ESTADO = 1)
        """)
        
        registros_pendientes = cursor.fetchall()
        registros_actualizados = 0
        
        for registro in registros_pendientes:
            id_asistencia = registro[0]
            hora_ingreso = registro[1]
            hora_salida = registro[2]
            estado_actual = registro[3]
            
            try:
                from datetime import datetime, timedelta
                
                # Manejar diferentes tipos de datos para hora_ingreso
                if isinstance(hora_ingreso, str):
                    ingreso_dt = datetime.strptime(hora_ingreso, '%H:%M:%S')
                elif hasattr(hora_ingreso, 'hour'):  # datetime.time object
                    ingreso_dt = datetime.combine(datetime.today(), hora_ingreso)
                else:  # datetime object
                    ingreso_dt = hora_ingreso
                
                # Manejar diferentes tipos de datos para hora_salida
                if isinstance(hora_salida, str):
                    salida_dt = datetime.strptime(hora_salida, '%H:%M:%S')
                elif hasattr(hora_salida, 'hour'):  # datetime.time object
                    salida_dt = datetime.combine(datetime.today(), hora_salida)
                else:  # datetime object
                    salida_dt = hora_salida
                
                # Si la salida es menor que el ingreso, asumimos que cruzó medianoche
                if salida_dt.time() < ingreso_dt.time():
                    salida_dt += timedelta(days=1)
                
                # Calcular diferencia en horas
                diferencia = salida_dt - ingreso_dt
                horas_trabajadas = diferencia.total_seconds() / 3600
                
                # Si trabajó 6 horas o más, marcar como completado (estado = 2)
                if horas_trabajadas >= 6:
                    cursor.execute("""
                        UPDATE ASISTENCIA 
                        SET ESTADO = 2
                        WHERE ID_ASISTENCIA = ?
                    """, [id_asistencia])
                    registros_actualizados += 1
                    print(f"Registro {id_asistencia} actualizado a estado 2 (Completado) - {horas_trabajadas:.2f} horas (estado anterior: {estado_actual})")
                else:
                    print(f"Registro {id_asistencia} no califica para Completado - {horas_trabajadas:.2f} horas")
                
            except Exception as e:
                print(f"Error calculando horas para registro {id_asistencia}: {e}")
                print(f"Tipos de datos - Ingreso: {type(hora_ingreso)}, Salida: {type(hora_salida)}")
                continue
        
        print(f"Se actualizaron {registros_actualizados} de {len(registros_pendientes)} registros a estado 'Completado'")
        
        return registros_actualizados
        
    except Exception as e:
        print(f"Error en actualizar_estados_completados: {e}")
        return 0

# ===============================
# Endpoint para actualizar estados manualmente
# ===============================
@csrf_exempt
def actualizar_estados_manual(request):
    """Endpoint para actualizar manualmente todos los estados basado en horas trabajadas"""
    if request.method == 'POST':
        try:
            cursor = connection_portalaei.cursor()
            
            # Primero verificar cuántos registros hay pendientes
            cursor.execute("""
                SELECT COUNT(*)
                FROM ASISTENCIA 
                WHERE HORA_INGRESO IS NOT NULL 
                AND HORA_SALIDA IS NOT NULL 
                AND (ESTADO != 2 OR ESTADO IS NULL OR ESTADO = 1)
            """)
            total_pendientes = cursor.fetchone()[0]
            
            print(f"DEBUG: Total registros pendientes de revisión: {total_pendientes}")
            
            registros_actualizados = actualizar_estados_completados(cursor)
            
            # Asegurar que los cambios se confirmen
            connection_portalaei.commit()
            
            # Verificar cuántos registros quedaron pendientes después de la actualización
            cursor.execute("""
                SELECT COUNT(*)
                FROM ASISTENCIA 
                WHERE HORA_INGRESO IS NOT NULL 
                AND HORA_SALIDA IS NOT NULL 
                AND (ESTADO != 2 OR ESTADO IS NULL OR ESTADO = 1)
            """)
            pendientes_restantes = cursor.fetchone()[0]
            
            cursor.close()
            
            mensaje = f'Estados actualizados correctamente. {registros_actualizados} registros marcados como Completado de {total_pendientes} revisados. {pendientes_restantes} registros siguen pendientes (menos de 6 horas).'
            
            return JsonResponse({
                'status': 'success', 
                'message': mensaje,
                'registros_actualizados': registros_actualizados,
                'total_pendientes': total_pendientes,
                'pendientes_restantes': pendientes_restantes
            })
            
        except Exception as e:
            connection_portalaei.rollback()
            print(f"ERROR en actualizar_estados_manual: {e}")
            return JsonResponse({
                'status': 'error', 
                'message': f'Error al actualizar estados: {str(e)}'
            }, status=500)
    
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)


# ===============================
# Endpoint de debug para verificar estados
# ===============================
@csrf_exempt
def verificar_estados_debug(request):
    """Endpoint para verificar el estado actual de los registros"""
    if request.method == 'GET':
        try:
            cursor = connection_portalaei.cursor()
            
            # Contar registros por estado
            cursor.execute("""
                SELECT 
                    ESTADO,
                    COUNT(*) as CANTIDAD
                FROM ASISTENCIA 
                WHERE HORA_INGRESO IS NOT NULL 
                AND HORA_SALIDA IS NOT NULL
                GROUP BY ESTADO
                ORDER BY ESTADO
            """)
            
            estados = []
            for row in cursor.fetchall():
                estados.append({
                    'estado': row[0],
                    'cantidad': row[1]
                })
            
            # Obtener algunos registros de ejemplo con 6+ horas
            cursor.execute("""
                SELECT TOP 5
                    ID_ASISTENCIA, 
                    HORA_INGRESO, 
                    HORA_SALIDA, 
                    ESTADO,
                    LOG_FECHA
                FROM ASISTENCIA 
                WHERE HORA_INGRESO IS NOT NULL 
                AND HORA_SALIDA IS NOT NULL
                ORDER BY LOG_FECHA DESC
            """)
            
            ejemplos = []
            for row in cursor.fetchall():
                try:
                    from datetime import datetime, timedelta
                    
                    hora_ingreso = row[1]
                    hora_salida = row[2]
                    
                    # Calcular horas trabajadas
                    if isinstance(hora_ingreso, str):
                        ingreso_dt = datetime.strptime(hora_ingreso, '%H:%M:%S')
                    elif hasattr(hora_ingreso, 'hour'):
                        ingreso_dt = datetime.combine(datetime.today(), hora_ingreso)
                    else:
                        ingreso_dt = hora_ingreso
                    
                    if isinstance(hora_salida, str):
                        salida_dt = datetime.strptime(hora_salida, '%H:%M:%S')
                    elif hasattr(hora_salida, 'hour'):
                        salida_dt = datetime.combine(datetime.today(), hora_salida)
                    else:
                        salida_dt = hora_salida
                    
                    if salida_dt.time() < ingreso_dt.time():
                        salida_dt += timedelta(days=1)
                    
                    diferencia = salida_dt - ingreso_dt
                    horas = diferencia.total_seconds() / 3600
                    
                    ejemplos.append({
                        'id': row[0],
                        'ingreso': str(hora_ingreso),
                        'salida': str(hora_salida),
                        'estado': row[3],
                        'fecha': str(row[4]),
                        'horas_calculadas': round(horas, 2),
                        'califica_completado': horas >= 6
                    })
                    
                except Exception as e:
                    ejemplos.append({
                        'id': row[0],
                        'error': str(e)
                    })
            
            cursor.close()
            
            return JsonResponse({
                'status': 'success',
                'data': {
                    'estados_resumen': estados,
                    'ejemplos_registros': ejemplos
                }
            })
            
        except Exception as e:
            return JsonResponse({
                'status': 'error',
                'message': str(e)
            }, status=500)
    
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)
