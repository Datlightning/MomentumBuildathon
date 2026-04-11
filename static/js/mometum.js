/**
 * Mometum — browser client for manager dashboard
 * ==============================================
 * - Fetches JSON from /api/* (mock services today; DB + workers later).
 * - Optional **desktop notifications** for new open alerts (spec §4.5 “route to manager”).
 * - In-app **toasts** as a fallback when notifications are denied.
 *
 * TODO: Replace polling with Server-Sent Events or WebSocket when alert worker exists
 *       (TECHNICAL_SPECIFICATION.md §4.5–6).
 */

(function () {
  "use strict";

  /** Polling interval for open alerts (ms). */
  const POLL_MS = 15_000;

  /** sessionStorage keys */
  const SS_INIT = "mometum_poll_initialized";
  const SS_SEEN = "mometum_seen_alert_ids";

  // ---------------------------------------------------------------------------
  // Small utilities
  // ---------------------------------------------------------------------------

  /**
   * Escape text for safe insertion into innerHTML (basic XSS mitigation).
   * TODO: Prefer textContent + DOM APIs everywhere; keep this for template strings.
   */
  function escapeHtml(s) {
    if (s == null) return "";
    const d = document.createElement("div");
    d.textContent = String(s);
    return d.innerHTML;
  }

  async function fetchJson(url) {
    const r = await fetch(url, { headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(`${url} → ${r.status}`);
    return r.json();
  }

  function formatTime(iso) {
    try {
      const d = new Date(iso);
      return d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return iso;
    }
  }

  /**
   * Map sentiment score [-1, 1] to a label + Tailwind color classes.
   * Google Natural Language returns continuous score + magnitude.
   */
  function sentimentPresentation(score, magnitude) {
    const s = typeof score === "number" ? score : 0;
    const mag = typeof magnitude === "number" ? magnitude : 0;
    let label = "Neutral";
    let tone = "text-zinc-400";
    if (s < -0.25) {
      label = "Negative";
      tone = "text-rose-400";
    } else if (s > 0.25) {
      label = "Positive";
      tone = "text-emerald-400";
    }
    return { label, tone, score: s, magnitude: mag };
  }

  /** Horizontal bar: marker at (score + 1) / 2 * 100%. */
  function sentimentBarHtml(score) {
    const pct = Math.max(0, Math.min(100, ((Number(score) + 1) / 2) * 100));
    return `
      <div class="relative h-2 w-full overflow-hidden rounded-full bg-zinc-800" aria-hidden="true">
        <div class="absolute inset-y-0 left-0 w-1/2 bg-gradient-to-r from-rose-600 via-zinc-600 to-emerald-500 opacity-90" style="width:100%"></div>
        <div class="absolute top-1/2 h-3 w-0.5 -translate-x-1/2 -translate-y-1/2 rounded bg-white shadow" style="left:${pct}%"></div>
      </div>
      <div class="mt-1 flex justify-between text-[10px] text-zinc-600">
        <span>−1</span><span>0</span><span>+1</span>
      </div>`;
  }

  function severityStyles(sev) {
    const s = (sev || "").toLowerCase();
    if (s === "high")
      return "border-rose-500/40 bg-rose-500/10 text-rose-200 ring-1 ring-rose-500/20";
    if (s === "medium")
      return "border-amber-500/40 bg-amber-500/10 text-amber-200 ring-1 ring-amber-500/20";
    return "border-zinc-600 bg-zinc-800/50 text-zinc-300";
  }

  // ---------------------------------------------------------------------------
  // Notifications + toasts (manager alert path)
  // ---------------------------------------------------------------------------

  function showToast(title, body, opts = {}) {
    const c = document.getElementById("toast-container");
    if (!c) return;
    const el = document.createElement("div");
    el.className =
      "pointer-events-auto max-w-sm rounded-lg border border-amber-500/30 bg-zinc-900/95 p-4 shadow-2xl shadow-black/40 backdrop-blur-sm animate-in fade-in slide-in-from-right-4 duration-300";
    el.setAttribute("role", "status");
    el.innerHTML = `
      <p class="font-semibold text-amber-200">${escapeHtml(title)}</p>
      <p class="mt-1 text-sm text-zinc-400">${escapeHtml(body)}</p>
      ${opts.href ? `<a href="${opts.href}" class="mt-2 inline-block text-sm font-medium text-amber-400 hover:text-amber-300">Open dashboard →</a>` : ""}
    `;
    c.appendChild(el);
    setTimeout(() => {
      el.classList.add("opacity-0", "transition-opacity", "duration-500");
      setTimeout(() => el.remove(), 500);
    }, 8000);
  }

  function notifyManager(alert) {
    if (!("Notification" in window)) return;
    if (Notification.permission !== "granted") return;
    const title = `Mometum · ${alert.severity?.toUpperCase() || "ALERT"}`;
    const body = `${alert.summary || ""} — ${alert.zone_id || ""}`;
    try {
      const n = new Notification(title, { body, tag: alert.id, requireInteraction: false });
      n.onclick = () => {
        window.focus();
        window.location.href = "/";
        n.close();
      };
    } catch (_) {
      /* ignore */
    }
  }

  function initNotificationUi() {
    const btn = document.getElementById("btn-enable-notifications");
    const badge = document.getElementById("badge-notify-on");
    if (!btn || !badge) return;

    if (!("Notification" in window)) {
      btn.classList.add("hidden");
      return;
    }

    const sync = () => {
      if (Notification.permission === "default") {
        btn.classList.remove("hidden");
        badge.classList.add("hidden");
      } else if (Notification.permission === "granted") {
        btn.classList.add("hidden");
        badge.classList.remove("hidden");
        badge.classList.add("flex");
      } else {
        btn.textContent = "Notifications blocked";
        btn.classList.remove("hidden");
        badge.classList.add("hidden");
      }
    };
    sync();

    btn.addEventListener("click", async () => {
      const p = await Notification.requestPermission();
      sync();
      if (p === "granted") showToast("Alerts enabled", "You’ll get desktop notifications for new open alerts.");
    });
  }

  // ---------------------------------------------------------------------------
  // Seen-alert tracking (avoid spamming notifications on first page load)
  // ---------------------------------------------------------------------------

  function getSeenIds() {
    try {
      return new Set(JSON.parse(sessionStorage.getItem(SS_SEEN) || "[]"));
    } catch {
      return new Set();
    }
  }

  function saveSeenIds(set) {
    sessionStorage.setItem(SS_SEEN, JSON.stringify([...set]));
  }

  async function pollOpenAlerts() {
    try {
      const data = await fetchJson("/api/alerts/open");
      const alerts = data.alerts || [];
      const countEl = document.getElementById("open-alerts-count");
      if (countEl) countEl.textContent = `${alerts.length} open`;

      const seen = getSeenIds();
      const first = !sessionStorage.getItem(SS_INIT);

      if (first) {
        alerts.forEach((a) => seen.add(a.id));
        saveSeenIds(seen);
        sessionStorage.setItem(SS_INIT, "1");
      } else {
        for (const a of alerts) {
          if (!seen.has(a.id)) {
            notifyManager(a);
            showToast("New alert", a.summary || a.zone_id, { href: "/" });
            seen.add(a.id);
          }
        }
        saveSeenIds(seen);
      }
    } catch (e) {
      console.warn("pollOpenAlerts", e);
    }
  }

  // ---------------------------------------------------------------------------
  // Page renderers (dashboard, zones, alerts, settings)
  // ---------------------------------------------------------------------------

  async function renderDashboard() {
    const mountAlerts = document.getElementById("open-alerts-mount");
    const mountZones = document.getElementById("zones-mount");
    const mountNlp = document.getElementById("nlp-mount");
    if (!mountAlerts || !mountZones || !mountNlp) return;

    try {
      const [openData, zonesData, nlpData] = await Promise.all([
        fetchJson("/api/alerts/open"),
        fetchJson("/api/zones"),
        fetchJson("/api/nlp-results?limit=20"),
      ]);

      const open = openData.alerts || [];
      document.getElementById("open-alerts-count").textContent = `${open.length} open`;

      if (open.length === 0) {
        mountAlerts.innerHTML = `<p class="text-sm text-zinc-500">No open alerts. Fusion engine is quiet.</p>`;
      } else {
        mountAlerts.innerHTML = open
          .map(
            (a) => `
          <article class="rounded-lg border ${severityStyles(a.severity)} p-4">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p class="text-xs font-medium uppercase tracking-wide text-zinc-500">${escapeHtml(a.zone_id)}</p>
                <p class="mt-1 font-medium text-zinc-100">${escapeHtml(a.summary)}</p>
                ${
                  a.suggested_action
                    ? `<p class="mt-2 text-sm text-zinc-400"><span class="text-zinc-500">Suggested:</span> ${escapeHtml(a.suggested_action)}</p>`
                    : ""
                }
              </div>
              <div class="text-right text-xs text-zinc-500">${formatTime(a.created_at)}</div>
            </div>
            <div class="mt-3 flex flex-wrap gap-2">
              ${(a.topics || []).map((t) => `<span class="rounded-md bg-zinc-800/80 px-2 py-0.5 text-xs text-zinc-300">${escapeHtml(t)}</span>`).join("")}
            </div>
            <div class="mt-4 flex gap-2">
              <button type="button" data-ack="${escapeHtml(a.id)}" class="rounded-md bg-zinc-700 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-600">Acknowledge</button>
            </div>
          </article>`
          )
          .join("");
        mountAlerts.querySelectorAll("[data-ack]").forEach((btn) => {
          btn.addEventListener("click", () => acknowledgeAlert(btn.getAttribute("data-ack")));
        });
      }

      const zones = zonesData.zones || [];
      mountZones.innerHTML = zones
        .map((z) => {
          const t = Number(z.tension_score) || 0;
          const barW = Math.min(100, t);
          const st = z.status === "attention" ? "Attention" : "OK";
          const stClass =
            z.status === "attention" ? "text-amber-400" : "text-emerald-400/90";
          return `
        <article class="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4 shadow-lg shadow-black/20">
          <div class="flex items-start justify-between gap-2">
            <div>
              <h3 class="font-semibold text-zinc-100">${escapeHtml(z.label)}</h3>
              <p class="text-xs text-zinc-500">${escapeHtml(z.id)}</p>
            </div>
            <span class="rounded-full border border-zinc-700 px-2 py-0.5 text-xs font-medium ${stClass}">${st}</span>
          </div>
          <div class="mt-4">
            <div class="mb-1 flex justify-between text-xs text-zinc-500">
              <span>Tension</span><span>${t}/100</span>
            </div>
            <div class="h-2 overflow-hidden rounded-full bg-zinc-800">
              <div class="h-full rounded-full bg-gradient-to-r from-emerald-600 via-amber-500 to-rose-600 transition-all" style="width:${barW}%"></div>
            </div>
          </div>
        </article>`;
        })
        .join("");

      const results = nlpData.results || [];
      mountNlp.innerHTML = results
        .map((row) => {
          const sp = sentimentPresentation(row.sentiment_score, row.sentiment_magnitude);
          const topics = (row.topics || [])
            .map((t) => `<span class="rounded-md bg-zinc-800 px-2 py-0.5 text-xs text-amber-200/80">${escapeHtml(t)}</span>`)
            .join(" ");
          const backends = row.backends || {};
          const be = Object.entries(backends)
            .map(([k, v]) => `${k}: ${v}`)
            .join(" · ");
          return `
        <article class="rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-3">
            <span class="text-xs font-medium text-zinc-500">${escapeHtml(row.zone_id)}</span>
            <span class="text-xs text-zinc-600">${formatTime(row.created_at)}</span>
          </div>
          <p class="mt-3 text-sm leading-relaxed text-zinc-300">“${escapeHtml(row.transcript_redacted)}”</p>
          <div class="mt-4 grid gap-4 sm:grid-cols-2">
            <div>
              <p class="text-xs font-medium uppercase tracking-wide text-zinc-500">Sentiment (document)</p>
              <p class="mt-1 text-sm ${sp.tone}">${sp.label} · score ${sp.score.toFixed(2)} · magnitude ${sp.magnitude.toFixed(2)}</p>
              ${sentimentBarHtml(sp.score)}
            </div>
            <div>
              <p class="text-xs font-medium uppercase tracking-wide text-zinc-500">Topics</p>
              <div class="mt-2 flex flex-wrap gap-2">${topics}</div>
              <p class="mt-3 text-[10px] text-zinc-600">Backends: ${escapeHtml(be)}</p>
            </div>
          </div>
        </article>`;
        })
        .join("");
    } catch (e) {
      console.error(e);
      mountAlerts.innerHTML = `<p class="text-sm text-rose-400">Could not load dashboard. Is the Flask server running?</p>`;
    }
  }

  async function renderZonesPage() {
    const tbody = document.getElementById("zones-table-body");
    if (!tbody) return;
    try {
      const [zonesData, nlpData] = await Promise.all([fetchJson("/api/zones"), fetchJson("/api/nlp-results?limit=100")]);
      const zones = zonesData.zones || [];
      const results = nlpData.results || [];
      const latestByZone = {};
      results.forEach((r) => {
        if (!latestByZone[r.zone_id]) latestByZone[r.zone_id] = r;
      });

      tbody.innerHTML = zones
        .map((z) => {
          const row = latestByZone[z.id];
          const sp = row
            ? sentimentPresentation(row.sentiment_score, row.sentiment_magnitude)
            : { label: "—", tone: "text-zinc-500", score: 0, magnitude: 0 };
          const tr = row ? escapeHtml(row.transcript_redacted) : "—";
          const topics = row
            ? (row.topics || []).map((t) => `<span class="mr-1 rounded bg-zinc-800 px-1.5 py-0.5 text-xs">${escapeHtml(t)}</span>`).join("")
            : "—";
          const tension = Number(z.tension_score) || 0;
          return `<tr class="hover:bg-zinc-800/30">
            <td class="px-4 py-3 align-top">
              <div class="font-medium text-zinc-200">${escapeHtml(z.label)}</div>
              <div class="text-xs text-zinc-600">${escapeHtml(z.device_id)}</div>
            </td>
            <td class="px-4 py-3 align-top">
              <div class="text-sm font-medium text-zinc-300">${tension}</div>
            </td>
            <td class="px-4 py-3 align-top text-sm text-zinc-400 max-w-md">${tr}</td>
            <td class="px-4 py-3 align-top text-sm ${sp.tone}">${row ? `${sp.label} (${sp.score.toFixed(2)})` : "—"}</td>
            <td class="px-4 py-3 align-top">${topics}</td>
          </tr>`;
        })
        .join("");
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="5" class="px-4 py-6 text-center text-rose-400">Failed to load.</td></tr>`;
    }
  }

  async function renderAlertsPage() {
    const mount = document.getElementById("alerts-mount");
    const filterEl = document.getElementById("alert-filter");
    if (!mount) return;

    const render = (filter) => {
      const alerts = window.__mometumAlerts || [];
      let rows = alerts;
      if (filter === "open") rows = alerts.filter((a) => !a.acknowledged_at);
      if (filter === "acked") rows = alerts.filter((a) => !!a.acknowledged_at);
      if (rows.length === 0) {
        mount.innerHTML = `<p class="text-sm text-zinc-500">No alerts match this filter.</p>`;
        return;
      }
      mount.innerHTML = rows
        .map((a) => {
          const acked = !!a.acknowledged_at;
          return `
        <article class="rounded-xl border border-zinc-800 bg-zinc-900/40 p-4 ${acked ? "opacity-75" : ""}">
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="rounded-md border px-2 py-0.5 text-xs font-semibold uppercase ${severityStyles(a.severity)}">${escapeHtml(a.severity)}</span>
                ${acked ? `<span class="text-xs text-zinc-500">Acknowledged</span>` : `<span class="text-xs text-amber-400/90">Open</span>`}
              </div>
              <p class="mt-2 font-medium text-zinc-200">${escapeHtml(a.summary)}</p>
              <p class="mt-1 text-xs text-zinc-500">${escapeHtml(a.zone_id)} · ${formatTime(a.created_at)}</p>
              <div class="mt-2 flex flex-wrap gap-2">${(a.topics || []).map((t) => `<span class="rounded bg-zinc-800 px-2 py-0.5 text-xs">${escapeHtml(t)}</span>`).join("")}</div>
            </div>
            ${!acked ? `<button type="button" data-ack="${escapeHtml(a.id)}" class="shrink-0 rounded-lg bg-zinc-700 px-4 py-2 text-sm font-medium text-zinc-200 hover:bg-zinc-600">Acknowledge</button>` : ""}
          </div>
        </article>`;
        })
        .join("");
      mount.querySelectorAll("[data-ack]").forEach((btn) => {
        btn.addEventListener("click", () => acknowledgeAlert(btn.getAttribute("data-ack")));
      });
    };

    try {
      const data = await fetchJson("/api/alerts");
      window.__mometumAlerts = data.alerts || [];
      render(filterEl ? filterEl.value : "all");
      if (filterEl) filterEl.addEventListener("change", () => render(filterEl.value));
    } catch (e) {
      mount.innerHTML = `<p class="text-rose-400">Failed to load alerts.</p>`;
    }
  }

  async function renderSettingsPage() {
    const mount = document.getElementById("settings-mount");
    if (!mount) return;
    try {
      const data = await fetchJson("/api/settings");
      const s = data.settings || {};
      mount.setAttribute("aria-busy", "false");
      mount.innerHTML = `
        <dl class="grid gap-4 sm:grid-cols-2">
          ${Object.entries(s)
            .map(
              ([k, v]) => `
            <div class="rounded-lg border border-zinc-800 bg-zinc-950/50 p-3">
              <dt class="text-xs font-medium uppercase tracking-wide text-zinc-500">${escapeHtml(k)}</dt>
              <dd class="mt-1 font-mono text-sm text-amber-200/90">${escapeHtml(String(v))}</dd>
            </div>`
            )
            .join("")}
        </dl>`;
    } catch (e) {
      mount.innerHTML = `<p class="text-rose-400">Could not load settings.</p>`;
    }
  }

  async function acknowledgeAlert(id) {
    if (!id) return;
    try {
      const r = await fetch(`/api/alerts/${encodeURIComponent(id)}/ack`, { method: "POST" });
      if (!r.ok) throw new Error(String(r.status));
      showToast("Acknowledged", id);
      const page = document.body.getAttribute("data-page");
      if (page === "dashboard") await renderDashboard();
      if (page === "alerts") await renderAlertsPage();
      await pollOpenAlerts();
    } catch (e) {
      showToast("Ack failed", String(e));
    }
  }

  // ---------------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------------

  document.addEventListener("DOMContentLoaded", () => {
    initNotificationUi();
    const page = document.body.getAttribute("data-page") || "";

    if (page === "dashboard") {
      renderDashboard();
      pollOpenAlerts();
      setInterval(pollOpenAlerts, POLL_MS);
    } else if (page === "zones") {
      renderZonesPage();
    } else if (page === "alerts") {
      renderAlertsPage();
    } else if (page === "settings") {
      renderSettingsPage();
    }

    /* Light polling on all pages so manager gets notifications even when not on dashboard */
    if (page !== "dashboard") {
      pollOpenAlerts();
      setInterval(pollOpenAlerts, POLL_MS);
    }
  });

  /** Called after browser mic ingest so the new NLP row appears (or user is sent to dashboard). */
  window.Mometum = {
    refreshDashboard: async function () {
      const page = document.body.getAttribute("data-page") || "";
      if (page === "dashboard") {
        await renderDashboard();
        await pollOpenAlerts();
      } else {
        window.location.assign("/");
      }
    },
  };
})();
