let asistenciasTable;
let fpFechaInicio = null;
let fpFechaFin = null;
let asistenciasActuales = [];
let filtroConsumoAlimentacion = 'ALL';
let mkMobileQuery = '';
let mkMobileLimit = 25;
let mkVisiblesCache = [];
const MARCADORES_CFG = window.MARCADORES_CONFIG || {};
const ID_SEDE = MARCADORES_CFG.idSede != null ? MARCADORES_CFG.idSede : null;
const PUEDE_EDITAR_MARCACIONES = Boolean(MARCADORES_CFG.puedeEditarMarcaciones);
const PUEDE_GESTIONAR_ALIMENTACION = Boolean(MARCADORES_CFG.puedeGestionarAlimentacion);
const ALIMENTACION_HABILITADA = Boolean(MARCADORES_CFG.alimentacionHabilitada);

function getLocalTodayIso() {
    const ahora = new Date();
    return `${ahora.getFullYear()}-${String(ahora.getMonth() + 1).padStart(2, '0')}-${String(ahora.getDate()).padStart(2, '0')}`;
}

$(document).ready(function () {
    // Verificar que tengamos ID de sede
    if (!ID_SEDE) {
        console.error('No se encontró ID de sede');
        return;
    }

    // Configurar fecha actual por defecto en hora local (evita salto de día UTC a las 7:00 p. m.)
    const hoy = getLocalTodayIso();
    if (!$('#filtro-fecha-inicio').val()) {
        $('#filtro-fecha-inicio').val(hoy);
    }
    if (!$('#filtro-fecha-fin').val()) {
        $('#filtro-fecha-fin').val(hoy);
    }

    if (typeof flatpickr === 'function') {
        const fpLocale = (flatpickr.l10ns && flatpickr.l10ns.es) ? flatpickr.l10ns.es : 'default';
        const baseFpOpts = {
            locale: fpLocale,
            dateFormat: 'Y-m-d',
            altInput: true,
            altFormat: 'd/m/Y',
            altInputClass: 'form-control mk-date-alt',
            disableMobile: true,
            monthSelectorType: 'dropdown'
        };
        fpFechaInicio = flatpickr('#filtro-fecha-inicio', Object.assign({}, baseFpOpts, {
            defaultDate: $('#filtro-fecha-inicio').val() || hoy,
            onChange: function (selectedDates, dateStr) {
                if (!fpFechaFin) return;
                fpFechaFin.set('minDate', dateStr || null);
                const finActual = $('#filtro-fecha-fin').val();
                if (dateStr && finActual && finActual < dateStr) {
                    fpFechaFin.setDate(dateStr, false);
                }
            }
        }));
        fpFechaFin = flatpickr('#filtro-fecha-fin', Object.assign({}, baseFpOpts, {
            defaultDate: $('#filtro-fecha-fin').val() || hoy,
            minDate: $('#filtro-fecha-inicio').val() || null,
            onChange: function (selectedDates, dateStr) {
                if (!fpFechaInicio) return;
                const inicioActual = $('#filtro-fecha-inicio').val();
                if (dateStr && inicioActual && dateStr < inicioActual) {
                    fpFechaInicio.setDate(dateStr, false);
                }
            }
        }));
    }

    if ($.fn.tooltip) {
        $('body').tooltip({
            selector: '[data-mk-tip]',
            container: 'body',
            trigger: 'hover',
            placement: 'top',
            boundary: 'window',
            delay: { show: 100, hide: 40 },
            title: function () { return this.getAttribute('data-mk-tip') || ''; },
            template: '<div class="tooltip mk-tooltip" role="tooltip"><div class="arrow"></div><div class="tooltip-inner"></div></div>'
        });
    }
    $(document).on('click', '[data-mk-tip]', function () {
        $('.mk-tooltip').remove();
    });

    // Inicializar DataTable con configuración simplificada
    asistenciasTable = $('#asistenciasTable').DataTable({
        responsive: true,
        processing: true,
        dom: "<'mk-dt-top'lf><'mk-dt-scroll'tr><'mk-dt-bottom'ip>",
        lengthMenu: [
            [25, 50, 100, 250],
            [25, 50, 100, 250]
        ],
        pageLength: 50,
        language: {
            lengthMenu: "Mostrar _MENU_ por página",
            zeroRecords: "No se encontraron coincidencias",
            emptyTable: "No hay registros disponibles",
            info: "Mostrando _START_–_END_ de _TOTAL_ registros",
            infoEmpty: "Sin registros para mostrar",
            infoFiltered: "(filtrado de _MAX_)",
            search: "",
            searchPlaceholder: "Buscar DNI, nombre o estado…",
            processing: "Cargando...",
            paginate: {
                first: "«",
                last: "»",
                next: "Siguiente ›",
                previous: "‹ Anterior"
            }
        },
        initComplete: function () {
            const $label = $('#asistenciasTable_filter label');
            if ($label.length && !$label.find('.mk-dt-search-ico').length) {
                $label.prepend('<i class="fa fa-search mk-dt-search-ico" aria-hidden="true"></i>');
            }
        },
        order: [[7, 'desc'], [5, 'desc']],
        columnDefs: [
            { targets: [0], visible: false }, // Ocultar ID
            { targets: [9], className: 'text-center' }, // Centrar horas
            { targets: [10], className: 'text-center' }, // Centrar estado
            { targets: 'meal-col', orderable: false, className: 'text-center align-middle meal-col' },
            { targets: 'actions-col', orderable: false, className: 'text-center align-middle' }
        ]
    });

    filtrarAsistencias();
    $('#solo-incompletas').on('change', function () { renderizarAsistencias(asistenciasActuales); });
    $('.meal-consumption-filter-link').on('click', function () {
        const selectedFilter = String($(this).data('filter') || 'ALL');
        filtroConsumoAlimentacion = filtroConsumoAlimentacion === selectedFilter ? 'ALL' : selectedFilter;
        $('.meal-consumption-filter-link').removeClass('active').attr('aria-pressed', 'false');
        if (filtroConsumoAlimentacion !== 'ALL') {
            $(this).addClass('active').attr('aria-pressed', 'true');
        }
        renderizarAsistencias(asistenciasActuales);
    });
    $('#asistenciasTable tbody, #mk-mobile-list').on('change', '.meal-assignment', function () {
        actualizarAsignacionAlimentacion(this);
    });
    $('#meal-all-LUNCH, #meal-all-DINNER, #meal-all-SNACK, #m-meal-all-LUNCH, #m-meal-all-DINNER, #m-meal-all-SNACK').on('change', function () {
        actualizarAsignacionMasiva(this);
    });
    $('#mk-mobile-search').on('input', function () {
        mkMobileQuery = String($(this).val() || '').trim().toLowerCase();
        mkMobileLimit = 25;
        $('#mk-mobile-search-clear').prop('hidden', !mkMobileQuery);
        renderizarTarjetasMoviles(mkVisiblesCache);
    });
    $('#mk-mobile-search-clear').on('click', function () {
        mkMobileQuery = '';
        mkMobileLimit = 25;
        $('#mk-mobile-search').val('').focus();
        $(this).prop('hidden', true);
        renderizarTarjetasMoviles(mkVisiblesCache);
    });
    $('#mk-mobile-filters-toggle').on('click', function () {
        const card = document.getElementById('mk-toolbar-card');
        if (!card) return;
        const open = card.classList.toggle('is-mobile-open');
        this.classList.toggle('is-active', open);
        this.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    $('#mk-mobile-list').on('click', '#mk-m-load-more', function () {
        mkMobileLimit += 25;
        renderizarTarjetasMoviles(mkVisiblesCache);
    });
});

function filtrarAsistencias() {
    const fechaInicio = $('#filtro-fecha-inicio').val();
    const fechaFin = $('#filtro-fecha-fin').val();
    const empresa = $('#filtro-empresa').val();

    // Mostrar indicador de carga
    $('#info-registros').show();
    $('#texto-info-registros').html('<i class="fa fa-spinner fa-spin"></i> Cargando registros...');
    $('#mk-mobile-list').html('<div class="mk-m-empty"><i class="fa fa-spinner fa-spin"></i> Consultando registros…</div>');

    $.ajax({
        url: '/marcadores/api/asistencias/',
        method: 'GET',
        cache: false,
        data: {
            fecha_inicio: fechaInicio,
            fecha_fin: fechaFin,
            empresa: empresa,
            sede: ID_SEDE
        },
        success: function (response) {
            if (response.status === 'success') {
                renderizarAsistencias(response.data);
                const meals = response.meal_summary || { attendance_total: 0, lunch_requested: 0, dinner_requested: 0, snack_requested: 0, lunch_not_consumed: 0, dinner_not_consumed: 0, snack_not_consumed: 0 };
                $('#marcador-total-marcaciones').text(meals.attendance_total || 0);
                $('#marcador-almuerzos-solicitar').text(meals.lunch_requested || 0);
                $('#marcador-cenas-solicitar').text(meals.dinner_requested || 0);
                $('#marcador-lonches-solicitar').text(meals.snack_requested || 0);
                $('#marcador-no-almuerzo').text(meals.lunch_not_consumed || 0);
                $('#marcador-no-cena').text(meals.dinner_not_consumed || 0);
                $('#marcador-no-lonche').text(meals.snack_not_consumed || 0);

                // Actualizar información de registros
                const total = response.data.length;
                const completados = response.data.filter(r => r.ESTADO === 'Completado').length;
                const completos = response.data.filter(r => r.ESTADO === 'Completo').length;
                const incompletos = response.data.filter(r => r.ESTADO === 'Incompleto').length;

                $('#texto-info-registros').html(
                    `Total: <strong>${total}</strong> registros | ` +
                    `<span class="text-success">Completados: ${completados}</span> | ` +
                    `<span class="text-info">Completos: ${completos}</span> | ` +
                    `<span class="text-warning">Incompletos: ${incompletos}</span>`
                );
            } else {
                $('#texto-info-registros').html('<i class="fa fa-exclamation-triangle"></i> Error al cargar registros');
                $('#mk-mobile-list').html(`<div class="mk-m-empty">${escapeHtml(response.message || 'Error al cargar registros')}</div>`);
                Swal.fire('Error', response.message, 'error');
            }
        },
        error: function (xhr) {
            $('#texto-info-registros').html('<i class="fa fa-exclamation-triangle"></i> Error al cargar registros');
            let message = 'Error al cargar asistencias';
            if (xhr.responseJSON && xhr.responseJSON.message) {
                message = xhr.responseJSON.message;
            }
            $('#mk-mobile-list').html(`<div class="mk-m-empty">${escapeHtml(message)}</div>`);
            Swal.fire('Error', message, 'error');
        }
    });
}

function calcularHorasTrabajadas(horaIngreso, horaSalida) {
    if (!horaIngreso || !horaSalida) {
        return { horas: 0, minutos: 0, texto: '-' };
    }

    const [hI, mI, sI] = horaIngreso.split(':').map(Number);
    const [hS, mS, sS] = horaSalida.split(':').map(Number);

    const ingresoMinutos = hI * 60 + mI;
    const salidaMinutos = hS * 60 + mS;

    let diferenciaMinutos = salidaMinutos - ingresoMinutos;

    if (diferenciaMinutos < 0) {
        diferenciaMinutos += 24 * 60;
    }

    const horas = Math.floor(diferenciaMinutos / 60);
    const minutos = diferenciaMinutos % 60;

    return {
        horas: horas,
        minutos: minutos,
        texto: `${horas}h ${minutos}m`,
        totalHoras: (horas + minutos / 60).toFixed(2)
    };
}

function renderizarAsistencias(asistencias) {
    asistenciasActuales = asistencias;
    $('.mk-tooltip').remove();
    asistenciasTable.clear();
    let visibles = $('#solo-incompletas').is(':checked') ? asistencias.filter(function (item) { return !item.HORA_SALIDA; }) : asistencias;
    if (filtroConsumoAlimentacion === 'NO_LUNCH') {
        visibles = visibles.filter(function (item) { return item.ALIMENTACION_HABILITADA && item.ALMUERZO_SELECCIONADO && !item.ALMUERZO_CONSUMIDO; });
    } else if (filtroConsumoAlimentacion === 'NO_DINNER') {
        visibles = visibles.filter(function (item) { return item.ALIMENTACION_HABILITADA && item.CENA_SELECCIONADA && !item.CENA_CONSUMIDA; });
    } else if (filtroConsumoAlimentacion === 'NO_SNACK') {
        visibles = visibles.filter(function (item) { return item.ALIMENTACION_HABILITADA && item.LONCHE_SELECCIONADO && !item.LONCHE_CONSUMIDO; });
    }

    visibles.forEach(function (asistencia) {
        // Corregir la lógica de estados
        let estadoClass, estadoTexto;

        if (asistencia.ESTADO === 'Completado') {
            estadoClass = 'success';
            estadoTexto = 'Completado';
        } else if (asistencia.ESTADO === 'Completo') {
            estadoClass = 'info';
            estadoTexto = 'Completo';
        } else if (asistencia.ESTADO === 'Incompleto') {
            estadoClass = 'warning';
            estadoTexto = 'Incompleto';
        } else {
            estadoClass = 'secondary';
            estadoTexto = asistencia.ESTADO || 'Sin datos';
        }

        const nocturnoBadge = asistencia.ES_TURNO_NOCTURNO
            ? ' <span class="badge badge-dark"><i class="fa fa-moon"></i> Turno nocturno</span>' : '';
        const estadoBadge = `<span class="badge badge-${estadoClass}">${estadoTexto}</span>${nocturnoBadge}`;

        // Usar las horas trabajadas que vienen del backend
        let horasHTML = '-';
        if (asistencia.HORAS_TRABAJADAS) {
            const fullMatch = String(asistencia.HORAS_TRABAJADAS).match(/(\d+)h\s*(\d+)m/);
            const horasMatch = fullMatch || String(asistencia.HORAS_TRABAJADAS).match(/(\d+)h/);
            const totalHoras = horasMatch ? parseInt(horasMatch[1], 10) : 0;
            const totalMinutos = totalHoras * 60 + (fullMatch ? parseInt(fullMatch[2], 10) : 0);
            const porcentaje = Math.max(8, Math.min((totalMinutos / 720) * 100, 100));
            const levelClass = totalHoras < 4 ? 'is-low' : (totalHoras < 8 ? 'is-warn' : 'is-ok');

            horasHTML = `<div class="mk-hours-cell">
                <span class="mk-hours-val ${levelClass}">${escapeHtml(asistencia.HORAS_TRABAJADAS)}</span>
                <div class="mk-hours-track"><div class="mk-hours-fill ${levelClass}" style="width: ${porcentaje.toFixed(1)}%"></div></div>
            </div>`;
        }

        const row = [
            asistencia.ID_ASISTENCIA,
            asistencia.CODIGO_PERSONAL,
            asistencia.NOMBRES,
            asistencia.APELLIDOS,
            asistencia.EMPRESA_NOMBRE || '-',
            asistencia.HORA_INGRESO || '-',
            asistencia.HORA_SALIDA || '-',
            asistencia.FECHA_INGRESO || '-',
            asistencia.FECHA_SALIDA || '-',
            horasHTML,
            estadoBadge
        ];
        if (ALIMENTACION_HABILITADA) {
            row.push(crearCheckAlimentacion(asistencia, 'LUNCH'));
            row.push(crearCheckAlimentacion(asistencia, 'DINNER'));
            row.push(crearCheckAlimentacion(asistencia, 'SNACK'));
        }
        if (PUEDE_EDITAR_MARCACIONES) {
            let acciones = '';
            const nombres = String(asistencia.NOMBRES || '').trim().toUpperCase();
            const apellidos = String(asistencia.APELLIDOS || '').trim().toUpperCase();
            const sinIdentidad = !nombres || !apellidos || nombres === 'SIN NOMBRE' || apellidos === 'SIN APELLIDO';
            const actualizarNombre = sinIdentidad
                ? `<button type="button" class="mk-action-btn is-identity" onclick="actualizarIdentidad(${asistencia.ID_ASISTENCIA}, this)"><i class="fa fa-id-card"></i><span>Actualizar nombre</span></button>`
                : '';
            acciones = `<button type="button" class="mk-action-btn" onclick="abrirEdicionMarcacion(${asistencia.ID_ASISTENCIA})"><i class="fa fa-edit"></i><span>Editar</span></button>${actualizarNombre}`;
            row.push(`<div class="mk-row-actions">${acciones}</div>`);
        }
        asistenciasTable.row.add(row);
    });

    asistenciasTable.draw();
    renderizarTarjetasMoviles(visibles);
    sincronizarChecksMasivos(visibles);
}

const MEAL_UI = {
    LUNCH: { label: 'Almuerzo', selected: 'ALMUERZO_SELECCIONADO', eligible: 'ALMUERZO_ELEGIBLE', consumed: 'ALMUERZO_CONSUMIDO', css: 'is-lunch', icon: 'fa-utensils' },
    DINNER: { label: 'Cena', selected: 'CENA_SELECCIONADA', eligible: 'CENA_ELEGIBLE', consumed: 'CENA_CONSUMIDA', css: 'is-dinner', icon: 'fa-moon' },
    SNACK: { label: 'Lonche', selected: 'LONCHE_SELECCIONADO', eligible: 'LONCHE_ELEGIBLE', consumed: 'LONCHE_CONSUMIDO', css: 'is-snack', icon: 'fa-coffee' }
};

function sincronizarChecksMasivos(asistencias) {
    Object.keys(MEAL_UI).forEach(function (tipo) {
        const config = MEAL_UI[tipo];
        const aplicables = asistencias.filter(function (item) {
            return item[config.eligible] || item[config.selected];
        });
        const seleccionados = aplicables.filter(function (item) {
            return item[config.selected];
        });
        const allChecked = aplicables.length > 0 && seleccionados.length === aplicables.length;
        const partial = seleccionados.length > 0 && seleccionados.length < aplicables.length;
        const disabled = !PUEDE_GESTIONAR_ALIMENTACION || aplicables.length === 0;
        [`meal-all-${tipo}`, `m-meal-all-${tipo}`].forEach(function (inputId) {
            const input = document.getElementById(inputId);
            if (!input) return;
            input.checked = allChecked;
            input.indeterminate = partial;
            input.disabled = disabled;
            const pill = input.closest('.meal-all-pill');
            if (pill) {
                pill.classList.toggle('is-checked', allChecked);
                pill.classList.toggle('is-partial', partial);
                pill.classList.toggle('is-disabled', disabled);
                const dot = pill.querySelector('.meal-all-dot');
                if (dot) {
                    dot.innerHTML = allChecked ? '<i class="fa fa-check"></i>' : (partial ? '<i class="fa fa-minus"></i>' : '');
                }
            }
        });
    });
}

function crearCheckAlimentacion(asistencia, tipo, idPrefix = 'meal', showLabel = false) {
    const config = MEAL_UI[tipo];
    const esAlmuerzo = tipo === 'LUNCH';
    const consumido = Boolean(asistencia[config.consumed]);
    const seleccionado = Boolean(asistencia[config.selected]);
    const elegible = Boolean(asistencia[config.eligible]);
    if (PUEDE_GESTIONAR_ALIMENTACION && esAlmuerzo && asistencia.ALMUERZO_REQUIERE_AUTORIZACION && !seleccionado && !consumido) {
        const workerName = `${asistencia.NOMBRES || ''} ${asistencia.APELLIDOS || ''}`.trim() || (asistencia.NOMBRE_COMPLETO || '');
        return `<div class="meal-chip-wrap">
  <button type="button" class="meal-chip is-lunch is-authorize late-lunch-authorization"
      data-document="${escapeHtml(asistencia.CODIGO_PERSONAL)}"
      data-date="${escapeHtml(asistencia.LOG_FECHA)}"
      data-worker="${escapeHtml(workerName)}"
      data-entry="${escapeHtml(asistencia.HORA_INGRESO || '')}"
      data-mk-tip="Ingreso posterior a las 11:00 a. m. · Clic para autorizar excepcionalmente">
    <i class="fa fa-shield-alt"></i><span class="meal-chip-label">Autorizar</span>
  </button>
</div>`;
    }
    const puedeCambiar = PUEDE_GESTIONAR_ALIMENTACION && !consumido && (seleccionado || elegible);
    const inputId = `${idPrefix}-${tipo}-${asistencia.ID_ASISTENCIA}`;
    const esHoy = String(asistencia.LOG_FECHA || '') === getLocalTodayIso();
    let stateClass = 'is-locked';
    let stateIcon = '<i class="fa fa-lock meal-chip-lock"></i>';
    let titulo = '';
    if (consumido) {
        stateClass = 'is-consumed';
        stateIcon = '<i class="fa fa-check-circle"></i>';
        titulo = `${config.label} consumido`;
    } else if (seleccionado) {
        stateClass = 'is-assigned';
        stateIcon = '<i class="fa fa-check"></i>';
        titulo = `${config.label} asignado · Clic para retirar`;
    } else if (elegible && PUEDE_GESTIONAR_ALIMENTACION) {
        stateClass = 'is-available';
        stateIcon = '<i class="fa fa-plus meal-chip-plus"></i>';
        titulo = `Asignar ${config.label.toLowerCase()}`;
    } else if (!PUEDE_GESTIONAR_ALIMENTACION) {
        titulo = 'Sin permiso para gestionar alimentación';
    } else if (!esHoy) {
        titulo = 'Solo disponible para marcaciones de hoy';
    } else if (esAlmuerzo) {
        titulo = asistencia.ALMUERZO_REQUIERE_AUTORIZACION
            ? 'Ingreso posterior a las 11:00 a. m.'
            : 'Almuerzo disponible desde las 11:00 a. m.';
    } else {
        const salioTemprano = Boolean(
            asistencia.HORA_SALIDA
            && asistencia.HORA_SALIDA < '15:30:00'
            && (!asistencia.HORA_INGRESO || asistencia.HORA_SALIDA >= asistencia.HORA_INGRESO)
        );
        titulo = salioTemprano
            ? 'No elegible (salió antes de las 3:30 p. m.)'
            : `${config.label} disponible desde las 3:30 p. m.`;
    }
    const iconsHtml = showLabel
        ? `<i class="fa ${config.icon}"></i><span class="meal-chip-label">${config.label}</span>${stateIcon}`
        : (stateClass === 'is-locked' ? stateIcon : `<i class="fa ${config.icon}"></i>${stateIcon}`);
    return `<div class="meal-chip-wrap">
  <label class="meal-chip ${config.css} ${stateClass}" for="${inputId}" data-mk-tip="${escapeHtml(titulo)}">
    <input type="checkbox" class="meal-assignment"
        id="${inputId}"
        data-document="${escapeHtml(asistencia.CODIGO_PERSONAL)}"
        data-date="${escapeHtml(asistencia.LOG_FECHA)}"
        data-type="${tipo}"
        ${seleccionado ? 'checked' : ''}
        ${puedeCambiar ? '' : 'disabled'}>
    ${iconsHtml}
    <span class="sr-only">${titulo}</span>
  </label>
</div>`;
}

function formatShortTime(val) {
    if (!val) return '—';
    return String(val).slice(0, 5);
}

function renderizarTarjetasMoviles(visibles) {
    mkVisiblesCache = Array.isArray(visibles) ? visibles : [];
    const cont = document.getElementById('mk-mobile-list');
    if (!cont) return;
    const q = mkMobileQuery;
    const filtradas = q
        ? mkVisiblesCache.filter(function (item) {
            const hay = `${item.CODIGO_PERSONAL || ''} ${item.NOMBRES || ''} ${item.APELLIDOS || ''} ${item.NOMBRE_COMPLETO || ''}`.toLowerCase();
            return hay.indexOf(q) !== -1;
        })
        : mkVisiblesCache;
    if (!filtradas.length) {
        cont.innerHTML = `<div class="mk-m-empty"><i class="fa fa-search mb-1"></i><br>${q ? 'Sin coincidencias para tu búsqueda.' : 'No se encontraron registros.'}</div>`;
        return;
    }
    const slice = filtradas.slice(0, mkMobileLimit);
    const cardsHtml = slice.map(function (asistencia) {
        let estadoClass = 'secondary';
        let estadoTexto = asistencia.ESTADO || 'Sin datos';
        if (asistencia.ESTADO === 'Completado') { estadoClass = 'success'; estadoTexto = 'Completado'; }
        else if (asistencia.ESTADO === 'Completo') { estadoClass = 'info'; estadoTexto = 'Completo'; }
        else if (asistencia.ESTADO === 'Incompleto') { estadoClass = 'warning'; estadoTexto = 'Incompleto'; }
        const nocturno = asistencia.ES_TURNO_NOCTURNO ? '<span class="badge badge-dark"><i class="fa fa-moon"></i> Nocturno</span>' : '';
        let horasPill = '';
        if (asistencia.HORAS_TRABAJADAS) {
            const hm = String(asistencia.HORAS_TRABAJADAS).match(/(\d+)h/);
            const th = hm ? parseInt(hm[1], 10) : 0;
            const hCls = th < 4 ? 'is-low' : (th < 8 ? 'is-warn' : 'is-ok');
            horasPill = `<span class="mk-m-hours ${hCls}">${escapeHtml(asistencia.HORAS_TRABAJADAS)}</span>`;
        }
        const fullName = `${asistencia.NOMBRES || ''} ${asistencia.APELLIDOS || ''}`.trim() || (asistencia.NOMBRE_COMPLETO || 'Sin nombre');
        const mealsHtml = ALIMENTACION_HABILITADA
            ? `<div class="mk-m-meals">${crearCheckAlimentacion(asistencia, 'LUNCH', 'm-meal', true)}${crearCheckAlimentacion(asistencia, 'DINNER', 'm-meal', true)}${crearCheckAlimentacion(asistencia, 'SNACK', 'm-meal', true)}</div>`
            : '';
        let footerHtml = '';
        if (PUEDE_EDITAR_MARCACIONES) {
            const n = String(asistencia.NOMBRES || '').trim().toUpperCase();
            const a = String(asistencia.APELLIDOS || '').trim().toUpperCase();
            const sinId = !n || !a || n === 'SIN NOMBRE' || a === 'SIN APELLIDO';
            const idBtn = sinId ? `<button type="button" class="mk-m-edit-btn is-id" onclick="actualizarIdentidad(${asistencia.ID_ASISTENCIA}, this)"><i class="fa fa-id-card"></i> Actualizar nombre</button>` : '';
            footerHtml = `<div class="mk-m-footer"><button type="button" class="mk-m-edit-btn" onclick="abrirEdicionMarcacion(${asistencia.ID_ASISTENCIA})"><i class="fa fa-edit"></i> Editar marcación</button>${idBtn}</div>`;
        }
        return `<article class="mk-m-card">
            <div class="mk-m-head">
                <div class="mk-m-identity">
                    <div class="mk-m-name">${escapeHtml(fullName)}</div>
                    <div class="mk-m-dni"><span>DNI ${escapeHtml(asistencia.CODIGO_PERSONAL || '—')}</span><span>·</span><span>${escapeHtml(asistencia.LOG_FECHA || '')}</span></div>
                </div>
                <div class="mk-m-status"><span class="badge badge-${estadoClass}">${escapeHtml(estadoTexto)}</span>${nocturno}</div>
            </div>
            <div class="mk-m-times">
                <div class="mk-m-time-pair">
                    <span class="mk-m-time-item" title="Ingreso: ${escapeHtml(asistencia.HORA_INGRESO || '—')}">Ing: <strong>${escapeHtml(formatShortTime(asistencia.HORA_INGRESO))}</strong></span>
                    <span class="mk-m-time-item" title="Salida: ${escapeHtml(asistencia.HORA_SALIDA || '—')}">Sal: <strong>${escapeHtml(formatShortTime(asistencia.HORA_SALIDA))}</strong></span>
                </div>
                ${horasPill}
            </div>
            ${mealsHtml}
            ${footerHtml}
        </article>`;
    }).join('');
    const remaining = filtradas.length - slice.length;
    const moreHtml = remaining > 0
        ? `<button type="button" id="mk-m-load-more" class="mk-m-more-btn">Mostrar ${Math.min(25, remaining)} más (quedan ${remaining})</button>`
        : '';
    cont.innerHTML = cardsHtml + moreHtml;
}

$(document).on('click', '.late-lunch-authorization', function () {
    const button = this;
    const worker = String($(button).data('worker') || '').trim();
    const entry = String($(button).data('entry') || '').trim();
    const detalle = worker
        ? `<strong>${escapeHtml(worker)}</strong> ingresó${entry ? ` a las <strong>${escapeHtml(entry)}</strong>` : ''} (después de las 11:00 a. m.).<br>¿Desea autorizar el almuerzo de forma excepcional?`
        : 'El trabajador ingresó después de las 11:00 a. m. ¿Desea autorizar el almuerzo de forma excepcional?';
    Swal.fire({
        title: 'Autorizar almuerzo excepcional',
        html: detalle,
        icon: 'warning',
        showCancelButton: true,
        confirmButtonText: 'Sí, autorizar',
        cancelButtonText: 'Cancelar',
        confirmButtonColor: '#d97706',
        cancelButtonColor: '#6c7a89',
        reverseButtons: true
    }).then(function (result) {
        if (!result.isConfirmed) return;
        button.disabled = true;
        $(button).addClass('is-loading');
        $.ajax({
            url: '/marcadores/api/alimentacion/asignar/',
            method: 'POST',
            contentType: 'application/json',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
            data: JSON.stringify({
                document: String($(button).data('document')),
                service_date: String($(button).data('date')),
                meal_type: 'LUNCH',
                selected: true,
                late_lunch_authorization: true
            }),
            success: function (response) {
                Swal.fire({
                    toast: true,
                    position: 'top-end',
                    icon: 'success',
                    title: `Almuerzo autorizado por ${response.authorized_by || 'usuario autorizado'}`,
                    showConfirmButton: false,
                    timer: 1800
                });
                filtrarAsistencias();
            },
            error: function (xhr) {
                button.disabled = false;
                $(button).removeClass('is-loading');
                Swal.fire('No se pudo autorizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error');
            }
        });
    });
});

function actualizarAsignacionAlimentacion(input) {
    const $input = $(input);
    const $chip = $input.closest('.meal-chip');
    const selected = input.checked;
    $input.prop('disabled', true);
    $chip.addClass('is-loading');
    $.ajax({
        url: '/marcadores/api/alimentacion/asignar/',
        method: 'POST',
        contentType: 'application/json',
        headers: { 'X-CSRFToken': getCookie('csrftoken') },
        data: JSON.stringify({
            document: String($input.data('document')),
            service_date: String($input.data('date')),
            meal_type: String($input.data('type')),
            selected: selected
        }),
        success: function () {
            const servicio = MEAL_UI[String($input.data('type'))].label;
            Swal.fire({
                toast: true,
                position: 'top-end',
                icon: 'success',
                title: selected ? `${servicio} autorizado` : `${servicio} retirado`,
                showConfirmButton: false,
                timer: 1300
            });
            filtrarAsistencias();
        },
        error: function (xhr) {
            input.checked = !selected;
            $input.prop('disabled', false);
            $chip.removeClass('is-loading');
            Swal.fire('No se pudo actualizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error');
        }
    });
}

function actualizarAsignacionMasiva(input) {
    const tipo = String((input.dataset && input.dataset.mealType) || String(input.id).replace(/^(?:m-)?meal-all-/, ''));
    const config = MEAL_UI[tipo];
    const esAlmuerzo = tipo === 'LUNCH';
    const selected = input.checked;
    const serviceDate = $('#filtro-fecha-inicio').val();
    const asistenciasVisibles = $('#solo-incompletas').is(':checked')
        ? asistenciasActuales.filter(function (item) { return !item.HORA_SALIDA; })
        : asistenciasActuales;
    const items = asistenciasVisibles.filter(function (item) {
        if (item.LOG_FECHA !== serviceDate) return false;
        if (selected) return item[config.eligible];
        return item[config.selected];
    });
    const documents = [...new Set(items.map(item => String(item.CODIGO_PERSONAL || '').trim()).filter(Boolean))];
    if (!documents.length) {
        input.checked = !selected;
        Swal.fire('Sin trabajadores', 'No hay trabajadores aplicables para esta selección.', 'info');
        return;
    }
    input.disabled = true;
    $.ajax({
        url: '/marcadores/api/alimentacion/asignar-masivo/',
        method: 'POST',
        contentType: 'application/json',
        headers: { 'X-CSRFToken': getCookie('csrftoken') },
        data: JSON.stringify({
            documents: documents,
            service_date: serviceDate,
            meal_type: tipo,
            selected: selected
        }),
        success: function (response) {
            const servicio = `${config.label.toLowerCase()}s`;
            const detalle = selected
                ? `${response.updated || 0} ${servicio} autorizados${response.rejected ? ` · ${response.rejected} no elegibles` : ''}`
                : `${response.updated || 0} ${servicio} retirados${response.locked ? ` · ${response.locked} consumos bloqueados` : ''}`;
            Swal.fire({
                toast: true,
                position: 'top-end',
                icon: 'success',
                title: detalle,
                showConfirmButton: false,
                timer: 2200
            });
            filtrarAsistencias();
        },
        error: function (xhr) {
            input.checked = !selected;
            input.disabled = false;
            Swal.fire('No se pudo actualizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error');
        }
    });
}

function getCookie(name) {
    const match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'));
    return match ? decodeURIComponent(match[2]) : '';
}

function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>'"]/g, function (character) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[character];
    });
}

