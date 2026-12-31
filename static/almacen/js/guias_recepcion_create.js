(function () {
  "use strict";

  const CFG = window.GR_CREATE_CONFIG || {};
  const $ = function (id) {
    return document.getElementById(id);
  };
  const esc = function (v) {
    return String(v == null ? "" : v).replace(/[&<>'"]/g, function (c) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        "'": "&#39;",
        '"': "&quot;",
      }[c];
    });
  };
  const moneyFmt = new Intl.NumberFormat("es-PE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const CONFIG_BRANCHES = "oc_enabled_branches";
  const CONFIG_WAREHOUSES = "oc_enabled_warehouses";
  const CONFIG_DOC_PROV = "gr_enabled_doc_prov";
  const CONFIG_GREM = "gr_enabled_grem";

  const ALL_DOC_PROV = [
    ["FAC", "Factura"],
    ["BOL", "Boleta"],
    ["GPF", "Guía / Doc. proveedor"],
  ];
  const ALL_GREM = [
    ["REM", "Guía de Remisión"],
    ["FAC", "Factura"],
  ];

  function readConfig(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      return Array.isArray(value) && value.length ? value : fallback;
    } catch (_) {
      return fallback;
    }
  }
  const enabledBranches = function () {
    return readConfig(CONFIG_BRANCHES, ["028"]);
  };
  const enabledWarehouses = function () {
    return readConfig(CONFIG_WAREHOUSES, ["028|030"]);
  };
  const enabledDocProv = function () {
    const raw = readConfig(CONFIG_DOC_PROV, ["FAC"]);
    return raw.includes("FAC") ? raw : ["FAC"].concat(raw);
  };
  const enabledGrem = function () {
    const raw = readConfig(CONFIG_GREM, ["REM"]);
    return raw.includes("REM") ? raw : ["REM"].concat(raw);
  };

  function renderDocTypeControls(keepDoc, keepGrem) {
    const docSel = $("grn-doc-prov-tipo");
    const docWrap = $("grn-doc-prov-wrap");
    if (docSel) {
      const allowed = new Set(enabledDocProv());
      const list = ALL_DOC_PROV.filter(function (d) {
        return allowed.has(d[0]);
      });
      docSel.innerHTML = list
        .map(function (d) {
          return `<option value="${esc(d[0])}" title="${esc(d[1])}">${esc(d[0])}</option>`;
        })
        .join("");
      docSel.value = keepDoc && allowed.has(keepDoc) ? keepDoc : "FAC";
      const locked = list.length <= 1;
      docSel.disabled = locked;
      docSel.tabIndex = locked ? -1 : 0;
      docSel.classList.toggle("is-locked", locked);
      if (docWrap) docWrap.classList.toggle("has-select", !locked);
    }

    const remSel = $("grn-grem-tipo");
    const remWrap = $("grn-grem-wrap");
    if (remSel) {
      const allowed = new Set(enabledGrem());
      const list = ALL_GREM.filter(function (d) {
        return allowed.has(d[0]);
      });
      remSel.innerHTML = list
        .map(function (d) {
          return `<option value="${esc(d[0])}" title="${esc(d[1])}">${esc(d[0])}</option>`;
        })
        .join("");
      remSel.value = keepGrem && allowed.has(keepGrem) ? keepGrem : "REM";
      const locked = list.length <= 1;
      remSel.disabled = locked;
      remSel.tabIndex = locked ? -1 : 0;
      remSel.classList.toggle("is-locked", locked);
      if (remWrap) remWrap.classList.toggle("has-select", !locked);
    }
  }

  function updateMetaStrip() {
    const doc = $("grn-documento") ? $("grn-documento").value : "GRC";
    const ser = $("grn-serie") ? $("grn-serie").value : "0001";
    const num = $("grn-numero") ? $("grn-numero").value : "Automático";
    const op = $("grn-operacion") ? $("grn-operacion").value : "IALM";
    const numOp = $("grn-numoperacion")
      ? $("grn-numoperacion").value
      : "Automático";
    const per = $("grn-periodo") ? $("grn-periodo").value : "—";
    const emi = $("grn-emisor") ? $("grn-emisor").value : "001";
    const tc = $("grn-tc") ? $("grn-tc").value : "—";

    if ($("grn-doc-display"))
      $("grn-doc-display").textContent = `${doc} ${ser}-${num}`;
    if ($("grn-op-display"))
      $("grn-op-display").textContent = `${op.split("·")[0].trim()} · ${numOp}`;
    if ($("grn-periodo-display"))
      $("grn-periodo-display").textContent = per || "—";
    if ($("grn-emisor-display"))
      $("grn-emisor-display").textContent = emi.split("·")[0].trim();
    if ($("grn-tc-display")) $("grn-tc-display").textContent = tc || "—";
  }

  function updateOcCounter() {
    const el = $("grn-oc-counter");
    if (!el) return;
    if (!approvedOcs.length) {
      el.textContent = "";
      return;
    }
    const sel = selectedOcIds.size;
    el.textContent = `${approvedOcs.length} ${approvedOcs.length === 1 ? "aprobada" : "aprobadas"}${sel ? ` · ${sel} ${sel === 1 ? "vinculada" : "vinculadas"}` : ""}`;
  }

  let catalogs = null;
  let approvedOcs = [];
  let selectedOcIds = new Set();
  let detailRows = [];
  let pickerDraftItems = new Set();
  let pickerFocusedOcId = null;
  let isLoadingOcs = false;
  let currentTc = 0;
  let confirmResolver = null;
  let cfgDraftBranches = new Set();
  let cfgDraftWarehouses = new Set();
  const datePickers = {};

  const itemKey = function (idcompra, itemref) {
    return `${idcompra}|${itemref}`;
  };

  function initDatePickers() {
    if (typeof flatpickr !== "function") return;
    if (flatpickr.l10ns && flatpickr.l10ns.es) {
      flatpickr.localize(flatpickr.l10ns.es);
    }
    [
      "gr-desde",
      "gr-hasta",
      "grn-fecha",
      "grn-doc-prov-fecha",
      "grn-grem-fecha",
    ].forEach(function (id) {
      const el = $(id);
      if (!el || datePickers[id]) return;
      const initial = el.value || undefined;
      const opts = {
        dateFormat: "Y-m-d",
        altInput: true,
        altFormat: "d/m/Y",
        altInputClass: el.className + " gr-date-input",
        disableMobile: true,
        allowInput: false,
        defaultDate: initial,
      };
      if (id === "grn-fecha") {
        opts.onChange = function () {
          refreshTc();
        };
      }
      datePickers[id] = flatpickr(el, opts);
    });
  }

  function setDateValue(id, isoDate) {
    const fp = datePickers[id];
    if (fp) {
      if (isoDate) fp.setDate(isoDate, false, "Y-m-d");
      else fp.clear();
      return;
    }
    const el = $(id);
    if (el) el.value = isoDate || "";
  }

  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return m ? decodeURIComponent(m[2]) : "";
  }

  function showAlert(msg, kind) {
    const box = $("gr-new-alert");
    if (!box) return;
    if (!msg) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    box.className = `alert alert-${kind || "info"} gr-new-alert`;
    box.textContent = msg;
    box.hidden = false;
  }

  function currencySymbol(code) {
    return code === "02" ? "US$" : "S/";
  }

  function setOptions(selectEl, rows, placeholder) {
    if (!selectEl) return;
    const head = placeholder
      ? `<option value="">${esc(placeholder)}</option>`
      : "";
    selectEl.innerHTML =
      head +
      rows
        .map(function (r) {
          return `<option value="${esc(r[0])}">${esc(r[0])} · ${esc(r[1])}</option>`;
        })
        .join("");
  }

  async function ensureCatalogs(force) {
    if (catalogs && !force) return catalogs;
    const res = await fetch(CFG.catalogosUrl, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
    });
    const payload = await res.json();
    if (!res.ok || !payload.success) {
      throw new Error(
        payload.message || "No se pudieron cargar los catálogos de NISIRA.",
      );
    }
    catalogs = payload.data;
    return catalogs;
  }

  function fillBranchesAndWarehouses(selectedBranch, selectedWarehouse) {
    if (!catalogs) return;
    const eb = new Set(enabledBranches());
    let branches = catalogs.sucursales.filter(function (s) {
      return eb.has(s[0]);
    });
    if (!branches.length) branches = catalogs.sucursales.slice(0, 1);
    setOptions($("grn-sucursal"), branches);
    const branchVal =
      selectedBranch &&
      branches.some(function (b) {
        return b[0] === selectedBranch;
      })
        ? selectedBranch
        : branches[0]
          ? branches[0][0]
          : "";
    $("grn-sucursal").value = branchVal;
    filterWarehouses(selectedWarehouse);
  }

  function filterWarehouses(preferred) {
    if (!catalogs) return;
    const branch = $("grn-sucursal").value;
    const ew = new Set(enabledWarehouses());
    let list = catalogs.almacenes.filter(function (a) {
      return a[2] === branch && ew.has(`${a[2]}|${a[0]}`);
    });
    if (!list.length) {
      list = catalogs.almacenes.filter(function (a) {
        return a[2] === branch;
      });
    }
    setOptions($("grn-almacen"), list, list.length ? "" : "Sin almacenes");
    if (
      preferred &&
      list.some(function (a) {
        return a[0] === preferred;
      })
    ) {
      $("grn-almacen").value = preferred;
    } else if (list.length) {
      $("grn-almacen").value = list[0][0];
    }
  }

  function openConfig() {
    ensureCatalogs(false)
      .then(function () {
        cfgDraftBranches = new Set(enabledBranches());
        cfgDraftWarehouses = new Set(enabledWarehouses());
        const dp = new Set(enabledDocProv());
        const gr = new Set(enabledGrem());
        if ($("gr-cfg-doc-BOL")) $("gr-cfg-doc-BOL").checked = dp.has("BOL");
        if ($("gr-cfg-doc-GPF")) $("gr-cfg-doc-GPF").checked = dp.has("GPF");
        if ($("gr-cfg-grem-FAC")) $("gr-cfg-grem-FAC").checked = gr.has("FAC");
        renderConfig("");
        window.jQuery("#gr-config-modal").modal("show");
      })
      .catch(function (err) {
        alert(err.message || "Error al cargar sucursales y almacenes.");
      });
  }

  function renderConfig(filterText) {
    if (!catalogs) return;
    const q = String(filterText || "")
      .trim()
      .toUpperCase();
    $("gr-config-branches").innerHTML = catalogs.sucursales
      .map(function (b) {
        const checked = cfgDraftBranches.has(b[0]) ? "checked" : "";
        return `<label class="gr-config-option"><input type="checkbox" data-cfg-b="${esc(b[0])}" ${checked}><span><strong>${esc(b[1])}</strong><small>Código ${esc(b[0])}</small></span></label>`;
      })
      .join("");
    const whs = catalogs.almacenes.filter(function (w) {
      if (!cfgDraftBranches.size || cfgDraftBranches.has(w[2])) {
        if (!q) return true;
        return `${w[0]} ${w[1]} ${w[2]}`.toUpperCase().includes(q);
      }
      return false;
    });
    $("gr-config-warehouses").innerHTML = whs.length
      ? whs
          .map(function (w) {
            const key = `${w[2]}|${w[0]}`;
            const checked = cfgDraftWarehouses.has(key) ? "checked" : "";
            return `<label class="gr-config-option"><input type="checkbox" data-cfg-w="${esc(key)}" ${checked}><span><strong>${esc(w[1])}</strong><small>Sucursal ${esc(w[2])} · Almacén ${esc(w[0])}</small></span></label>`;
          })
          .join("")
      : '<div class="gr-oc-empty">No hay almacenes para la selección actual.</div>';
  }

  function saveConfig() {
    if (!cfgDraftBranches.size || !cfgDraftWarehouses.size) {
      alert("Seleccione al menos una sucursal y un almacén.");
      return;
    }
    localStorage.setItem(
      CONFIG_BRANCHES,
      JSON.stringify(Array.from(cfgDraftBranches)),
    );
    localStorage.setItem(
      CONFIG_WAREHOUSES,
      JSON.stringify(Array.from(cfgDraftWarehouses)),
    );
    const nextDocProv = ["FAC"];
    if ($("gr-cfg-doc-BOL") && $("gr-cfg-doc-BOL").checked)
      nextDocProv.push("BOL");
    if ($("gr-cfg-doc-GPF") && $("gr-cfg-doc-GPF").checked)
      nextDocProv.push("GPF");
    localStorage.setItem(CONFIG_DOC_PROV, JSON.stringify(nextDocProv));

    const nextGrem = ["REM"];
    if ($("gr-cfg-grem-FAC") && $("gr-cfg-grem-FAC").checked)
      nextGrem.push("FAC");
    localStorage.setItem(CONFIG_GREM, JSON.stringify(nextGrem));

    window.jQuery("#gr-config-modal").modal("hide");
    if (window.jQuery("#gr-new-modal").hasClass("show")) {
      fillBranchesAndWarehouses();
      renderDocTypeControls(
        $("grn-doc-prov-tipo") ? $("grn-doc-prov-tipo").value : "FAC",
        $("grn-grem-tipo") ? $("grn-grem-tipo").value : "REM",
      );
    }
  }

  function renderProviderMenu(query) {
    const menu = $("grn-prov-menu");
    if (!menu || !catalogs) return;
    const q = String(query || "")
      .trim()
      .toUpperCase();
    const matches = catalogs.proveedores
      .filter(function (p) {
        if (!q) return p[3] > 0;
        return `${p[0]} ${p[1]} ${p[2]}`.toUpperCase().includes(q);
      })
      .slice(0, 40);

    if (!matches.length) {
      menu.innerHTML =
        '<div class="gr-oc-empty">Sin proveedores coincidentes.</div>';
    } else {
      menu.innerHTML = matches
        .map(function (p) {
          const badge =
            p[3] > 0
              ? `<span class="gr-ac-badge">${p[3]} ${p[3] === 1 ? "OC AP" : "OCs AP"}</span>`
              : "";
          return `<button type="button" class="gr-ac-item" data-prov-id="${esc(p[0])}" data-prov-name="${esc(p[1])}" data-prov-ruc="${esc(p[2])}">
            <span><strong>${esc(p[1])}</strong><small>${esc(p[0])}${p[2] ? " · RUC " + esc(p[2]) : ""}</small></span>
            ${badge}
          </button>`;
        })
        .join("");
    }
    menu.hidden = false;
  }

  function selectProvider(id, name, ruc) {
    $("grn-proveedor").value = id;
    $("grn-proveedor-search").value = name;
    $("grn-ruc").value = ruc || id;
    $("grn-prov-menu").hidden = true;
    approvedOcs = [];
    selectedOcIds.clear();
    detailRows = [];
    pickerDraftItems.clear();
    pickerFocusedOcId = null;
    updateOcSectionUI();
    renderDetailRows();
    loadApprovedOcs(id);
  }

  function updateOcSectionUI(errorMsg) {
    const btn = $("grn-open-oc-picker");
    const status = $("grn-oc-status");
    const hasProv = Boolean($("grn-proveedor") && $("grn-proveedor").value);

    if (btn) {
      btn.disabled = !hasProv || isLoadingOcs || approvedOcs.length === 0;
      if (isLoadingOcs) {
        btn.innerHTML = '<i class="fa fa-spinner fa-spin"></i> Consultando…';
      } else if (approvedOcs.length > 0) {
        btn.innerHTML = `<i class="fa fa-binoculars"></i> Seleccionar OCs`;
      } else {
        btn.innerHTML = '<i class="fa fa-binoculars"></i> Seleccionar OCs';
      }
    }

    if (status) {
      status.classList.remove("text-danger");
      if (selectedOcIds.size > 0) {
        status.hidden = true;
      } else {
        status.hidden = false;
        if (errorMsg) {
          status.classList.add("text-danger");
          status.textContent = errorMsg;
        } else if (!hasProv) {
          status.textContent =
            "Seleccione un proveedor para consultar sus órdenes de compra aprobadas o parciales.";
        } else if (isLoadingOcs) {
          status.innerHTML =
            '<i class="fa fa-spinner fa-spin"></i> Buscando órdenes de compra aprobadas o parciales…';
        } else if (!approvedOcs.length) {
          status.innerHTML =
            "Este proveedor no tiene órdenes de compra en estado <strong>Aprobado</strong> o <strong>Parcial</strong> con saldo pendiente.";
        } else {
          status.innerHTML = `haz clic en <strong>Seleccionar OCs</strong> para elegirlas.`;
        }
      }
    }

    updateOcCounter();
    renderSelectedOcChips();

    const monSel = $("grn-moneda");
    if (monSel) {
      const locked = selectedOcIds.size > 0;
      monSel.disabled = locked;
      monSel.title = locked ? "Moneda definida por la O.C. vinculada" : "";
    }
  }

  async function loadApprovedOcs(proveedorId) {
    approvedOcs = [];
    isLoadingOcs = true;
    updateOcSectionUI();
    try {
      const url = `${CFG.ordenesAprobadasUrl}?proveedor=${encodeURIComponent(proveedorId)}`;
      const res = await fetch(url, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const payload = await res.json();
      if (!res.ok || !payload.success) {
        throw new Error(
          payload.message || "Error al consultar órdenes aprobadas.",
        );
      }
      approvedOcs = payload.data || [];
      isLoadingOcs = false;
      updateOcSectionUI();
    } catch (err) {
      isLoadingOcs = false;
      updateOcSectionUI(err.message || "Error al consultar órdenes aprobadas.");
    }
  }

  function showPickerAlert(msg) {
    const box = $("gr-picker-alert");
    if (!box) return;
    if (!msg) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.hidden = false;
  }

  function draftCurrency() {
    for (const oc of approvedOcs) {
      for (const it of oc.items) {
        if (pickerDraftItems.has(itemKey(it.idcompra, it.itemref))) {
          return oc.moneda;
        }
      }
    }
    return null;
  }

  function normalizeSearch(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toUpperCase();
  }

  function filteredPickerOcs() {
    const q = normalizeSearch(
      ($("gr-picker-search") && $("gr-picker-search").value) || "",
    ).trim();
    if (!q) return approvedOcs;
    return approvedOcs.filter(function (oc) {
      if (
        normalizeSearch(
          `${oc.documento} ${oc.serie} ${oc.numero} ${oc.fecha}`,
        ).includes(q)
      ) {
        return true;
      }
      return oc.items.some(function (it) {
        return normalizeSearch(`${it.producto} ${it.descripcion}`).includes(q);
      });
    });
  }

  function openOcPicker() {
    if (!$("grn-proveedor").value || !approvedOcs.length) return;
    pickerDraftItems = new Set(
      detailRows.map(function (r) {
        return itemKey(r.idcompra, r.itemref);
      }),
    );
    const firstSelected = approvedOcs.find(function (oc) {
      return selectedOcIds.has(oc.id);
    });
    pickerFocusedOcId = firstSelected ? firstSelected.id : approvedOcs[0].id;
    if ($("gr-picker-search")) $("gr-picker-search").value = "";
    showPickerAlert("");
    const provLabel = $("gr-picker-prov-label");
    if (provLabel) {
      const name = $("grn-proveedor-search").value || "";
      const ruc = $("grn-ruc").value || "";
      provLabel.textContent = ruc ? `${name} · RUC ${ruc}` : name;
    }
    renderPickerOcs();
    renderPickerItems();
    updatePickerSummary();
    $("gr-oc-picker-layer").hidden = false;
    if (window.jQuery) window.jQuery(document).off("focusin.bs.modal");
    setTimeout(function () {
      if ($("gr-picker-search")) $("gr-picker-search").focus();
    }, 0);
  }

  function closeOcPicker() {
    const layer = $("gr-oc-picker-layer");
    if (layer) layer.hidden = true;
    showPickerAlert("");
  }

  function renderPickerOcs() {
    const tbody = $("gr-picker-oc-body");
    const countEl = $("gr-picker-oc-count");
    if (!tbody) return;
    const list = filteredPickerOcs();
    if (countEl) countEl.textContent = String(list.length);

    if (!list.length) {
      tbody.innerHTML =
        '<tr><td colspan="8" class="gr-empty">No se encontraron órdenes aprobadas o parciales con ese filtro.</td></tr>';
      return;
    }
    if (
      !list.some(function (oc) {
        return oc.id === pickerFocusedOcId;
      })
    ) {
      pickerFocusedOcId = list[0].id;
    }

    const partialIds = new Set();
    tbody.innerHTML = list
      .map(function (oc) {
        const totalItems = oc.items.length;
        const checkedCount = oc.items.filter(function (it) {
          return pickerDraftItems.has(itemKey(it.idcompra, it.itemref));
        }).length;
        const allChecked = totalItems > 0 && checkedCount === totalItems;
        const partial = checkedCount > 0 && !allChecked;
        if (partial) partialIds.add(oc.id);
        const isActive = oc.id === pickerFocusedOcId;
        const sym = currencySymbol(oc.moneda);
        const monTxt =
          oc.moneda_desc || (oc.moneda === "02" ? "Dólares" : "Soles");
        const itemsTxt =
          checkedCount > 0
            ? `${checkedCount}/${totalItems}`
            : String(totalItems);
        const partialBadge =
          oc.estado === "TP"
            ? ' <span class="gr-oc-partial-badge">PARCIAL</span>'
            : "";
        return `<tr class="gr-picker-row ${checkedCount > 0 ? "is-checked" : ""} ${isActive ? "is-active" : ""}" data-picker-oc="${esc(oc.id)}">
          <td class="text-center"><input type="checkbox" class="gr-picker-oc-chk" data-oc-id="${esc(oc.id)}" ${allChecked ? "checked" : ""}></td>
          <td style="font-family:monospace;font-weight:700;">OCO</td>
          <td style="font-family:monospace;">${esc(oc.serie)}</td>
          <td class="gr-oc-doc" style="white-space:nowrap;">${esc(oc.numero)}${partialBadge}</td>
          <td style="white-space:nowrap;">${esc(oc.fecha)}</td>
          <td>${esc(monTxt)}</td>
          <td class="text-center font-weight-bold">${esc(itemsTxt)}</td>
          <td class="text-right font-weight-bold" style="white-space:nowrap;">${esc(sym)} ${moneyFmt.format(oc.subtotal_oc || 0)}</td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".gr-picker-oc-chk").forEach(function (cb) {
      cb.indeterminate = partialIds.has(cb.getAttribute("data-oc-id"));
    });
  }

  function renderPickerItems() {
    const tbody = $("gr-picker-items-body");
    const titleEl = $("gr-picker-items-title");
    if (!tbody) return;
    const oc = approvedOcs.find(function (x) {
      return x.id === pickerFocusedOcId;
    });
    if (!oc) {
      if (titleEl) titleEl.textContent = "Detalle de productos de la O.C.";
      tbody.innerHTML =
        '<tr><td colspan="8" class="gr-empty">Seleccione una orden arriba para ver sus productos.</td></tr>';
      return;
    }
    const sym = currencySymbol(oc.moneda);
    const monTxt = oc.moneda_desc || (oc.moneda === "02" ? "Dólares" : "Soles");
    if (titleEl) {
      titleEl.textContent = `Productos de ${oc.documento} (${oc.fecha} · ${monTxt})`;
    }
    tbody.innerHTML = oc.items
      .map(function (it) {
        const key = itemKey(it.idcompra, it.itemref);
        const checked = pickerDraftItems.has(key);
        const consTitle = it.consumidor_desc
          ? `title="${esc(it.consumidor_desc)}"`
          : "";
        return `<tr class="gr-picker-row ${checked ? "is-checked" : ""}" data-picker-item-row="1">
          <td class="text-center"><input type="checkbox" class="gr-picker-item-chk" data-oc-id="${esc(it.idcompra)}" data-itemref="${esc(it.itemref)}" ${checked ? "checked" : ""}></td>
          <td style="white-space:nowrap;font-family:monospace;">${esc(it.producto)}</td>
          <td>${esc(it.descripcion)}</td>
          <td class="text-center font-weight-bold">${esc(it.um)}</td>
          <td class="text-right text-muted" style="white-space:nowrap;">${moneyFmt.format(it.cantidad_oc || 0)}</td>
          <td class="text-right font-weight-bold" style="white-space:nowrap;">${moneyFmt.format(it.cantidad_pendiente || 0)}</td>
          <td class="text-right" style="white-space:nowrap;">${esc(sym)} ${moneyFmt.format(it.precio_neto || 0)}</td>
          <td ${consTitle} style="white-space:nowrap;">${esc(it.consumidor || "—")}</td>
        </tr>`;
      })
      .join("");
  }

  function updatePickerSummary() {
    const el = $("gr-picker-summary");
    if (!el) return;
    const ocIds = new Set();
    let itemCount = 0;
    pickerDraftItems.forEach(function (k) {
      itemCount += 1;
      ocIds.add(k.split("|")[0]);
    });
    const ocTxt = `${ocIds.size} ${ocIds.size === 1 ? "OC" : "OCs"}`;
    const itTxt = `${itemCount} ${itemCount === 1 ? "ítem seleccionado" : "ítems seleccionados"}`;
    el.textContent = `${ocTxt} · ${itTxt}`;
  }

  function togglePickerOc(ocId, checked) {
    const oc = approvedOcs.find(function (x) {
      return x.id === ocId;
    });
    if (!oc) return;
    if (checked) {
      const cur = draftCurrency();
      if (cur && cur !== oc.moneda) {
        showPickerAlert(
          `No puedes combinar órdenes en distintas monedas. Ya seleccionaste órdenes en ${cur === "02" ? "Dólares" : "Soles"}.`,
        );
        renderPickerOcs();
        return;
      }
      oc.items.forEach(function (it) {
        pickerDraftItems.add(itemKey(it.idcompra, it.itemref));
      });
    } else {
      oc.items.forEach(function (it) {
        pickerDraftItems.delete(itemKey(it.idcompra, it.itemref));
      });
    }
    pickerFocusedOcId = ocId;
    showPickerAlert("");
    renderPickerOcs();
    renderPickerItems();
    updatePickerSummary();
  }

  function togglePickerItem(ocId, itemref, checked) {
    const oc = approvedOcs.find(function (x) {
      return x.id === ocId;
    });
    if (!oc) return;
    const key = itemKey(ocId, itemref);
    if (checked) {
      const cur = draftCurrency();
      if (cur && cur !== oc.moneda) {
        showPickerAlert(
          `No puedes combinar órdenes en distintas monedas. Ya seleccionaste órdenes en ${cur === "02" ? "Dólares" : "Soles"}.`,
        );
        renderPickerItems();
        return;
      }
      pickerDraftItems.add(key);
    } else {
      pickerDraftItems.delete(key);
    }
    showPickerAlert("");
    renderPickerOcs();
    renderPickerItems();
    updatePickerSummary();
  }

  function acceptOcPicker() {
    const nextRows = [];
    const addedKeys = new Set();
    detailRows.forEach(function (r) {
      const k = itemKey(r.idcompra, r.itemref);
      if (pickerDraftItems.has(k)) {
        nextRows.push(r);
        addedKeys.add(k);
      }
    });

    approvedOcs.forEach(function (oc) {
      oc.items.forEach(function (it) {
        const k = itemKey(it.idcompra, it.itemref);
        if (pickerDraftItems.has(k) && !addedKeys.has(k)) {
          nextRows.push({
            idcompra: it.idcompra,
            documento_oc: it.documento_oc,
            itemref: it.itemref,
            producto: it.producto,
            descripcion: it.descripcion,
            um: it.um,
            cantidad_pendiente: it.cantidad_pendiente,
            cantidad: it.cantidad_pendiente,
            precio: it.precio_neto,
            consumidor: it.consumidor,
          });
          addedKeys.add(k);
        }
      });
    });

    detailRows = nextRows;
    selectedOcIds = new Set(
      detailRows.map(function (r) {
        return r.idcompra;
      }),
    );

    if (detailRows.length > 0) {
      const firstOc = approvedOcs.find(function (oc) {
        return oc.id === detailRows[0].idcompra;
      });
      if (firstOc) $("grn-moneda").value = firstOc.moneda;
    }

    showAlert("");
    updateOcSectionUI();
    renderDetailRows();
    closeOcPicker();
  }

  function renderSelectedOcChips() {
    const wrap = $("grn-oc-chips");
    if (!selectedOcIds.size) {
      wrap.innerHTML = "";
      return;
    }
    wrap.innerHTML = Array.from(selectedOcIds)
      .map(function (id) {
        const oc = approvedOcs.find(function (x) {
          return x.id === id;
        });
        const label = oc ? oc.documento : id;
        return `<span class="gr-oc-chip">${esc(label)} <button type="button" data-remove-oc="${esc(id)}" aria-label="Quitar">&times;</button></span>`;
      })
      .join("");
  }

  function renderDetailRows() {
    const tbody = $("grn-items");
    if (!detailRows.length) {
      tbody.innerHTML =
        '<tr><td colspan="11" class="gr-empty">Selecciona un proveedor y marca una o varias órdenes aprobadas para cargar sus productos.</td></tr>';
      recalcTotals();
      return;
    }
    const consOpts = (catalogs && catalogs.consumidores) || [];
    tbody.innerHTML = detailRows
      .map(function (row, idx) {
        const imp = (Number(row.cantidad) || 0) * (Number(row.precio) || 0);
        const datalistHint = consOpts.length
          ? 'list="grn-consumidores-dl"'
          : "";
        return `<tr data-row="${idx}">
          <td class="text-center font-weight-bold">${String(idx + 1).padStart(3, "0")}</td>
          <td style="white-space:nowrap;"><small class="gr-oc-doc">${esc(row.documento_oc)}</small><br><small class="text-muted">Ítem ${esc(row.itemref)}</small></td>
          <td style="white-space:nowrap;font-family:monospace;">${esc(row.producto)}</td>
          <td><input type="text" class="form-control" data-f="descripcion" value="${esc(row.descripcion)}" maxlength="200"></td>
          <td class="text-center font-weight-bold">${esc(row.um)}</td>
          <td class="text-right text-muted" style="white-space:nowrap;">${moneyFmt.format(row.cantidad_pendiente)}</td>
          <td><input type="number" step="0.001" min="0.001" max="${esc(row.cantidad_pendiente)}" class="form-control text-right" data-f="cantidad" value="${esc(row.cantidad)}"></td>
          <td><input type="number" step="0.0001" min="0" class="form-control text-right" data-f="precio" value="${esc(row.precio)}"></td>
          <td class="text-right font-weight-bold" data-imp="${idx}" style="white-space:nowrap;">${moneyFmt.format(imp)}</td>
          <td><input type="text" class="form-control" data-f="consumidor" ${datalistHint} value="${esc(row.consumidor)}" placeholder="Código"></td>
          <td class="text-center"><button type="button" class="gr-det-del" data-del="${idx}" title="Quitar fila"><i class="fa fa-trash"></i></button></td>
        </tr>`;
      })
      .join("");
    recalcTotals();
  }

  function recalcTotals() {
    let total = 0;
    detailRows.forEach(function (r, idx) {
      const imp = (Number(r.cantidad) || 0) * (Number(r.precio) || 0);
      total += imp;
      const cell = document.querySelector(`[data-imp="${idx}"]`);
      if (cell) cell.textContent = moneyFmt.format(imp);
    });
    const mon = $("grn-moneda").value || "01";
    const sym = currencySymbol(mon);
    $("grn-total-items").textContent = String(detailRows.length);
    $("grn-total-neto").textContent = `${sym} ${moneyFmt.format(total)}`;
    if (currentTc > 0) {
      if (mon === "01") {
        $("grn-total-alt").textContent =
          `US$ ${moneyFmt.format(total / currentTc)}`;
      } else {
        $("grn-total-alt").textContent =
          `S/ ${moneyFmt.format(total * currentTc)}`;
      }
    } else {
      $("grn-total-alt").textContent = "—";
    }
  }

  async function refreshTc() {
    const fecha = $("grn-fecha").value;
    if (!fecha || !CFG.tipoCambioUrl) return;
    try {
      const res = await fetch(
        `${CFG.tipoCambioUrl}?fecha=${encodeURIComponent(fecha)}`,
        {
          headers: { "X-Requested-With": "XMLHttpRequest" },
        },
      );
      const data = await res.json();
      if (res.ok && data.success) {
        currentTc = Number(data.tipo_cambio) || 0;
        $("grn-tc").value = currentTc.toFixed(4);
        $("grn-periodo").value =
          data.periodo || fecha.slice(0, 7).replace("-", "");
        $("grn-numoperacion").value = data.numoperacion || "Automático";
        updateMetaStrip();
        recalcTotals();
      }
    } catch (_) {
      // Silencioso; al guardar se valida en servidor.
    }
  }

  async function openNewModal() {
    showAlert("Cargando catálogos vigentes de NISIRA…", "info");
    window.jQuery("#gr-new-modal").modal({ focus: false, show: true });
    try {
      await ensureCatalogs(true);
      const d = catalogs.defaults;
      setOptions($("grn-motivo"), catalogs.motivos);
      setOptions($("grn-responsable"), catalogs.responsables);
      setOptions($("grn-moneda"), catalogs.monedas);

      const dl = $("grn-consumidores-dl");
      if (dl) {
        dl.innerHTML = catalogs.consumidores
          .map(function (c) {
            return `<option value="${esc(c[0])}">${esc(c[1])}</option>`;
          })
          .join("");
      }

      $("grn-emisor").value = `${d.emisor} · ${d.emisor_desc}`;
      $("grn-periodo").value = d.periodo;
      $("grn-operacion").value = `${d.operacion} · ${d.operacion_desc}`;
      $("grn-numoperacion").value =
        catalogs.correlativos.numoperacion || "Automático";
      $("grn-documento").value = d.documento;
      $("grn-serie").value = d.serie;
      $("grn-numero").value = catalogs.correlativos.numero || "Automático";
      setDateValue("grn-fecha", d.fecha);
      currentTc = Number(catalogs.tipo_cambio) || 0;
      $("grn-tc").value = currentTc > 0 ? currentTc.toFixed(4) : "—";
      updateMetaStrip();

      fillBranchesAndWarehouses(d.sucursal, d.almacen);
      $("grn-motivo").value = d.motivo;
      $("grn-responsable").value = d.responsable;
      $("grn-moneda").value = d.moneda;

      $("grn-proveedor").value = "";
      $("grn-proveedor-search").value = "";
      $("grn-ruc").value = "";
      renderDocTypeControls(d.doc_proveedor_tipo, d.guia_remision_tipo);
      $("grn-doc-prov-serie").value = "";
      $("grn-doc-prov-numero").value = "";
      setDateValue("grn-doc-prov-fecha", d.fecha);
      $("grn-grem-serie").value = "";
      $("grn-grem-numero").value = "";
      setDateValue("grn-grem-fecha", d.fecha);
      $("grn-glosa").value = "";

      approvedOcs = [];
      selectedOcIds.clear();
      detailRows = [];
      pickerDraftItems.clear();
      pickerFocusedOcId = null;
      isLoadingOcs = false;
      updateOcSectionUI();
      renderDetailRows();
      showAlert("");
    } catch (err) {
      showAlert(err.message || "Error al inicializar el formulario.", "danger");
    }
  }

  function askConfirm(message) {
    return new Promise(function (resolve) {
      confirmResolver = resolve;
      $("gr-confirm-msg").innerHTML = message;
      $("gr-confirm-layer").hidden = false;
    });
  }

  function closeConfirm(accepted) {
    $("gr-confirm-layer").hidden = true;
    if (confirmResolver) {
      const fn = confirmResolver;
      confirmResolver = null;
      fn(Boolean(accepted));
    }
  }

  function collectAndValidate() {
    const payload = {
      sucursal: $("grn-sucursal").value,
      almacen: $("grn-almacen").value,
      motivo: $("grn-motivo").value,
      fecha: $("grn-fecha").value,
      proveedor: $("grn-proveedor").value,
      responsable: $("grn-responsable").value,
      moneda: $("grn-moneda").value,
      doc_prov_tipo: $("grn-doc-prov-tipo").value,
      doc_prov_serie: ($("grn-doc-prov-serie").value || "")
        .trim()
        .toUpperCase(),
      doc_prov_numero: ($("grn-doc-prov-numero").value || "").trim(),
      doc_prov_fecha: $("grn-doc-prov-fecha").value,
      grem_tipo: $("grn-grem-tipo").value,
      grem_serie: ($("grn-grem-serie").value || "").trim().toUpperCase(),
      grem_numero: ($("grn-grem-numero").value || "").trim(),
      grem_fecha: $("grn-grem-fecha").value,
      glosa: ($("grn-glosa").value || "").trim(),
      items: detailRows.map(function (r) {
        return {
          idcompra: r.idcompra,
          itemref: r.itemref,
          producto: r.producto,
          descripcion: String(r.descripcion || "").trim(),
          consumidor: String(r.consumidor || "").trim(),
          cantidad: Number(r.cantidad),
          precio: Number(r.precio),
        };
      }),
    };

    if (!payload.sucursal || !payload.almacen) {
      throw new Error("Seleccione la sucursal y el almacén.");
    }
    if (!payload.fecha) throw new Error("Ingrese la fecha de recepción.");
    if (!payload.proveedor) throw new Error("Seleccione el proveedor.");
    if (!payload.responsable) throw new Error("Seleccione el responsable.");
    if (
      !payload.doc_prov_serie ||
      !payload.doc_prov_numero ||
      !payload.doc_prov_fecha
    ) {
      throw new Error(
        "Complete todos los datos obligatorios del Doc. Proveedor (Factura): serie, número y fecha.",
      );
    }
    if (!payload.grem_serie || !payload.grem_numero || !payload.grem_fecha) {
      throw new Error(
        "Complete todos los datos obligatorios de la Guía de Remisión Proveedor: serie, número y fecha.",
      );
    }
    if (!payload.items.length) {
      throw new Error(
        "Vincule al menos una orden de compra aprobada con productos.",
      );
    }
    payload.items.forEach(function (it, idx) {
      const pend = detailRows[idx].cantidad_pendiente;
      if (!it.cantidad || it.cantidad <= 0) {
        throw new Error(`Fila ${idx + 1}: la cantidad debe ser mayor a 0.`);
      }
      if (it.cantidad > pend + 0.0001) {
        throw new Error(
          `Fila ${idx + 1}: la cantidad (${it.cantidad}) excede el saldo pendiente (${pend}).`,
        );
      }
      if (it.precio < 0 || Number.isNaN(it.precio)) {
        throw new Error(`Fila ${idx + 1}: el precio ingresado no es válido.`);
      }
      if (!it.descripcion) {
        throw new Error(`Fila ${idx + 1}: ingrese la descripción.`);
      }
    });
    return payload;
  }

  async function saveGuide() {
    let payload;
    try {
      payload = collectAndValidate();
    } catch (err) {
      showAlert(err.message, "danger");
      return;
    }

    const totalTxt = $("grn-total-neto").textContent;
    const ok = await askConfirm(
      `Se registrará una <strong>Guía de Recepción (${esc($("grn-documento").value)} ${esc($("grn-serie").value)})</strong> por <strong>${esc(totalTxt)}</strong> (${payload.items.length} ítems) para <strong>${esc($("grn-proveedor-search").value)}</strong>.<br><br>` +
        `Esto actualizará el <strong>Kardex (MOVALMACEN)</strong>, descargará el comprometido y cambiará el estado de las OCs vinculadas a <strong>AT / TP</strong>.`,
    );
    if (!ok) return;

    const btn = $("grn-save");
    btn.disabled = true;
    btn.innerHTML = '<i class="fa fa-spinner fa-spin"></i> Guardando…';

    try {
      const csrf =
        (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value ||
        getCookie("csrftoken");
      const res = await fetch(CFG.crearUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrf,
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(
          data.message || "No se pudo registrar la guía de recepción.",
        );
      }

      window.jQuery("#gr-new-modal").modal("hide");
      $("gr-success-doc").textContent = data.documento;
      $("gr-success-op").textContent =
        `N° Operación IALM: ${data.numoperacion}`;
      const pdfLink = $("gr-success-pdf");
      if (pdfLink && CFG.pdfBaseUrl) {
        pdfLink.href = CFG.pdfBaseUrl.replace(
          "__ID__",
          encodeURIComponent(data.id),
        );
      }
      $("gr-success-layer").hidden = false;
      if ($("gr-buscar")) $("gr-buscar").click();
    } catch (err) {
      showAlert(err.message, "danger");
    } finally {
      btn.disabled = false;
      btn.innerHTML = '<i class="fa fa-save"></i> Registrar en NISIRA';
    }
  }

  function bindEvents() {
    if ($("gr-config")) $("gr-config").addEventListener("click", openConfig);
    if ($("gr-config-save"))
      $("gr-config-save").addEventListener("click", saveConfig);
    if ($("gr-config-wh-search")) {
      $("gr-config-wh-search").addEventListener("input", function () {
        renderConfig(this.value);
      });
    }
    if ($("gr-config-branches")) {
      $("gr-config-branches").addEventListener("change", function (e) {
        const b = e.target.getAttribute("data-cfg-b");
        if (!b) return;
        if (e.target.checked) cfgDraftBranches.add(b);
        else cfgDraftBranches.delete(b);
        renderConfig($("gr-config-wh-search").value);
      });
    }
    if ($("gr-config-warehouses")) {
      $("gr-config-warehouses").addEventListener("change", function (e) {
        const w = e.target.getAttribute("data-cfg-w");
        if (!w) return;
        if (e.target.checked) cfgDraftWarehouses.add(w);
        else cfgDraftWarehouses.delete(w);
      });
    }

    if ($("gr-nueva")) $("gr-nueva").addEventListener("click", openNewModal);
    if ($("grn-sucursal")) {
      $("grn-sucursal").addEventListener("change", function () {
        filterWarehouses();
      });
    }
    if ($("grn-fecha")) {
      $("grn-fecha").addEventListener("change", refreshTc);
    }
    if ($("grn-moneda")) {
      $("grn-moneda").addEventListener("change", recalcTotals);
    }

    const provInput = $("grn-proveedor-search");
    if (provInput) {
      provInput.addEventListener("focus", function () {
        renderProviderMenu(this.value);
      });
      provInput.addEventListener("input", function () {
        $("grn-proveedor").value = "";
        $("grn-ruc").value = "";
        renderProviderMenu(this.value);
      });
    }
    if ($("grn-prov-menu")) {
      $("grn-prov-menu").addEventListener("click", function (e) {
        const btn = e.target.closest("[data-prov-id]");
        if (!btn) return;
        selectProvider(
          btn.getAttribute("data-prov-id"),
          btn.getAttribute("data-prov-name"),
          btn.getAttribute("data-prov-ruc"),
        );
      });
    }
    document.addEventListener("click", function (e) {
      const wrap = e.target.closest(".gr-autocomplete");
      if (!wrap && $("grn-prov-menu")) {
        $("grn-prov-menu").hidden = true;
      }
    });

    if ($("grn-open-oc-picker")) {
      $("grn-open-oc-picker").addEventListener("click", openOcPicker);
    }
    if ($("gr-picker-close")) {
      $("gr-picker-close").addEventListener("click", closeOcPicker);
    }
    if ($("gr-picker-cancel")) {
      $("gr-picker-cancel").addEventListener("click", closeOcPicker);
    }
    if ($("gr-picker-accept")) {
      $("gr-picker-accept").addEventListener("click", acceptOcPicker);
    }
    if ($("gr-oc-picker-layer")) {
      $("gr-oc-picker-layer").addEventListener("click", function (e) {
        if (e.target.hasAttribute("data-picker-close")) closeOcPicker();
      });
    }
    if ($("gr-picker-search")) {
      $("gr-picker-search").addEventListener("input", function () {
        renderPickerOcs();
        renderPickerItems();
      });
    }
    if ($("gr-picker-oc-body")) {
      $("gr-picker-oc-body").addEventListener("click", function (e) {
        if (e.target.classList.contains("gr-picker-oc-chk")) return;
        const row = e.target.closest("tr[data-picker-oc]");
        if (!row) return;
        pickerFocusedOcId = row.getAttribute("data-picker-oc");
        renderPickerOcs();
        renderPickerItems();
      });
      $("gr-picker-oc-body").addEventListener("change", function (e) {
        if (!e.target.classList.contains("gr-picker-oc-chk")) return;
        togglePickerOc(e.target.getAttribute("data-oc-id"), e.target.checked);
      });
    }
    if ($("gr-picker-items-body")) {
      $("gr-picker-items-body").addEventListener("click", function (e) {
        if (e.target.classList.contains("gr-picker-item-chk")) return;
        const row = e.target.closest("tr[data-picker-item-row]");
        if (!row) return;
        const cb = row.querySelector(".gr-picker-item-chk");
        if (!cb) return;
        cb.checked = !cb.checked;
        togglePickerItem(
          cb.getAttribute("data-oc-id"),
          cb.getAttribute("data-itemref"),
          cb.checked,
        );
      });
      $("gr-picker-items-body").addEventListener("change", function (e) {
        if (!e.target.classList.contains("gr-picker-item-chk")) return;
        togglePickerItem(
          e.target.getAttribute("data-oc-id"),
          e.target.getAttribute("data-itemref"),
          e.target.checked,
        );
      });
    }
    if ($("grn-oc-chips")) {
      $("grn-oc-chips").addEventListener("click", function (e) {
        const btn = e.target.closest("[data-remove-oc]");
        if (!btn) return;
        const ocId = btn.getAttribute("data-remove-oc");
        selectedOcIds.delete(ocId);
        detailRows = detailRows.filter(function (r) {
          return r.idcompra !== ocId;
        });
        updateOcSectionUI();
        renderDetailRows();
      });
    }
    document.addEventListener(
      "keydown",
      function (e) {
        if (e.key !== "Escape") return;
        const layer = $("gr-oc-picker-layer");
        if (layer && !layer.hidden) {
          e.preventDefault();
          e.stopPropagation();
          closeOcPicker();
        }
      },
      true,
    );

    if ($("grn-items")) {
      $("grn-items").addEventListener("input", function (e) {
        const tr = e.target.closest("tr[data-row]");
        if (!tr) return;
        const idx = Number(tr.getAttribute("data-row"));
        const field = e.target.getAttribute("data-f");
        if (!field || !detailRows[idx]) return;
        detailRows[idx][field] = e.target.value;
        if (field === "cantidad" || field === "precio") {
          recalcTotals();
        }
      });
      $("grn-items").addEventListener("click", function (e) {
        const del = e.target.closest("[data-del]");
        if (!del) return;
        const idx = Number(del.getAttribute("data-del"));
        detailRows.splice(idx, 1);
        selectedOcIds = new Set(
          detailRows.map(function (r) {
            return r.idcompra;
          }),
        );
        updateOcSectionUI();
        renderDetailRows();
      });
    }

    if ($("grn-save")) $("grn-save").addEventListener("click", saveGuide);
    if ($("gr-confirm-accept"))
      $("gr-confirm-accept").addEventListener("click", function () {
        closeConfirm(true);
      });
    if ($("gr-confirm-cancel"))
      $("gr-confirm-cancel").addEventListener("click", function () {
        closeConfirm(false);
      });
    if ($("gr-confirm-close"))
      $("gr-confirm-close").addEventListener("click", function () {
        closeConfirm(false);
      });
    if ($("gr-success-close"))
      $("gr-success-close").addEventListener("click", function () {
        $("gr-success-layer").hidden = true;
      });
    if ($("gr-success-x"))
      $("gr-success-x").addEventListener("click", function () {
        $("gr-success-layer").hidden = true;
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initDatePickers();
    bindEvents();
  });
})();
