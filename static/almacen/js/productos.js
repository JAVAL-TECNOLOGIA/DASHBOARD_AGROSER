(function () {
  "use strict";

  const CFG = window.ALMACEN_PRODUCTOS_CONFIG || {};
  const $ = function (id) {
    return document.getElementById(id);
  };

  const state = {
    page: 1,
    pageSize: 50,
    sort: "codigo_asc",
    utilizados: false,
    grupo: "",
    subgrupo: "",
    uso: "",
    clasificacion: "",
    estado: "ACTIVO",
    buscar: "",
    grupos: [],
    subgrupos: [],
    utilizadosGrupos: [],
    utilizadosSubgrupos: [],
    utilizadosMeta: null,
    unidades: [],
    items: [],
    ts: {},
    abortCtrl: null,
    ocsAbort: null,
    nextCodeAbort: null,
    previewCode: "",
    searchTimer: null,
  };

  function setSelectValue(id, value) {
    const inst = state.ts[id];
    if (inst) {
      inst.setValue(value, true);
      return;
    }
    const el = $(id);
    if (el) el.value = value;
  }

  function renderCatalogOption(data, escape) {
    if (!data.value) {
      return `<div class="option"><span class="pr-ts-text">${escape(data.text || "")}</span></div>`;
    }
    return `<div class="option"><span class="pr-ts-code">${escape(data.code || data.value)}</span><span class="pr-ts-text">${escape(data.label || data.text || "")}</span></div>`;
  }

  function renderCatalogItem(data, escape) {
    if (!data.value) {
      return `<div class="item"><span class="pr-ts-text">${escape(data.text || "")}</span></div>`;
    }
    return `<div class="item"><span class="pr-ts-code">${escape(data.code || data.value)}</span><span class="pr-ts-text">${escape(data.label || data.text || "")}</span></div>`;
  }

  function initTomSelects() {
    if (typeof TomSelect !== "function") return;
    const baseOpts = {
      allowEmptyOption: true,
      dropdownParent: "body",
      dropdownClass: "ts-dropdown pr-ts-drop",
      maxOptions: 250,
      create: false,
      closeAfterSelect: true,
      render: {
        no_results: function () {
          return '<div class="no-results">Sin coincidencias</div>';
        },
      },
    };

    ["pr-grupo", "pr-subgrupo"].forEach(function (id) {
      const el = $(id);
      if (!el) return;
      state.ts[id] = new TomSelect(
        el,
        Object.assign({}, baseOpts, {
          plugins: ["dropdown_input"],
          placeholder: id === "pr-grupo" ? "Buscar grupo…" : "Buscar subgrupo…",
          searchField: ["text", "code", "label", "value"],
          onItemAdd: function () {
            this.blur();
          },
          render: {
            option: renderCatalogOption,
            item: renderCatalogItem,
            no_results: function () {
              return '<div class="no-results">Sin coincidencias</div>';
            },
          },
        }),
      );
    });

    if (state.ts["pr-subgrupo"]) {
      state.ts["pr-subgrupo"].disable();
    }

    ["pr-uso", "pr-clasificacion", "pr-estado"].forEach(function (id) {
      const el = $(id);
      if (!el) return;
      state.ts[id] = new TomSelect(
        el,
        Object.assign({}, baseOpts, {
          controlInput: null,
        }),
      );
    });

    [
      { id: "pr-new-grupo", placeholder: "Buscar grupo…" },
      { id: "pr-new-subgrupo", placeholder: "Buscar subgrupo…" },
      { id: "pr-new-um-principal", placeholder: "Buscar unidad…" },
      { id: "pr-new-um-compra", placeholder: "Buscar unidad…" },
      { id: "pr-new-um-venta", placeholder: "Buscar unidad…" },
    ].forEach(function (cfg) {
      const el = $(cfg.id);
      if (!el) return;
      state.ts[cfg.id] = new TomSelect(
        el,
        Object.assign({}, baseOpts, {
          plugins: ["dropdown_input"],
          placeholder: cfg.placeholder,
          searchField: ["text", "code", "label", "value"],
          onItemAdd: function () {
            this.blur();
          },
          render: {
            option: renderCatalogOption,
            item: renderCatalogItem,
            no_results: function () {
              return '<div class="no-results">Sin coincidencias</div>';
            },
          },
        }),
      );
    });

    if (state.ts["pr-new-subgrupo"]) {
      state.ts["pr-new-subgrupo"].disable();
    }
  }

  function esc(val) {
    return String(val == null ? "" : val).replace(/[&<>'"]/g, function (c) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        "'": "&#39;",
        '"': "&quot;",
      }[c];
    });
  }

  const numFmt = new Intl.NumberFormat("es-PE");
  const qtyFmt = new Intl.NumberFormat("es-PE", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
  const moneyFmt = new Intl.NumberFormat("es-PE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  function showAlert(msg) {
    const box = $("pr-alert");
    const txt = $("pr-alert-text");
    if (!box || !txt) return;
    if (msg) {
      txt.textContent = msg;
      box.hidden = false;
    } else {
      box.hidden = true;
      txt.textContent = "";
    }
  }

  function setLoading(loading) {
    const chip = $("pr-loading-indicator");
    if (chip) chip.hidden = !loading;
  }

  function renderUsoBadges(item) {
    const badges = [];
    if (item.para_compra)
      badges.push('<span class="pr-badge is-compra">Compra</span>');
    if (item.para_venta)
      badges.push('<span class="pr-badge is-venta">Venta</span>');
    if (item.para_exportacion)
      badges.push('<span class="pr-badge is-expo">Exportación</span>');
    return badges.length
      ? `<div class="pr-badge-list">${badges.join("")}</div>`
      : '<span class="pr-muted-dash">—</span>';
  }

  function renderClassBadges(item) {
    const badges = [];
    if (item.es_terminado)
      badges.push('<span class="pr-badge is-term">Terminado</span>');
    if (item.es_servicio)
      badges.push('<span class="pr-badge is-serv">Servicio</span>');
    if (item.es_matprima)
      badges.push('<span class="pr-badge is-mp">Materia prima</span>');
    if (item.es_proceso)
      badges.push('<span class="pr-badge is-proc">Proceso</span>');
    return badges.length
      ? `<div class="pr-badge-list">${badges.join("")}</div>`
      : '<span class="pr-muted-dash">—</span>';
  }

  function renderStatusBadge(active) {
    return active
      ? '<span class="pr-status-pill is-on"><span class="pr-status-dot"></span>Activo</span>'
      : '<span class="pr-status-pill is-off"><span class="pr-status-dot"></span>Inactivo</span>';
  }

  function renderUmCell(item) {
    const principal = item.um_principal || "—";
    const extras = [];
    if (item.um_compra && item.um_compra !== item.um_principal) {
      extras.push(
        `<span class="pr-um-mini" title="U.M. Compra">C: ${esc(item.um_compra)}</span>`,
      );
    }
    if (item.um_venta && item.um_venta !== item.um_principal) {
      extras.push(
        `<span class="pr-um-mini" title="U.M. Venta">V: ${esc(item.um_venta)}</span>`,
      );
    }
    return `<div class="pr-um-cell">
      <span class="pr-um-main" title="${esc(item.um_principal_desc || principal)}">${esc(principal)}</span>
      ${extras.length ? `<div class="pr-um-extras">${extras.join("")}</div>` : ""}
    </div>`;
  }

  function populateGrupos() {
    const source = state.utilizados ? state.utilizadosGrupos : state.grupos;
    const emptyLabel = state.utilizados
      ? "Todos los grupos usados"
      : "Todos los grupos";
    const inst = state.ts["pr-grupo"];
    if (inst) {
      inst.clear(true);
      inst.clearOptions();
      inst.addOption({
        value: "",
        code: "",
        label: emptyLabel,
        text: emptyLabel,
      });
      source.forEach(function (g) {
        const label =
          state.utilizados && g.count != null
            ? `${g.descripcion} (${g.count})`
            : g.descripcion;
        inst.addOption({
          value: g.id,
          code: g.id,
          label: label,
          text: `${g.id} · ${label}`,
        });
      });
      inst.setValue(state.grupo, true);
      return;
    }
    const sel = $("pr-grupo");
    if (!sel) return;
    const opts = [`<option value="">${esc(emptyLabel)}</option>`].concat(
      source.map(function (g) {
        const label =
          state.utilizados && g.count != null
            ? `${g.descripcion} (${g.count})`
            : g.descripcion;
        return `<option value="${esc(g.id)}">${esc(g.id)} · ${esc(label)}</option>`;
      }),
    );
    sel.innerHTML = opts.join("");
    sel.value = state.grupo;
  }

  function populateSubgrupos() {
    const source = state.utilizados
      ? state.utilizadosSubgrupos
      : state.subgrupos;
    const emptyLabel = state.utilizados
      ? "Todos los subgrupos usados"
      : "Todos los subgrupos";
    const inst = state.ts["pr-subgrupo"];
    const filtered = state.grupo
      ? source.filter(function (s) {
          return s.id_grupo === state.grupo;
        })
      : [];
    if (inst) {
      inst.clear(true);
      inst.clearOptions();
      inst.addOption({
        value: "",
        code: "",
        label: emptyLabel,
        text: emptyLabel,
      });
      filtered.forEach(function (s) {
        const label =
          state.utilizados && s.count != null
            ? `${s.descripcion} (${s.count})`
            : s.descripcion;
        inst.addOption({
          value: s.id,
          code: s.id,
          label: label,
          text: `${s.id} · ${label}`,
        });
      });
      if (!state.grupo || filtered.length === 0) {
        inst.setValue("", true);
        inst.disable();
      } else {
        inst.enable();
        inst.setValue(state.subgrupo, true);
      }
      return;
    }
    const sel = $("pr-subgrupo");
    if (!sel) return;
    if (!state.grupo) {
      sel.innerHTML = `<option value="">${esc(emptyLabel)}</option>`;
      sel.value = "";
      sel.disabled = true;
      return;
    }
    const opts = [`<option value="">${esc(emptyLabel)}</option>`].concat(
      filtered.map(function (s) {
        const label =
          state.utilizados && s.count != null
            ? `${s.descripcion} (${s.count})`
            : s.descripcion;
        return `<option value="${esc(s.id)}">${esc(s.id)} · ${esc(label)}</option>`;
      }),
    );
    sel.innerHTML = opts.join("");
    sel.disabled = filtered.length === 0;
    sel.value = state.subgrupo;
  }

  async function loadCatalogos() {
    if (!CFG.catalogosUrl) return;
    try {
      const res = await fetch(CFG.catalogosUrl, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();
      if (!res.ok || !data.success) return;
      state.grupos = data.grupos || [];
      state.subgrupos = data.subgrupos || [];
      state.utilizadosGrupos = data.utilizados_grupos || [];
      state.utilizadosSubgrupos = data.utilizados_subgrupos || [];
      state.utilizadosMeta = data.utilizados_meta || null;
      state.unidades = data.unidades || [];
      const usedBadge = $("pr-tab-used-count");
      if (usedBadge && state.utilizadosMeta && state.utilizadosMeta.total_productos) {
        usedBadge.textContent = numFmt.format(state.utilizadosMeta.total_productos);
        usedBadge.hidden = false;
      }
      populateGrupos();
      populateSubgrupos();
      populateCreateCatalogs();
    } catch (_) {
      // Catálogos opcionales ante fallo transitorio; el listado principal muestra el error si corresponde.
    }
  }

  function updateKpis(summary) {
    const s = summary || {};
    $("pr-kpi-total").textContent = numFmt.format(s.total || 0);
    $("pr-kpi-activos").textContent = numFmt.format(s.activos || 0);
    $("pr-kpi-compra").textContent = numFmt.format(s.para_compra || 0);
    $("pr-kpi-venta").textContent = numFmt.format(s.para_venta || 0);
    $("pr-kpi-expo").textContent = numFmt.format(s.para_exportacion || 0);
    $("pr-header-count").textContent =
      `${numFmt.format(s.total || 0)} registros`;

    // document.querySelectorAll(".pr-kpi").forEach(function (card) {
    //   const action = card.getAttribute("data-kpi-action");
    //   let selected = false;
    //   if (action === "COMPRA" && state.uso === "COMPRA") selected = true;
    //   else if (action === "VENTA" && state.uso === "VENTA") selected = true;
    //   else if (action === "EXPORTACION" && state.uso === "EXPORTACION")
    //     selected = true;
    //   else if (action === "ACTIVO" && state.estado === "ACTIVO" && !state.uso)
    //     selected = true;
    //   else if (action === "ALL" && state.estado === "ALL" && !state.uso)
    //     selected = true;
    //   card.classList.toggle("is-selected", selected);
    // });
  }

  function updateSortHeaders() {
    document
      .querySelectorAll("#pr-table thead th.is-sortable")
      .forEach(function (th) {
        const field = th.getAttribute("data-sort");
        const ico = th.querySelector(".pr-sort-ico");
        const isAsc = state.sort === `${field}_asc`;
        const isDesc = state.sort === `${field}_desc`;
        th.classList.toggle("is-sorted", isAsc || isDesc);
        if (ico) {
          ico.className = isAsc
            ? "fa fa-sort-up pr-sort-ico"
            : isDesc
              ? "fa fa-sort-down pr-sort-ico"
              : "fa fa-sort pr-sort-ico";
        }
      });
  }

  function renderDesktopTable(items) {
    const tbody = $("pr-tbody");
    if (!tbody) return;
    const cols = state.utilizados ? 8 : 7;
    if (!items.length) {
      tbody.innerHTML =
        `<tr><td colspan="${cols}" class="pr-empty"><i class="fa fa-search" aria-hidden="true"></i> No se encontraron productos ni servicios con los filtros seleccionados.</td></tr>`;
      return;
    }
    tbody.innerHTML = items
      .map(function (item, idx) {
        const grupoTxt = item.id_grupo
          ? `${item.id_grupo} · ${item.grupo || "SIN DESCRIPCIÓN"}`
          : "—";
        const subTxt = item.id_subgrupo
          ? `${item.id_subgrupo} · ${item.subgrupo || "SIN DESCRIPCIÓN"}`
          : "—";
        const commHtml = item.nombre_comercial
          ? `<span class="pr-prod-comm" title="${esc(item.nombre_comercial)}">${esc(item.nombre_comercial)}</span>`
          : "";
        const ocLabel = item.oc_count === 1 ? "1 OC" : `${item.oc_count || 0} OCs`;
        const ocDate = item.ultima_oc
          ? `<span class="pr-ocs-date">${esc(item.ultima_oc)}</span>`
          : "";
        return `<tr class="${item.estado ? "" : "is-inactive"}" data-index="${idx}">
        <td><span class="pr-code-chip">${esc(item.codigo)}</span></td>
        <td><div class="pr-prod-cell"><span class="pr-prod-desc" title="${esc(item.descripcion)}">${esc(item.descripcion || "Sin descripción")}</span>${commHtml}</div></td>
        <td><div class="pr-grp-cell"><span class="pr-grp-main" title="${esc(grupoTxt)}">${esc(grupoTxt)}</span><span class="pr-grp-sub" title="${esc(subTxt)}">${esc(subTxt)}</span></div></td>
        <td class="text-center">${renderUmCell(item)}</td>
        <td>${renderUsoBadges(item)}</td>
        <td>${renderClassBadges(item)}</td>
        <td class="pr-col-ocs text-center"><div class="pr-ocs-cell"><button type="button" class="pr-ocs-badge pr-ocs-trigger" data-ocs-index="${idx}" title="Ver órdenes de compra asociadas">${esc(ocLabel)}</button>${ocDate}</div></td>
        <td class="text-center">${renderStatusBadge(item.estado)}</td>
      </tr>`;
      })
      .join("");
  }

  function renderMobileCards(items) {
    const list = $("pr-mobile-list");
    if (!list) return;
    if (!items.length) {
      list.innerHTML =
        '<div class="pr-m-empty">No se encontraron productos ni servicios con los filtros seleccionados.</div>';
      return;
    }
    list.innerHTML = items
      .map(function (item, idx) {
        const grupoTxt = item.id_grupo
          ? `${item.id_grupo} · ${item.grupo}`
          : "—";
        const subTxt = item.id_subgrupo
          ? `${item.id_subgrupo} · ${item.subgrupo}`
          : "";
        const commHtml = item.nombre_comercial
          ? `<div class="pr-m-comm">${esc(item.nombre_comercial)}</div>`
          : "";
        const ocMobile =
          state.utilizados && item.oc_count > 0
            ? `<button type="button" class="pr-m-oc pr-ocs-trigger" data-ocs-index="${idx}">${esc(item.oc_count === 1 ? "1 OC" : `${item.oc_count} OCs`)}${item.ultima_oc ? ` · ${esc(item.ultima_oc)}` : ""}</button>`
            : "";
        return `<button type="button" class="pr-m-card ${item.estado ? "" : "is-inactive"}" data-index="${idx}">
        <div class="pr-m-top">
          <span class="pr-code-chip">${esc(item.codigo)}</span>
          ${renderStatusBadge(item.estado)}
        </div>
        <div class="pr-m-desc">${esc(item.descripcion || "Sin descripción")}</div>
        ${commHtml}
        <div class="pr-m-grp"><strong>${esc(grupoTxt)}</strong>${subTxt ? ` · ${esc(subTxt)}` : ""}</div>
        <div class="pr-m-foot">
          ${renderUmCell(item)}
          ${ocMobile}
          ${renderUsoBadges(item)}
        </div>
      </button>`;
      })
      .join("");
  }

  function buildPageNumbers(current, total) {
    if (total <= 7) {
      const arr = [];
      for (let i = 1; i <= total; i++) arr.push(i);
      return arr;
    }
    const pages = [1];
    if (current > 3) pages.push("…");
    const start = Math.max(2, current - 1);
    const end = Math.min(total - 1, current + 1);
    for (let i = start; i <= end; i++) pages.push(i);
    if (current < total - 2) pages.push("…");
    pages.push(total);
    return pages;
  }

  function renderPagination(p) {
    const info = $("pr-page-info");
    const chip = $("pr-summary-chip");
    const nav = $("pr-pagination");
    if (info) {
      info.textContent =
        p.total > 0
          ? `Mostrando ${numFmt.format(p.start)}–${numFmt.format(p.end)} de ${numFmt.format(p.total)} registros`
          : "Sin registros para mostrar";
    }
    if (chip) {
      chip.textContent = `${numFmt.format(p.total || 0)} registros`;
    }
    if (!nav) return;

    const nums = buildPageNumbers(p.page, p.total_pages);
    const buttons = [
      `<button type="button" class="pr-pg-btn" data-page="${p.page - 1}" ${p.page <= 1 ? "disabled" : ""} aria-label="Página anterior"><i class="fa fa-chevron-left" aria-hidden="true"></i></button>`,
    ];
    nums.forEach(function (n) {
      if (n === "…") {
        buttons.push('<span class="pr-pg-ellipsis">…</span>');
      } else {
        buttons.push(
          `<button type="button" class="pr-pg-btn ${n === p.page ? "is-current" : ""}" data-page="${n}">${n}</button>`,
        );
      }
    });
    buttons.push(
      `<button type="button" class="pr-pg-btn" data-page="${p.page + 1}" ${p.page >= p.total_pages ? "disabled" : ""} aria-label="Página siguiente"><i class="fa fa-chevron-right" aria-hidden="true"></i></button>`,
    );
    nav.innerHTML = buttons.join("");
  }

  async function loadProducts() {
    if (!CFG.dataUrl) return;
    if (state.abortCtrl) state.abortCtrl.abort();
    state.abortCtrl = new AbortController();

    const params = new URLSearchParams({
      page: String(state.page),
      page_size: String(state.pageSize),
      sort: state.sort,
      estado: state.estado,
    });
    if (state.utilizados) params.set("utilizados", "1");
    if (state.grupo) params.set("grupo", state.grupo);
    if (state.subgrupo) params.set("subgrupo", state.subgrupo);
    if (state.uso) params.set("uso", state.uso);
    if (state.clasificacion) params.set("clasificacion", state.clasificacion);
    if (state.buscar) params.set("buscar", state.buscar);

    setLoading(true);
    showAlert("");

    try {
      const res = await fetch(`${CFG.dataUrl}?${params.toString()}`, {
        signal: state.abortCtrl.signal,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const payload = await res.json();
      if (!res.ok || !payload.success) {
        throw new Error(
          payload.message || "No se pudo obtener el listado de productos.",
        );
      }
      state.items = payload.data || [];
      updateKpis(payload.summary);
      updateSortHeaders();
      renderDesktopTable(state.items);
      renderMobileCards(state.items);
      renderPagination(
        payload.pagination || {
          page: 1,
          page_size: state.pageSize,
          total: 0,
          total_pages: 1,
          start: 0,
          end: 0,
        },
      );
    } catch (err) {
      if (err && err.name === "AbortError") return;
      showAlert(err.message || "Error de conexión con el servidor.");
      $("pr-tbody").innerHTML =
        '<tr><td colspan="7" class="pr-empty">No se pudieron cargar los registros.</td></tr>';
      $("pr-mobile-list").innerHTML =
        '<div class="pr-m-empty">No se pudieron cargar los registros.</div>';
    } finally {
      setLoading(false);
    }
  }

  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return m ? decodeURIComponent(m[2]) : "";
  }

  function showCreateError(msg) {
    const box = $("pr-create-error");
    const txt = $("pr-create-error-text");
    if (!box || !txt) return;
    if (msg) {
      txt.textContent = msg;
      box.hidden = false;
    } else {
      box.hidden = true;
      txt.textContent = "";
    }
  }

  function populateSelectItems(id, emptyLabel, list, value, disableIfEmpty) {
    const inst = state.ts[id];
    if (inst) {
      inst.clear(true);
      inst.clearOptions();
      inst.addOption({
        value: "",
        code: "",
        label: emptyLabel,
        text: emptyLabel,
      });
      list.forEach(function (item) {
        inst.addOption(item);
      });
      if (disableIfEmpty && list.length === 0) {
        inst.setValue("", true);
        inst.disable();
      } else {
        inst.enable();
        inst.setValue(value || "", true);
      }
      return;
    }
    const sel = $(id);
    if (!sel) return;
    sel.innerHTML = [`<option value="">${esc(emptyLabel)}</option>`]
      .concat(
        list.map(function (item) {
          return `<option value="${esc(item.value)}">${esc(item.text)}</option>`;
        }),
      )
      .join("");
    sel.disabled = Boolean(disableIfEmpty && list.length === 0);
    sel.value = value || "";
  }

  function populateCreateCatalogs() {
    const activeGroups = state.grupos
      .filter(function (g) {
        return g.estado;
      })
      .map(function (g) {
        return {
          value: g.id,
          code: g.id,
          label: g.descripcion,
          text: `${g.id} · ${g.descripcion}`,
        };
      });
    populateSelectItems(
      "pr-new-grupo",
      "Seleccione grupo",
      activeGroups,
      $("pr-new-grupo").value,
      false,
    );
    populateCreateSubgrupos(
      $("pr-new-grupo").value,
      $("pr-new-subgrupo").value,
    );

    const units = state.unidades.map(function (u) {
      return {
        value: u.id,
        code: u.id,
        label: u.descripcion,
        text: `${u.id} · ${u.descripcion}`,
      };
    });
    populateSelectItems(
      "pr-new-um-principal",
      "Seleccione unidad",
      units,
      $("pr-new-um-principal").value,
      false,
    );
    populateSelectItems(
      "pr-new-um-compra",
      "Usa U.M. principal",
      units,
      $("pr-new-um-compra").value,
      false,
    );
    populateSelectItems(
      "pr-new-um-venta",
      "Usa U.M. principal",
      units,
      $("pr-new-um-venta").value,
      false,
    );
  }

  function populateCreateSubgrupos(grupoId, selectedSub) {
    const subs = grupoId
      ? state.subgrupos
          .filter(function (s) {
            return s.id_grupo === grupoId && s.estado;
          })
          .map(function (s) {
            return {
              value: s.id,
              code: s.id,
              label: s.descripcion,
              text: `${s.id} · ${s.descripcion}`,
            };
          })
      : [];
    populateSelectItems(
      "pr-new-subgrupo",
      "Seleccione subgrupo",
      subs,
      selectedSub || "",
      true,
    );
  }

  async function refreshNextCode() {
    const grupo = $("pr-new-grupo").value;
    const subgrupo = $("pr-new-subgrupo").value;
    const codeEl = $("pr-new-codigo");
    const hintEl = $("pr-new-codigo-hint");
    state.previewCode = "";
    if (!grupo || !subgrupo || !CFG.nextCodeUrl) {
      codeEl.value = "Automático";
      hintEl.textContent = "Grupo + Sub-Grupo + correlativo";
      return;
    }
    if (state.nextCodeAbort) state.nextCodeAbort.abort();
    state.nextCodeAbort = new AbortController();
    codeEl.value = "Calculando…";
    hintEl.textContent = "Consultando correlativo en NISIRA…";
    try {
      const qs = new URLSearchParams({
        grupo: grupo,
        subgrupo: subgrupo,
      }).toString();
      const res = await fetch(`${CFG.nextCodeUrl}?${qs}`, {
        signal: state.nextCodeAbort.signal,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.message || "No se pudo obtener el código.");
      }
      state.previewCode = data.codigo;
      codeEl.value = data.codigo;
      hintEl.textContent = `Prefijo ${data.prefijo} · Correlativo #${data.correlativo}`;
    } catch (err) {
      if (err && err.name === "AbortError") return;
      codeEl.value = "Error";
      hintEl.textContent = err.message || "Error al calcular correlativo.";
    }
  }

  function updateCharCounters() {
    const descLen = ($("pr-new-descripcion").value || "").length;
    const commLen = ($("pr-new-comercial").value || "").length;
    $("pr-desc-count").textContent = `${descLen} / 240`;
    $("pr-comm-count").textContent = `${commLen} / 200`;
  }

  function resetCreateForm() {
    showCreateError("");
    setSelectValue("pr-new-grupo", "");
    populateCreateSubgrupos("", "");
    setSelectValue("pr-new-um-principal", "");
    setSelectValue("pr-new-um-compra", "");
    setSelectValue("pr-new-um-venta", "");
    $("pr-new-descripcion").value = "";
    $("pr-new-comercial").value = "";
    $("pr-new-para-compra").checked = true;
    $("pr-new-para-venta").checked = false;
    $("pr-new-para-expo").checked = false;
    $("pr-new-igv").checked = true;
    state.previewCode = "";
    $("pr-new-codigo").value = "Automático";
    $("pr-new-codigo-hint").textContent = "Grupo + Sub-Grupo + correlativo";
    updateCharCounters();
  }

  function openCreateDrawer() {
    closeDrawer();
    resetCreateForm();
    $("pr-create-backdrop").hidden = false;
    $("pr-create-drawer").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeCreateDrawer() {
    $("pr-create-backdrop").hidden = true;
    $("pr-create-drawer").hidden = true;
    document.body.style.overflow = "";
  }

  async function submitCreateForm(e) {
    e.preventDefault();
    showCreateError("");

    const payload = {
      id_grupo: $("pr-new-grupo").value,
      id_subgrupo: $("pr-new-subgrupo").value,
      descripcion: ($("pr-new-descripcion").value || "").trim().toUpperCase(),
      nombre_comercial: ($("pr-new-comercial").value || "")
        .trim()
        .toUpperCase(),
      um_principal: $("pr-new-um-principal").value,
      um_compra: $("pr-new-um-compra").value,
      um_venta: $("pr-new-um-venta").value,
      para_compra: $("pr-new-para-compra").checked,
      para_venta: $("pr-new-para-venta").checked,
      para_exportacion: $("pr-new-para-expo").checked,
      afecto_igv: $("pr-new-igv").checked,
    };

    if (!payload.id_grupo) return showCreateError("Seleccione el grupo.");
    if (!payload.id_subgrupo) return showCreateError("Seleccione el subgrupo.");
    if (payload.descripcion.length < 3)
      return showCreateError(
        "La descripción debe tener al menos 3 caracteres.",
      );
    if (!payload.um_principal)
      return showCreateError("Seleccione la unidad de medida principal.");
    if (
      !payload.para_compra &&
      !payload.para_venta &&
      !payload.para_exportacion
    ) {
      return showCreateError(
        "Marque al menos un uso: Para compra, Para venta o Exportación.",
      );
    }

    const usos = [];
    if (payload.para_compra) usos.push("Compra");
    if (payload.para_venta) usos.push("Venta");
    if (payload.para_exportacion) usos.push("Exportación");

    let confirmed = true;
    if (typeof Swal !== "undefined") {
      const result = await Swal.fire({
        title: "¿Registrar en NISIRA?",
        html: `<div style="text-align:left;font-size:13px;line-height:1.6;">
          <div><strong>Código estimado:</strong> <code>${esc(state.previewCode || "Se asignará al guardar")}</code></div>
          <div><strong>Descripción:</strong> ${esc(payload.descripcion)}</div>
          <div><strong>Grupo / Sub-Grupo:</strong> ${esc(payload.id_grupo)} / ${esc(payload.id_subgrupo)}</div>
          <div><strong>U.M. Principal:</strong> ${esc(payload.um_principal)}</div>
          <div><strong>Uso:</strong> ${esc(usos.join(", "))} · <strong>IGV:</strong> ${payload.afecto_igv ? "Sí (001)" : "No"}</div>
        </div>`,
        icon: "question",
        showCancelButton: true,
        confirmButtonText: "Sí, guardar en NISIRA",
        cancelButtonText: "Revisar",
        confirmButtonColor: "#087a4e",
        cancelButtonColor: "#64748b",
        reverseButtons: true,
      });
      confirmed = Boolean(result.isConfirmed);
    }
    if (!confirmed) return;

    const btn = $("pr-create-submit");
    btn.disabled = true;
    btn.innerHTML =
      '<i class="fa fa-spinner fa-spin" aria-hidden="true"></i> Guardando…';

    try {
      const csrfInput = document.querySelector(
        "#pr-create-form [name=csrfmiddlewaretoken]",
      );
      const csrf = (csrfInput && csrfInput.value) || getCookie("csrftoken");
      const res = await fetch(CFG.createUrl, {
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
        showCreateError(data.message || "No se pudo registrar en NISIRA.");
        return;
      }

      closeCreateDrawer();
      if (typeof Swal !== "undefined") {
        Swal.fire({
          toast: true,
          position: "top-end",
          icon: "success",
          title: `Registro ${data.codigo} creado en NISIRA`,
          showConfirmButton: false,
          timer: 3200,
        });
      }
      state.grupo = "";
      state.subgrupo = "";
      state.uso = "";
      state.clasificacion = "";
      state.estado = "ACTIVO";
      state.buscar = "";
      state.sort = "fecha_desc";
      state.page = 1;
      setSelectValue("pr-grupo", "");
      populateSubgrupos();
      setSelectValue("pr-uso", "");
      setSelectValue("pr-clasificacion", "");
      setSelectValue("pr-estado", "ACTIVO");
      syncSearchInputs("");
      loadProducts();
    } catch (_) {
      showCreateError(
        "Error de conexión con el servidor. Verifique e intente nuevamente.",
      );
    } finally {
      btn.disabled = false;
      btn.innerHTML =
        '<i class="fa fa-save" aria-hidden="true"></i> Guardar registro';
    }
  }

  function openDrawer(index) {
    const item = state.items[index];
    if (!item) return;
    $("pr-drawer-title").textContent = item.codigo || "—";
    $("pr-drawer-status-wrap").innerHTML = renderStatusBadge(item.estado);

    const grupoTxt = item.id_grupo
      ? `${item.id_grupo} · ${item.grupo || "SIN DESCRIPCIÓN"}`
      : "—";
    const subTxt = item.id_subgrupo
      ? `${item.id_subgrupo} · ${item.subgrupo || "SIN DESCRIPCIÓN"}`
      : "—";
    const ccTxt = item.id_clase_costo
      ? `${item.id_clase_costo} · ${item.clase_costo || ""}`.trim()
      : "No asignada";

    const commHtml = item.nombre_comercial
      ? `<div class="pr-d-comm">${esc(item.nombre_comercial)}</div>`
      : '<div class="pr-d-comm is-muted">Sin nombre comercial</div>';

    $("pr-drawer-body").innerHTML = `
      <div class="pr-d-hero">
        <div class="pr-d-name">${esc(item.descripcion || "Sin descripción")}</div>
        ${commHtml}
      </div>

      <section class="pr-d-section">
        <h3 class="pr-d-section-title">Clasificación</h3>
        <dl class="pr-d-dl">
          <div class="pr-d-row">
            <dt class="pr-d-dt">Grupo</dt>
            <dd class="pr-d-dd">${esc(grupoTxt)}</dd>
          </div>
          <div class="pr-d-row">
            <dt class="pr-d-dt">Sub-Grupo</dt>
            <dd class="pr-d-dd">${esc(subTxt)}</dd>
          </div>
          <div class="pr-d-row">
            <dt class="pr-d-dt">Clase de costo</dt>
            <dd class="pr-d-dd ${item.id_clase_costo ? "" : "is-muted"}">${esc(ccTxt)}</dd>
          </div>
        </dl>
      </section>

      <section class="pr-d-section">
        <h3 class="pr-d-section-title">Unidades de medida</h3>
        <div class="pr-d-um-strip">
          <div class="pr-d-um-col">
            <span class="pr-d-um-label">Principal</span>
            <strong class="pr-d-um-code">${esc(item.um_principal || "—")}</strong>
            <small class="pr-d-um-desc">${esc(item.um_principal_desc || "Sin especificar")}</small>
          </div>
          <div class="pr-d-um-col">
            <span class="pr-d-um-label">Compra</span>
            <strong class="pr-d-um-code">${esc(item.um_compra || "—")}</strong>
            <small class="pr-d-um-desc">${esc(item.um_compra_desc || "Usa principal")}</small>
          </div>
          <div class="pr-d-um-col">
            <span class="pr-d-um-label">Venta</span>
            <strong class="pr-d-um-code">${esc(item.um_venta || "—")}</strong>
            <small class="pr-d-um-desc">${esc(item.um_venta_desc || "Usa principal")}</small>
          </div>
        </div>
      </section>

      <section class="pr-d-section">
        <h3 class="pr-d-section-title">Configuración</h3>
        <dl class="pr-d-dl">
          <div class="pr-d-row">
            <dt class="pr-d-dt">Uso comercial</dt>
            <dd class="pr-d-dd">${renderUsoBadges(item)}</dd>
          </div>
          <div class="pr-d-row">
            <dt class="pr-d-dt">Clasificación</dt>
            <dd class="pr-d-dd">${renderClassBadges(item)}</dd>
          </div>
          <div class="pr-d-row">
            <dt class="pr-d-dt">Fecha de creación</dt>
            <dd class="pr-d-dd is-muted">${esc(item.fecha_creacion || "—")}</dd>
          </div>
          ${
            item.oc_count > 0
              ? `<div class="pr-d-row">
            <dt class="pr-d-dt">Compras 2026</dt>
            <dd class="pr-d-dd">${esc(item.oc_count === 1 ? "1 OC" : `${item.oc_count} OCs`)}${item.ultima_oc ? ` · Última: ${esc(item.ultima_oc)}` : ""}<button type="button" class="pr-drawer-ocs-link" data-ocs-index="${index}">Ver órdenes</button></dd>
          </div>`
              : ""
          }
        </dl>
      </section>

      <div class="pr-d-footnote">Catálogo maestro NISIRA · Solo lectura</div>
    `;
    $("pr-drawer-backdrop").hidden = false;
    $("pr-drawer").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeDrawer() {
    $("pr-drawer-backdrop").hidden = true;
    $("pr-drawer").hidden = true;
    document.body.style.overflow = "";
  }

  function closeOcsModal() {
    if (state.ocsAbort) {
      state.ocsAbort.abort();
      state.ocsAbort = null;
    }
    $("pr-ocs-backdrop").hidden = true;
    $("pr-ocs-modal").hidden = true;
    document.body.style.overflow = "";
  }

  async function openOcsModal(index) {
    const item = state.items[index];
    if (!item || !CFG.productOcsUrlTemplate) return;
    closeDrawer();

    $("pr-ocs-title").textContent = `Órdenes de compra 2026`;
    $("pr-ocs-subtitle").textContent = `${item.codigo} · ${item.descripcion || ""}`;
    $("pr-ocs-error").hidden = true;
    $("pr-ocs-error-text").textContent = "";
    $("pr-ocs-foot-meta").textContent = "Consultando NISIRA…";
    $("pr-ocs-tbody").innerHTML =
      '<tr><td colspan="7" class="pr-empty"><i class="fa fa-spinner fa-spin" aria-hidden="true"></i> Cargando órdenes de compra…</td></tr>';
    $("pr-ocs-backdrop").hidden = false;
    $("pr-ocs-modal").hidden = false;
    document.body.style.overflow = "hidden";

    if (state.ocsAbort) state.ocsAbort.abort();
    state.ocsAbort = new AbortController();

    try {
      const url = CFG.productOcsUrlTemplate.replace(
        "__CODIGO__",
        encodeURIComponent(item.codigo),
      );
      const res = await fetch(url, {
        signal: state.ocsAbort.signal,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const payload = await res.json();
      if (!res.ok || !payload.success) {
        throw new Error(
          payload.message || "No se pudieron obtener las órdenes de compra.",
        );
      }
      const rows = payload.data || [];
      $("pr-ocs-foot-meta").textContent =
        `${rows.length} ${rows.length === 1 ? "orden" : "órdenes"} · ${payload.responsable || "GLADYS PALACIOS"} ${payload.anio || 2026}`;
      if (!rows.length) {
        $("pr-ocs-tbody").innerHTML =
          '<tr><td colspan="7" class="pr-empty">No se encontraron órdenes de compra para este producto.</td></tr>';
        return;
      }
      $("pr-ocs-tbody").innerHTML = rows
        .map(function (oc) {
          const ocUrl = `${CFG.ordenesCompraUrl}?serie=${encodeURIComponent(oc.serie || "")}&documento=${encodeURIComponent(oc.documento || "")}&ver=${encodeURIComponent(oc.id || "")}`;
          const pdfUrl = (CFG.ordenCompraPdfUrlTemplate || "").replace(
            "__IDCOMPRA__",
            encodeURIComponent(oc.id || ""),
          );
          return `<tr>
            <td style="white-space:nowrap;">${esc(oc.fecha || "—")}</td>
            <td><span class="pr-ocs-doc">${esc(oc.documento || "—")}</span></td>
            <td><div class="pr-ocs-prov"><strong>${esc(oc.proveedor || "Sin proveedor")}</strong>${oc.ruc ? `<small>${esc(oc.ruc)}</small>` : ""}</div></td>
            <td class="text-right pr-ocs-qty">${qtyFmt.format(oc.cantidad || 0)}<small>${esc(oc.um || "")}</small></td>
            <td class="text-right pr-ocs-amt">${esc(oc.moneda_simbolo || "S/")} ${moneyFmt.format(oc.total || 0)}</td>
            <td class="text-center"><span class="pr-ocs-st is-${esc(oc.codigo_estado)}">${esc(oc.estado || "—")}</span></td>
            <td class="text-center">
              <div class="pr-ocs-actions">
                <a class="pr-ocs-link" href="${esc(ocUrl)}" target="_blank" rel="noopener" title="Abrir en el módulo de Órdenes de Compra">
                  <i class="fa fa-external-link-alt" aria-hidden="true"></i> Ver en OC
                </a>
                <a class="pr-ocs-pdf" href="${esc(pdfUrl)}" target="_blank" rel="noopener" title="Abrir PDF corporativo">
                  <i class="fa fa-file-pdf" aria-hidden="true"></i> PDF
                </a>
              </div>
            </td>
          </tr>`;
        })
        .join("");
    } catch (err) {
      if (err && err.name === "AbortError") return;
      $("pr-ocs-error-text").textContent =
        err.message || "Error al consultar órdenes de compra.";
      $("pr-ocs-error").hidden = false;
      $("pr-ocs-foot-meta").textContent = "Error al consultar";
      $("pr-ocs-tbody").innerHTML =
        '<tr><td colspan="7" class="pr-empty">No se pudieron cargar las órdenes.</td></tr>';
    }
  }

  function syncSearchInputs(val) {
    if ($("pr-buscar").value !== val) $("pr-buscar").value = val;
    if ($("pr-mobile-search").value !== val) $("pr-mobile-search").value = val;
    $("pr-mobile-search-clear").hidden = !val;
  }

  function applyFilters() {
    state.buscar = ($("pr-buscar").value || "").trim();
    state.grupo = $("pr-grupo").value;
    state.subgrupo = $("pr-subgrupo").value;
    state.uso = $("pr-uso").value;
    state.clasificacion = $("pr-clasificacion").value;
    state.estado = $("pr-estado").value;
    state.page = 1;
    loadProducts();
  }

  function setScope(useUtilizados) {
    const next = Boolean(useUtilizados);
    if (state.utilizados === next) return;
    state.utilizados = next;

    const tabAll = $("pr-tab-all");
    const tabUsed = $("pr-tab-used");
    if (tabAll) {
      tabAll.classList.toggle("is-active", !next);
      tabAll.setAttribute("aria-selected", !next ? "true" : "false");
    }
    if (tabUsed) {
      tabUsed.classList.toggle("is-active", next);
      tabUsed.setAttribute("aria-selected", next ? "true" : "false");
    }
    const meta = $("pr-used-meta");
    if (meta) meta.hidden = !next;
    const card = document.querySelector(".pr-table-card");
    if (card) card.classList.toggle("is-used-mode", next);
    const totalSub = $("pr-kpi-total-sub");
    if (totalSub) {
      totalSub.textContent = next ? "Usados en OC 2026" : "Total en catálogo";
    }

    state.grupo = "";
    state.subgrupo = "";
    state.uso = "";
    state.clasificacion = "";
    state.estado = "ACTIVO";
    state.buscar = "";
    state.sort = next ? "uso_desc" : "codigo_asc";
    state.page = 1;
    populateGrupos();
    populateSubgrupos();
    setSelectValue("pr-uso", "");
    setSelectValue("pr-clasificacion", "");
    setSelectValue("pr-estado", "ACTIVO");
    syncSearchInputs("");
    loadProducts();
  }

  function resetFilters() {
    state.grupo = "";
    state.subgrupo = "";
    state.uso = "";
    state.clasificacion = "";
    state.estado = "ACTIVO";
    state.buscar = "";
    state.sort = state.utilizados ? "uso_desc" : "codigo_asc";
    state.page = 1;
    setSelectValue("pr-grupo", "");
    populateSubgrupos();
    setSelectValue("pr-uso", "");
    setSelectValue("pr-clasificacion", "");
    setSelectValue("pr-estado", "ACTIVO");
    syncSearchInputs("");
    loadProducts();
  }

  function bindEvents() {
    $("pr-buscar").addEventListener("input", function () {
      syncSearchInputs(this.value);
    });
    $("pr-buscar").addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        applyFilters();
      }
    });
    $("pr-mobile-search").addEventListener("input", function () {
      syncSearchInputs(this.value);
    });
    $("pr-mobile-search").addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        applyFilters();
      }
    });
    $("pr-mobile-search-clear").addEventListener("click", function () {
      syncSearchInputs("");
      applyFilters();
      $("pr-mobile-search").focus();
    });

    $("pr-mobile-filters-toggle").addEventListener("click", function () {
      const toolbar = $("pr-toolbar");
      const open = toolbar.classList.toggle("is-mobile-open");
      this.classList.toggle("is-active", open);
      this.setAttribute("aria-expanded", open ? "true" : "false");
    });

    $("pr-grupo").addEventListener("change", function () {
      state.grupo = this.value;
      state.subgrupo = "";
      populateSubgrupos();
    });

    $("pr-page-size").addEventListener("change", function () {
      state.pageSize = Number(this.value) || 50;
      state.page = 1;
      loadProducts();
    });

    $("pr-limpiar").addEventListener("click", resetFilters);
    if ($("pr-filtrar")) {
      $("pr-filtrar").addEventListener("click", applyFilters);
    }
    if ($("pr-tab-all")) {
      $("pr-tab-all").addEventListener("click", function () {
        setScope(false);
      });
    }
    if ($("pr-tab-used")) {
      $("pr-tab-used").addEventListener("click", function () {
        setScope(true);
      });
    }

    // document.querySelectorAll('.pr-kpi').forEach(function (card) {
    //   card.addEventListener('click', function () {
    //     const action = this.getAttribute('data-kpi-action');
    //     if (action === 'ALL') {
    //       state.estado = 'ALL';
    //       state.uso = '';
    //     } else if (action === 'ACTIVO') {
    //       state.estado = 'ACTIVO';
    //       state.uso = '';
    //     } else {
    //       state.uso = state.uso === action ? '' : action;
    //     }
    //     setSelectValue('pr-estado', state.estado);
    //     setSelectValue('pr-uso', state.uso);
    //     state.page = 1;
    //     loadProducts();
    //   });
    // });

    document
      .querySelectorAll("#pr-table thead th.is-sortable")
      .forEach(function (th) {
        th.addEventListener("click", function () {
          const field = this.getAttribute("data-sort");
          if (field === "grupo") {
            state.sort = "grupo_asc";
          } else if (field === "uso") {
            state.sort = state.sort === "uso_desc" ? "uso_asc" : "uso_desc";
          } else {
            state.sort =
              state.sort === `${field}_asc` ? `${field}_desc` : `${field}_asc`;
          }
          state.page = 1;
          loadProducts();
        });
      });

    $("pr-pagination").addEventListener("click", function (e) {
      const btn = e.target.closest("button[data-page]");
      if (!btn || btn.disabled) return;
      const next = Number(btn.getAttribute("data-page"));
      if (!next || next === state.page) return;
      state.page = next;
      loadProducts();
      const card = document.querySelector(".pr-table-card");
      if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
    });

    $("pr-tbody").addEventListener("click", function (e) {
      const ocsBtn = e.target.closest("[data-ocs-index]");
      if (ocsBtn) {
        e.stopPropagation();
        openOcsModal(Number(ocsBtn.getAttribute("data-ocs-index")));
        return;
      }
      const tr = e.target.closest("tr[data-index]");
      if (!tr) return;
      openDrawer(Number(tr.getAttribute("data-index")));
    });

    $("pr-mobile-list").addEventListener("click", function (e) {
      const ocsBtn = e.target.closest("[data-ocs-index]");
      if (ocsBtn) {
        e.stopPropagation();
        openOcsModal(Number(ocsBtn.getAttribute("data-ocs-index")));
        return;
      }
      const btn = e.target.closest(".pr-m-card[data-index]");
      if (!btn) return;
      openDrawer(Number(btn.getAttribute("data-index")));
    });

    $("pr-drawer-body").addEventListener("click", function (e) {
      const ocsBtn = e.target.closest("[data-ocs-index]");
      if (!ocsBtn) return;
      openOcsModal(Number(ocsBtn.getAttribute("data-ocs-index")));
    });

    $("pr-drawer-close").addEventListener("click", closeDrawer);
    $("pr-drawer-backdrop").addEventListener("click", closeDrawer);
    if ($("pr-ocs-close")) $("pr-ocs-close").addEventListener("click", closeOcsModal);
    if ($("pr-ocs-close-btn")) $("pr-ocs-close-btn").addEventListener("click", closeOcsModal);
    if ($("pr-ocs-backdrop")) $("pr-ocs-backdrop").addEventListener("click", closeOcsModal);

    const btnNew = $("pr-btn-new");
    if (btnNew) btnNew.addEventListener("click", openCreateDrawer);
    $("pr-create-close").addEventListener("click", closeCreateDrawer);
    $("pr-create-cancel").addEventListener("click", closeCreateDrawer);
    $("pr-create-backdrop").addEventListener("click", closeCreateDrawer);
    $("pr-create-form").addEventListener("submit", submitCreateForm);
    $("pr-new-grupo").addEventListener("change", function () {
      populateCreateSubgrupos(this.value, "");
      refreshNextCode();
    });
    $("pr-new-subgrupo").addEventListener("change", refreshNextCode);
    $("pr-new-descripcion").addEventListener("input", updateCharCounters);
    $("pr-new-comercial").addEventListener("input", updateCharCounters);

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        if ($("pr-ocs-modal") && !$("pr-ocs-modal").hidden) closeOcsModal();
        else if (!$("pr-create-drawer").hidden) closeCreateDrawer();
        else if (!$("pr-drawer").hidden) closeDrawer();
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initTomSelects();
    bindEvents();
    loadCatalogos();
    loadProducts();
  });
})();