function abrirEdicionMarcacion(id) {
    const asistencia = asistenciasActuales.find(function (item) { return Number(item.ID_ASISTENCIA) === Number(id); });
    if (!asistencia) return;
    $('#editar-id-asistencia').val(asistencia.ID_ASISTENCIA);
    $('#editar-persona').text(asistencia.CODIGO_PERSONAL + ' · ' + asistencia.NOMBRE_COMPLETO);
    $('#editar-fecha').text(asistencia.LOG_FECHA + ' · ' + (asistencia.SEDE_NOMBRE || ''));
    $('#editar-hora-ingreso').val((asistencia.HORA_INGRESO_REAL || asistencia.HORA_INGRESO || '').slice(0, 8));
    $('#editar-hora-salida').val((asistencia.HORA_SALIDA_REAL || asistencia.HORA_SALIDA || '').slice(0, 8));
    $('#editar-motivo').val('');
    $('#editarMarcacionModal').modal('show');
}

function guardarEdicionMarcacion() {
    const payload = {
        id_asistencia: Number($('#editar-id-asistencia').val()),
        hora_ingreso: $('#editar-hora-ingreso').val(),
        hora_salida: $('#editar-hora-salida').val(),
        motivo: $('#editar-motivo').val().trim()
    };
    if (!payload.hora_ingreso || payload.motivo.length < 8) {
        Swal.fire('Datos incompletos', 'Indique la hora de ingreso y un motivo de al menos 8 caracteres.', 'warning');
        return;
    }
    $.ajax({
        url: '/marcadores/api/asistencias/editar/', method: 'POST', contentType: 'application/json',
        headers: { 'X-CSRFToken': getCookie('csrftoken') }, data: JSON.stringify(payload),
        success: function (response) {
            $('#editarMarcacionModal').modal('hide');
            Swal.fire('Actualizado', response.message, 'success');
            filtrarAsistencias();
        },
        error: function (xhr) { Swal.fire('No se pudo actualizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error'); }
    });
}

