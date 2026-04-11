/**
 * Momentum MVP — Dashboard frontend
 * Handles: device monitor, store map, alerts, events, analytics, demo controls
 */
(function () {
  "use strict";

  const POLL_MS = 3000;
  let zones = [];
  let chartWorker = null;
  let chartZone = null;

  // ---------------------------------------------------------------------------
  // Utilities
  // ---------------------------------------------------------------------------
  function esc(s) {
    if (s == null) return "";
    const d = document.createElement("div");
    d.textContent = String(s);
    return d.innerHTML;
  }

  async function api(url, opts) {
    const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    return r.json();
  }

  function fmtTime(iso) {
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch { return iso; }
  }

  function fmtCoord(v) { return Number(v).toFixed(4); }

  function showToast(title, body, type) {
    const c = document.getElementById("toast-container");
    if (!c) return;
    const el = document.createElement("div");
    const border = type === "error" ? "border-rose-500/50" : type === "warning" ? "border-amber-500/50" : "border-emerald-500/50";
    el.className = `toast ${border}`;
    el.innerHTML = `<p class="font-semibold text-sm">${esc(title)}</p><p class="text-xs text-gray-400 mt-1">${esc(body)}</p>`;
    c.appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity 0.5s"; setTimeout(() => el.remove(), 500); }, 5000);
  }

  // ---------------------------------------------------------------------------
  // Clock
  // ---------------------------------------------------------------------------
  function updateClock() {
    const el = document.getElementById("live-clock");
    if (el) el.textContent = new Date().toLocaleTimeString();
  }

  // ---------------------------------------------------------------------------
  // Map layout — convert zone bounds to pixel positions
  // ---------------------------------------------------------------------------
  const MAP_BOUNDS = { minLat: 29.7499, maxLat: 29.7513, minLng: -95.3601, maxLng: -95.3587 };

  function latLngToPixel(lat, lng, w, h) {
    const x = ((lng - MAP_BOUNDS.minLng) / (MAP_BOUNDS.maxLng - MAP_BOUNDS.minLng)) * w;
    const y = ((MAP_BOUNDS.maxLat - lat) / (MAP_BOUNDS.maxLat - MAP_BOUNDS.minLat)) * h;
    return { x, y };
  }

  function renderMap(devicesData) {
    const map = document.getElementById("store-map");
    if (!map) return;
    const W = map.offsetWidth;
    const H = map.offsetHeight;

    // Only re-render zones if empty
    if (!map.querySelector(".map-zone")) {
      zones.forEach((z) => {
        const tl = latLngToPixel(z.bounds.max_lat, z.bounds.min_lng, W, H);
        const br = latLngToPixel(z.bounds.min_lat, z.bounds.max_lng, W, H);
        const el = document.createElement("div");
        el.className = `map-zone ${z.type}`;
        el.style.left = tl.x + "px";
        el.style.top = tl.y + "px";
        el.style.width = (br.x - tl.x) + "px";
        el.style.height = (br.y - tl.y) + "px";
        el.innerHTML = `<span class="text-center leading-tight px-1">${esc(z.name)}</span>`;
        el.title = `${z.name} (${z.type})`;
        map.appendChild(el);
      });
    }

    // Remove old dots
    map.querySelectorAll(".worker-dot").forEach((d) => d.remove());

    // Place worker dots
    (devicesData || []).forEach((dev) => {
      const pos = latLngToPixel(dev.lat, dev.lng, W, H);
      const dot = document.createElement("div");
      const color = !dev.recording_enabled ? "bg-gray-500" : dev.escalation_status === "escalated" ? "bg-rose-500" : "bg-amber-400";
      dot.className = `worker-dot ${color}`;
      dot.style.left = (pos.x - 8) + "px";
      dot.style.top = (pos.y - 8) + "px";
      dot.title = `${dev.worker_name} — ${dev.zone_name}`;
      dot.innerHTML = `<span class="dot-label">${esc(dev.worker_name.split(" ")[0])}</span>`;
      map.appendChild(dot);
    });
  }

  // ---------------------------------------------------------------------------
  // Device cards
  // ---------------------------------------------------------------------------
  function renderDevices(devices) {
    const grid = document.getElementById("devices-grid");
    if (!grid) return;

    grid.innerHTML = devices.map((d) => {
      const isPrivacy = !d.recording_enabled;
      const isEsc = d.escalation_status === "escalated";
      const cls = isEsc ? "escalated" : isPrivacy ? "privacy-mode" : "";
      const recBadge = isPrivacy
        ? `<span class="badge badge-gray">PRIVACY MODE</span>`
        : `<span class="badge badge-green">RECORDING</span>`;
      const escBadge = isEsc ? `<span class="badge badge-red">ESCALATION</span>` : "";
      return `
        <div class="device-card ${cls}">
          <div class="flex items-start justify-between">
            <div>
              <div class="font-semibold text-sm">${esc(d.worker_name)}</div>
              <div class="text-xs text-gray-500">${esc(d.device_id)} / ${esc(d.worker_id)}</div>
            </div>
            <div class="flex flex-col gap-1 items-end">${recBadge}${escBadge}</div>
          </div>
          <div class="text-xs text-gray-400 space-y-0.5">
            <div><span class="text-gray-500">Zone:</span> ${esc(d.zone_name)} <span class="text-gray-600">(${esc(d.zone_type)})</span></div>
            <div><span class="text-gray-500">GPS:</span> ${fmtCoord(d.lat)}, ${fmtCoord(d.lng)}</div>
          </div>
        </div>`;
    }).join("");
  }

  // ---------------------------------------------------------------------------
  // Alerts
  // ---------------------------------------------------------------------------
  function renderAlerts(alerts) {
    const panel = document.getElementById("alerts-panel");
    const badge = document.getElementById("alert-count-badge");
    if (!panel) return;
    if (badge) badge.textContent = alerts.length;

    if (alerts.length === 0) {
      panel.innerHTML = `<p class="text-sm text-gray-500">No active alerts</p>`;
      return;
    }
    panel.innerHTML = alerts.map((a) => {
      const cls = a.status === "new" ? "severity-new" : "severity-acknowledged";
      const statusBadge = a.status === "new"
        ? `<span class="badge badge-red">NEW</span>`
        : `<span class="badge badge-amber">ACK'D</span>`;
      return `
        <div class="alert-card ${cls}">
          <div class="flex items-start justify-between gap-2">
            <div class="flex-1 min-w-0">
              <div class="flex items-center gap-2">${statusBadge}<span class="text-xs text-gray-500">${fmtTime(a.timestamp)}</span></div>
              <div class="font-medium text-sm mt-1">${esc(a.worker_name)}</div>
              <div class="text-xs text-gray-400 mt-0.5">${esc(a.zone_name)} &middot; Score: ${Number(a.escalation_score).toFixed(2)}</div>
              <div class="text-xs text-gray-300 mt-1">${esc(a.summary)}</div>
              <div class="text-[10px] text-gray-600 mt-1">GPS: ${fmtCoord(a.latitude)}, ${fmtCoord(a.longitude)}</div>
            </div>
          </div>
          <div class="flex gap-2 mt-2">
            ${a.status === "new" ? `<button onclick="ackAlert('${esc(a.alert_id)}')" class="btn-sm bg-amber-600/80 hover:bg-amber-500 text-white">Acknowledge</button>` : ""}
            <button onclick="resolveAlert('${esc(a.alert_id)}')" class="btn-sm bg-gray-700 hover:bg-gray-600 text-gray-200">Resolve</button>
          </div>
        </div>`;
    }).join("");
  }

  // ---------------------------------------------------------------------------
  // Events table
  // ---------------------------------------------------------------------------
  function renderEvents(events) {
    const tbody = document.getElementById("events-tbody");
    if (!tbody) return;
    if (events.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="px-3 py-4 text-gray-500 text-center">No events yet</td></tr>`;
      return;
    }
    tbody.innerHTML = events.slice(0, 50).map((e) => `
      <tr class="hover:bg-gray-800/30">
        <td class="px-3 py-2 text-xs text-gray-400">${fmtTime(e.timestamp)}</td>
        <td class="px-3 py-2 text-xs">${esc(e.worker_name)}</td>
        <td class="px-3 py-2 text-xs text-gray-400">${esc(e.zone_name)}</td>
        <td class="px-3 py-2 text-xs font-mono ${Number(e.escalation_score) > 0.75 ? "text-rose-400" : "text-amber-400"}">${Number(e.escalation_score).toFixed(2)}</td>
      </tr>`).join("");
  }

  // ---------------------------------------------------------------------------
  // Analytics charts
  // ---------------------------------------------------------------------------
  function renderCharts(analytics) {
    const workerCtx = document.getElementById("chart-by-worker");
    const zoneCtx = document.getElementById("chart-by-zone");
    if (!workerCtx || !zoneCtx) return;

    const bw = analytics.by_worker || [];
    const bz = analytics.by_zone || [];

    if (chartWorker) chartWorker.destroy();
    if (chartZone) chartZone.destroy();

    const chartOpts = {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#6b7280", font: { size: 10 } }, grid: { color: "#1f2937" } },
        y: { beginAtZero: true, ticks: { color: "#6b7280", stepSize: 1 }, grid: { color: "#1f2937" } },
      },
    };

    chartWorker = new Chart(workerCtx, {
      type: "bar",
      data: {
        labels: bw.map((r) => r.worker_name),
        datasets: [{ data: bw.map((r) => r.count), backgroundColor: "#f59e0b88", borderColor: "#f59e0b", borderWidth: 1 }],
      },
      options: chartOpts,
    });

    chartZone = new Chart(zoneCtx, {
      type: "bar",
      data: {
        labels: bz.map((r) => r.zone_name),
        datasets: [{ data: bz.map((r) => r.count), backgroundColor: "#3b82f688", borderColor: "#3b82f6", borderWidth: 1 }],
      },
      options: chartOpts,
    });
  }

  // ---------------------------------------------------------------------------
  // Stats bar
  // ---------------------------------------------------------------------------
  function renderStats(devices, analytics) {
    const el = (id) => document.getElementById(id);
    const recording = devices.filter((d) => d.recording_enabled).length;
    const privacy = devices.filter((d) => !d.recording_enabled).length;
    if (el("stat-devices")) el("stat-devices").textContent = devices.length;
    if (el("stat-recording")) el("stat-recording").textContent = recording;
    if (el("stat-privacy")) el("stat-privacy").textContent = privacy;
    if (el("stat-alerts")) el("stat-alerts").textContent = analytics.active_alerts;
    if (el("stat-total")) el("stat-total").textContent = analytics.total_escalations;
    if (el("stat-blocks")) el("stat-blocks").textContent = analytics.privacy_blocks;
  }

  // ---------------------------------------------------------------------------
  // Populate control dropdowns
  // ---------------------------------------------------------------------------
  function populateControls(devices) {
    const devSel = document.getElementById("ctrl-device");
    const zoneSel = document.getElementById("ctrl-zone");
    if (!devSel || !zoneSel) return;
    if (devSel.options.length > 0) return; // already populated

    devices.forEach((d) => {
      const o = document.createElement("option");
      o.value = d.device_id;
      o.textContent = `${d.worker_name} (${d.device_id})`;
      devSel.appendChild(o);
    });
    zones.forEach((z) => {
      const o = document.createElement("option");
      o.value = z.id;
      o.textContent = `${z.name} (${z.type})`;
      zoneSel.appendChild(o);
    });
  }

  // ---------------------------------------------------------------------------
  // Demo control actions (global scope)
  // ---------------------------------------------------------------------------
  window.moveWorker = async function () {
    const deviceId = document.getElementById("ctrl-device").value;
    const zoneId = document.getElementById("ctrl-zone").value;
    const fb = document.getElementById("ctrl-feedback");
    try {
      const res = await api("/api/device/move-to-zone", {
        method: "POST",
        body: JSON.stringify({ device_id: deviceId, zone_id: zoneId }),
      });
      const dev = res.device;
      fb.className = "rounded-lg p-3 text-sm " + (dev.recording_enabled ? "bg-emerald-500/10 text-emerald-300 border border-emerald-500/30" : "bg-gray-800 text-gray-400 border border-gray-700");
      fb.textContent = `${dev.worker_name} moved to ${dev.zone_name} — Recording: ${dev.recording_enabled ? "ON" : "OFF (Privacy Mode)"}`;
      fb.classList.remove("hidden");
      showToast("Worker Moved", `${dev.worker_name} → ${dev.zone_name}`, dev.recording_enabled ? "success" : "warning");
      await refresh();
    } catch (e) {
      fb.className = "rounded-lg p-3 text-sm bg-rose-500/10 text-rose-400 border border-rose-500/30";
      fb.textContent = "Error: " + e.message;
      fb.classList.remove("hidden");
    }
  };

  window.triggerEscalation = async function () {
    const deviceId = document.getElementById("ctrl-device").value;
    const summary = document.getElementById("ctrl-summary").value || undefined;
    const fb = document.getElementById("ctrl-feedback");
    try {
      const res = await api("/api/escalation/trigger", {
        method: "POST",
        body: JSON.stringify({ device_id: deviceId, summary }),
      });
      if (res.blocked) {
        fb.className = "rounded-lg p-3 text-sm bg-gray-800 text-gray-400 border border-gray-700";
        fb.textContent = `BLOCKED: ${res.message}`;
        fb.classList.remove("hidden");
        showToast("Privacy Block", res.message, "warning");
      } else {
        fb.className = "rounded-lg p-3 text-sm bg-rose-500/10 text-rose-300 border border-rose-500/30";
        fb.textContent = `Escalation triggered! Event: ${res.event.event_id} — Score: ${res.event.escalation_score}`;
        fb.classList.remove("hidden");
        showToast("Escalation Alert", `${res.event.worker_name} in ${res.event.zone_name}`, "error");
      }
      await refresh();
    } catch (e) {
      fb.className = "rounded-lg p-3 text-sm bg-rose-500/10 text-rose-400 border border-rose-500/30";
      fb.textContent = "Error: " + e.message;
      fb.classList.remove("hidden");
    }
  };

  window.ackAlert = async function (alertId) {
    await api(`/api/alerts/${alertId}/acknowledge`, { method: "POST" });
    showToast("Alert Acknowledged", alertId, "success");
    await refresh();
  };

  window.resolveAlert = async function (alertId) {
    await api(`/api/alerts/${alertId}/resolve`, { method: "POST" });
    showToast("Alert Resolved", alertId, "success");
    await refresh();
  };

  window.exportCSV = async function () {
    const data = await api("/api/events");
    const events = data.events || [];
    if (events.length === 0) { showToast("No Data", "No events to export", "warning"); return; }
    const headers = ["event_id", "timestamp", "device_id", "worker_id", "worker_name", "zone_id", "zone_name", "latitude", "longitude", "escalation_score", "summary"];
    const csv = [headers.join(",")].concat(
      events.map((e) => headers.map((h) => `"${String(e[h] || "").replace(/"/g, '""')}"`).join(","))
    ).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "momentum_events.csv";
    a.click();
  };

  // ---------------------------------------------------------------------------
  // Main refresh loop
  // ---------------------------------------------------------------------------
  async function refresh() {
    try {
      const [devData, alertData, eventData, analyticsData] = await Promise.all([
        api("/api/devices"),
        api("/api/alerts"),
        api("/api/events?limit=50"),
        api("/api/analytics/summary"),
      ]);
      const devices = devData.devices || [];
      const alerts = alertData.alerts || [];
      const events = eventData.events || [];

      renderDevices(devices);
      renderMap(devices);
      renderAlerts(alerts);
      renderEvents(events);
      renderCharts(analyticsData);
      renderStats(devices, analyticsData);
      populateControls(devices);
    } catch (e) {
      console.error("refresh failed:", e);
    }
  }

  // ---------------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", async () => {
    updateClock();
    setInterval(updateClock, 1000);

    // Load zones first
    try {
      const zData = await api("/api/zones");
      zones = zData.zones || [];
    } catch (e) {
      console.error("Failed to load zones:", e);
    }

    await refresh();
    setInterval(refresh, POLL_MS);
  });
})();
