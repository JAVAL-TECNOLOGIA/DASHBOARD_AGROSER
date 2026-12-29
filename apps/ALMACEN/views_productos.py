import json
import math
import re

from django.http import JsonResponse
from django.views import View
from django.views.generic import TemplateView

from apps.connection.connect_donluis import connection_donluis
from .views import OrdenCompraPermissionMixin


EMPRESA_NISIRA = '001'
RESPONSABLE_UTILIZADOS_ID = '000111'  # PALACIOS GLADYS (GPALACIOS)
RESPONSABLE_UTILIZADOS_NOMBRE = 'PALACIOS GLADYS'
ANIO_UTILIZADOS = 2026
ESTADOS_OC = {
    'PE': 'Pendiente',
    'V1': 'Visto Bueno',
    'AP': 'Aprobado',
    'AT': 'Atendido',
    'TP': 'Atendido Parcial',
    'AN': 'Anulado',
    'RE': 'Rechazado',
}
ALLOWED_PAGE_SIZES = (25, 50, 100)
SORT_SQL = {
    'codigo_asc': 'P.IDPRODUCTO ASC',
    'codigo_desc': 'P.IDPRODUCTO DESC',
    'descripcion_asc': 'P.DESCRIPCION ASC, P.IDPRODUCTO ASC',
    'descripcion_desc': 'P.DESCRIPCION DESC, P.IDPRODUCTO ASC',
    'grupo_asc': 'P.IDGRUPO ASC, P.IDSUBGRUPO ASC, P.IDPRODUCTO ASC',
    'fecha_desc': 'P.FECHACREACION DESC, P.IDPRODUCTO DESC',
    'uso_desc': 'UOC.OC_COUNT DESC, UOC.ULTIMA_OC DESC, P.IDPRODUCTO ASC',
    'uso_asc': 'UOC.OC_COUNT ASC, UOC.ULTIMA_OC ASC, P.IDPRODUCTO ASC',
}


def _clean_text(value):
    return str(value or '').strip()


