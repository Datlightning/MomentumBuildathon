/**
 * Browser “ESP32”: capture mic → multipart POST /api/ingest/audio (+ optional telemetry),
 * same wire format as scripts/mock_esp32_client.py. Refresh the ops dashboard when done.
 */
(function () {
  "use strict";

  var DEFAULT_ZONE = "checkout-B-lane-4";
  var DEVICE_ID = "browser-esp32-001";

  function $(id) {
    return document.getElementById(id);
  }

  function setStatus(el, msg, isError) {
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle("text-rose-400", !!isError);
    el.classList.toggle("text-zinc-400", !isError);
  }

  function setLevel(levelFill, levelLabel, levelMeter, t) {
    if (!levelFill) return;
    var pct = Math.min(100, Math.round(t * 100));
    levelFill.style.width = pct + "%";
    if (levelLabel) levelLabel.textContent = pct + "%";
    if (levelMeter) levelMeter.setAttribute("aria-valuenow", String(pct));
  }

  function populateZones(selectEl) {
    if (!selectEl) return Promise.resolve();
    return fetch("/api/zones", { headers: { Accept: "application/json" } })
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        var zones = data.zones || [];
        selectEl.innerHTML = zones
          .map(function (z) {
            return (
              '<option value="' +
              encodeURIComponent(z.id) +
              '">' +
              (z.label || z.id) +
              "</option>"
            );
          })
          .join("");
        if (!zones.length) {
          selectEl.innerHTML =
            '<option value="' + DEFAULT_ZONE + '">Checkout B · Lane 4</option>';
        }
      })
      .catch(function () {
        selectEl.innerHTML =
          '<option value="' + DEFAULT_ZONE + '">Checkout B · Lane 4</option>';
      });
  }

  function zoneIdFromSelect(zoneSel) {
    if (!zoneSel || !zoneSel.value) return DEFAULT_ZONE;
    return String(zoneSel.value).trim() || DEFAULT_ZONE;
  }

  function postIngest(blob, zoneId) {
    var fd = new FormData();
    fd.append("audio", blob, "browser-mic.wav");
    fd.append("zone_id", zoneId);
    fd.append("store_id", "store-001");
    fd.append("device_id", DEVICE_ID);
    return fetch("/api/ingest/audio", { method: "POST", body: fd }).then(function (r) {
      return r.json().then(function (j) {
        return { ok: r.ok, status: r.status, body: j };
      });
    });
  }

  function postTelemetry(zoneId) {
    return fetch("/api/ingest/telemetry", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        device_id: DEVICE_ID,
        store_id: "store-001",
        zone_id: zoneId,
        telemetry: { browser_client: true },
      }),
    }).catch(function () {});
  }

  document.addEventListener("DOMContentLoaded", function () {
    var btnStart = $("be-start");
    var btnStop = $("be-stop");
    var status = $("be-status");
    var zoneSel = $("be-zone");
    var lastOut = $("be-last");
    var levelFill = $("be-level-fill");
    var levelLabel = $("be-level-label");
    var levelMeter = $("be-level-meter");
    if (!btnStart || !btnStop || !status) return;

    var rec = null;
    var recording = false;

    btnStart.disabled = true;
    setStatus(status, "Loading zones…");
    populateZones(zoneSel).finally(function () {
      btnStart.disabled = false;
      setStatus(status, "Idle — allow microphone when prompted.");
    });

    btnStart.addEventListener("click", function () {
      if (recording) return;
      if (!window.MicRecorder) {
        setStatus(status, "Mic recorder script failed to load.", true);
        return;
      }
      rec = new window.MicRecorder();
      rec.start().then(
        function () {
          recording = true;
          btnStart.disabled = true;
          btnStop.disabled = false;
          setStatus(status, "Recording… speak, then click Stop to send (ESP32-style POST).");
          if (lastOut) lastOut.textContent = "";
          rec.startLevelMonitor(function (level) {
            setLevel(levelFill, levelLabel, levelMeter, level);
          });
        },
        function (err) {
          setStatus(
            status,
            "Microphone denied or unavailable: " + (err && err.message ? err.message : String(err)),
            true
          );
        }
      );
    });

    btnStop.addEventListener("click", function () {
      if (!recording || !rec) return;
      recording = false;
      btnStart.disabled = false;
      btnStop.disabled = true;
      rec.stopLevelMonitor();
      setLevel(levelFill, levelLabel, levelMeter, 0);
      setStatus(status, "Uploading clip (multipart)…");

      var blob = rec.getWavBlob();
      var zid = zoneIdFromSelect(zoneSel);
      rec.stop();
      rec = null;

      postIngest(blob, zid)
        .then(function (res) {
          if (!res.ok) {
            var msg =
              (res.body && res.body.message) ||
              (res.body && res.body.error) ||
              JSON.stringify(res.body);
            setStatus(status, "Error " + res.status + ": " + msg, true);
            return;
          }
          postTelemetry(zid);
          var tr =
            res.body.transcript ||
            (res.body.nlp && res.body.nlp.transcript_redacted) ||
            "";
          setStatus(status, "Ingest OK — refreshing dashboard.");
          if (lastOut) lastOut.textContent = tr || "(empty)";
          if (window.Mometum && typeof window.Mometum.refreshDashboard === "function") {
            return window.Mometum.refreshDashboard();
          }
        })
        .catch(function (e) {
          setStatus(status, "Request failed: " + e, true);
        });
    });

    btnStop.disabled = true;
  });
})();
