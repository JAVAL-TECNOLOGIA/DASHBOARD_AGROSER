(function () {
  'use strict';
  const config = document.getElementById('os-create-config');
  if (!config) return;
  const $ = id => document.getElementById(id);
  const money = new Intl.NumberFormat('es-PE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const normalize = value => String(value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase();
  const todayIso = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  };
  const DEFAULT_DELIVERY_PLACE = 'CAR.PANAMERICANA SUR KM. 297 (FTE. AL GRIFO SUBTANJALLA) ICA - ICA - SUBTANJALLA';
  let catalogs = null;
  let serviceLookupLine = null;
  let consumerLookupLine = null;
  let pendingConfirm = null;
  let returnFocus = null;
  let warehouses = [];
  let configDraftBranches = new Set();
  let configDraftWarehouses = new Set();
  const CONFIG_BRANCHES = 'os_enabled_branches';
  const CONFIG_WAREHOUSES = 'os_enabled_warehouses';
  const readConfig = (key, fallback) => {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      return Array.isArray(value) && value.length ? value : fallback;
    } catch (error) { return fallback; }
  };
  const enabledBranches = () => readConfig(CONFIG_BRANCHES, ['028']);
  const enabledWarehouses = () => readConfig(CONFIG_WAREHOUSES, ['028|030']);
  const symbol = () => /dol|usd|d[oó]lar/i.test($('osn-currency').selectedOptions[0]?.textContent || '') ? 'US$' : 'S/';
  const label = (row, includeThird = false) => [row?.[0], row?.[1], includeThird && row?.[2]].filter(Boolean).join(' · ');
  const getCookie = name => {
    const match = document.cookie.split(';').map(part => part.trim()).find(part => part.startsWith(`${name}=`));
    return match ? decodeURIComponent(match.slice(name.length + 1)) : '';
  };

  function setAlert(message, type = 'info') {
    const el = $('os-create-alert');
    el.className = `alert alert-${type}`;
    el.textContent = message;
  }

  function setOptions(id, rows, placeholder) {
    $(id).innerHTML = `<option value="">${esc(placeholder)}</option>` + (rows || []).map(row =>
      `<option value="${esc(row[0])}">${esc(label(row, row.length > 2))}</option>`
    ).join('');
  }

  function filterWarehouses() {
    const selectedBranch = $('osn-branch').value;
    const allowed = enabledWarehouses();
    const available = warehouses.filter(row => row[2] === selectedBranch && allowed.includes(`${row[2]}|${row[0]}`));
    const current = $('osn-warehouse').value;
    setOptions('osn-warehouse', available, 'Seleccione almacén…');
    if (available.some(row => row[0] === current)) $('osn-warehouse').value = current;
    else if (available.length) $('osn-warehouse').value = available.find(row => row[0] === '030')?.[0] || available[0][0];
  }

  function renderSuggestions(menu, matches, labelFor, total, query) {
    if (!matches.length) {
      menu.innerHTML = query ? '<div class="os-create-option-copy p-2">Sin coincidencias</div>' : '';
      return;
    }
    const heading = `<div class="os-create-menu-heading">${query ? `Coincidencias · ${matches.length}${total > matches.length ? '+' : ''}` : `Opciones disponibles · ${matches.length}${total > matches.length ? '+' : ''}`}</div>`;
    const options = matches.map((row, index) => {
      const code = String(row[0] ?? '');
      const fullLabel = String(labelFor(row) ?? '');
      const description = fullLabel.startsWith(code) ? fullLabel.slice(code.length).replace(/^\s*[·-]?\s*/, '') : fullLabel;
      const extra = row[2] && !description.includes(String(row[2])) ? `<small>${esc(row[2])}</small>` : '';
      return `<button type="button" class="os-create-option" data-index="${index}" role="option"><span class="os-create-option-code">${esc(code)}</span><span class="os-create-option-copy">${esc(description)}${extra}</span></button>`;
    }).join('');
    menu.innerHTML = heading + options;
  }

  function attachAutocomplete(inputId, rowsFor, labelFor, choose) {
    const input = $(inputId);
    if (!input || input._osAutocompleteBound) return;
    const menu = input._osAutocompleteMenu || input.parentElement?.querySelector('.os-create-menu');
    if (!menu) throw new Error(`No se encontró la lista desplegable del campo ${inputId}.`);
    input._osAutocompleteMenu = menu;
    input._osAutocompleteBound = true;
    if (menu.parentElement !== document.body) document.body.appendChild(menu);
    let matches = [];
    const scrollParents = [input.closest('.os-create-body'), input.closest('.table-responsive')].filter(Boolean);
    const close = () => { menu.hidden = true; };
    input._osAutocompleteClose = close;
    const position = () => {
      if (menu.hidden) return;
      const rect = input.getBoundingClientRect();
      menu.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - rect.width - 8))}px`;
      menu.style.top = `${rect.bottom + 5}px`;
      menu.style.width = `${Math.min(rect.width, window.innerWidth - 16)}px`;
      menu.style.maxHeight = `${Math.max(90, Math.min(240, window.innerHeight - rect.bottom - 12))}px`;
    };
    const draw = () => {
      const query = normalize(input.value.trim());
      const filtered = (rowsFor() || []).filter(row => !query || normalize(`${labelFor(row)} ${row.join(' ')}`).includes(query));
      matches = filtered.slice(0, 24);
      renderSuggestions(menu, matches, labelFor, filtered.length, query);
      menu.hidden = false;
      position();
    };
    const select = index => {
      const row = matches[index];
      if (!row) return;
      input.value = labelFor(row);
      choose(row);
      close();
    };
    input.addEventListener('focus', draw);
    input.addEventListener('input', () => { choose(null); draw(); });
    input.addEventListener('keydown', event => {
      if (event.key === 'Escape') close();
      if (event.key === 'Enter' && !menu.hidden && matches.length) { event.preventDefault(); select(0); }
      if (event.key === 'ArrowDown' && !menu.hidden) { event.preventDefault(); menu.querySelector('.os-create-option')?.focus(); }
    });
    menu.addEventListener('mousedown', event => event.preventDefault());
    menu.addEventListener('click', event => {
      const option = event.target.closest('[data-index]');
      if (option) select(Number(option.dataset.index));
    });
    input.addEventListener('blur', () => setTimeout(close, 120));
    window.addEventListener('scroll', position, true);
    window.addEventListener('resize', position);
    scrollParents.forEach(parent => parent.addEventListener('scroll', position));
  }

  async function loadCatalogs() {
    if (catalogs) return;
    setAlert('Cargando catálogos de NISIRA…', 'info');
    const response = await fetch(config.dataset.catalogUrl, { headers: { 'Accept': 'application/json' } });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw new Error(payload.message || 'No se pudieron cargar los catálogos.');
    catalogs = payload.data;
    const catalogLabels = { proveedores: 'proveedores', areas: 'áreas', responsables: 'responsables', monedas: 'monedas', pagos: 'formas de pago', sucursales: 'sucursales', almacenes: 'almacenes', productos: 'servicios/productos', consumidores: 'centros de costo', documento: 'numeración del documento' };
    const failedCatalogs = (payload.catalogos_fallidos || []).map(key => catalogLabels[key] || key);
    warehouses = catalogs.almacenes || [];
    const branches = (catalogs.sucursales || []).filter(row => enabledBranches().includes(row[0]));
    setOptions('osn-branch', branches, 'Seleccione sucursal…');
    setOptions('osn-responsible', catalogs.responsables, 'Seleccione responsable…');
    setOptions('osn-currency', catalogs.monedas, 'Seleccione moneda…');
    $('osn-branch').value = branches.find(row => row[0] === '028')?.[0] || branches[0]?.[0] || '';
    if (catalogs.responsables?.length === 1) $('osn-responsible').value = catalogs.responsables[0][0];
    if (catalogs.monedas?.length) $('osn-currency').value = catalogs.monedas[0][0];
    $('osn-number').value = catalogs.siguiente_correlativo || 'Automático';
    $('osn-document').value = catalogs.documento || 'OSR';
    filterWarehouses();
    attachAutocomplete('osn-provider-search', () => catalogs.proveedores || [], row => label(row, true), row => {
      $('osn-provider').value = row ? row[0] : '';
      $('osn-provider-ruc').value = row ? row[2] || '' : '';
      $('osn-provider-address').value = row ? row[3] || '' : '';
      $('osn-provider-account').value = row ? row[4] || '' : '';
    });
    attachAutocomplete('osn-payment-search', () => catalogs.pagos || [], row => label(row), row => $('osn-payment').value = row?.[0] || '');
    attachAutocomplete('osn-area-search', () => catalogs.areas || [], row => label(row), row => {
      $('osn-area').value = row?.[0] || '';
      syncLineAreas();
    });
    if (failedCatalogs.length) setAlert(`No se pudieron cargar estos datos: ${failedCatalogs.join(', ')}. Los demás catálogos sí están disponibles.`, 'warning');
    else setAlert('La orden se registrará en NISIRA como Pendiente.', 'info');
  }

  function recalculate() {
    let subtotal = 0, taxTotal = 0, grand = 0;
    [...$('osn-lines').rows].forEach(row => {
      const quantity = Number(row.querySelector('.osn-quantity').value || 0);
      const price = Number(row.querySelector('.osn-price').value || 0);
      const rate = Number(row.querySelector('.osn-tax').value || 0);
      const full = quantity * price;
      const base = rate ? full / (1 + rate / 100) : full;
      const tax = full - base;
      subtotal += base; taxTotal += tax; grand += full;
      row.querySelector('.osn-line-total').textContent = `${symbol()} ${money.format(full)}`;
    });
    $('osn-subtotal').textContent = `${symbol()} ${money.format(subtotal)}`;
    $('osn-tax-total').textContent = `${symbol()} ${money.format(taxTotal)}`;
    $('osn-total').textContent = `${symbol()} ${money.format(grand)}`;
  }

  function addLine() {
    const body = $('osn-lines');
    const row = document.createElement('tr');
    const number = body.rows.length + 1;
    row.innerHTML = `<td class="osn-item-number">${String(number).padStart(3, '0')}</td>
      <td><input class="form-control osn-code" readonly placeholder="Código"></td>
      <td><input class="form-control osn-product-search" autocomplete="off" placeholder="Código o descripción · F2 para buscar" title="Presiona F2 para abrir la búsqueda"><input class="osn-product" type="hidden"></td>
      <td><input class="form-control osn-unit" readonly placeholder="U.M."></td>
      <td><input class="form-control osn-consumer-search" autocomplete="off" placeholder="Centro de costo · F2 para buscar" title="Presiona F2 para buscar consumidor"><input class="osn-consumer" type="hidden"></td>
      <td><input class="form-control osn-quantity" type="number" min="0.001" step="0.001" value="1"></td>
      <td><input class="form-control osn-price" type="number" min="0" step="0.000001" value="0"></td>
      <td><select class="form-control osn-tax"><option value="18">18%</option><option value="0">0%</option></select></td>
      <td><input class="form-control osn-line-area" readonly aria-label="Área de la orden"></td>
      <td><input class="form-control osn-consumer-description" readonly placeholder="Descripción del centro de costo"></td>
      <td class="osn-line-total">S/ 0.00</td><td><button type="button" class="osn-remove-line" aria-label="Quitar servicio"><i class="fa fa-times"></i></button></td>`;
    body.appendChild(row);
    row.querySelector('.osn-line-area').value = $('osn-area').value || '';
    const serviceSearch = row.querySelector('.osn-product-search');
    serviceSearch.addEventListener('input', () => {
      row.querySelector('.osn-product').value = '';
      row.querySelector('.osn-code').value = '';
      row.querySelector('.osn-unit').value = '';
    });
    serviceSearch.addEventListener('keydown', event => {
      if (event.key === 'F2' || event.code === 'F2') {
        event.preventDefault();
        openServiceLookup(row);
      }
    });
    const consumerSearch = row.querySelector('.osn-consumer-search');
    consumerSearch.addEventListener('input', () => {
      row.querySelector('.osn-consumer').value = '';
      row.querySelector('.osn-consumer-description').value = '';
    });
    consumerSearch.addEventListener('keydown', event => {
      if (event.key === 'F2' || event.code === 'F2') {
        event.preventDefault();
        openConsumerLookup(row);
      }
    });
    row.addEventListener('input', recalculate);
    row.addEventListener('change', recalculate);
    row.querySelector('.osn-remove-line').addEventListener('click', () => {
      if (body.rows.length > 1) row.remove();
      [...body.rows].forEach((line, index) => line.querySelector('.osn-item-number').textContent = String(index + 1).padStart(3, '0'));
      recalculate();
    });
    recalculate();
  }

  function openServiceLookup(line) {
    serviceLookupLine = line;
    line.querySelector('.osn-product-search')._osAutocompleteClose?.();
    const search = $('os-service-lookup-search');
    search.value = line.querySelector('.osn-product-search').value.trim();
    renderServiceLookup(search.value);
    window.jQuery('#os-service-lookup-modal').modal('show');
    setTimeout(() => { search.focus(); search.select(); }, 250);
  }

  function renderServiceLookup(term) {
    const query = normalize(String(term || '').trim());
    const body = $('os-service-lookup-body');
    if (query.length < 2) {
      body.innerHTML = '<tr><td colspan="3" class="os-service-lookup-empty">Escribe al menos 2 caracteres.</td></tr>';
      return;
    }
    const rows = (catalogs?.productos || []).filter(item => normalize(item.join(' ')).includes(query)).slice(0, 100);
    body.innerHTML = rows.map((item, index) => `<tr class="os-service-lookup-row" tabindex="0" data-index="${index}"><td><strong>${esc(item[0])}</strong></td><td>${esc(item[1])}</td><td>${esc(item[2] || '')}</td><td><button class="os-service-choose" type="button" data-index="${index}">Elegir</button></td></tr>`).join('') || '<tr><td colspan="4" class="os-service-lookup-empty">No se encontraron servicios.</td></tr>';
  }

  function chooseServiceLookup(index) {
    const item = (catalogs?.productos || []).filter(row => normalize(row.join(' ')).includes(normalize($('os-service-lookup-search').value.trim()))).slice(0, 100)[index];
    if (!item || !serviceLookupLine) return;
    const line = serviceLookupLine;
    line.querySelector('.osn-product').value = item[0] || '';
    line.querySelector('.osn-code').value = item[0] || '';
    line.querySelector('.osn-unit').value = item[2] || '';
    line.querySelector('.osn-product-search').value = item[1] || '';
    serviceLookupLine = null;
    window.jQuery('#os-service-lookup-modal').modal('hide');
    setTimeout(() => line.querySelector('.osn-quantity').focus(), 120);
  }

  function openConsumerLookup(line) {
    consumerLookupLine = line;
    const search = $('os-consumer-lookup-search');
    search.oninput = () => renderConsumerLookup(search.value);
    search.onchange = () => renderConsumerLookup(search.value);
    $('os-consumer-lookup-submit').onclick = () => renderConsumerLookup(search.value);
    search.value = line.querySelector('.osn-consumer-search').value.trim();
    renderConsumerLookup(search.value);
    window.jQuery('#os-consumer-lookup-modal').modal('show');
    setTimeout(() => { search.focus(); search.select(); }, 250);
  }

  function filteredConsumers(term) {
    const query = normalize(String(term || '').trim());
    return query.length < 2 ? [] : (catalogs?.consumidores || [])
      .filter(item => normalize(item.join(' ')).includes(query))
      .slice(0, 100);
  }

  function renderConsumerLookup(term) {
    const query = String(term || '').trim();
    const body = $('os-consumer-lookup-body');
    if (query.length < 2) {
      body.innerHTML = '<tr><td colspan="4" class="os-service-lookup-empty">Escribe al menos 2 caracteres.</td></tr>';
      return;
    }
    const rows = filteredConsumers(query);
    body.innerHTML = rows.map((item, index) => `<tr><td><strong>${esc(item[0])}</strong></td><td>${esc(item[1])}</td><td>${esc(item[0])}</td><td><button class="os-consumer-choose" type="button" data-index="${index}">Elegir</button></td></tr>`).join('') || '<tr><td colspan="4" class="os-service-lookup-empty">No se encontraron consumidores.</td></tr>';
    body.querySelectorAll('.os-consumer-choose').forEach(button => {
      button.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        chooseConsumerLookup(Number(button.dataset.index));
      });
    });
  }

  function chooseConsumerLookup(index) {
    const item = filteredConsumers($('os-consumer-lookup-search').value)[index];
    if (!item || !consumerLookupLine) return;
    const line = consumerLookupLine;
    line.querySelector('.osn-consumer').value = item[0] || '';
    line.querySelector('.osn-consumer-search').value = label(item);
    line.querySelector('.osn-consumer-description').value = item[1] || '';
    consumerLookupLine = null;
    window.jQuery('#os-consumer-lookup-modal').modal('hide');
    setTimeout(() => line.querySelector('.osn-quantity').focus(), 120);
  }

  function syncLineAreas() {
    const area = $('osn-area').value || '';
    document.querySelectorAll('#osn-lines .osn-line-area').forEach(input => { input.value = area; });
  }

  async function loadExchangeRate() {
    const date = $('osn-date').value;
    if (!date) { $('osn-rate').value = ''; return; }
    try {
      const response = await fetch(`${config.dataset.tcUrl}?fecha=${encodeURIComponent(date)}`);
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.message || 'No se encontró el tipo de cambio.');
      $('osn-rate').value = Number(payload.tipo_cambio).toFixed(4);
      $('os-create-alert').className = 'alert alert-info';
      $('os-create-alert').textContent = 'La orden se registrará en NISIRA como Pendiente.';
    } catch (error) {
      $('osn-rate').value = 'Sin TC';
      setAlert(error.message, 'danger');
    }
  }

  function confirmSave() {
    return new Promise(resolve => {
      pendingConfirm = resolve;
      returnFocus = document.activeElement;
      $('os-create-confirm').hidden = false;
      $('osn-confirm-cancel').focus({ preventScroll: true });
    });
  }

  function closeConfirm(accepted) {
    if (!pendingConfirm) return;
    const resolve = pendingConfirm;
    pendingConfirm = null;
    $('os-create-confirm').hidden = true;
    if (returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
    resolve(Boolean(accepted));
  }

  async function openConfig() {
    try {
      await loadCatalogs();
      configDraftBranches = new Set(enabledBranches());
      configDraftWarehouses = new Set(enabledWarehouses());
      $('os-config-warehouse-search').value = '';
      renderConfig();
      window.jQuery('#os-config-modal').modal('show');
    } catch (error) {
      $('os-alert').textContent = error.message || 'No se pudieron cargar sucursales y almacenes.';
      $('os-alert').hidden = false;
    }
  }

  function renderConfig(term = '') {
    if (!catalogs) return;
    const query = normalize(term.trim());
    $('os-config-branches').innerHTML = (catalogs.sucursales || []).map(row =>
      `<label class="os-config-option"><input type="checkbox" class="os-config-branch" value="${esc(row[0])}" ${configDraftBranches.has(row[0]) ? 'checked' : ''}><span><strong>${esc(row[0])} · ${esc(row[1])}</strong><small>Sucursal NISIRA</small></span></label>`
    ).join('') || '<div class="p-3 text-muted">No hay sucursales disponibles.</div>';
    const visible = (catalogs.almacenes || []).filter(row => !query || normalize(row.join(' ')).includes(query));
    $('os-config-warehouses').innerHTML = visible.map(row => {
      const key = `${row[2]}|${row[0]}`;
      return `<label class="os-config-option"><input type="checkbox" class="os-config-warehouse" value="${esc(key)}" ${configDraftWarehouses.has(key) ? 'checked' : ''}><span><strong>${esc(row[0])} · ${esc(row[1])}</strong><small>Sucursal ${esc(row[2])}</small></span></label>`;
    }).join('') || '<div class="p-3 text-muted">No hay almacenes disponibles.</div>';
    document.querySelectorAll('.os-config-branch').forEach(input => input.addEventListener('change', () => {
      if (input.checked) configDraftBranches.add(input.value); else configDraftBranches.delete(input.value);
    }));
    document.querySelectorAll('.os-config-warehouse').forEach(input => input.addEventListener('change', () => {
      if (input.checked) configDraftWarehouses.add(input.value); else configDraftWarehouses.delete(input.value);
    }));
  }

  function saveConfig() {
    const branches = [...configDraftBranches];
    const allowedWarehouses = [...configDraftWarehouses].filter(key => branches.includes(key.split('|')[0]));
    if (!branches.length || !allowedWarehouses.length) {
      $('os-config-alert').className = 'alert alert-warning';
      $('os-config-alert').textContent = 'Habilita al menos una sucursal y un almacén de esa sucursal.';
      return;
    }
    localStorage.setItem(CONFIG_BRANCHES, JSON.stringify(branches));
    localStorage.setItem(CONFIG_WAREHOUSES, JSON.stringify(allowedWarehouses));
    const currentBranch = $('osn-branch').value;
    if (!$('os-create-modal').classList.contains('show')) {
      setOptions('osn-branch', (catalogs.sucursales || []).filter(row => branches.includes(row[0])), 'Seleccione sucursal…');
      $('osn-branch').value = branches.includes(currentBranch) ? currentBranch : (branches.includes('028') ? '028' : branches[0]);
    }
    filterWarehouses();
    window.jQuery('#os-config-modal').modal('hide');
  }

  async function save() {
    const lines = [...$('osn-lines').rows];
    const required = ['osn-provider', 'osn-branch', 'osn-warehouse', 'osn-payment', 'osn-area', 'osn-responsible', 'osn-currency', 'osn-date', 'osn-start', 'osn-end', 'osn-rate', 'osn-place'];
    if (required.some(id => !$(id).value.trim()) || !lines.length || lines.some(row => !row.querySelector('.osn-product').value || !row.querySelector('.osn-consumer').value || Number(row.querySelector('.osn-quantity').value) <= 0 || Number(row.querySelector('.osn-price').value) < 0)) {
      setAlert('Complete los campos obligatorios y revise servicio, centro de costo, cantidad e importe.', 'danger');
      return;
    }
    if ($('osn-end').value < $('osn-start').value) { setAlert('La fecha de fin del servicio no puede ser anterior a la fecha de inicio.', 'danger'); return; }
    if (!await confirmSave()) return;
    const payload = {
      proveedor: $('osn-provider').value, sucursal: $('osn-branch').value, almacen: $('osn-warehouse').value,
      forma_pago: $('osn-payment').value, area: $('osn-area').value, responsable: $('osn-responsible').value,
      moneda: $('osn-currency').value, fecha: $('osn-date').value, fecha_inicio: $('osn-start').value,
      fecha_fin: $('osn-end').value,
      lugar_entrega: $('osn-place').value.trim(),
      nota: $('osn-note').value, items: lines.map(row => ({
        producto: row.querySelector('.osn-product').value, unidad: row.querySelector('.osn-unit').value,
        consumidor: row.querySelector('.osn-consumer').value, cantidad: row.querySelector('.osn-quantity').value,
        precio: row.querySelector('.osn-price').value, igv: row.querySelector('.osn-tax').value
      }))
    };
    const button = $('osn-save');
    button.disabled = true;
    button.innerHTML = '<i class="fa fa-spinner fa-spin"></i> Registrando…';
    try {
      const response = await fetch(config.dataset.createUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken'), 'Accept': 'application/json' },
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok || !result.success) throw new Error(result.message || 'No se pudo registrar la orden.');
      catalogs = null;
      $('osn-success-number').textContent = result.numero_orden || `OS-${result.serie || '0001'}-${result.numero || ''}`;
      window.jQuery('#os-create-modal').one('hidden.bs.modal', () => {
        $('os-create-success').hidden = false;
        $('osn-success-close').focus({ preventScroll: true });
        document.dispatchEvent(new Event('os:refresh'));
      });
      window.jQuery('#os-create-modal').modal('hide');
    } catch (error) {
      setAlert(error.message, 'danger');
    } finally {
      button.disabled = false;
      button.innerHTML = '<i class="fa fa-save"></i> Registrar en NISIRA';
    }
  }

  async function openModal() {
    $('osn-lines').innerHTML = '';
    $('osn-provider-search').value = ''; $('osn-provider').value = '';
    $('osn-provider-ruc').value = ''; $('osn-provider-address').value = ''; $('osn-provider-account').value = '';
    $('osn-payment-search').value = ''; $('osn-payment').value = '';
    $('osn-area-search').value = ''; $('osn-area').value = '';
    $('osn-place').value = DEFAULT_DELIVERY_PLACE;
    $('osn-note').value = '';
    $('osn-date').value = todayIso(); $('osn-start').value = todayIso(); $('osn-end').value = todayIso();
    setAlert('Cargando catálogos de NISIRA…', 'info');
    window.jQuery('#os-create-modal').modal('show');
    try {
      await loadCatalogs();
      await loadExchangeRate();
      addLine();
    } catch (error) { setAlert(error.message, 'danger'); }
  }

  $('os-new-open').addEventListener('click', openModal);
  $('os-config-open').addEventListener('click', openConfig);
  $('os-config-save').addEventListener('click', saveConfig);
  $('os-config-warehouse-search').addEventListener('input', event => renderConfig(event.target.value));
  $('osn-add-line').addEventListener('click', addLine);
  $('os-service-lookup-search').addEventListener('input', event => renderServiceLookup(event.target.value));
  $('os-service-lookup-search').addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); renderServiceLookup(event.target.value); }
  });
  $('os-service-lookup-submit').addEventListener('click', () => renderServiceLookup($('os-service-lookup-search').value));
  $('os-service-lookup-body').addEventListener('click', event => {
    const button = event.target.closest('.os-service-choose');
    if (button) { chooseServiceLookup(Number(button.dataset.index)); return; }
    const row = event.target.closest('.os-service-lookup-row');
    if (row) chooseServiceLookup(Number(row.dataset.index));
  });
  $('os-service-lookup-body').addEventListener('keydown', event => {
    const row = event.target.closest('.os-service-lookup-row');
    if (row && event.key === 'Enter') { event.preventDefault(); chooseServiceLookup(Number(row.dataset.index)); }
  });
  window.jQuery('#os-service-lookup-modal').on('hidden.bs.modal', () => { serviceLookupLine = null; });
  $('os-consumer-lookup-search').addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); renderConsumerLookup(event.target.value); }
  });
  window.jQuery('#os-consumer-lookup-modal').on('hidden.bs.modal', () => { consumerLookupLine = null; });
  $('osn-save').addEventListener('click', save);
  $('osn-date').addEventListener('change', loadExchangeRate);
  $('osn-branch').addEventListener('change', filterWarehouses);
  $('osn-currency').addEventListener('change', recalculate);
  $('osn-confirm-accept').addEventListener('click', () => closeConfirm(true));
  $('osn-confirm-cancel').addEventListener('click', () => closeConfirm(false));
  $('osn-confirm-close').addEventListener('click', () => closeConfirm(false));
  $('os-create-confirm').querySelector('[data-os-confirm-cancel]').addEventListener('click', () => closeConfirm(false));
  $('osn-success-close').addEventListener('click', () => { $('os-create-success').hidden = true; $('os-new-open').focus({ preventScroll: true }); });
  window.jQuery('#os-create-modal').on('hidden.bs.modal', () => {
    document.querySelectorAll('.os-create-menu').forEach(menu => { menu.hidden = true; });
  });
  document.addEventListener('keydown', event => {
    if (pendingConfirm && event.key === 'Escape') { event.preventDefault(); closeConfirm(false); }
    if (!$('os-create-success').hidden && event.key === 'Escape') { event.preventDefault(); $('osn-success-close').click(); }
  });
})();
