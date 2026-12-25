(() => {
  "use strict";

  const CATEGORY_META = {
    results: { label: "Results & Scorecards", short: "Result" },
    "admit-card": { label: "Admit Card & Call Letter", short: "Admit Card" },
    "latest-jobs": { label: "Latest Jobs & Notifications", short: "Job / Notice" },
    "important-notices": { label: "Important Notices", short: "Notice" },
  };
  const CATEGORIES = ["results", "admit-card", "latest-jobs", "important-notices"];
  const BOARD_INITIAL_LIMIT = 8;
  const SAVED_KEY = "ibps_alerts_saved_ids_v1";

  const state = {
    updates: [],
    status: null,
    search: "",
    exam: "all",
    officialOnly: false,
    savedOnly: false,
    view: "board",
    expanded: {
      results: false,
      "admit-card": false,
      "latest-jobs": false,
      "important-notices": false,
    },
    savedIds: loadSavedIds(),
    activeItem: null,
  };

  function loadSavedIds() {
    try {
      const raw = localStorage.getItem(SAVED_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(arr) ? arr : []);
    } catch {
      return new Set();
    }
  }

  function persistSavedIds() {
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify([...state.savedIds]));
    } catch {
      // Ignore storage quota errors
    }
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    try {
      const parsed = new URL(url, window.location.href);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "https://www.ibps.in/";
    } catch {
      return "https://www.ibps.in/";
    }
  }

  function parseDateValue(dateStr) {
    if (!dateStr) return 0;
    const t = Date.parse(dateStr.length === 10 ? `${dateStr}T00:00:00Z` : dateStr);
    return Number.isNaN(t) ? 0 : t;
  }

  function formatDisplayDate(dateStr) {
    const ms = parseDateValue(dateStr);
    if (!ms) return "—";
    return new Intl.DateTimeFormat("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    }).format(new Date(ms));
  }

  function formatRelativeTime(isoStr) {
    const ms = Date.parse(isoStr || "");
    if (Number.isNaN(ms)) return "—";
    const diffSec = Math.round((Date.now() - ms) / 1000);
    if (diffSec < 60) return "just now";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    const diffDay = Math.floor(diffHr / 24);
    return `${diffDay}d ago`;
  }

  function isNewItem(item) {
    const ts = parseDateValue(item.published_date || item.first_seen);
    if (!ts) return false;
    const sevenDaysMs = 7 * 24 * 60 * 60 * 1000;
    return Date.now() - ts <= sevenDaysMs && Date.now() - ts >= -24 * 60 * 60 * 1000;
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
      el.hidden = true;
    }, 2200);
  }

  function getFilteredUpdates() {
    const q = state.search.trim().toLowerCase();
    return state.updates.filter((item) => {
      if (state.exam !== "all" && item.exam !== state.exam) return false;
      if (state.officialOnly && !item.verified) return false;
      if (state.savedOnly && !state.savedIds.has(item.id)) return false;
      if (q) {
        const hay = `${item.title} ${item.exam} ${item.crp_cycle || ""} ${item.source} ${item.category} ${item.published_date} ${item.vacancies || ""} ${item.summary || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderStatus() {
    const status = state.status;
    const dot = document.getElementById("sync-dot");
    const lastChecked = document.getElementById("last-checked");
    const healthStatus = document.getElementById("health-status");
    const healthLastRun = document.getElementById("health-last-run");
    const healthSources = document.getElementById("health-sources");

    if (!status) {
      lastChecked.textContent = "Awaiting first sync";
      return;
    }

    const st = status.status || "seed";
    dot.classList.remove("is-warn", "is-err");
    if (st === "healthy") {
      healthStatus.textContent = "Healthy (Official IBPS live)";
    } else if (st === "fallback") {
      dot.classList.add("is-warn");
      healthStatus.textContent = "Fallback active (News RSS)";
    } else if (st === "seed") {
      healthStatus.textContent = "Ready (Verified seed loaded)";
    } else {
      dot.classList.add("is-err");
      healthStatus.textContent = "Degraded (Using cached feed)";
    }

    if (status.last_run_at) {
      lastChecked.textContent = `Last checked: ${formatRelativeTime(status.last_run_at)}`;
      healthLastRun.textContent = `${status.last_run_at.replace("T", " ").replace("Z", " UTC")} (${formatRelativeTime(status.last_run_at)})`;
    }

    if (Array.isArray(status.sources) && status.sources.length) {
      healthSources.textContent = status.sources
        .map((s) => `${s.name.replace(/\s*\(.*\)/, "")}: ${s.status} (${s.items_found ?? 0})`)
        .join(" · ");
    }
  }

  function renderStats() {
    const total = state.updates.length;
    const official = state.updates.filter((u) => u.verified).length;
    const recent = state.updates.filter(isNewItem).length;

    document.getElementById("stat-total").textContent = String(total);
    document.getElementById("stat-official").textContent = String(official);
    document.getElementById("stat-recent").textContent = String(recent);
    document.getElementById("saved-count").textContent = String(state.savedIds.size);
  }

  function renderTicker() {
    const track = document.getElementById("ticker-track");
    const items = state.updates.slice(0, 6);
    if (!items.length) {
      track.innerHTML = `<span class="ticker-item">No updates available yet.</span>`;
      return;
    }

    const html = items
      .map(
        (u) => `
        <button type="button" class="ticker-item" style="border:0;background:none;padding:0;" data-open-id="${escapeHtml(u.id)}">
          <span class="ticker-cat">${escapeHtml(CATEGORY_META[u.category]?.short || "Update")}</span>
          <span>${escapeHtml(u.title.length > 88 ? `${u.title.slice(0, 88)}…` : u.title)}</span>
        </button>`
      )
      .join("");

    // Duplicate once for seamless infinite CSS scroll
    track.innerHTML = html + html;
  }

  function renderHighlights() {
    const grid = document.getElementById("highlights-grid");
    const picked = [];
    for (const cat of CATEGORIES) {
      const top = state.updates.find((u) => u.category === cat);
      if (top) picked.push(top);
    }

    grid.innerHTML = picked
      .map((item) => {
        const meta = CATEGORY_META[item.category] || { short: "Update" };
        return `
        <button type="button" class="hl-tile hl-tile--${escapeHtml(item.category)}" data-open-id="${escapeHtml(item.id)}">
          <div class="hl-tile__top">
            <span>${escapeHtml(meta.short)}</span>
            <span>${escapeHtml(item.exam)}</span>
          </div>
          <div class="hl-tile__title">${escapeHtml(item.title)}</div>
          <div class="hl-tile__meta">${escapeHtml(formatDisplayDate(item.published_date))}${item.vacancies ? ` · ${escapeHtml(item.vacancies)} Posts` : ""}</div>
        </button>`;
      })
      .join("");
  }

  function renderUpdateRow(item) {
    const saved = state.savedIds.has(item.id);
    const isFresh = isNewItem(item);
    const sourceChip = item.verified
      ? `<span class="meta-chip meta-chip--official">Official · ${escapeHtml(item.link_type || "Link")}</span>`
      : `<span class="meta-chip meta-chip--press">Press · ${escapeHtml(item.source)}</span>`;

    return `
      <li class="update-row">
        <div class="update-row__main">
          <button type="button" class="update-row__title" data-open-id="${escapeHtml(item.id)}">${escapeHtml(item.title)}</button>${isFresh ? '<span class="tag-new">NEW</span>' : ""}
          <div class="update-row__meta">
            <span class="meta-chip">${escapeHtml(item.exam)}</span>
            ${sourceChip}
            ${item.vacancies ? `<span class="meta-chip meta-chip--vacancy">${escapeHtml(item.vacancies)} Posts</span>` : ""}
            <span class="meta-date">${escapeHtml(formatDisplayDate(item.published_date))}</span>
          </div>
        </div>
        <div class="update-row__actions">
          <button type="button" class="icon-btn ${saved ? "is-saved" : ""}" data-bookmark-id="${escapeHtml(item.id)}" aria-label="${saved ? "Remove bookmark" : "Save update"}" title="${saved ? "Saved" : "Save for later"}">
            ${starSvg(saved)}
          </button>
          <a href="${escapeHtml(safeUrl(item.url))}" target="_blank" rel="noopener" class="icon-btn" aria-label="Open link in new tab" title="Open official link">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path>
              <polyline points="15 3 21 3 21 9"></polyline>
              <line x1="10" y1="14" x2="21" y2="3"></line>
            </svg>
          </a>
        </div>
      </li>`;
  }

  function starSvg(filled) {
    return `<svg viewBox="0 0 24 24" width="16" height="16" fill="${filled ? "currentColor" : "none"}" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon>
    </svg>`;
  }

  function renderBoards(filtered) {
    for (const cat of CATEGORIES) {
      const items = filtered.filter((u) => u.category === cat);
      const listEl = document.getElementById(`list-${cat}`);
      const countEl = document.getElementById(`count-${cat}`);
      const moreBtn = document.getElementById(`more-${cat}`);

      countEl.textContent = String(items.length);

      if (!items.length) {
        listEl.innerHTML = `<li class="board__empty">No updates match your current filter in this category.</li>`;
        moreBtn.hidden = true;
        continue;
      }

      const expanded = state.expanded[cat];
      const shown = expanded ? items : items.slice(0, BOARD_INITIAL_LIMIT);
      listEl.innerHTML = shown.map(renderUpdateRow).join("");

      if (items.length > BOARD_INITIAL_LIMIT) {
        moreBtn.hidden = false;
        moreBtn.textContent = expanded
          ? "Show fewer"
          : `Show all ${items.length} updates`;
      } else {
        moreBtn.hidden = true;
      }
    }
  }

  function renderTimeline(filtered) {
    const tbody = document.getElementById("timeline-tbody");
    const empty = document.getElementById("timeline-empty");
    if (!filtered.length) {
      tbody.innerHTML = "";
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    tbody.innerHTML = filtered
      .map((item) => {
        const saved = state.savedIds.has(item.id);
        const catMeta = CATEGORY_META[item.category] || { short: "Notice" };
        return `
        <tr>
          <td class="mono" style="white-space:nowrap;font-size:12px;">${escapeHtml(formatDisplayDate(item.published_date))}</td>
          <td><span class="cat-pill cat-pill--${escapeHtml(item.category)}">${escapeHtml(catMeta.short)}</span></td>
          <td style="white-space:nowrap;font-weight:600;">${escapeHtml(item.exam)}</td>
          <td>
            <button type="button" class="update-row__title" data-open-id="${escapeHtml(item.id)}">${escapeHtml(item.title)}</button>${isNewItem(item) ? '<span class="tag-new">NEW</span>' : ""}
          </td>
          <td>
            ${item.verified ? `<span class="meta-chip meta-chip--official">Official</span>` : `<span class="meta-chip meta-chip--press">${escapeHtml(item.source)}</span>`}
          </td>
          <td class="col-actions" style="white-space:nowrap;">
            <button type="button" class="icon-btn ${saved ? "is-saved" : ""}" style="display:inline-grid;" data-bookmark-id="${escapeHtml(item.id)}" aria-label="${saved ? "Remove bookmark" : "Save update"}">
              ${starSvg(saved)}
            </button>
            <a href="${escapeHtml(safeUrl(item.url))}" target="_blank" rel="noopener" class="icon-btn" style="display:inline-grid;" aria-label="Open link">↗</a>
          </td>
        </tr>`;
      })
      .join("");
  }

  function renderActiveBar(filtered) {
    const bar = document.getElementById("active-bar");
    const text = document.getElementById("active-bar-text");
    const hasFilter =
      state.search.trim() !== "" ||
      state.exam !== "all" ||
      state.officialOnly ||
      state.savedOnly;

    bar.hidden = !hasFilter;
    if (!hasFilter) {
      text.textContent = "";
      return;
    }

    const parts = [];
    if (state.exam !== "all") parts.push(state.exam);
    if (state.officialOnly) parts.push("Official Only");
    if (state.savedOnly) parts.push("Saved");
    if (state.search.trim()) parts.push(`"${state.search.trim()}"`);
    text.textContent = `Showing ${filtered.length} of ${state.updates.length} updates (${parts.join(" · ")})`;
  }

  function render() {
    const filtered = getFilteredUpdates();
    renderStats();
    renderActiveBar(filtered);

    const boardsView = document.getElementById("boards-view");
    const timelineView = document.getElementById("timeline-view");
    const isBoard = state.view === "board";

    boardsView.hidden = !isBoard;
    timelineView.hidden = isBoard;

    if (isBoard) {
      renderBoards(filtered);
    } else {
      renderTimeline(filtered);
    }
  }

  function openModal(itemId) {
    const item = state.updates.find((u) => u.id === itemId);
    if (!item) return;
    state.activeItem = item;

    const modal = document.getElementById("detail-modal");
    const badges = document.getElementById("modal-badges");
    const title = document.getElementById("modal-title");
    const summary = document.getElementById("modal-summary");
    const meta = document.getElementById("modal-meta");
    const openBtn = document.getElementById("modal-open");
    const waBtn = document.getElementById("modal-whatsapp");
    const bmBtn = document.getElementById("modal-bookmark");

    const catMeta = CATEGORY_META[item.category] || { label: "IBPS Update" };
    badges.innerHTML = `
      <span class="cat-pill cat-pill--${escapeHtml(item.category)}">${escapeHtml(catMeta.label)}</span>
      <span class="meta-chip">${escapeHtml(item.exam)}</span>
      ${item.verified ? '<span class="meta-chip meta-chip--official">Official IBPS</span>' : '<span class="meta-chip meta-chip--press">Press Alert</span>'}
    `;

    title.textContent = item.title;
    summary.textContent =
      item.summary ||
      "Click the button below to view the official notification, PDF circular, or candidate portal directly on IBPS.";

    const rows = [
      ["Published Date", formatDisplayDate(item.published_date)],
      ["Exam / Cycle", item.crp_cycle ? `${item.exam} (${item.crp_cycle})` : item.exam],
      ["Source Domain", item.source || "ibps.in"],
      ["Link Type", item.link_type || "Notice"],
    ];
    if (item.vacancies) rows.push(["Indicative Vacancies", `${item.vacancies} Posts`]);
    if (item.first_seen) rows.push(["First Detected", formatRelativeTime(item.first_seen)]);

    meta.innerHTML = rows
      .map(([k, v]) => `<div><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd></div>`)
      .join("");

    const url = safeUrl(item.url);
    openBtn.href = url;
    openBtn.textContent = item.verified ? "Open Official Link ↗" : "Read News Source ↗";

    const shareMsg = `${item.title}\nExam: ${item.exam}\nLink: ${url}`;
    waBtn.href = `https://wa.me/?text=${encodeURIComponent(shareMsg)}`;
    bmBtn.textContent = state.savedIds.has(item.id) ? "Saved ★" : "Save ☆";

    if (typeof modal.showModal === "function") {
      modal.showModal();
    } else {
      modal.setAttribute("open", "");
    }
  }

  function closeModal() {
    const modal = document.getElementById("detail-modal");
    if (typeof modal.close === "function" && modal.open) {
      modal.close();
    } else {
      modal.removeAttribute("open");
    }
  }

  function toggleBookmark(itemId) {
    if (state.savedIds.has(itemId)) {
      state.savedIds.delete(itemId);
      showToast("Removed from saved updates");
    } else {
      state.savedIds.add(itemId);
      showToast("Saved for quick access");
    }
    persistSavedIds();
    render();
    if (state.activeItem && state.activeItem.id === itemId) {
      document.getElementById("modal-bookmark").textContent = state.savedIds.has(itemId) ? "Saved ★" : "Save ☆";
    }
  }

  function bindEvents() {
    const searchInput = document.getElementById("search-input");
    const searchClear = document.getElementById("search-clear");

    searchInput.addEventListener("input", () => {
      state.search = searchInput.value;
      searchClear.hidden = !state.search;
      render();
    });

    searchClear.addEventListener("click", () => {
      state.search = "";
      searchInput.value = "";
      searchClear.hidden = true;
      searchInput.focus();
      render();
    });

    document.getElementById("exam-pills").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-exam]");
      if (!btn) return;
      state.exam = btn.dataset.exam;
      document.querySelectorAll("#exam-pills .pill").forEach((el) => {
        const active = el === btn;
        el.classList.toggle("is-active", active);
        el.setAttribute("aria-selected", String(active));
      });
      render();
    });

    document.getElementById("toggle-official").addEventListener("click", (ev) => {
      state.officialOnly = !state.officialOnly;
      ev.currentTarget.setAttribute("aria-pressed", String(state.officialOnly));
      render();
    });

    document.getElementById("toggle-saved").addEventListener("click", (ev) => {
      state.savedOnly = !state.savedOnly;
      ev.currentTarget.setAttribute("aria-pressed", String(state.savedOnly));
      render();
    });

    document.querySelectorAll(".view-switch__btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.dataset.view;
        document.querySelectorAll(".view-switch__btn").forEach((el) => {
          const active = el === btn;
          el.classList.toggle("is-active", active);
          el.setAttribute("aria-pressed", String(active));
        });
        render();
      });
    });

    document.getElementById("reset-filters").addEventListener("click", () => {
      state.search = "";
      state.exam = "all";
      state.officialOnly = false;
      state.savedOnly = false;
      searchInput.value = "";
      searchClear.hidden = true;
      document.getElementById("toggle-official").setAttribute("aria-pressed", "false");
      document.getElementById("toggle-saved").setAttribute("aria-pressed", "false");
      document.querySelectorAll("#exam-pills .pill").forEach((el) => {
        const active = el.dataset.exam === "all";
        el.classList.toggle("is-active", active);
        el.setAttribute("aria-selected", String(active));
      });
      render();
    });

    // Global delegated clicks for opening modals, bookmarks, expanding boards, and nav jumps
    document.addEventListener("click", (ev) => {
      const openBtn = ev.target.closest("[data-open-id]");
      if (openBtn) {
        openModal(openBtn.dataset.openId);
        return;
      }

      const bmBtn = ev.target.closest("[data-bookmark-id]");
      if (bmBtn) {
        toggleBookmark(bmBtn.dataset.bookmarkId);
        return;
      }

      const expandBtn = ev.target.closest("[data-expand]");
      if (expandBtn) {
        const cat = expandBtn.dataset.expand;
        state.expanded[cat] = !state.expanded[cat];
        render();
        return;
      }

      const jumpLink = ev.target.closest("[data-jump]");
      if (jumpLink && state.view !== "board") {
        state.view = "board";
        document.getElementById("btn-view-board").classList.add("is-active");
        document.getElementById("btn-view-board").setAttribute("aria-pressed", "true");
        document.getElementById("btn-view-timeline").classList.remove("is-active");
        document.getElementById("btn-view-timeline").setAttribute("aria-pressed", "false");
        render();
      }
    });

    // Modal controls
    const modal = document.getElementById("detail-modal");
    document.getElementById("modal-close").addEventListener("click", closeModal);
    modal.addEventListener("click", (ev) => {
      if (ev.target === modal) closeModal();
    });
    document.getElementById("modal-bookmark").addEventListener("click", () => {
      if (state.activeItem) toggleBookmark(state.activeItem.id);
    });
    document.getElementById("modal-copy").addEventListener("click", async () => {
      if (!state.activeItem) return;
      try {
        await navigator.clipboard.writeText(safeUrl(state.activeItem.url));
        showToast("Official link copied!");
      } catch {
        showToast("Could not copy automatically");
      }
    });
  }

  async function init() {
    bindEvents();
    const cacheBust = `?v=${Math.floor(Date.now() / 60000)}`;

    try {
      const [updatesRes, statusRes] = await Promise.all([
        fetch(`data/updates.json${cacheBust}`),
        fetch(`data/status.json${cacheBust}`),
      ]);

      if (updatesRes.ok) {
        const payload = await updatesRes.json();
        state.updates = Array.isArray(payload.updates)
          ? payload.updates.sort((a, b) => {
              const dateDiff = parseDateValue(b.published_date) - parseDateValue(a.published_date);
              if (dateDiff !== 0) return dateDiff;
              return parseDateValue(b.first_seen) - parseDateValue(a.first_seen);
            })
          : [];
      }
      if (statusRes.ok) {
        state.status = await statusRes.json();
      }
    } catch (err) {
      console.error("Failed loading IBPS feed:", err);
      showToast("Unable to load updates.json");
    }

    renderStatus();
    renderTicker();
    renderHighlights();
    render();
  }

  init();
})();