function actualizarIdentidad(idAsistencia, button) {
    const $button = $(button);
    $button.prop('disabled', true).html('<i class="fa fa-spinner fa-spin"></i> Consultando...');
    $.ajax({
        url: '/marcadores/api/asistencias/actualizar-identidad/',
        method: 'POST',
        contentType: 'application/json',
        headers: { 'X-CSRFToken': getCookie('csrftoken') },
        data: JSON.stringify({ id_asistencia: Number(idAsistencia) }),
        success: function (response) {
            Swal.fire('Identidad actualizada', response.data.nombre_completo, 'success');
            filtrarAsistencias();
        },
        error: function (xhr) {
            Swal.fire('No se pudo actualizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error');
            $button.prop('disabled', false).html('<i class="fa fa-id-card"></i> Actualizar nombre');
        }
    });
}

function abrirHistorial(idAsistencia) {
    $('#historialMarcacionModal').modal('show');
    $('#historial-marcaciones-body').html('<tr><td colspan="7" class="text-center py-4"><i class="fa fa-spinner fa-spin"></i> Cargando historial...</td></tr>');
    $.ajax({
        url: '/marcadores/api/asistencias/historial/', method: 'GET',
        data: idAsistencia ? { id_asistencia: idAsistencia } : {},
        success: function (response) {
            const rows = response.data.map(function (item) {
                const antes = (item.ingreso_anterior || '—') + ' / ' + (item.salida_anterior || '—');
                const despues = (item.ingreso_nuevo || '—') + ' / ' + (item.salida_nueva || '—');
                return `<tr><td>${escapeHtml(item.fecha_modificacion)}</td><td><strong>${escapeHtml(item.codigo_personal)}</strong><br>${escapeHtml(item.nombre_completo)}</td><td>${escapeHtml(antes)}</td><td>${escapeHtml(despues)}</td><td>${escapeHtml(item.motivo)}</td><td>${escapeHtml(item.usuario)}</td><td>${escapeHtml(item.ip || '—')}</td></tr>`;
            });
            $('#historial-marcaciones-body').html(rows.length ? rows.join('') : '<tr><td colspan="7" class="text-center text-muted py-4">Aún no hay modificaciones.</td></tr>');
        },
        error: function (xhr) { $('#historial-marcaciones-body').html('<tr><td colspan="7" class="text-center text-danger py-4">No se pudo cargar el historial.</td></tr>'); }
    });
}

