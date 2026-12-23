(function () {
  "use strict";

  const modal = document.getElementById("alm-adj-modal");
  if (!modal) return;

  const URLS = {
    summary: modal.dataset.urlSummary,
    list: modal.dataset.urlList,
    upload: modal.dataset.urlUpload,
    deleteBase: modal.dataset.urlDeleteBase,
  };

  const els = {
    typePill: document.getElementById("alm-adj-type-pill"),
    wmPill: document.getElementById("alm-adj-wm-pill"),
    title: document.getElementById("alm-adj-title"),
    // notice: document.getElementById("alm-adj-notice"),
    cameraInput: document.getElementById("alm-adj-camera"),
    galleryInput: document.getElementById("alm-adj-gallery"),
    btnCamera: document.getElementById("alm-adj-btn-camera"),
    btnGallery: document.getElementById("alm-adj-btn-gallery"),
    galleryLabel: document.getElementById("alm-adj-gallery-label"),
    pendingBox: document.getElementById("alm-adj-pending"),
    pendingCount: document.getElementById("alm-adj-pending-count"),
    pendingGrid: document.getElementById("alm-adj-pending-grid"),
    btnClear: document.getElementById("alm-adj-btn-clear"),
    btnSave: document.getElementById("alm-adj-btn-save"),
    saveLabel: document.getElementById("alm-adj-save-label"),
    progress: document.getElementById("alm-adj-progress"),
    progressText: document.getElementById("alm-adj-progress-text"),
    progressBar: document.getElementById("alm-adj-progress-bar"),
    error: document.getElementById("alm-adj-error"),
    listTitle: document.getElementById("alm-adj-list-title"),
    listCount: document.getElementById("alm-adj-list-count"),
    grid: document.getElementById("alm-adj-grid"),
    lightbox: document.getElementById("alm-adj-lightbox"),
    lbImg: document.getElementById("alm-adj-lb-img"),
    lbName: document.getElementById("alm-adj-lb-name"),
    lbSize: document.getElementById("alm-adj-lb-size"),
    lbClose: document.getElementById("alm-adj-lb-close"),
  };

  let pendingSeq = 0;
  let state = {
    orderType: "OC",
    orderId: "",
    orderNumber: "",
    attachmentType: "EVIDENCIA",
    uploading: false,
    pending: [],
  };

  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );

  function getCookie(name) {
    const entry = document.cookie
      .split("; ")
      .find((row) => row.startsWith(name + "="));
    return entry ? decodeURIComponent(entry.split("=").slice(1).join("=")) : "";
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / (1024 * 1024)).toFixed(2) + " MB";
  }

  function showError(msg) {
    if (!msg) {
      els.error.hidden = true;
      els.error.textContent = "";
      return;
    }
    els.error.textContent = msg;
    els.error.hidden = false;
  }

  function fireToast(icon, title) {
    if (!window.Swal || typeof window.Swal.fire !== "function") return;
    window.Swal.fire({
      toast: true,
      position: "top-end",
      icon,
      title,
      showConfirmButton: false,
      timer: 2400,
      timerProgressBar: true,
    });
  }

  function fireAlert(icon, title, text) {
    if (!window.Swal || typeof window.Swal.fire !== "function") return;
    return window.Swal.fire({
      icon,
      title,
      text,
      confirmButtonText: "Entendido",
      confirmButtonColor: "#087b58",
    });
  }

  function setBadgeCount(orderType, orderId, attachmentType, count) {
    const key = `${orderType}|${orderId}|${attachmentType}`;
    const safeKey = key.replace(/"/g, '\\"');
    const n = Number(count || 0);
    document
      .querySelectorAll(`.alm-adj-badge[data-count-key="${safeKey}"]`)
      .forEach((badge) => {
        badge.textContent = n > 0 ? String(n) : "";
        badge.dataset.empty = n > 0 ? "0" : "1";
      });
    document
      .querySelectorAll(`.alm-m-chip[data-mini-key="${safeKey}"]`)
      .forEach((chip) => {
        if (n > 0) {
          chip.classList.remove("is-empty");
          const numEl = chip.querySelector(".alm-m-chip-num");
          if (numEl) numEl.textContent = String(n);
        } else {
          chip.classList.add("is-empty");
        }
      });
  }

  async function refreshCounts(orderType, ids) {
    const cleanIds = [
      ...new Set(
        (ids || []).map((id) => String(id || "").trim()).filter(Boolean),
      ),
    ];
    if (!cleanIds.length || !URLS.summary) return;
    try {
      const params = new URLSearchParams({
        order_type: orderType,
        ids: cleanIds.join(","),
      });
      const resp = await fetch(`${URLS.summary}?${params}`, {
        credentials: "same-origin",
      });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data.success || !data.counts) return;
      cleanIds.forEach((oid) => {
        const entry = data.counts[oid] || {};
        setBadgeCount(orderType, oid, "EVIDENCIA", entry.EVIDENCIA || 0);
        setBadgeCount(
          orderType,
          oid,
          "GUIA_REMISION",
          entry.GUIA_REMISION || 0,
        );
      });
    } catch (_err) {
      /* Contadores son informativos; no bloquean el listado principal. */
    }
  }

  function configureModalHeader() {
    const isGuia = state.attachmentType === "GUIA_REMISION";
    const allowsPdf = isGuia || state.orderType === "OS";

    els.typePill.textContent = isGuia ? "Guía de remisión" : "Evidencias";
    els.typePill.classList.toggle("is-guia", isGuia);
    els.title.textContent = `${state.orderType} ${state.orderNumber || state.orderId}`;

    if (isGuia) {
      els.wmPill.textContent = "Sin marca de agua · Original";
      // els.notice.className = "alm-adj-notice is-guia";
      // els.notice.textContent =
      //   "Las guías de remisión se guardan originales (sin marca de agua ni compresión) para preservar la legibilidad. Se admiten fotos y PDF.";
    } else if (state.orderType === "OS") {
      els.wmPill.textContent = "Fotos con marca de agua de fecha y hora";
      // els.notice.className = "alm-adj-notice";
      // els.notice.textContent =
      //   "Las fotos de evidencia se estampan automáticamente con fecha y hora del servidor. Los archivos PDF se guardan intactos.";
    } else {
      els.wmPill.textContent = "Fotos con marca de agua de fecha y hora";
      // els.notice.className = "alm-adj-notice";
      // els.notice.textContent =
      //   "Todas las fotos de recepción se estampan automáticamente en el servidor con la fecha, hora y N° de orden.";
    }

    els.galleryInput.accept = allowsPdf
      ? "image/*,application/pdf,.pdf"
      : "image/*";
    els.galleryLabel.textContent = allowsPdf
      ? "Galería / PDF"
      : "Galería / Varias fotos";
    els.listTitle.textContent = isGuia
      ? "Guías cargadas"
      : "Evidencias cargadas";
  }

  function renderItems(items) {
    const list = Array.isArray(items) ? items : [];
    els.listCount.textContent = String(list.length);
    setBadgeCount(
      state.orderType,
      state.orderId,
      state.attachmentType,
      list.length,
    );

    if (!list.length) {
      els.grid.innerHTML =
        '<div class="alm-adj-empty"><i class="fas fa-folder-open fa-2x mb-2 d-block"></i>Aún no hay archivos cargados para esta sección.</div>';
      return;
    }

    els.grid.innerHTML = list
      .map((item) => {
        const thumb = item.is_image
          ? `<a class="alm-adj-thumb" href="${esc(item.view_url)}" target="_blank" rel="noopener"><img src="${esc(item.view_url)}" alt="${esc(item.original_name)}" loading="lazy"></a>`
          : `<a class="alm-adj-thumb is-pdf" href="${esc(item.view_url)}" target="_blank" rel="noopener"><i class="fas fa-file-pdf"></i><span>Abrir PDF</span></a>`;
        const wmTag = item.watermarked
          ? '<span class="alm-adj-wm-tag">Con marca de agua</span>'
          : '<span class="alm-adj-wm-tag is-original">Original</span>';
        const deleteBtn = item.can_delete
          ? `<button type="button" class="alm-adj-card-btn is-delete alm-adj-delete" data-id="${esc(item.id)}" data-name="${esc(item.original_name)}" title="Eliminar"><i class="fas fa-trash-alt"></i></button>`
          : "";
        return `
        <article class="alm-adj-card" data-attachment-id="${esc(item.id)}">
          ${thumb}
          <div class="alm-adj-meta">
            <div class="alm-adj-name" title="${esc(item.original_name)}">${esc(item.original_name)}</div>
            <div><i class="far fa-clock"></i> ${esc(item.captured_at)}</div>
            <div>${esc(formatBytes(item.size_bytes))}${item.uploaded_by ? " · " + esc(item.uploaded_by) : ""}</div>
            ${wmTag}
          </div>
          <div class="alm-adj-card-actions">
            <a class="alm-adj-card-btn is-view" href="${esc(item.view_url)}" target="_blank" rel="noopener" title="Ver en tamaño completo"><i class="fas fa-eye"></i><span>Ver</span></a>
            <a class="alm-adj-card-btn is-download" href="${esc(item.download_url)}" title="Descargar archivo"><i class="fas fa-download"></i></a>
            ${deleteBtn}
          </div>
        </article>
      `;
      })
      .join("");
  }

  async function loadItems() {
    showError("");
    els.grid.innerHTML =
      '<div class="alm-adj-empty"><i class="fas fa-spinner fa-spin mr-1"></i> Cargando adjuntos…</div>';
    try {
      const params = new URLSearchParams({
        order_type: state.orderType,
        order_id: state.orderId,
        attachment_type: state.attachmentType,
      });
      const resp = await fetch(`${URLS.list}?${params}`, {
        credentials: "same-origin",
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.message || "No se pudieron cargar los adjuntos.");
      }
      renderItems(data.items);
    } catch (err) {
      els.grid.innerHTML = "";
      showError(err.message || "Error al cargar los adjuntos.");
    }
  }

  function resizeEvidenceIfHeavy(file) {
    // Solo optimiza peso en fotos de evidencia grandes (>1.8 MB). Nunca toca guías ni PDFs.
    if (state.attachmentType !== "EVIDENCIA") return Promise.resolve(file);
    if (!file || !String(file.type || "").startsWith("image/"))
      return Promise.resolve(file);
    if (file.size <= 1.8 * 1024 * 1024) return Promise.resolve(file);

    return new Promise((resolve) => {
      const img = new Image();
      const objUrl = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(objUrl);
        const maxSide = 2000;
        let { width, height } = img;
        if (Math.max(width, height) <= maxSide) {
          resolve(file);
          return;
        }
        const ratio = maxSide / Math.max(width, height);
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(width * ratio));
        canvas.height = Math.max(1, Math.round(height * ratio));
        canvas
          .getContext("2d")
          .drawImage(img, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(
          (blob) => {
            if (!blob) {
              resolve(file);
              return;
            }
            const baseName =
              String(file.name || "evidencia").replace(/\.[^.]+$/, "") + ".jpg";
            resolve(new File([blob], baseName, { type: "image/jpeg" }));
          },
          "image/jpeg",
          0.88,
        );
      };
      img.onerror = () => {
        URL.revokeObjectURL(objUrl);
        resolve(file);
      };
      img.src = objUrl;
    });
  }

  function clearPending() {
    state.pending.forEach((entry) => {
      if (entry.previewUrl) {
        URL.revokeObjectURL(entry.previewUrl);
      }
    });
    state.pending = [];
    renderPending();
  }

  function removePendingItem(uid) {
    const idx = state.pending.findIndex((entry) => entry.uid === uid);
    if (idx === -1) return;
    const [removed] = state.pending.splice(idx, 1);
    if (removed && removed.previewUrl) {
      URL.revokeObjectURL(removed.previewUrl);
    }
    renderPending();
  }

  function stageFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length || state.uploading) return;
    showError("");

    files.forEach((file) => {
      pendingSeq += 1;
      const isImage =
        String(file.type || "").startsWith("image/") ||
        /\.(jpe?g|png|webp)$/i.test(String(file.name || ""));
      state.pending.push({
        uid: `p-${pendingSeq}`,
        file,
        isImage,
        previewUrl: URL.createObjectURL(file),
      });
    });

    els.cameraInput.value = "";
    els.galleryInput.value = "";
    renderPending();
  }

  function renderPending() {
    const count = state.pending.length;
    const isGuia = state.attachmentType === "GUIA_REMISION";
    els.pendingBox.hidden = count === 0;
    els.pendingBox.classList.toggle("is-guia", isGuia);
    els.btnSave.classList.toggle("is-guia", isGuia);
    els.pendingCount.textContent = String(count);

    const noun = isGuia
      ? count === 1
        ? "guía"
        : "guías"
      : count === 1
        ? "evidencia"
        : "evidencias";
    els.saveLabel.textContent = `Guardar ${noun} (${count})`;

    if (!count) {
      els.pendingGrid.innerHTML = "";
      return;
    }

    els.pendingGrid.innerHTML = state.pending
      .map((entry) => {
        const thumb = entry.isImage
          ? `<button type="button" class="alm-adj-pending-thumb alm-adj-pending-preview" data-uid="${esc(entry.uid)}" title="Ver foto en grande"><img src="${esc(entry.previewUrl)}" alt="${esc(entry.file.name)}"><span class="alm-adj-pending-eye"><i class="fas fa-eye"></i> Ver</span></button>`
          : `<a class="alm-adj-pending-thumb is-pdf" href="${esc(entry.previewUrl)}" target="_blank" rel="noopener" title="Abrir vista previa del PDF"><i class="fas fa-file-pdf"></i><span>Ver PDF</span></a>`;
        return `
          <div class="alm-adj-pending-card" data-uid="${esc(entry.uid)}">
            ${thumb}
            <button type="button" class="alm-adj-pending-remove" data-uid="${esc(entry.uid)}" title="Quitar de la cola" ${state.uploading ? "disabled" : ""}>&times;</button>
            <div class="alm-adj-pending-info">
              <div class="alm-adj-pending-name" title="${esc(entry.file.name)}">${esc(entry.file.name)}</div>
              <div>${esc(formatBytes(entry.file.size))}</div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function uploadPending() {
    if (!state.pending.length || state.uploading) return;

    const queue = [...state.pending];
    state.uploading = true;
    showError("");
    els.btnCamera.disabled = true;
    els.btnGallery.disabled = true;
    els.btnClear.disabled = true;
    els.btnSave.disabled = true;
    els.progress.hidden = false;
    renderPending();

    const errors = [];
    const succeededUids = new Set();

    for (let i = 0; i < queue.length; i += 1) {
      const entry = queue[i];
      const file = entry.file;
      const pct = Math.round((i / queue.length) * 100);
      els.progressBar.style.width = `${pct}%`;
      els.progressText.textContent = `Subiendo ${i + 1} de ${queue.length}: ${file.name}`;
      try {
        const prepared = await resizeEvidenceIfHeavy(file);
        const form = new FormData();
        form.append("order_type", state.orderType);
        form.append("order_id", state.orderId);
        form.append("order_number", state.orderNumber);
        form.append("attachment_type", state.attachmentType);
        form.append("files", prepared, prepared.name);

        const resp = await fetch(URLS.upload, {
          method: "POST",
          headers: { "X-CSRFToken": getCookie("csrftoken") },
          body: form,
          credentials: "same-origin",
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          errors.push(data.message || `${file.name}: error al subir.`);
        } else {
          succeededUids.add(entry.uid);
          if (Array.isArray(data.errors) && data.errors.length) {
            errors.push(...data.errors);
          }
        }
      } catch (_err) {
        errors.push(`${file.name}: error de conexión al subir.`);
      }
    }

    // Quita los que subieron OK y mantiene los que fallaron para reintentar sin volver a tomar foto.
    state.pending = state.pending.filter((entry) => {
      if (succeededUids.has(entry.uid)) {
        if (entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
        return false;
      }
      return true;
    });

    els.progressBar.style.width = "100%";
    els.progressText.textContent = "Carga finalizada";
    setTimeout(() => {
      els.progress.hidden = true;
      els.progressBar.style.width = "0%";
    }, 600);

    els.btnCamera.disabled = false;
    els.btnGallery.disabled = false;
    els.btnClear.disabled = false;
    els.btnSave.disabled = false;
    state.uploading = false;
    renderPending();

    await loadItems();
    if (errors.length) {
      showError(errors.join(" "));
      fireAlert(
        succeededUids.size ? "warning" : "error",
        succeededUids.size ? "Carga parcial" : "Error al subir",
        errors.join("\n"),
      );
    } else if (succeededUids.size > 0) {
      const savedCount = succeededUids.size;
      const isGuia = state.attachmentType === "GUIA_REMISION";
      const msg = isGuia
        ? savedCount === 1
          ? "Guía guardada"
          : `${savedCount} guías guardadas`
        : savedCount === 1
          ? "Evidencia guardada"
          : `${savedCount} evidencias guardadas`;
      fireToast("success", msg);
    }
  }

  async function confirmDelete(id, name) {
    let accepted = false;
    if (window.Swal && typeof window.Swal.fire === "function") {
      const result = await window.Swal.fire({
        title: "¿Eliminar adjunto?",
        text: `Se ocultará "${name}" de la orden.`,
        icon: "warning",
        showCancelButton: true,
        confirmButtonText: "Sí, eliminar",
        cancelButtonText: "Cancelar",
        confirmButtonColor: "#c64545",
        cancelButtonColor: "#6c7a89",
        reverseButtons: true,
      });
      accepted = Boolean(result.isConfirmed);
    } else {
      accepted = window.confirm(`¿Eliminar "${name}"?`);
    }
    if (!accepted) return;

    showError("");
    let statusCode = 0;
    try {
      const url = URLS.deleteBase.replace("/0/", `/${encodeURIComponent(id)}/`);
      const resp = await fetch(url, {
        method: "POST",
        headers: { "X-CSRFToken": getCookie("csrftoken") },
        credentials: "same-origin",
      });
      statusCode = resp.status;
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        const msg = data.message || "No se pudo eliminar el adjunto.";
        if (resp.status === 403) {
          await loadItems();
        }
        throw new Error(msg);
      }
      await loadItems();
      fireToast("success", "Adjunto eliminado");
    } catch (err) {
      const msg = err.message || "Error al eliminar el adjunto.";
      showError(msg);
      if (statusCode === 403) {
        fireAlert("warning", "Acción no permitida", msg);
      } else {
        fireAlert("error", "No se pudo eliminar", msg);
      }
    }
  }

  function open(opts) {
    state.orderType = String(opts.orderType || "OC").toUpperCase();
    state.orderId = String(opts.orderId || "").trim();
    state.orderNumber = String(opts.orderNumber || "").trim();
    state.attachmentType = String(
      opts.attachmentType || "EVIDENCIA",
    ).toUpperCase();
    if (!state.orderId) return;

    clearPending();
    configureModalHeader();
    loadItems();
    if (window.jQuery) {
      window.jQuery(modal).modal("show");
    }
  }

  els.btnCamera.addEventListener("click", () => els.cameraInput.click());
  els.btnGallery.addEventListener("click", () => els.galleryInput.click());
  els.cameraInput.addEventListener("change", (e) => stageFiles(e.target.files));
  els.galleryInput.addEventListener("change", (e) =>
    stageFiles(e.target.files),
  );
  function openLightbox(url, name, sizeBytes) {
    if (!els.lightbox || !url) return;
    els.lbImg.src = url;
    els.lbImg.alt = name || "Vista previa";
    els.lbName.textContent = name || "Vista previa";
    els.lbSize.textContent = sizeBytes ? formatBytes(sizeBytes) : "";
    els.lightbox.hidden = false;
  }

  function closeLightbox() {
    if (!els.lightbox) return;
    els.lightbox.hidden = true;
    els.lbImg.removeAttribute("src");
  }

  els.btnClear.addEventListener("click", async () => {
    if (state.uploading) return;
    if (
      state.pending.length >= 2 &&
      window.Swal &&
      typeof window.Swal.fire === "function"
    ) {
      const result = await window.Swal.fire({
        icon: "question",
        title: "¿Descartar archivos?",
        text: `Se quitarán los ${state.pending.length} archivos pendientes de la cola.`,
        showCancelButton: true,
        confirmButtonText: "Sí, descartar",
        cancelButtonText: "Cancelar",
        confirmButtonColor: "#c64545",
        cancelButtonColor: "#6c7a89",
        reverseButtons: true,
      });
      if (!result.isConfirmed) return;
    }
    clearPending();
  });
  els.btnSave.addEventListener("click", uploadPending);
  els.pendingGrid.addEventListener("click", (e) => {
    const rmBtn = e.target.closest(".alm-adj-pending-remove");
    if (rmBtn && !state.uploading) {
      e.preventDefault();
      removePendingItem(rmBtn.dataset.uid);
      return;
    }
    const previewBtn = e.target.closest(".alm-adj-pending-preview");
    if (previewBtn) {
      e.preventDefault();
      const entry = state.pending.find(
        (item) => item.uid === previewBtn.dataset.uid,
      );
      if (entry && entry.previewUrl) {
        openLightbox(entry.previewUrl, entry.file.name, entry.file.size);
      }
    }
  });
  if (els.lbClose) {
    els.lbClose.addEventListener("click", closeLightbox);
  }
  if (els.lightbox) {
    els.lightbox.addEventListener("click", (e) => {
      if (
        e.target === els.lightbox ||
        e.target.classList.contains("alm-adj-lightbox-stage")
      ) {
        closeLightbox();
      }
    });
  }
  document.addEventListener(
    "keydown",
    (e) => {
      if (e.key === "Escape" && els.lightbox && !els.lightbox.hidden) {
        e.preventDefault();
        e.stopPropagation();
        closeLightbox();
      }
    },
    true,
  );
  if (window.jQuery) {
    window.jQuery(modal).on("hidden.bs.modal", () => {
      closeLightbox();
      if (!state.uploading) clearPending();
    });
  }

  els.grid.addEventListener("click", (e) => {
    const delBtn = e.target.closest(".alm-adj-delete");
    if (delBtn) {
      e.preventDefault();
      confirmDelete(delBtn.dataset.id, delBtn.dataset.name || "archivo");
    }
  });

  document.addEventListener(
    "click",
    (e) => {
      const trigger = e.target.closest(".alm-adj-btn");
      if (!trigger) return;
      e.preventDefault();
      e.stopPropagation();
      open({
        orderType: trigger.dataset.orderType,
        orderId: trigger.dataset.orderId,
        orderNumber: trigger.dataset.orderNumber,
        attachmentType: trigger.dataset.attachmentType,
      });
    },
    true,
  );

  const MONTH_ABBR = [
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
  ];
  const mobileMoney = new Intl.NumberFormat("es-PE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  function formatShortDateParts(isoDate) {
    const parts = String(isoDate || "").split("-");
    if (parts.length !== 3) return { dayMonth: esc(isoDate), year: "" };
    const monthIdx = Number(parts[1]) - 1;
    const day = Number(parts[2]);
    if (isNaN(day) || monthIdx < 0 || monthIdx > 11) {
      return { dayMonth: esc(isoDate), year: "" };
    }
    return { dayMonth: `${day} ${MONTH_ABBR[monthIdx]}`, year: parts[0] };
  }

  function currencyPrefix(moneda) {
    const upper = String(moneda || "").toUpperCase();
    return upper.includes("DOL") || upper.includes("US") ? "US$" : "S/";
  }

  function initMobileBar(config) {
    const container = document.getElementById(config.containerId);
    if (!container || container.dataset.initialized === "1") return;
    container.dataset.initialized = "1";

    const filtersEl = document.querySelector(config.filtersSelector);
    const searchInputEl = document.getElementById(config.searchInputId);
    const providerInputEl = document.getElementById(config.providerInputId);
    const statusSelectEl = document.getElementById(config.statusSelectId);
    const searchBtnEl = document.getElementById(config.searchButtonId);

    const pills = [
      { value: "", label: "Todos" },
      { value: "AP", label: "Aprobado" },
      { value: "AT", label: "Atendido" },
      { value: "PE", label: "Pendiente" },
    ];

    container.innerHTML = `
      <div class="alm-m-search-row">
        <div class="alm-m-search-wrap">
          <i class="fas fa-search"></i>
          <input type="search" class="alm-m-search-input" placeholder="Buscar orden o proveedor...">
        </div>
        <button type="button" class="alm-m-filter-btn" title="Más filtros" aria-label="Más filtros">
          <i class="fas fa-sliders-h"></i>
        </button>
      </div>
      <div class="alm-m-pills">
        ${pills
          .map(
            (p) =>
              `<button type="button" class="alm-m-pill${p.value === "" ? " is-active" : ""}" data-status="${esc(p.value)}">${esc(p.label)}</button>`,
          )
          .join("")}
      </div>
    `;

    const mobileSearch = container.querySelector(".alm-m-search-input");
    const filterBtn = container.querySelector(".alm-m-filter-btn");
    const pillBtns = container.querySelectorAll(".alm-m-pill");

    function syncPills(val) {
      const current = String(val || "");
      pillBtns.forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.status === current);
      });
    }

    function runSearch() {
      const term = String(mobileSearch.value || "").trim();
      if (!term) {
        if (searchInputEl) searchInputEl.value = "";
        if (providerInputEl) providerInputEl.value = "";
      } else if (/^[\d\-\s]+$/.test(term)) {
        if (searchInputEl) searchInputEl.value = term;
        if (providerInputEl) providerInputEl.value = "";
      } else {
        if (providerInputEl) providerInputEl.value = term;
        if (searchInputEl) searchInputEl.value = "";
      }
      if (searchBtnEl) searchBtnEl.click();
    }

    mobileSearch.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        runSearch();
      }
    });
    mobileSearch.addEventListener("search", runSearch);

    filterBtn.addEventListener("click", () => {
      if (!filtersEl) return;
      const isOpen = filtersEl.classList.toggle("is-mobile-open");
      filterBtn.classList.toggle("is-active", isOpen);
    });

    pillBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = btn.dataset.status || "";
        if (statusSelectEl) statusSelectEl.value = val;
        syncPills(val);
        if (searchBtnEl) searchBtnEl.click();
      });
    });

    if (statusSelectEl) {
      statusSelectEl.addEventListener("change", () => {
        syncPills(statusSelectEl.value);
      });
      syncPills(statusSelectEl.value);
    }
  }

  function renderMobileList(config) {
    const container = document.getElementById(config.containerId);
    if (!container) return;

    const orderType = String(config.orderType || "OC").toUpperCase();
    const isOC = orderType === "OC";
    const items = Array.isArray(config.items) ? config.items : [];
    const pdfBase = String(config.pdfBase || "");
    const pdfToken = String(config.pdfToken || "ID_COMPRA");

    if (!items.length) {
      container.innerHTML =
        '<div class="alm-m-empty">No hay órdenes para los filtros seleccionados.</div>';
      return;
    }

    container.innerHTML = items
      .map((o) => {
        const dParts = formatShortDateParts(o.fecha);
        const itemCount = Number(o.items || 0);
        const itemWord = isOC
          ? itemCount === 1
            ? "ítem"
            : "ítems"
          : itemCount === 1
            ? "ítem"
            : "ítems";
        const detailWord = isOC
          ? itemCount === 1
            ? "producto"
            : "productos"
          : itemCount === 1
            ? "servicio"
            : "servicios";
        const areaText = o.area || "—";
        const monedaText = o.moneda || "—";
        const price = `${currencyPrefix(o.moneda)} ${mobileMoney.format(o.total || 0)}`;
        const pdfUrl = pdfBase.replace(pdfToken, encodeURIComponent(o.id));
        const evKey = `${orderType}|${o.id}|EVIDENCIA`;
        const guiaKey = `${orderType}|${o.id}|GUIA_REMISION`;

        return `
          <article class="alm-m-item" data-id="${esc(o.id)}" data-doc="${esc(o.documento)}">
            <div class="alm-m-top">
              <div class="alm-m-left">
                <div class="alm-m-doc-line">
                  <strong>${esc(o.documento)}</strong>
                  <span class="alm-m-date">· ${dParts.dayMonth}<span class="alm-m-date-year">${dParts.year ? " " + dParts.year : ""}</span></span>
                </div>
                <div class="alm-m-provider">${esc(o.proveedor)}</div>
                <div class="alm-m-sub">${esc(areaText)} · ${itemCount} ${itemWord}</div>
              </div>
              <div class="alm-m-right">
                <div class="alm-m-status-row">
                  <span class="alm-m-status ${esc(o.codigo_estado)}">${esc(o.estado)}</span>
                  <i class="fas fa-chevron-down alm-m-chevron"></i>
                </div>
                <div class="alm-m-amount">${esc(price)}</div>
                <div class="alm-m-mini-badges">
                  <span class="alm-m-chip alm-m-chip-ev is-empty" data-mini-key="${esc(evKey)}"><i class="fas fa-camera"></i> <span class="alm-m-chip-num"></span></span>
                  ${isOC ? `<span class="alm-m-chip alm-m-chip-guia is-empty" data-mini-key="${esc(guiaKey)}">Guía</span>` : ""}
                  <a class="alm-m-chip alm-m-chip-pdf" href="${esc(pdfUrl)}" target="_blank" rel="noopener">PDF</a>
                </div>
              </div>
            </div>
            <div class="alm-m-details">
              <div class="alm-m-meta-grid">
                <div>
                  <div class="alm-m-meta-label">ÁREA</div>
                  <div class="alm-m-meta-val">${esc(areaText)}</div>
                </div>
                <div>
                  <div class="alm-m-meta-label">MONEDA</div>
                  <div class="alm-m-meta-val">${esc(monedaText)}</div>
                </div>
                <div>
                  <div class="alm-m-meta-label">ÍTEMS</div>
                  <div class="alm-m-meta-val">${itemCount} ${itemWord}</div>
                </div>
              </div>
              <div class="alm-m-actions">
                <a class="btn alm-m-btn-pdf" href="${esc(pdfUrl)}" target="_blank" rel="noopener"><i class="fas fa-file-pdf"></i> PDF</a>
                <button type="button" class="btn alm-adj-btn alm-adj-evidencia" data-order-type="${esc(orderType)}" data-order-id="${esc(o.id)}" data-order-number="${esc(o.documento)}" data-attachment-type="EVIDENCIA"><i class="fas fa-camera"></i> Evidencias <span class="alm-adj-badge" data-count-key="${esc(evKey)}" data-empty="1"></span></button>
                ${isOC ? `<button type="button" class="btn alm-adj-btn alm-adj-guia" data-order-type="OC" data-order-id="${esc(o.id)}" data-order-number="${esc(o.documento)}" data-attachment-type="GUIA_REMISION"><i class="fas fa-file-invoice"></i> Guía <span class="alm-adj-badge" data-count-key="${esc(guiaKey)}" data-empty="1"></span></button>` : ""}
              </div>
              ${isOC && o.codigo_estado === "PE" ? `<button type="button" class="alm-m-edit-btn" data-edit="${esc(o.id)}"><i class="fa fa-edit"></i> Editar orden pendiente</button>` : ""}
              <button type="button" class="alm-m-detail-link" data-id="${esc(o.id)}" data-doc="${esc(o.documento)}">
                <span>Ver ${itemCount} ${detailWord} de la orden</span>
                <i class="fas fa-chevron-right"></i>
              </button>
            </div>
          </article>
        `;
      })
      .join("");

    container.querySelectorAll(".alm-m-item").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("a, button")) return;
        const wasExpanded = card.classList.contains("is-expanded");
        container
          .querySelectorAll(".alm-m-item.is-expanded")
          .forEach((other) => other.classList.remove("is-expanded"));
        if (!wasExpanded) card.classList.add("is-expanded");
      });
    });

    if (typeof config.onDetail === "function") {
      container.querySelectorAll(".alm-m-detail-link").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          config.onDetail(btn.dataset.id, btn.dataset.doc);
        });
      });
    }

    if (typeof config.onEdit === "function") {
      container.querySelectorAll(".alm-m-edit-btn").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          config.onEdit(btn.dataset.edit);
        });
      });
    }
  }

  window.AlmacenAdjuntos = {
    open,
    refreshCounts,
    initMobileBar,
    renderMobileList,
  };
})();
