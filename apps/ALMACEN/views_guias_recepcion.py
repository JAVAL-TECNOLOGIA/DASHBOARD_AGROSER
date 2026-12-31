import json
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.http import JsonResponse
from django.utils.dateparse import parse_date
from django.views import View

from apps.connection.connect_donluis import connection_donluis
from .views import OrdenCompraPermissionMixin


EMPRESA_NISIRA = '001'
EMISOR_DEFAULT = '001'
OPERACION_DEFAULT = 'IALM'
MOTIVO_DEFAULT = 'I01'
DOCUMENTO_DEFAULT = 'GRC'
SERIE_DEFAULT = '0001'
RESPONSABLE_GLADYS_ID = '000111'

DOCS_PROVEEDOR = [
    ['FAC', 'Factura'],
    ['BOL', 'Boleta'],
    ['GPF', 'Guía / Doc. proveedor'],
]
DOCS_PROVEEDOR_SET = {d[0] for d in DOCS_PROVEEDOR}

DOCS_REMISION = [
    ['REM', 'Guía de Remisión'],
    ['FAC', 'Factura'],
]
DOCS_REMISION_SET = {d[0] for d in DOCS_REMISION}


def _clean(value):
    return str(value).strip() if value is not None else ''


def _to_decimal(value, default=Decimal('0')):
    try:
        return Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        return default


def _next_grc_numero(cursor, lock=False):
    hint = 'WITH (UPDLOCK, HOLDLOCK)' if lock else 'WITH (NOLOCK)'
    cursor.execute(
        f"""
        SELECT ISNULL(MAX(TRY_CAST(NUMERO AS INT)), 0)
        FROM NUMEMISOR {hint}
        WHERE IDEMPRESA = ? AND IDEMISOR = ? AND IDDOCUMENTO = ? AND SERIE = ?
        """,
        [EMPRESA_NISIRA, EMISOR_DEFAULT, DOCUMENTO_DEFAULT, SERIE_DEFAULT],
    )
    num_emisor = int((cursor.fetchone() or [0])[0] or 0)

    cursor.execute(
        f"""
        SELECT ISNULL(MAX(TRY_CAST(NUMERO AS INT)), 0)
        FROM INGRESOSALIDAALM {hint}
        WHERE IDEMPRESA = ? AND IDDOCUMENTO = ? AND SERIE = ?
        """,
        [EMPRESA_NISIRA, DOCUMENTO_DEFAULT, SERIE_DEFAULT],
    )
    max_tabla = int((cursor.fetchone() or [0])[0] or 0)

    siguiente = max(num_emisor, max_tabla + 1)
    if siguiente < 1:
        siguiente = 1
    return f'{siguiente:07d}', siguiente


def _next_num_operacion(cursor, periodo, lock=False):
    hint = 'WITH (UPDLOCK, HOLDLOCK)' if lock else 'WITH (NOLOCK)'
    cursor.execute(
        f"""
        SELECT ISNULL(MAX(TRY_CAST(NUMOPERACION AS INT)), 0) + 1
        FROM INGRESOSALIDAALM {hint}
        WHERE IDEMPRESA = ? AND IDEMISOR = ? AND PERIODO = ? AND IDOPERACION = ?
        """,
        [EMPRESA_NISIRA, EMISOR_DEFAULT, periodo, OPERACION_DEFAULT],
    )
    siguiente = int((cursor.fetchone() or [1])[0] or 1)
    return f'{siguiente:010d}', siguiente


def _calc_precio_neto_sin_igv(cantidad_oc, precio_unit, precio_unit_dscto, subtotal_con_dscto):
    cant = _to_decimal(cantidad_oc)
    sub = _to_decimal(subtotal_con_dscto)
    p_dscto = _to_decimal(precio_unit_dscto)
    p_unit = _to_decimal(precio_unit)
    if cant > 0 and sub > 0:
        return (sub / cant).quantize(Decimal('0.000001'), ROUND_HALF_UP)
    if p_dscto > 0:
        return p_dscto.quantize(Decimal('0.000001'), ROUND_HALF_UP)
    return p_unit.quantize(Decimal('0.000001'), ROUND_HALF_UP)