function sincronizarNisiraERP() {
    const fechaInicio = $('#filtro-fecha-inicio').val();
    const fechaFin = $('#filtro-fecha-fin').val();
    const empresa = $('#filtro-empresa').val();
    if (!fechaInicio || !fechaFin) {
        Swal.fire('Periodo requerido', 'Seleccione la fecha inicial y final.', 'warning');
        return;
    }
    Swal.fire({
        title: '¿Sincronizar con NISIRA ERP?',
        html: `Se enviarán las marcaciones del <strong>${escapeHtml(fechaInicio)}</strong> al <strong>${escapeHtml(fechaFin)}</strong> al módulo RRHH · Gestión de Asistencia · Control de Ingreso/Salida Personal.<br><small>Las marcas que ya existen no se duplicarán.</small>`,
        icon: 'warning', showCancelButton: true, confirmButtonText: 'Sí, sincronizar', cancelButtonText: 'Cancelar',
        confirmButtonColor: '#138496'
    }).then(function (result) {
        if (!result.isConfirmed) return;
        const button = $('#btn-sincronizar-erp');
        button.prop('disabled', true).html('<i class="fa fa-spinner fa-spin"></i> Sincronizando...');
        $.ajax({
            url: '/marcadores/api/asistencias/sincronizar-nisira/', method: 'POST', contentType: 'application/json',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
            data: JSON.stringify({ fecha_inicio: fechaInicio, fecha_fin: fechaFin, empresa: empresa, sede: ID_SEDE }),
            success: function (response) {
                const warnings = response.data.warnings || [];
                Swal.fire(warnings.length ? 'Sincronización con observaciones' : 'Sincronización completada',
                    response.message + (warnings.length ? '<br><small>' + warnings.slice(0, 5).map(escapeHtml).join('<br>') + '</small>' : ''),
                    warnings.length ? 'warning' : 'success');
            },
            error: function (xhr) {
                Swal.fire('No se pudo sincronizar', (xhr.responseJSON && xhr.responseJSON.message) || 'Error inesperado', 'error');
            },
            complete: function () {
                button.prop('disabled', false).html('<i class="fa fa-sync-alt"></i> Sincronización ERP');
            }
        });
    });
}