def _normalize_upper(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().upper()


def _next_product_code(cursor, id_grupo, id_subgrupo, lock=False):
    prefix = f"{id_grupo.strip()}{id_subgrupo.strip()}"
    hint = 'WITH (UPDLOCK, HOLDLOCK)' if lock else 'WITH (NOLOCK)'
    cursor.execute(
        f"""
        SELECT ISNULL(MAX(TRY_CAST(SUBSTRING(RTRIM(IDPRODUCTO), 8, 6) AS INT)), 0) + 1
        FROM PRODUCTOS {hint}
        WHERE IDEMPRESA = ?
          AND LEN(RTRIM(IDPRODUCTO)) = 13
          AND LEFT(RTRIM(IDPRODUCTO), 7) = ?
          AND TRY_CAST(SUBSTRING(RTRIM(IDPRODUCTO), 8, 6) AS INT) IS NOT NULL
        """,
        [EMPRESA_NISIRA, prefix],
    )
    row = cursor.fetchone()
    siguiente = int((row[0] if row else 1) or 1)
    if siguiente > 999999:
        raise ValueError('Se agotó el correlativo de 6 dígitos para este grupo y subgrupo.')
    return f"{prefix}{siguiente:06d}", siguiente


def _parse_int(value, default, minimum=1, maximum=None):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    if parsed < minimum:
        return minimum
    if maximum is not None and parsed > maximum:
        return maximum
    return parsed


class ProductosView(OrdenCompraPermissionMixin, TemplateView):
    """Catálogo maestro de productos registrados en NISIRA ERP (solo lectura)."""

    template_name = 'ALMACEN/pages/productos.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['disable_page_loader'] = True
        context['disable_external_assets'] = True
        return context


class ProductosCatalogosView(OrdenCompraPermissionMixin, View):
    """Catálogos de grupos, subgrupos y unidades de medida desde NISIRA."""

    def get(self, request, *args, **kwargs):
        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT RTRIM(IDGRUPO), RTRIM(ISNULL(DESCRIPCION, '')), ISNULL(ESTADO, 1)
                    FROM GRUPOPRO WITH (NOLOCK)
                    WHERE IDEMPRESA = ?
                    ORDER BY IDGRUPO
                    """,
                    [EMPRESA_NISIRA],
                )
                grupos = [
                    {
                        'id': _clean_text(row[0]),
                        'descripcion': _clean_text(row[1]),
                        'estado': int(row[2] or 0) == 1,
                    }
                    for row in cursor.fetchall()
                ]

                cursor.execute(
                    """
                    SELECT RTRIM(IDGRUPO), RTRIM(IDSUBGRUPO), RTRIM(ISNULL(DESCRIPCION, '')), ISNULL(ESTADO, 1)
                    FROM SUBGRUPOS WITH (NOLOCK)
                    WHERE IDEMPRESA = ?
                    ORDER BY IDGRUPO, IDSUBGRUPO
                    """,
                    [EMPRESA_NISIRA],
                )
                subgrupos = [
                    {
                        'id_grupo': _clean_text(row[0]),
                        'id': _clean_text(row[1]),
                        'descripcion': _clean_text(row[2]),
                        'estado': int(row[3] or 0) == 1,
                    }
                    for row in cursor.fetchall()
                ]

                cursor.execute(
                    """
                    SELECT RTRIM(IDMEDIDA), RTRIM(ISNULL(DESCRIPCION, '')), RTRIM(ISNULL(NOMBRE_CORTO, ''))
                    FROM UNIMEDIDA WITH (NOLOCK)
                    WHERE IDEMPRESA = ?
                    ORDER BY DESCRIPCION
                    """,
                    [EMPRESA_NISIRA],
                )
                unidades = [
                    {
                        'id': _clean_text(row[0]),
                        'descripcion': _clean_text(row[1]),
                        'nombre_corto': _clean_text(row[2]),
                    }
                    for row in cursor.fetchall()
                ]

                fecha_ini = f'{ANIO_UTILIZADOS}-01-01'
                fecha_fin = f'{ANIO_UTILIZADOS + 1}-01-01'
                cursor.execute(
                    """
                    SELECT
                        RTRIM(ISNULL(P.IDGRUPO, '')),
                        RTRIM(ISNULL(G.DESCRIPCION, '')),
                        RTRIM(ISNULL(P.IDSUBGRUPO, '')),
                        RTRIM(ISNULL(S.DESCRIPCION, '')),
                        COUNT(DISTINCT DOC.IDPRODUCTO) AS prods_count,
                        COUNT(DISTINCT OC.IDCOMPRA) AS ocs_count
                    FROM ORDENCOMPRA OC WITH (NOLOCK)
                    INNER JOIN DORDENCOMPRA DOC WITH (NOLOCK)
                        ON DOC.IDEMPRESA = OC.IDEMPRESA AND DOC.IDCOMPRA = OC.IDCOMPRA
                    INNER JOIN PRODUCTOS P WITH (NOLOCK)
                        ON P.IDEMPRESA = DOC.IDEMPRESA AND P.IDPRODUCTO = DOC.IDPRODUCTO
                    LEFT JOIN GRUPOPRO G WITH (NOLOCK)
                        ON G.IDEMPRESA = P.IDEMPRESA AND G.IDGRUPO = P.IDGRUPO
                    LEFT JOIN SUBGRUPOS S WITH (NOLOCK)
                        ON S.IDEMPRESA = P.IDEMPRESA AND S.IDGRUPO = P.IDGRUPO AND S.IDSUBGRUPO = P.IDSUBGRUPO
                    WHERE OC.IDEMPRESA = ?
                      AND RTRIM(OC.IDRESPONSABLE) = ?
                      AND OC.FECHA >= ? AND OC.FECHA < ?
                      AND ISNULL(OC.IDESTADO, '') <> 'AN'
                    GROUP BY
                        RTRIM(ISNULL(P.IDGRUPO, '')),
                        RTRIM(ISNULL(G.DESCRIPCION, '')),
                        RTRIM(ISNULL(P.IDSUBGRUPO, '')),
                        RTRIM(ISNULL(S.DESCRIPCION, ''))
                    ORDER BY prods_count DESC, RTRIM(ISNULL(P.IDGRUPO, '')) ASC, RTRIM(ISNULL(P.IDSUBGRUPO, '')) ASC
                    """,
                    [EMPRESA_NISIRA, RESPONSABLE_UTILIZADOS_ID, fecha_ini, fecha_fin],
                )
                grupos_map = {}
                utilizados_subgrupos = []
                total_productos_uso = 0
                for row in cursor.fetchall():
                    idg = _clean_text(row[0])
                    gdesc = _clean_text(row[1])
                    ids = _clean_text(row[2])
                    sdesc = _clean_text(row[3])
                    pcnt = int(row[4] or 0)
                    ocnt = int(row[5] or 0)
                    total_productos_uso += pcnt
                    if idg not in grupos_map:
                        grupos_map[idg] = {'id': idg, 'descripcion': gdesc, 'count': 0}
                    grupos_map[idg]['count'] += pcnt
                    utilizados_subgrupos.append({
                        'id_grupo': idg,
                        'id': ids,
                        'descripcion': sdesc,
                        'count': pcnt,
                        'ocs_count': ocnt,
                    })

                utilizados_grupos = sorted(
                    grupos_map.values(),
                    key=lambda g: (-g['count'], g['id']),
                )

            return JsonResponse({
                'success': True,
                'grupos': grupos,
                'subgrupos': subgrupos,
                'unidades': unidades,
                'utilizados_grupos': utilizados_grupos,
                'utilizados_subgrupos': utilizados_subgrupos,
                'utilizados_meta': {
                    'responsable': RESPONSABLE_UTILIZADOS_NOMBRE,
                    'id_responsable': RESPONSABLE_UTILIZADOS_ID,
                    'anio': ANIO_UTILIZADOS,
                    'total_productos': total_productos_uso,
                    'total_grupos': len(utilizados_grupos),
                    'total_subgrupos': len(utilizados_subgrupos),
                },
            })
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudieron cargar los catálogos de NISIRA.'},
                status=503,
            )


class ProductosDataView(OrdenCompraPermissionMixin, View):
    """Listado paginado en servidor y KPIs del catálogo de productos NISIRA."""

    def get(self, request, *args, **kwargs):
        utilizados = _clean_text(request.GET.get('utilizados')).lower() in ('1', 'true', 'si', 'yes')
        grupo = _clean_text(request.GET.get('grupo'))
        subgrupo = _clean_text(request.GET.get('subgrupo'))
        uso = _clean_text(request.GET.get('uso')).upper()
        clasificacion = _clean_text(request.GET.get('clasificacion')).upper()
        estado = _clean_text(request.GET.get('estado', 'ACTIVO')).upper()
        buscar = _clean_text(request.GET.get('buscar'))[:120]
        sort_key = _clean_text(request.GET.get('sort'))
        if not sort_key:
            sort_key = 'uso_desc' if utilizados else 'codigo_asc'
        if not utilizados and sort_key in ('uso_desc', 'uso_asc'):
            sort_key = 'codigo_asc'
        order_by = SORT_SQL.get(sort_key, SORT_SQL['uso_desc'] if utilizados else SORT_SQL['codigo_asc'])

        page_size = _parse_int(request.GET.get('page_size'), 50, minimum=25, maximum=100)
        if page_size not in ALLOWED_PAGE_SIZES:
            page_size = 50
        page = _parse_int(request.GET.get('page'), 1, minimum=1)

        where_clauses = ['P.IDEMPRESA = ?']
        params = [EMPRESA_NISIRA]

        if grupo:
            where_clauses.append('RTRIM(P.IDGRUPO) = ?')
            params.append(grupo)
        if subgrupo:
            where_clauses.append('RTRIM(P.IDSUBGRUPO) = ?')
            params.append(subgrupo)

        if uso == 'COMPRA':
            where_clauses.append('ISNULL(P.para_compra, 0) = 1')
        elif uso == 'VENTA':
            where_clauses.append('ISNULL(P.PARA_VENTA, 0) = 1')
        elif uso == 'EXPORTACION':
            where_clauses.append('ISNULL(P.PARA_EXPORTACION, 0) = 1')

        if clasificacion == 'TERMINADO':
            where_clauses.append('ISNULL(P.ES_TERMINADO, 0) = 1')
        elif clasificacion == 'SERVICIO':
            where_clauses.append('ISNULL(P.ES_SERVICIO, 0) = 1')
        elif clasificacion == 'MATPRIMA':
            where_clauses.append('ISNULL(P.ES_MATPRIMA, 0) = 1')
        elif clasificacion == 'PROCESO':
            where_clauses.append('ISNULL(P.ES_PProceso, 0) = 1')

        if estado == 'ACTIVO':
            where_clauses.append('ISNULL(P.ESTADO, 0) = 1')
        elif estado == 'INACTIVO':
            where_clauses.append('ISNULL(P.ESTADO, 0) = 0')

        if buscar:
            like = '%' + buscar + '%'
            where_clauses.append(
                '(P.IDPRODUCTO LIKE ? OR P.DESCRIPCION LIKE ? OR ISNULL(P.NOMBRE_COMERCIAL, \'\') LIKE ?)'
            )
            params.extend([like, like, like])

        where_sql = ' AND '.join(where_clauses)

        cte_sql = ''
        cte_params = []
        uso_join = ''
        uso_select = '0 AS oc_count, NULL AS ultima_oc'
        if utilizados:
            cte_sql = """
                WITH UsoOC AS (
                    SELECT
                        DOC.IDPRODUCTO,
                        COUNT(DISTINCT OC.IDCOMPRA) AS OC_COUNT,
                        MAX(OC.FECHA) AS ULTIMA_OC
                    FROM ORDENCOMPRA OC WITH (NOLOCK)
                    INNER JOIN DORDENCOMPRA DOC WITH (NOLOCK)
                        ON DOC.IDEMPRESA = OC.IDEMPRESA AND DOC.IDCOMPRA = OC.IDCOMPRA
                    WHERE OC.IDEMPRESA = ?
                      AND RTRIM(OC.IDRESPONSABLE) = ?
                      AND OC.FECHA >= ? AND OC.FECHA < ?
                      AND ISNULL(OC.IDESTADO, '') <> 'AN'
                    GROUP BY DOC.IDPRODUCTO
                )
            """
            cte_params = [
                EMPRESA_NISIRA,
                RESPONSABLE_UTILIZADOS_ID,
                f'{ANIO_UTILIZADOS}-01-01',
                f'{ANIO_UTILIZADOS + 1}-01-01',
            ]
            uso_join = 'INNER JOIN UsoOC UOC ON UOC.IDPRODUCTO = P.IDPRODUCTO'
            uso_select = 'UOC.OC_COUNT AS oc_count, UOC.ULTIMA_OC AS ultima_oc'

        # KPIs siempre globales del alcance activo (no se encogen al filtrar)
        summary_sql = f"""
            {cte_sql}
            SELECT
                COUNT(*) AS total,
                ISNULL(SUM(CASE WHEN ISNULL(P.ESTADO, 0) = 1 THEN 1 ELSE 0 END), 0) AS activos,
                ISNULL(SUM(CASE WHEN ISNULL(P.para_compra, 0) = 1 THEN 1 ELSE 0 END), 0) AS para_compra,
                ISNULL(SUM(CASE WHEN ISNULL(P.PARA_VENTA, 0) = 1 THEN 1 ELSE 0 END), 0) AS para_venta,
                ISNULL(SUM(CASE WHEN ISNULL(P.PARA_EXPORTACION, 0) = 1 THEN 1 ELSE 0 END), 0) AS para_exportacion
            FROM PRODUCTOS P WITH (NOLOCK)
            {uso_join}
            WHERE P.IDEMPRESA = ?
        """

        count_sql = f"""
            {cte_sql}
            SELECT COUNT(*)
            FROM PRODUCTOS P WITH (NOLOCK)
            {uso_join}
            WHERE {where_sql}
        """

        data_sql = f"""
            {cte_sql}
            SELECT
                RTRIM(P.IDPRODUCTO) AS id_producto,
                RTRIM(ISNULL(P.IDGRUPO, '')) AS id_grupo,
                RTRIM(ISNULL(G.DESCRIPCION, '')) AS grupo_descripcion,
                RTRIM(ISNULL(P.IDSUBGRUPO, '')) AS id_subgrupo,
                RTRIM(ISNULL(S.DESCRIPCION, '')) AS subgrupo_descripcion,
                RTRIM(ISNULL(P.DESCRIPCION, '')) AS descripcion,
                RTRIM(ISNULL(P.NOMBRE_COMERCIAL, '')) AS nombre_comercial,
                RTRIM(ISNULL(P.IDMEDIDA, '')) AS um_principal,
                RTRIM(ISNULL(U1.DESCRIPCION, '')) AS um_principal_desc,
                RTRIM(ISNULL(P.IDMEDIDA_COMPRA, '')) AS um_compra,
                RTRIM(ISNULL(U2.DESCRIPCION, '')) AS um_compra_desc,
                RTRIM(ISNULL(P.IDMEDIDA_VENTA, '')) AS um_venta,
                RTRIM(ISNULL(U3.DESCRIPCION, '')) AS um_venta_desc,
                CAST(ISNULL(P.para_compra, 0) AS INT) AS para_compra,
                CAST(ISNULL(P.PARA_VENTA, 0) AS INT) AS para_venta,
                CAST(ISNULL(P.PARA_EXPORTACION, 0) AS INT) AS para_exportacion,
                CAST(ISNULL(P.ES_TERMINADO, 0) AS INT) AS es_terminado,
                CAST(ISNULL(P.ES_SERVICIO, 0) AS INT) AS es_servicio,
                CAST(ISNULL(P.ES_MATPRIMA, 0) AS INT) AS es_matprima,
                CAST(ISNULL(P.ES_PProceso, 0) AS INT) AS es_proceso,
                RTRIM(ISNULL(P.IDCLASECCOSTO, '')) AS id_clase_costo,
                RTRIM(ISNULL(CC.descripcion, '')) AS clase_costo_desc,
                CAST(ISNULL(P.ESTADO, 0) AS INT) AS estado,
                P.FECHACREACION AS fecha_creacion,
                {uso_select}
            FROM PRODUCTOS P WITH (NOLOCK)
            {uso_join}
            LEFT JOIN GRUPOPRO G WITH (NOLOCK)
                ON G.IDEMPRESA = P.IDEMPRESA AND G.IDGRUPO = P.IDGRUPO
            LEFT JOIN SUBGRUPOS S WITH (NOLOCK)
                ON S.IDEMPRESA = P.IDEMPRESA AND S.IDGRUPO = P.IDGRUPO AND S.IDSUBGRUPO = P.IDSUBGRUPO
            LEFT JOIN UNIMEDIDA U1 WITH (NOLOCK)
                ON U1.IDEMPRESA = P.IDEMPRESA AND U1.IDMEDIDA = P.IDMEDIDA
            LEFT JOIN UNIMEDIDA U2 WITH (NOLOCK)
                ON U2.IDEMPRESA = P.IDEMPRESA AND U2.IDMEDIDA = P.IDMEDIDA_COMPRA
            LEFT JOIN UNIMEDIDA U3 WITH (NOLOCK)
                ON U3.IDEMPRESA = P.IDEMPRESA AND U3.IDMEDIDA = P.IDMEDIDA_VENTA
            LEFT JOIN CLASESCCOSTO CC WITH (NOLOCK)
                ON CC.idempresa = P.IDEMPRESA AND CC.idclaseccosto = P.IDCLASECCOSTO
            WHERE {where_sql}
            ORDER BY {order_by}
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """

        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(summary_sql, cte_params + [EMPRESA_NISIRA])
                s_row = cursor.fetchone()
                summary = {
                    'total': int(s_row[0] or 0),
                    'activos': int(s_row[1] or 0),
                    'para_compra': int(s_row[2] or 0),
                    'para_venta': int(s_row[3] or 0),
                    'para_exportacion': int(s_row[4] or 0),
                }

                cursor.execute(count_sql, cte_params + params)
                total = int((cursor.fetchone() or [0])[0] or 0)

                total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
                if page > total_pages:
                    page = total_pages
                offset = (page - 1) * page_size

                cursor.execute(data_sql, cte_params + params + [offset, page_size])
                rows = cursor.fetchall()

            data = []
            for r in rows:
                fecha_creacion = ''
                if r[23]:
                    try:
                        fecha_creacion = r[23].strftime('%d/%m/%Y %H:%M')
                    except Exception:
                        fecha_creacion = str(r[23])[:16]
                ultima_oc = ''
                if r[25]:
                    try:
                        ultima_oc = r[25].strftime('%d/%m/%Y')
                    except Exception:
                        ultima_oc = str(r[25])[:10]
                data.append({
                    'codigo': _clean_text(r[0]),
                    'id_grupo': _clean_text(r[1]),
                    'grupo': _clean_text(r[2]),
                    'id_subgrupo': _clean_text(r[3]),
                    'subgrupo': _clean_text(r[4]),
                    'descripcion': _clean_text(r[5]),
                    'nombre_comercial': _clean_text(r[6]),
                    'um_principal': _clean_text(r[7]),
                    'um_principal_desc': _clean_text(r[8]),
                    'um_compra': _clean_text(r[9]),
                    'um_compra_desc': _clean_text(r[10]),
                    'um_venta': _clean_text(r[11]),
                    'um_venta_desc': _clean_text(r[12]),
                    'para_compra': bool(r[13]),
                    'para_venta': bool(r[14]),
                    'para_exportacion': bool(r[15]),
                    'es_terminado': bool(r[16]),
                    'es_servicio': bool(r[17]),
                    'es_matprima': bool(r[18]),
                    'es_proceso': bool(r[19]),
                    'id_clase_costo': _clean_text(r[20]),
                    'clase_costo': _clean_text(r[21]),
                    'estado': int(r[22] or 0) == 1,
                    'fecha_creacion': fecha_creacion,
                    'oc_count': int(r[24] or 0),
                    'ultima_oc': ultima_oc,
                })

            start = offset + 1 if total > 0 else 0
            end = min(offset + len(data), total)
            return JsonResponse({
                'success': True,
                'data': data,
                'summary': summary,
                'pagination': {
                    'page': page,
                    'page_size': page_size,
                    'total': total,
                    'total_pages': total_pages,
                    'start': start,
                    'end': end,
                },
            })
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudo consultar el catálogo de productos en NISIRA.'},
                status=503,
            )


class ProductoSiguienteCodigoView(OrdenCompraPermissionMixin, View):
    """Previsualiza el próximo código correlativo de 13 dígitos según la regla de NISIRA."""

    def get(self, request, *args, **kwargs):
        grupo = _clean_text(request.GET.get('grupo'))
        subgrupo = _clean_text(request.GET.get('subgrupo'))
        if not grupo or not subgrupo:
            return JsonResponse(
                {'success': False, 'message': 'Seleccione un grupo y un subgrupo válidos.'},
                status=400,
            )
        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM GRUPOPRO WITH (NOLOCK)
                    WHERE IDEMPRESA = ? AND RTRIM(IDGRUPO) = ?
                    """,
                    [EMPRESA_NISIRA, grupo],
                )
                if not cursor.fetchone()[0]:
                    return JsonResponse(
                        {'success': False, 'message': 'El grupo seleccionado no existe en NISIRA.'},
                        status=400,
                    )

                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM SUBGRUPOS WITH (NOLOCK)
                    WHERE IDEMPRESA = ? AND RTRIM(IDGRUPO) = ? AND RTRIM(IDSUBGRUPO) = ?
                    """,
                    [EMPRESA_NISIRA, grupo, subgrupo],
                )
                if not cursor.fetchone()[0]:
                    return JsonResponse(
                        {'success': False, 'message': 'El subgrupo no pertenece al grupo seleccionado.'},
                        status=400,
                    )

                codigo, correlativo = _next_product_code(cursor, grupo, subgrupo, lock=False)
                return JsonResponse({
                    'success': True,
                    'codigo': codigo,
                    'correlativo': correlativo,
                    'prefijo': f"{grupo}{subgrupo}",
                })
        except ValueError as exc:
            return JsonResponse({'success': False, 'message': str(exc)}, status=400)
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudo calcular el siguiente código en NISIRA.'},
                status=503,
            )


class ProductoCrearView(OrdenCompraPermissionMixin, View):
    """Registra un nuevo producto en NISIRA ERP con correlativo bloqueado y auditoría."""

    def post(self, request, *args, **kwargs):
        try:
            payload = json.loads((request.body or b'{}').decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'success': False, 'message': 'Solicitud JSON inválida.'}, status=400)

        id_grupo = _clean_text(payload.get('id_grupo'))
        id_subgrupo = _clean_text(payload.get('id_subgrupo'))
        descripcion = _normalize_upper(payload.get('descripcion'))
        nombre_comercial = _normalize_upper(payload.get('nombre_comercial'))
        um_principal = _normalize_upper(payload.get('um_principal'))
        um_compra = _normalize_upper(payload.get('um_compra'))
        um_venta = _normalize_upper(payload.get('um_venta'))
        para_compra = bool(payload.get('para_compra'))
        para_venta = bool(payload.get('para_venta'))
        para_exportacion = bool(payload.get('para_exportacion'))
        afecto_igv = bool(payload.get('afecto_igv', True if para_compra else False))
        usuario_dashboard = _clean_text(getattr(request.user, 'username', '')).upper()

        if not id_grupo:
            return JsonResponse({'success': False, 'message': 'Seleccione el grupo del producto.'}, status=400)
        if not id_subgrupo:
            return JsonResponse({'success': False, 'message': 'Seleccione el subgrupo del producto.'}, status=400)
        if len(descripcion) < 3:
            return JsonResponse({'success': False, 'message': 'La descripción debe tener al menos 3 caracteres.'}, status=400)
        if len(descripcion) > 240:
            return JsonResponse({'success': False, 'message': 'La descripción no puede superar los 240 caracteres.'}, status=400)
        if len(nombre_comercial) > 200:
            return JsonResponse({'success': False, 'message': 'El nombre comercial no puede superar los 200 caracteres.'}, status=400)
        if not um_principal:
            return JsonResponse({'success': False, 'message': 'Seleccione la unidad de medida principal.'}, status=400)
        if not (para_compra or para_venta or para_exportacion):
            return JsonResponse(
                {'success': False, 'message': 'Marque al menos un uso: Para compra, Para venta o Para exportación.'},
                status=400,
            )
        if not usuario_dashboard or len(usuario_dashboard) > 20:
            return JsonResponse(
                {'success': False, 'message': 'El usuario del portal no es válido para auditoría (máx. 20 caracteres).'},
                status=400,
            )

        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute('BEGIN TRANSACTION')
                try:
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM GRUPOPRO WITH (NOLOCK)
                        WHERE IDEMPRESA = ? AND RTRIM(IDGRUPO) = ? AND ISNULL(ESTADO, 1) = 1
                        """,
                        [EMPRESA_NISIRA, id_grupo],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError('El grupo seleccionado no existe o está inactivo en NISIRA.')

                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM SUBGRUPOS WITH (NOLOCK)
                        WHERE IDEMPRESA = ? AND RTRIM(IDGRUPO) = ? AND RTRIM(IDSUBGRUPO) = ? AND ISNULL(ESTADO, 1) = 1
                        """,
                        [EMPRESA_NISIRA, id_grupo, id_subgrupo],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError('El subgrupo no existe, está inactivo o no pertenece al grupo seleccionado.')

                    for label, code in (
                        ('principal', um_principal),
                        ('de compra', um_compra),
                        ('de venta', um_venta),
                    ):
                        if not code:
                            continue
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM UNIMEDIDA WITH (NOLOCK)
                            WHERE IDEMPRESA = ? AND RTRIM(IDMEDIDA) = ?
                            """,
                            [EMPRESA_NISIRA, code],
                        )
                        if not cursor.fetchone()[0]:
                            raise ValueError(f'La unidad de medida {label} ({code}) no existe en NISIRA.')

                    cursor.execute(
                        """
                        SELECT TOP 1 RTRIM(IDPRODUCTO)
                        FROM PRODUCTOS WITH (UPDLOCK, HOLDLOCK)
                        WHERE IDEMPRESA = ?
                          AND RTRIM(IDGRUPO) = ?
                          AND RTRIM(IDSUBGRUPO) = ?
                          AND ISNULL(ESTADO, 0) = 1
                          AND RTRIM(UPPER(ISNULL(DESCRIPCION, ''))) = ?
                        """,
                        [EMPRESA_NISIRA, id_grupo, id_subgrupo, descripcion],
                    )
                    dup = cursor.fetchone()
                    if dup:
                        cursor.execute('ROLLBACK TRANSACTION')
                        return JsonResponse(
                            {
                                'success': False,
                                'message': f'Ya existe un producto activo con esa descripción en este subgrupo (código {dup[0]}).',
                                'codigo_existente': _clean_text(dup[0]),
                            },
                            status=409,
                        )

                    id_producto, _ = _next_product_code(cursor, id_grupo, id_subgrupo, lock=True)
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM PRODUCTOS WITH (UPDLOCK, HOLDLOCK)
                        WHERE IDEMPRESA = ? AND RTRIM(IDPRODUCTO) = ?
                        """,
                        [EMPRESA_NISIRA, id_producto],
                    )
                    if cursor.fetchone()[0]:
                        raise ValueError(f'El código generado {id_producto} ya existe. Intente nuevamente.')

                    cursor.execute(
                        """
                        INSERT INTO PRODUCTOS (
                            IDEMPRESA, IDPRODUCTO, IDGRUPO, IDSUBGRUPO,
                            DESCRIPCION, NOMBRE_COMERCIAL,
                            IDMEDIDA, IDMEDIDA_COMPRA, IDMEDIDA_VENTA,
                            para_compra, PARA_VENTA, PARA_EXPORTACION,
                            ESTADO, SINCRONIZA, FECHACREACION,
                            IDTIPOCATALOGO, tipo_valorizacion, TIPO_PROCESO_ORIGEN,
                            FACTOR_U2, UM_PARAREPORTE, compania, TIPO_USO,
                            REVISADO, ES_PProceso, ES_MATPRIMA, ES_FLETE,
                            ES_HORMONA, mas_ccosto, ES_INDDRAWBACK, es_ganado,
                            UM2_FORMULA, MRPCompraLote, PARA_PVENTA,
                            IDVARIEDAD, IDBIEN_PER, idespecie
                        )
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,GETDATE(),?,?,?,?,?,?,?,0,0,0,0,0,0,0,0,0,0,0,'','','')
                        """,
                        [
                            EMPRESA_NISIRA,
                            id_producto,
                            id_grupo,
                            id_subgrupo,
                            descripcion,
                            nombre_comercial or None,
                            um_principal,
                            um_compra or None,
                            um_venta or None,
                            1 if para_compra else 0,
                            1 if para_venta else 0,
                            1 if para_exportacion else 0,
                            1,
                            'N',
                            '003',
                            'A',
                            'P',
                            1,
                            1,
                            1,
                            1,
                        ],
                    )

                    if afecto_igv:
                        cursor.execute(
                            """
                            INSERT INTO PRODUCTO_IMPUESTO (IDEMPRESA, IDPRODUCTO, IDIMPUESTO, FECHACREACION)
                            VALUES (?, ?, ?, GETDATE())
                            """,
                            [EMPRESA_NISIRA, id_producto, '001'],
                        )

                    cursor.execute("SELECT dbo.DEVUELVE_ID(?)", ['LOG'])
                    fila_idlog = cursor.fetchone()
                    idlog = _clean_text(fila_idlog[0] if fila_idlog else '')
                    if idlog:
                        idtabla = f"{EMPRESA_NISIRA}{id_producto}"
                        cursor.execute(
                            """
                            INSERT INTO LOGTABLAS (
                                IDEMPRESA, IDLOG, ITEM, TABLA, IDCAMPO, CAMPOCLAVE,
                                IDTABLA, EVENTO, VALORANTERIOR, VALORACTUAL,
                                IDUSUARIO, MAQUINA, FECHACREACION, VENTANA
                            )
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,GETDATE(),?)
                            """,
                            [
                                EMPRESA_NISIRA,
                                idlog,
                                '0001',
                                'Productos',
                                None,
                                'IDEMPRESA+ IDPRODUCTO',
                                idtabla,
                                'NUEVO',
                                None,
                                '',
                                usuario_dashboard,
                                'JAVAL-AGRO',
                                'mnt_productos',
                            ],
                        )

                    cursor.execute('COMMIT TRANSACTION')
                except Exception:
                    cursor.execute('ROLLBACK TRANSACTION')
                    raise

            return JsonResponse(
                {
                    'success': True,
                    'message': f'Producto {id_producto} creado correctamente en NISIRA.',
                    'codigo': id_producto,
                },
                status=201,
            )
        except ValueError as exc:
            return JsonResponse({'success': False, 'message': str(exc)}, status=400)
        except Exception as exc:
            return JsonResponse(
                {'success': False, 'message': 'NISIRA rechazó el registro del producto. No se guardó ningún dato. Detalle: ' + str(exc)},
                status=500,
            )


class ProductoOrdenesCompraView(OrdenCompraPermissionMixin, View):
    """Lista las órdenes de compra de Gladys 2026 asociadas a un producto."""

    def get(self, request, codigo, *args, **kwargs):
        codigo = _clean_text(codigo)
        if not codigo:
            return JsonResponse({'success': False, 'message': 'Código de producto inválido.'}, status=400)

        fecha_ini = f'{ANIO_UTILIZADOS}-01-01'
        fecha_fin = f'{ANIO_UTILIZADOS + 1}-01-01'

        sql = """
            SELECT
                RTRIM(OC.IDCOMPRA) AS id_compra,
                RTRIM(ISNULL(OC.SERIE, '')) AS serie,
                RTRIM(ISNULL(OC.NUMERO, '')) AS numero,
                OC.FECHA AS fecha,
                RTRIM(ISNULL(CP.RAZON_SOCIAL, '')) AS proveedor,
                RTRIM(ISNULL(CP.RUC, '')) AS ruc,
                RTRIM(ISNULL(DOC.IDMEDIDA, '')) AS um,
                DOC.CANTIDAD AS cantidad,
                DOC.PRECIO_UNITARIO AS precio_unitario,
                DOC.TOTAL AS total,
                RTRIM(ISNULL(M.DESCRIPCION, '')) AS moneda,
                RTRIM(ISNULL(OC.IDESTADO, '')) AS codigo_estado,
                RTRIM(ISNULL(E.DESCRIPCION, '')) AS estado_desc
            FROM ORDENCOMPRA OC WITH (NOLOCK)
            INNER JOIN DORDENCOMPRA DOC WITH (NOLOCK)
                ON DOC.IDEMPRESA = OC.IDEMPRESA AND DOC.IDCOMPRA = OC.IDCOMPRA
            LEFT JOIN CLIEPROV CP WITH (NOLOCK)
                ON CP.IDEMPRESA = OC.IDEMPRESA AND CP.IDCLIEPROV = OC.IDCLIEPROV
            LEFT JOIN MONEDAS M WITH (NOLOCK)
                ON M.IDMONEDA = OC.IDMONEDA
            LEFT JOIN ESTADOS E WITH (NOLOCK)
                ON E.IDESTADO = OC.IDESTADO
            WHERE OC.IDEMPRESA = ?
              AND RTRIM(OC.IDRESPONSABLE) = ?
              AND OC.FECHA >= ? AND OC.FECHA < ?
              AND ISNULL(OC.IDESTADO, '') <> 'AN'
              AND RTRIM(DOC.IDPRODUCTO) = ?
            ORDER BY OC.FECHA DESC, OC.SERIE DESC, TRY_CAST(OC.NUMERO AS BIGINT) DESC, DOC.ITEM ASC
        """

        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(sql, [EMPRESA_NISIRA, RESPONSABLE_UTILIZADOS_ID, fecha_ini, fecha_fin, codigo])
                rows = cursor.fetchall()
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudieron consultar las órdenes de compra en NISIRA.'},
                status=503,
            )

        data = []
        for r in rows:
            serie = _clean_text(r[1])
            numero = _clean_text(r[2])
            documento = f'{serie}-{numero}'.strip('-')
            fecha_str = ''
            if r[3]:
                try:
                    fecha_str = r[3].strftime('%d/%m/%Y')
                except Exception:
                    fecha_str = str(r[3])[:10]
            moneda_txt = _clean_text(r[10]).upper()
            moneda_simbolo = 'US$' if ('DOL' in moneda_txt or 'US' in moneda_txt) else 'S/'
            cod_est = _clean_text(r[11])
            data.append({
                'id': _clean_text(r[0]),
                'serie': serie,
                'numero': numero,
                'documento': documento,
                'fecha': fecha_str,
                'proveedor': _clean_text(r[4]),
                'ruc': _clean_text(r[5]),
                'um': _clean_text(r[6]),
                'cantidad': float(r[7] or 0),
                'precio_unitario': float(r[8] or 0),
                'total': float(r[9] or 0),
                'moneda_simbolo': moneda_simbolo,
                'codigo_estado': cod_est,
                'estado': ESTADOS_OC.get(cod_est, _clean_text(r[12]) or cod_est),
            })

        return JsonResponse({
            'success': True,
            'codigo': codigo,
            'anio': ANIO_UTILIZADOS,
            'responsable': RESPONSABLE_UTILIZADOS_NOMBRE,
            'total': len(data),
            'data': data,
        })