class GuiaRecepcionCatalogosView(OrdenCompraPermissionMixin, View):
    """Catálogos vigentes de NISIRA para el formulario de creación de Guía de Recepción."""

    def get(self, request, *args, **kwargs):
        hoy = date.today()
        periodo = hoy.strftime('%Y%m')
        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT RTRIM(IDSUCURSAL), RTRIM(ISNULL(DESCRIPCION, ''))
                    FROM SUCURSALES WITH (NOLOCK)
                    WHERE IDEMPRESA = ? AND ISNULL(DESCRIPCION, '') <> ''
                    ORDER BY DESCRIPCION
                    """,
                    [EMPRESA_NISIRA],
                )
                sucursales = [[_clean(r[0]), _clean(r[1])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT RTRIM(IDALMACEN), RTRIM(ISNULL(DESCRIPCION, '')), RTRIM(IDSUCURSAL)
                    FROM ALMACENES WITH (NOLOCK)
                    WHERE IDEMPRESA = ? AND ISNULL(DESCRIPCION, '') <> ''
                    ORDER BY IDSUCURSAL, DESCRIPCION
                    """,
                    [EMPRESA_NISIRA],
                )
                almacenes = [[_clean(r[0]), _clean(r[1]), _clean(r[2])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT RTRIM(IDMOTIVO), RTRIM(ISNULL(DESCRIPCION, ''))
                    FROM MOTIVOS WITH (NOLOCK)
                    WHERE ISNULL(ESTADO, 1) = 1
                      AND (RTRIM(IDMOTIVO) = ? OR RTRIM(ISNULL(TIPO_MOTIVO, '')) = 'I')
                      AND RTRIM(ISNULL(DESCRIPCION, '')) <> ''
                    ORDER BY CASE WHEN RTRIM(IDMOTIVO) = ? THEN 0 ELSE 1 END, RTRIM(IDMOTIVO)
                    """,
                    [MOTIVO_DEFAULT, MOTIVO_DEFAULT],
                )
                motivos = [[_clean(r[0]), _clean(r[1])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT RTRIM(IDRESPONSABLE), RTRIM(ISNULL(NOMBRE, '')), RTRIM(ISNULL(IDUSUARIO, ''))
                    FROM RESPONSABLE WITH (NOLOCK)
                    WHERE ISNULL(NOMBRE, '') <> ''
                    ORDER BY CASE WHEN RTRIM(IDRESPONSABLE) = ? THEN 0 ELSE 1 END, NOMBRE
                    """,
                    [RESPONSABLE_GLADYS_ID],
                )
                responsables = [[_clean(r[0]), _clean(r[1]), _clean(r[2])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT RTRIM(IDMONEDA), RTRIM(ISNULL(DESCRIPCION, ''))
                    FROM MONEDAS WITH (NOLOCK)
                    WHERE IDMONEDA IN ('01', '02')
                    ORDER BY IDMONEDA
                    """
                )
                monedas = [[_clean(r[0]), _clean(r[1])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT RTRIM(IDCONSUMIDOR), RTRIM(ISNULL(DESCRIPCION, ''))
                    FROM CONSUMIDOR WITH (NOLOCK)
                    WHERE IDEMPRESA = ? AND ISNULL(DESCRIPCION, '') <> ''
                    ORDER BY IDCONSUMIDOR
                    """,
                    [EMPRESA_NISIRA],
                )
                consumidores = [[_clean(r[0]), _clean(r[1])] for r in cursor.fetchall()]

                cursor.execute(
                    """
                    WITH OCsAP AS (
                        SELECT RTRIM(OC.IDCLIEPROV) AS idprov, COUNT(*) AS ocs_ap
                        FROM ORDENCOMPRA OC WITH (NOLOCK)
                        WHERE OC.IDEMPRESA = ?
                          AND RTRIM(ISNULL(OC.IDESTADO, '')) IN ('AP', 'TP')
                        GROUP BY RTRIM(OC.IDCLIEPROV)
                    )
                    SELECT
                        RTRIM(CP.IDCLIEPROV),
                        RTRIM(ISNULL(CP.RAZON_SOCIAL, '')),
                        RTRIM(ISNULL(CP.RUC, '')),
                        ISNULL(O.ocs_ap, 0) AS ocs_ap
                    FROM CLIEPROV CP WITH (NOLOCK)
                    LEFT JOIN OCsAP O ON O.idprov = RTRIM(CP.IDCLIEPROV)
                    WHERE CP.IDEMPRESA = ?
                      AND ISNULL(CP.RAZON_SOCIAL, '') <> ''
                    ORDER BY CASE WHEN ISNULL(O.ocs_ap, 0) > 0 THEN 0 ELSE 1 END,
                             ISNULL(O.ocs_ap, 0) DESC,
                             CP.RAZON_SOCIAL ASC
                    """,
                    [EMPRESA_NISIRA, EMPRESA_NISIRA],
                )
                proveedores = [
                    [_clean(r[0]), _clean(r[1]), _clean(r[2]), int(r[3] or 0)]
                    for r in cursor.fetchall()
                ]

                siguiente_numero, _ = _next_grc_numero(cursor, lock=False)
                siguiente_operacion, _ = _next_num_operacion(cursor, periodo, lock=False)

                cursor.execute(
                    """
                    SELECT TOP 1 T_VENTA, FECHA
                    FROM TCAMBIO WITH (NOLOCK)
                    WHERE CAST(FECHA AS date) <= ? AND T_VENTA > 0
                    ORDER BY FECHA DESC
                    """,
                    [hoy.strftime('%Y%m%d')],
                )
                tc_row = cursor.fetchone()
                tipo_cambio = float(tc_row[0]) if tc_row and tc_row[0] else 0.0
                tc_fecha = tc_row[1].strftime('%d/%m/%Y') if tc_row and tc_row[1] else ''

            return JsonResponse({
                'success': True,
                'data': {
                    'sucursales': sucursales,
                    'almacenes': almacenes,
                    'motivos': motivos,
                    'responsables': responsables,
                    'monedas': monedas,
                    'consumidores': consumidores,
                    'proveedores': proveedores,
                    'docs_proveedor': DOCS_PROVEEDOR,
                    'docs_remision': DOCS_REMISION,
                    'defaults': {
                        'emisor': EMISOR_DEFAULT,
                        'emisor_desc': 'PTO. EMISIÓN',
                        'operacion': OPERACION_DEFAULT,
                        'operacion_desc': 'INGRESOS A ALMACÉN',
                        'motivo': MOTIVO_DEFAULT,
                        'documento': DOCUMENTO_DEFAULT,
                        'serie': SERIE_DEFAULT,
                        'responsable': RESPONSABLE_GLADYS_ID,
                        'sucursal': '028',
                        'almacen': '030',
                        'moneda': '01',
                        'doc_proveedor_tipo': 'FAC',
                        'guia_remision_tipo': 'REM',
                        'fecha': hoy.strftime('%Y-%m-%d'),
                        'periodo': periodo,
                    },
                    'correlativos': {
                        'numero': siguiente_numero,
                        'numoperacion': siguiente_operacion,
                    },
                    'tipo_cambio': tipo_cambio,
                    'tipo_cambio_fecha': tc_fecha,
                },
            })
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudieron cargar los catálogos de NISIRA para Guías de Recepción.'},
                status=503,
            )


class GuiaRecepcionTipoCambioView(OrdenCompraPermissionMixin, View):
    """Obtiene el tipo de cambio venta y el correlativo interno IALM para una fecha."""

    def get(self, request, *args, **kwargs):
        fecha = parse_date(_clean(request.GET.get('fecha'))) or date.today()
        periodo = fecha.strftime('%Y%m')
        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT TOP 1 T_VENTA, FECHA
                    FROM TCAMBIO WITH (NOLOCK)
                    WHERE CAST(FECHA AS date) <= ? AND T_VENTA > 0
                    ORDER BY FECHA DESC
                    """,
                    [fecha.strftime('%Y%m%d')],
                )
                row = cursor.fetchone()
                numoperacion, _ = _next_num_operacion(cursor, periodo, lock=False)
            if not row:
                return JsonResponse(
                    {'success': False, 'message': 'No existe tipo de cambio registrado para la fecha seleccionada.'},
                    status=404,
                )
            return JsonResponse({
                'success': True,
                'tipo_cambio': float(row[0]),
                'fecha_tc': row[1].strftime('%d/%m/%Y') if row[1] else '',
                'periodo': periodo,
                'numoperacion': numoperacion,
            })
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudo consultar el tipo de cambio en NISIRA.'},
                status=503,
            )


class GuiaRecepcionOrdenesAprobadasView(OrdenCompraPermissionMixin, View):
    """Lista estrictamente las Órdenes de Compra en estado APROBADO (AP) de un proveedor."""

    def get(self, request, *args, **kwargs):
        proveedor = _clean(request.GET.get('proveedor'))
        if not proveedor:
            return JsonResponse(
                {'success': False, 'message': 'Seleccione un proveedor válido.'},
                status=400,
            )

        sql = """
            SELECT
                RTRIM(OC.IDCOMPRA) AS id_compra,
                RTRIM(ISNULL(OC.SERIE, '')) AS serie,
                RTRIM(ISNULL(OC.NUMERO, '')) AS numero,
                OC.FECHA AS fecha_oc,
                RTRIM(ISNULL(OC.IDMONEDA, '01')) AS id_moneda,
                RTRIM(ISNULL(M.DESCRIPCION, '')) AS moneda_desc,
                ISNULL(OC.CONIGV, 0) AS con_igv,
                ISNULL(OC.SUBTOTALCONDSCTO, 0) AS subtotal_oc,
                ISNULL(OC.TOTAL, 0) AS total_oc,
                RTRIM(ISNULL(OC.IDSUCURSAL, '')) AS id_sucursal,
                RTRIM(ISNULL(OC.IDALMACEN, '')) AS id_almacen,
                RTRIM(DOC.ITEM) AS item,
                RTRIM(ISNULL(DOC.IDPRODUCTO, '')) AS id_producto,
                RTRIM(ISNULL(DOC.DESCRIPCION, '')) AS descripcion,
                RTRIM(ISNULL(DOC.IDMEDIDA, '')) AS um,
                ISNULL(DOC.CANTIDAD, 0) AS cant_oc,
                ISNULL(DOC.PRECIO_UNITARIO, 0) AS precio_unit,
                ISNULL(DOC.PRECIO_UNITARIODSCTO, 0) AS precio_unit_dscto,
                ISNULL(DOC.SUBTOTALCONDSCTO, 0) AS subtotal_item,
                RTRIM(ISNULL(DOC.IDCONSUMIDOR, '')) AS id_consumidor,
                RTRIM(ISNULL(C.DESCRIPCION, '')) AS consumidor_desc,
                ISNULL((
                    SELECT SUM(ISNULL(D.CANTIDAD, 0))
                    FROM DINGRESOSALIDAALM D WITH (NOLOCK)
                    INNER JOIN INGRESOSALIDAALM I WITH (NOLOCK)
                        ON I.IDEMPRESA = D.IDEMPRESA
                       AND I.IDINGRESOSALIDAALM = D.IDINGRESOSALIDAALM
                    WHERE D.IDEMPRESA = OC.IDEMPRESA
                      AND RTRIM(ISNULL(D.TABLAREF, '')) = 'ORDENCOMPRA'
                      AND RTRIM(D.IDREFERENCIA) = RTRIM(OC.IDCOMPRA)
                      AND RTRIM(D.ITEMREF) = RTRIM(DOC.ITEM)
                      AND ISNULL(I.IDESTADO, '') <> 'AN'
                ), 0) AS ya_recibido,
                (
                    SELECT TOP 1 RTRIM(MC.idmovcomprometido)
                    FROM MOVCOMPROMETIDO MC WITH (NOLOCK)
                    WHERE MC.idempresa = OC.IDEMPRESA
                      AND RTRIM(MC.idcompra) = RTRIM(OC.IDCOMPRA)
                      AND RTRIM(MC.itemcompra) = RTRIM(DOC.ITEM)
                      AND RTRIM(ISNULL(MC.factor, '')) = '1'
                    ORDER BY MC.fechacreacion DESC
                ) AS id_mov_comp,
                RTRIM(ISNULL(OC.IDESTADO, '')) AS id_estado
            FROM ORDENCOMPRA OC WITH (NOLOCK)
            INNER JOIN DORDENCOMPRA DOC WITH (NOLOCK)
                ON DOC.IDEMPRESA = OC.IDEMPRESA AND DOC.IDCOMPRA = OC.IDCOMPRA
            LEFT JOIN MONEDAS M WITH (NOLOCK)
                ON M.IDMONEDA = OC.IDMONEDA
            LEFT JOIN CONSUMIDOR C WITH (NOLOCK)
                ON C.IDEMPRESA = DOC.IDEMPRESA AND C.IDCONSUMIDOR = DOC.IDCONSUMIDOR
            WHERE OC.IDEMPRESA = ?
              AND RTRIM(OC.IDCLIEPROV) = ?
              AND RTRIM(ISNULL(OC.IDESTADO, '')) IN ('AP', 'TP')
            ORDER BY OC.FECHA DESC, OC.SERIE DESC, TRY_CAST(OC.NUMERO AS BIGINT) DESC, DOC.ITEM ASC
        """

        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute(sql, [EMPRESA_NISIRA, proveedor])
                rows = cursor.fetchall()
        except Exception:
            return JsonResponse(
                {'success': False, 'message': 'No se pudieron consultar las órdenes aprobadas del proveedor.'},
                status=503,
            )

        ocs_map = {}
        for r in rows:
            id_compra = _clean(r[0])
            cant_oc = _to_decimal(r[15])
            ya_recibido = _to_decimal(r[21])
            pendiente = cant_oc - ya_recibido
            if pendiente <= 0:
                continue

            if id_compra not in ocs_map:
                serie = _clean(r[1])
                numero = _clean(r[2])
                fecha_oc = r[3]
                ocs_map[id_compra] = {
                    'id': id_compra,
                    'serie': serie,
                    'numero': numero,
                    'documento': f'OCO {serie}-{numero}'.strip(),
                    'fecha': fecha_oc.strftime('%d/%m/%Y') if fecha_oc else '',
                    'fecha_iso': fecha_oc.strftime('%Y-%m-%d') if fecha_oc else '',
                    'moneda': _clean(r[4]) or '01',
                    'moneda_desc': _clean(r[5]),
                    'con_igv': bool(r[6]),
                    'subtotal_oc': float(r[7] or 0),
                    'total_oc': float(r[8] or 0),
                    'sucursal': _clean(r[9]),
                    'almacen': _clean(r[10]),
                    'estado': _clean(r[23]) or 'AP',
                    'items': [],
                }

            precio_neto = _calc_precio_neto_sin_igv(r[15], r[16], r[17], r[18])
            ocs_map[id_compra]['items'].append({
                'idcompra': id_compra,
                'documento_oc': ocs_map[id_compra]['documento'],
                'itemref': _clean(r[11]),
                'producto': _clean(r[12]),
                'descripcion': _clean(r[13]),
                'um': _clean(r[14]),
                'cantidad_oc': float(cant_oc),
                'ya_recibido': float(ya_recibido),
                'cantidad_pendiente': float(pendiente),
                'precio_neto': float(precio_neto),
                'consumidor': _clean(r[19]),
                'consumidor_desc': _clean(r[20]),
                'idmovcomprometido': _clean(r[22]),
            })

        data = [oc for oc in ocs_map.values() if oc['items']]
        return JsonResponse({
            'success': True,
            'proveedor': proveedor,
            'total': len(data),
            'data': data,
        })


class GuiaRecepcionCrearView(OrdenCompraPermissionMixin, View):
    """Registra una Guía de Recepción (GRC / IALM / I01) completa y atómica en NISIRA."""

    def post(self, request, *args, **kwargs):
        try:
            payload = json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'message': 'Los datos enviados no son válidos.'}, status=400)

        sucursal = _clean(payload.get('sucursal'))
        almacen = _clean(payload.get('almacen'))
        motivo = _clean(payload.get('motivo')) or MOTIVO_DEFAULT
        proveedor = _clean(payload.get('proveedor'))
        responsable = _clean(payload.get('responsable')) or RESPONSABLE_GLADYS_ID
        moneda = _clean(payload.get('moneda'))
        glosa = _clean(payload.get('glosa'))[:500]
        fecha = parse_date(_clean(payload.get('fecha')))

        doc_prov_tipo = _clean(payload.get('doc_prov_tipo')).upper() or 'FAC'
        doc_prov_serie = _clean(payload.get('doc_prov_serie')).upper()[:10]
        doc_prov_numero = _clean(payload.get('doc_prov_numero'))[:15]
        doc_prov_fecha = parse_date(_clean(payload.get('doc_prov_fecha')))

        grem_tipo = _clean(payload.get('grem_tipo')).upper() or 'REM'
        grem_serie = _clean(payload.get('grem_serie')).upper()[:10]
        grem_numero = _clean(payload.get('grem_numero'))[:15]
        grem_fecha = parse_date(_clean(payload.get('grem_fecha')))

        items_in = payload.get('items') or []

        if not sucursal or not almacen:
            return JsonResponse({'success': False, 'message': 'Seleccione la sucursal y el almacén de recepción.'}, status=400)
        if not fecha:
            return JsonResponse({'success': False, 'message': 'Ingrese una fecha válida para la guía de recepción.'}, status=400)
        if not proveedor:
            return JsonResponse({'success': False, 'message': 'Seleccione el proveedor.'}, status=400)
        if not responsable:
            return JsonResponse({'success': False, 'message': 'Seleccione el responsable.'}, status=400)
        if moneda not in ('01', '02'):
            return JsonResponse({'success': False, 'message': 'Seleccione una moneda válida (Soles o Dólares).'}, status=400)
        if doc_prov_tipo not in DOCS_PROVEEDOR_SET or not doc_prov_serie or not doc_prov_numero or not doc_prov_fecha:
            return JsonResponse(
                {'success': False, 'message': 'Complete todos los datos del Doc. Proveedor (Factura): tipo, serie, número y fecha.'},
                status=400,
            )
        if grem_tipo not in DOCS_REMISION_SET or not grem_serie or not grem_numero or not grem_fecha:
            return JsonResponse(
                {'success': False, 'message': 'Complete todos los datos de la Guía de Remisión del Proveedor: tipo, serie, número y fecha.'},
                status=400,
            )
        if not isinstance(items_in, list) or not items_in:
            return JsonResponse(
                {'success': False, 'message': 'Vincule al menos una orden de compra aprobada con productos.'},
                status=400,
            )

        seen_keys = set()
        normalized_items = []
        for idx, raw in enumerate(items_in, 1):
            idcompra = _clean(raw.get('idcompra'))
            itemref = _clean(raw.get('itemref'))
            producto = _clean(raw.get('producto'))
            descripcion = _clean(raw.get('descripcion'))[:200]
            consumidor = _clean(raw.get('consumidor'))[:20]
            cantidad = _to_decimal(raw.get('cantidad'))
            precio = _to_decimal(raw.get('precio'))

            if not idcompra or not itemref or not producto:
                return JsonResponse({'success': False, 'message': f'Fila {idx}: falta la referencia de orden de compra o producto.'}, status=400)
            if (idcompra, itemref) in seen_keys:
                return JsonResponse({'success': False, 'message': f'Fila {idx}: la línea {itemref} de la OC está duplicada.'}, status=400)
            seen_keys.add((idcompra, itemref))
            if cantidad <= 0:
                return JsonResponse({'success': False, 'message': f'Fila {idx}: la cantidad a recibir debe ser mayor a 0.'}, status=400)
            if precio < 0:
                return JsonResponse({'success': False, 'message': f'Fila {idx}: el precio no puede ser negativo.'}, status=400)
            if not descripcion:
                return JsonResponse({'success': False, 'message': f'Fila {idx}: la descripción es obligatoria.'}, status=400)

            normalized_items.append({
                'idcompra': idcompra,
                'itemref': itemref,
                'producto': producto,
                'descripcion': descripcion,
                'consumidor': consumidor,
                'cantidad': cantidad.quantize(Decimal('0.000001'), ROUND_HALF_UP),
                'precio': precio.quantize(Decimal('0.000001'), ROUND_HALF_UP),
            })

        usuario_dashboard = _clean(request.user.get_username())
        if not usuario_dashboard or len(usuario_dashboard) > 20:
            return JsonResponse(
                {'success': False, 'message': 'El usuario del portal no es válido para auditar en NISIRA (máx. 20 caracteres).'},
                status=400,
            )

        periodo = fecha.strftime('%Y%m')
        now_dt = datetime.now()
        fecha_dt = datetime.combine(fecha, now_dt.time())
        fecha_sql = fecha_dt.strftime('%Y%m%d %H:%M:%S')
        doc_prov_fecha_sql = doc_prov_fecha.strftime('%Y%m%d')
        grem_fecha_sql = grem_fecha.strftime('%Y%m%d')
        id_ingreso = ('_' + uuid.uuid4().hex[:14].upper())
        oc_ids_unicos = []
        for it in normalized_items:
            if it['idcompra'] not in oc_ids_unicos:
                oc_ids_unicos.append(it['idcompra'])

        try:
            with connection_donluis.cursor() as cursor:
                cursor.execute('BEGIN TRANSACTION')
                try:
                    # 1. Validaciones de catálogos
                    cursor.execute(
                        "SELECT COUNT(*) FROM CLIEPROV WITH (NOLOCK) WHERE IDEMPRESA = ? AND RTRIM(IDCLIEPROV) = ?",
                        [EMPRESA_NISIRA, proveedor],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError('El proveedor seleccionado no existe en NISIRA.')

                    cursor.execute(
                        "SELECT COUNT(*) FROM ALMACENES WITH (NOLOCK) WHERE IDEMPRESA = ? AND RTRIM(IDSUCURSAL) = ? AND RTRIM(IDALMACEN) = ?",
                        [EMPRESA_NISIRA, sucursal, almacen],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError('La sucursal o almacén seleccionado no es válido.')

                    cursor.execute(
                        "SELECT COUNT(*) FROM RESPONSABLE WITH (NOLOCK) WHERE RTRIM(IDRESPONSABLE) = ?",
                        [responsable],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError('El responsable seleccionado no existe en NISIRA.')

                    cursor.execute(
                        "SELECT COUNT(*) FROM MOTIVOS WITH (NOLOCK) WHERE RTRIM(IDMOTIVO) = ? AND ISNULL(ESTADO, 1) = 1",
                        [motivo],
                    )
                    if not cursor.fetchone()[0]:
                        raise ValueError(f'El motivo de recepción ({motivo}) no es válido.')

                    # 2. Tipo de cambio vigente para la fecha
                    cursor.execute(
                        """
                        SELECT TOP 1 T_VENTA
                        FROM TCAMBIO WITH (NOLOCK)
                        WHERE CAST(FECHA AS date) <= ? AND T_VENTA > 0
                        ORDER BY FECHA DESC
                        """,
                        [fecha.strftime('%Y%m%d')],
                    )
                    tc_row = cursor.fetchone()
                    if not tc_row or not tc_row[0]:
                        raise ValueError('No existe tipo de cambio registrado en NISIRA para la fecha seleccionada.')
                    tcambio = _to_decimal(tc_row[0]).quantize(Decimal('0.0001'), ROUND_HALF_UP)

                    # 3. Bloquear y validar todas las OCs referenciadas (SOLO 'AP', mismo proveedor y moneda)
                    ocs_info = {}
                    for id_oc in oc_ids_unicos:
                        cursor.execute(
                            """
                            SELECT RTRIM(IDCOMPRA), RTRIM(ISNULL(SERIE, '')), RTRIM(ISNULL(NUMERO, '')),
                                   FECHA, RTRIM(ISNULL(IDCLIEPROV, '')), RTRIM(ISNULL(IDMONEDA, '01')),
                                   RTRIM(ISNULL(IDESTADO, '')), RTRIM(ISNULL(IDDOCUMENTO, 'OCO'))
                            FROM ORDENCOMPRA WITH (UPDLOCK, HOLDLOCK)
                            WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ?
                            """,
                            [EMPRESA_NISIRA, id_oc],
                        )
                        oc_row = cursor.fetchone()
                        if not oc_row:
                            raise ValueError(f'La orden de compra {id_oc} no existe en NISIRA.')
                        if _clean(oc_row[4]) != proveedor:
                            raise ValueError(f'La orden {_clean(oc_row[1])}-{_clean(oc_row[2])} no pertenece al proveedor seleccionado.')
                        if _clean(oc_row[6]) not in ('AP', 'TP'):
                            raise ValueError(f'La orden {_clean(oc_row[1])}-{_clean(oc_row[2])} no está disponible para recepción (estado actual: {_clean(oc_row[6])}).')
                        if _clean(oc_row[5]) != moneda:
                            raise ValueError(f'Todas las órdenes vinculadas deben tener la misma moneda que la guía ({moneda}).')
                        ocs_info[id_oc] = {
                            'id': _clean(oc_row[0]),
                            'serie': _clean(oc_row[1]),
                            'numero': _clean(oc_row[2]),
                            'fecha': oc_row[3],
                            'documento': _clean(oc_row[7]) or 'OCO',
                        }

                    # 4. Validar líneas de DORDENCOMPRA, cantidades pendientes y preparar cálculos
                    lineas_preparadas = []
                    total_guia = Decimal('0')
                    for idx, it in enumerate(normalized_items, 1):
                        cursor.execute(
                            """
                            SELECT RTRIM(IDPRODUCTO), RTRIM(ISNULL(IDMEDIDA, '')),
                                   ISNULL(CANTIDAD, 0), RTRIM(ISNULL(IDCONSUMIDOR, ''))
                            FROM DORDENCOMPRA WITH (UPDLOCK, HOLDLOCK)
                            WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ? AND RTRIM(ITEM) = ?
                            """,
                            [EMPRESA_NISIRA, it['idcompra'], it['itemref']],
                        )
                        d_row = cursor.fetchone()
                        if not d_row:
                            raise ValueError(f'Fila {idx}: la línea {it["itemref"]} no existe en la orden de compra.')
                        if _clean(d_row[0]) != it['producto']:
                            raise ValueError(f'Fila {idx}: el producto no coincide con la orden de compra.')

                        cant_oc = _to_decimal(d_row[2])
                        cursor.execute(
                            """
                            SELECT ISNULL(SUM(ISNULL(D.CANTIDAD, 0)), 0)
                            FROM DINGRESOSALIDAALM D WITH (UPDLOCK, HOLDLOCK)
                            INNER JOIN INGRESOSALIDAALM I WITH (NOLOCK)
                                ON I.IDEMPRESA = D.IDEMPRESA AND I.IDINGRESOSALIDAALM = D.IDINGRESOSALIDAALM
                            WHERE D.IDEMPRESA = ?
                              AND RTRIM(ISNULL(D.TABLAREF, '')) = 'ORDENCOMPRA'
                              AND RTRIM(D.IDREFERENCIA) = ?
                              AND RTRIM(D.ITEMREF) = ?
                              AND ISNULL(I.IDESTADO, '') <> 'AN'
                            """,
                            [EMPRESA_NISIRA, it['idcompra'], it['itemref']],
                        )
                        ya_rec = _to_decimal((cursor.fetchone() or [0])[0])
                        pendiente = cant_oc - ya_rec
                        if it['cantidad'] > pendiente:
                            oc_doc = f"{ocs_info[it['idcompra']]['serie']}-{ocs_info[it['idcompra']]['numero']}"
                            raise ValueError(
                                f'Fila {idx} (OC {oc_doc}): la cantidad ({it["cantidad"]}) excede el saldo pendiente ({pendiente}).'
                            )

                        cursor.execute(
                            """
                            SELECT TOP 1 RTRIM(idmovcomprometido)
                            FROM MOVCOMPROMETIDO WITH (NOLOCK)
                            WHERE idempresa = ? AND RTRIM(idcompra) = ? AND RTRIM(itemcompra) = ? AND RTRIM(ISNULL(factor, '')) = '1'
                            ORDER BY fechacreacion DESC
                            """,
                            [EMPRESA_NISIRA, it['idcompra'], it['itemref']],
                        )
                        mc_row = cursor.fetchone()
                        id_mov_comp = _clean(mc_row[0]) if mc_row else ''

                        cantidad = it['cantidad']
                        precio = it['precio']
                        importe = (cantidad * precio).quantize(Decimal('0.01'), ROUND_HALF_UP)
                        if moneda == '01':
                            precio_mof = precio
                            precio_mex = (precio / tcambio).quantize(Decimal('0.000001'), ROUND_HALF_UP)
                            importe_mof = importe
                            importe_mex = (importe / tcambio).quantize(Decimal('0.01'), ROUND_HALF_UP)
                        else:
                            precio_mex = precio
                            precio_mof = (precio * tcambio).quantize(Decimal('0.000001'), ROUND_HALF_UP)
                            importe_mex = importe
                            importe_mof = (importe * tcambio).quantize(Decimal('0.01'), ROUND_HALF_UP)

                        total_guia += importe
                        lineas_preparadas.append({
                            'item': f'{idx:03d}',
                            'idcompra': it['idcompra'],
                            'itemref': it['itemref'],
                            'producto': it['producto'],
                            'descripcion': it['descripcion'],
                            'um': _clean(d_row[1]) or 'UND',
                            'consumidor': it['consumidor'] or _clean(d_row[3]),
                            'cant_oc': cant_oc.quantize(Decimal('0.001'), ROUND_HALF_UP),
                            'cantidad': cantidad,
                            'precio': precio,
                            'importe': importe,
                            'precio_mof': precio_mof,
                            'precio_mex': precio_mex,
                            'importe_mof': importe_mof,
                            'importe_mex': importe_mex,
                            'id_mov_comp': id_mov_comp,
                        })

                    # 5. Correlativos atómicos
                    numero, numero_int = _next_grc_numero(cursor, lock=True)
                    numoperacion, _ = _next_num_operacion(cursor, periodo, lock=True)

                    # 6. INSERT INGRESOSALIDAALM (cabecera)
                    cursor.execute(
                        """
                        INSERT INTO INGRESOSALIDAALM (
                            IDEMPRESA, IDINGRESOSALIDAALM, IDEMISOR, PERIODO, IDOPERACION, NUMOPERACION,
                            IDSUCURSAL, IDALMACEN, IDMOTIVO, IDDOCUMENTO, SERIE, NUMERO, FECHA,
                            IDCLIEPROV, IDRESPONSABLE, IDMONEDA, TCAMBIO, TCMONEDA, TOTAL,
                            IDESTADO, CONTABILIZADO, SINCRONIZA, FECHACREACION, VENTANA, GLOSA,
                            IDDOCORIGEN2, SERIEDOCORIGEN2, NUMDOCORIGEN2, FECHADOCORIGEN2,
                            IDDOCORIGEN3, SERIEDOCORIGEN3, NUMDOCORIGEN3, FECHADOCORIGEN3,
                            PRECIOIGV, ES_GASTOS, ES_PROVISION, ES_RIEGO, numversion,
                            FECHATRASLADO, FECHACOSECHA, FECHAEXPIRACION, FECHA1, FECHA2,
                            Ini_Descarga, Fin_Descarga, fecha_syncro,
                            VOLUMEN, PESO_TOTAL, AREA_HA, total_distribucion, peso_descuento_comercial
                        )
                        VALUES (
                            ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, CAST(? AS NUMERIC(10,4)), CAST(1.000000 AS NUMERIC(10,6)), CAST(? AS NUMERIC(15,4)),
                            'PE', 1, 'N', GETDATE(), 'edt_recepcion', ?,
                            ?, ?, ?, ?,
                            ?, ?, ?, ?,
                            0, 0, 0, 0, 1,
                            '19000101', '19000101', '19000101', '19000101', '19000101',
                            '19000101', '19000101', '19000101',
                            0, 0, 0, 0, 0
                        )
                        """,
                        [
                            EMPRESA_NISIRA, id_ingreso, EMISOR_DEFAULT, periodo, OPERACION_DEFAULT, numoperacion,
                            sucursal, almacen, motivo, DOCUMENTO_DEFAULT, SERIE_DEFAULT, numero, fecha_sql,
                            proveedor, responsable, moneda, str(tcambio), str(total_guia.quantize(Decimal('0.0001'), ROUND_HALF_UP)),
                            glosa,
                            doc_prov_tipo, doc_prov_serie, doc_prov_numero, doc_prov_fecha_sql,
                            grem_tipo, grem_serie, grem_numero, grem_fecha_sql,
                        ],
                    )

                    # 7. INSERT DINGRESOSALIDAALM + MOVALMACEN + MOVCOMPROMETIDO (descarga -1)
                    glosa_mov = f'GUIA DE RECEPCION DE ALMACEN {SERIE_DEFAULT} - {numero}'
                    for ln in lineas_preparadas:
                        cursor.execute(
                            """
                            INSERT INTO DINGRESOSALIDAALM (
                                IDEMPRESA, IDINGRESOSALIDAALM, ITEM, IDPRODUCTO, DESCRIPCION, IDMEDIDA, IDCONSUMIDOR,
                                IDDOCUMENTO, SERIE, NUMERO, FECHA, TCAMBIO,
                                CANTEMPAQUE, TARA, CANTBRUTA, CANTREMITIDA, CANTREFERENCIAL,
                                LIQUIDADO, DEVUELTO, DESCUENTO_I, DESCUENTO, ARANCEL,
                                CANTIDAD, AREA, COSTODESCUENTO, REVISADO,
                                PRECIO, IMPORTE, PRECIOMOF, PRECIOMEX, IMPORTEMOF, IMPORTEMEX,
                                IMPUESTO_I, IDREFERENCIA, ITEMREF, TABLAREF, IDMOVCOMPROMETIDO,
                                FECHA_SALIDA, FECHAETIQUETA, fecha_d, BRUTO, NETO, CANTEMPAQUE2, dosis_tanque
                            )
                            VALUES (
                                ?, ?, ?, ?, ?, ?, ?,
                                ?, ?, ?, ?, CAST(? AS NUMERIC(10,4)),
                                0, 0, 0, 0, CAST(? AS NUMERIC(17,3)),
                                0, 0, 0, 0, 0,
                                CAST(? AS NUMERIC(17,6)), 0, 0, 1,
                                CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,2)),
                                CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,6)),
                                CAST(? AS NUMERIC(17,2)), CAST(? AS NUMERIC(17,6)),
                                0, ?, ?, 'ORDENCOMPRA', ?,
                                '19000101', '19000101', '19000101', 0, 0, 0, 0
                            )
                            """,
                            [
                                EMPRESA_NISIRA, id_ingreso, ln['item'], ln['producto'], ln['descripcion'], ln['um'], ln['consumidor'],
                                doc_prov_tipo, doc_prov_serie, doc_prov_numero, doc_prov_fecha_sql, str(tcambio),
                                str(ln['cant_oc']),
                                str(ln['cantidad']),
                                str(ln['precio']), str(ln['importe']),
                                str(ln['precio_mof']), str(ln['precio_mex']),
                                str(ln['importe_mof']), str(ln['importe_mex']),
                                ln['idcompra'], ln['itemref'], ln['id_mov_comp'] or None,
                            ],
                        )

                        cursor.execute("SELECT dbo.DEVUELVE_ID('MOVALM')")
                        id_mov_row = cursor.fetchone()
                        id_movalm = _clean(id_mov_row[0]) if id_mov_row and id_mov_row[0] else ('_' + uuid.uuid4().hex[:14].upper())
                        cursor.execute(
                            """
                            INSERT INTO MOVALMACEN (
                                IDEMPRESA, IDMOVALMACEN, IDEMISOR, IDSUCURSAL, VENTANA, TABLA, IDINGRESOSALIDAALM,
                                IDALMACEN, FECHA, IDMONEDA, TCAMBIO, IDPRODUCTO, IDMEDIDA,
                                CANTIDAD, PRECIO, IDMEDIDABASE, CANTIDADBASE, PRECIOBASE,
                                TCMONEDA, PRECIOMOF, PRECIOMEX, IMPORTE, IMPORTEMOF, IMPORTEMEX,
                                GLOSA, FACTOR, ESTADO, IDMOTIVO, ITEM, SINCRONIZA, IDCONSUMIDOR, CANTIDAD2
                            )
                            VALUES (
                                ?, ?, ?, ?, 'edt_recepcion', 'INGRESOSALIDAALM', ?,
                                ?, ?, ?, CAST(? AS NUMERIC(10,6)), ?, ?,
                                CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,6)), ?, CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,6)),
                                CAST(1.000000 AS NUMERIC(10,6)), CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,6)),
                                CAST(? AS NUMERIC(17,2)), CAST(? AS NUMERIC(17,2)), CAST(? AS NUMERIC(17,2)),
                                ?, 1, '0', ?, ?, 'P', ?, 0
                            )
                            """,
                            [
                                EMPRESA_NISIRA, id_movalm, EMISOR_DEFAULT, sucursal, id_ingreso,
                                almacen, fecha_sql, moneda, str(tcambio), ln['producto'], ln['um'],
                                str(ln['cantidad']), str(ln['precio']), ln['um'], str(ln['cantidad']), str(ln['precio']),
                                str(ln['precio_mof']), str(ln['precio_mex']),
                                str(ln['importe']), str(ln['importe_mof']), str(ln['importe_mex']),
                                glosa_mov, motivo, ln['item'], ln['consumidor'],
                            ],
                        )

                        cursor.execute("SELECT dbo.DEVUELVE_ID('MOVCMP')")
                        id_mc_row = cursor.fetchone()
                        id_mc = _clean(id_mc_row[0]) if id_mc_row and id_mc_row[0] else ('_' + uuid.uuid4().hex[:14].upper())
                        cursor.execute(
                            """
                            INSERT INTO MOVCOMPROMETIDO (
                                idempresa, idmovcomprometido, idemisor, idsucursal, idalmacen,
                                idcompra, itemcompra, idproducto, idestadoproducto, idmedida,
                                factor, origen, idorigen, itemorigen, ventana,
                                fechaatencion, fecha, tipo, idmoneda, tipocambio, tcmoneda,
                                cantidad, precio, importe, idseguimiento, fechacreacion, sincroniza
                            )
                            VALUES (
                                ?, ?, ?, ?, ?,
                                ?, ?, ?, '0', ?,
                                '-1', 'INGRESOSALIDAALM', ?, ?, 'edt_recepcion',
                                ?, ?, 'TS', ?, CAST(? AS NUMERIC(12,3)), CAST(1.000 AS NUMERIC(12,3)),
                                CAST(? AS NUMERIC(17,6)), CAST(? AS NUMERIC(17,3)), CAST(? AS NUMERIC(17,3)),
                                ?, GETDATE(), 'N'
                            )
                            """,
                            [
                                EMPRESA_NISIRA, id_mc, EMISOR_DEFAULT, sucursal, almacen,
                                ln['idcompra'], ln['itemref'], ln['producto'], ln['um'],
                                id_ingreso, ln['item'],
                                fecha_sql, fecha_sql, moneda, str(tcambio.quantize(Decimal('0.001'), ROUND_HALF_UP)),
                                str(ln['cantidad']),
                                str(ln['precio'].quantize(Decimal('0.001'), ROUND_HALF_UP)),
                                str(ln['importe'].quantize(Decimal('0.001'), ROUND_HALF_UP)),
                                ln['id_mov_comp'] or None,
                            ],
                        )

                    # 8. INSERT DOCREFERENCIA (1 fila por cada OC vinculada)
                    for id_oc in oc_ids_unicos:
                        oc = ocs_info[id_oc]
                        oc_fecha_sql = oc['fecha'].strftime('%Y%m%d %H:%M:%S') if oc['fecha'] else fecha_sql
                        cursor.execute(
                            """
                            INSERT INTO DOCREFERENCIA (
                                IDEMPRESA, IDORIGEN, TABLA, IDREFERENCIA, IDDOCUMENTO,
                                SERIE, NUMERO, FECHA, EXONERADO, archivar, APLICAR_NCR
                            )
                            VALUES (?, ?, 'ORDENCOMPRA', ?, ?, ?, ?, ?, 0, 0, 0)
                            """,
                            [EMPRESA_NISIRA, id_ingreso, id_oc, oc['documento'], oc['serie'], oc['numero'], oc_fecha_sql],
                        )

                    # 9. Actualizar estado AT / TP en DORDENCOMPRA y ORDENCOMPRA
                    for id_oc in oc_ids_unicos:
                        cursor.execute(
                            """
                            SELECT RTRIM(DOC.ITEM), ISNULL(DOC.CANTIDAD, 0),
                                   ISNULL((
                                       SELECT SUM(ISNULL(D.CANTIDAD, 0))
                                       FROM DINGRESOSALIDAALM D WITH (NOLOCK)
                                       INNER JOIN INGRESOSALIDAALM I WITH (NOLOCK)
                                           ON I.IDEMPRESA = D.IDEMPRESA AND I.IDINGRESOSALIDAALM = D.IDINGRESOSALIDAALM
                                       WHERE D.IDEMPRESA = ?
                                         AND RTRIM(ISNULL(D.TABLAREF, '')) = 'ORDENCOMPRA'
                                         AND RTRIM(D.IDREFERENCIA) = ?
                                         AND RTRIM(D.ITEMREF) = RTRIM(DOC.ITEM)
                                         AND ISNULL(I.IDESTADO, '') <> 'AN'
                                   ), 0) AS total_rec
                            FROM DORDENCOMPRA DOC WITH (NOLOCK)
                            WHERE DOC.IDEMPRESA = ? AND RTRIM(DOC.IDCOMPRA) = ?
                            """,
                            [EMPRESA_NISIRA, id_oc, EMPRESA_NISIRA, id_oc],
                        )
                        oc_lines = cursor.fetchall()
                        all_at = bool(oc_lines)
                        any_rec = False
                        for item_code, c_oc, c_rec in oc_lines:
                            c_oc_d = _to_decimal(c_oc)
                            c_rec_d = _to_decimal(c_rec)
                            if c_rec_d > 0:
                                any_rec = True
                            if c_rec_d >= c_oc_d and c_oc_d > 0:
                                cursor.execute(
                                    "UPDATE DORDENCOMPRA SET ATENDIDO = 1, IDESTADO = 'AT' WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ? AND RTRIM(ITEM) = ?",
                                    [EMPRESA_NISIRA, id_oc, _clean(item_code)],
                                )
                            elif c_rec_d > 0:
                                all_at = False
                                cursor.execute(
                                    "UPDATE DORDENCOMPRA SET IDESTADO = 'TP' WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ? AND RTRIM(ITEM) = ?",
                                    [EMPRESA_NISIRA, id_oc, _clean(item_code)],
                                )
                            else:
                                all_at = False

                        if all_at:
                            cursor.execute(
                                "UPDATE ORDENCOMPRA SET IDESTADO = 'AT' WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ?",
                                [EMPRESA_NISIRA, id_oc],
                            )
                        elif any_rec:
                            cursor.execute(
                                "UPDATE ORDENCOMPRA SET IDESTADO = 'TP' WHERE IDEMPRESA = ? AND RTRIM(IDCOMPRA) = ?",
                                [EMPRESA_NISIRA, id_oc],
                            )

                    # 10. Avanzar NUMEMISOR para GRC serie 0001
                    siguiente_emisor = f'{numero_int + 1:07d}'
                    cursor.execute(
                        """
                        UPDATE NUMEMISOR
                        SET NUMERO = ?
                        WHERE IDEMPRESA = ? AND IDEMISOR = ? AND IDDOCUMENTO = ? AND SERIE = ?
                        """,
                        [siguiente_emisor, EMPRESA_NISIRA, EMISOR_DEFAULT, DOCUMENTO_DEFAULT, SERIE_DEFAULT],
                    )

                    # 11. Auditoría en LOGTABLAS
                    cursor.execute("SELECT dbo.DEVUELVE_ID(?)", ['LOG'])
                    fila_idlog = cursor.fetchone()
                    idlog = _clean(fila_idlog[0]) if fila_idlog else ''
                    if idlog:
                        cursor.execute(
                            """
                            INSERT INTO LOGTABLAS (
                                IDEMPRESA, IDLOG, ITEM, TABLA, IDCAMPO, CAMPOCLAVE,
                                IDTABLA, EVENTO, VALORANTERIOR, VALORACTUAL,
                                IDUSUARIO, MAQUINA, FECHACREACION, VENTANA
                            )
                            VALUES (?, ?, '0001', 'ingresosalidaalm', NULL, 'idempresa+idingresosalidaalm',
                                    ?, 'NUEVO', NULL, '', ?, 'JAVAL-AGRO', GETDATE(), 'EDT_RECEPCION')
                            """,
                            [EMPRESA_NISIRA, idlog, f'{EMPRESA_NISIRA}{id_ingreso}', usuario_dashboard],
                        )

                    cursor.execute('COMMIT TRANSACTION')
                except Exception:
                    cursor.execute('ROLLBACK TRANSACTION')
                    raise

            return JsonResponse(
                {
                    'success': True,
                    'id': id_ingreso,
                    'serie': SERIE_DEFAULT,
                    'numero': numero,
                    'documento': f'{DOCUMENTO_DEFAULT} {SERIE_DEFAULT}-{numero}',
                    'numoperacion': numoperacion,
                    'message': f'Guía de recepción {DOCUMENTO_DEFAULT} {SERIE_DEFAULT}-{numero} registrada correctamente en NISIRA.',
                },
                status=201,
            )
        except ValueError as exc:
            return JsonResponse({'success': False, 'message': str(exc)}, status=400)
        except Exception as exc:
            return JsonResponse(
                {'success': False, 'message': 'NISIRA rechazó la guía de recepción. No se guardó ningún dato. Detalle: ' + str(exc)},
                status=500,
            )