function exportarNisira() {
    const fechaInicio = $('#filtro-fecha-inicio').val();
    const fechaFin = $('#filtro-fecha-fin').val();
    const empresa = $('#filtro-empresa').val();

    let url = '/marcadores/api/exportar-txt/';
    let params = [];

    params.push('sede=' + ID_SEDE);

    if (fechaInicio) {
        params.push('fecha_inicio=' + fechaInicio);
    }
    if (fechaFin) {
        params.push('fecha_fin=' + fechaFin);
    }
    if (empresa) {
        params.push('empresa=' + encodeURIComponent(empresa));
    }

    if (params.length > 0) {
        url += '?' + params.join('&');
    }

    window.open(url, '_blank');

    Swal.fire({
        icon: 'success',
        title: 'Exportación iniciada',
        text: 'Se está descargando el archivo TXT para Nisira',
        timer: 2000,
        showConfirmButton: false
    });
}

function exportarExcel() {
    const fecha = $('#filtro-fecha').val();
    const empresa = $('#filtro-empresa').val();

    let url = '/marcadores/api/exportar-excel/';
    let params = [];

    params.push('sede=' + ID_SEDE);

    if (fecha) {
        params.push('fecha=' + fecha);
    }
    if (empresa) {
        params.push('empresa=' + encodeURIComponent(empresa));
    }

    if (params.length > 0) {
        url += '?' + params.join('&');
    }

    window.open(url, '_blank');

    Swal.fire({
        icon: 'success',
        title: 'Exportación iniciada',
        text: 'Se está descargando el archivo Excel',
        timer: 2000,
        showConfirmButton: false
    });
}
