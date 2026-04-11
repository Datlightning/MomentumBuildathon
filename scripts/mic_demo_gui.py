#!/usr/bin/env python3
"""
Tkinter demo: speak into the mic, POST audio to the Flask app (same as Browser ESP32 / mic_esp32_client).

Prerequisites: ``python run.py`` in another terminal; optional deps match ``record_from_mic.py``.

Run from project root::

  python scripts/mic_demo_gui.py
"""

from __future__ import annotations

import io
import json
import sys
import threading
import webbrowser
from pathlib import Path


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def main() -> int:
    root_dir = _root_dir()
    sys.path.insert(0, str(root_dir))

    try:
        import tkinter as tk
        from tkinter import messagebox, scrolledtext, ttk
    except ImportError:
        print("Tkinter not available.", file=sys.stderr)
        return 1

    try:
        import numpy as np
        import requests
        import soundfile as sf
    except ImportError as e:
        print(f"Missing dependency: {e}\n pip install numpy requests soundfile", file=sys.stderr)
        return 1

    from app.services.audio_pipeline import (
        microphone_available,
        mono_audio_levels,
        record_microphone_seconds,
    )

    if not microphone_available():
        print("Install sounddevice: pip install sounddevice", file=sys.stderr)
        return 1

    win = tk.Tk()
    win.title("Mometum · Mic → dashboard")
    win.minsize(520, 420)

    frm = ttk.Frame(win, padding=10)
    frm.pack(fill=tk.BOTH, expand=True)

    row = 0
    ttk.Label(frm, text="Flask base URL").grid(row=row, column=0, sticky=tk.W, pady=2)
    base_var = tk.StringVar(value="http://127.0.0.1:5000")
    ttk.Entry(frm, textvariable=base_var, width=48).grid(row=row, column=1, columnspan=2, sticky=tk.EW, pady=2)
    row += 1

    ttk.Label(frm, text="Zone ID").grid(row=row, column=0, sticky=tk.W, pady=2)
    zone_var = tk.StringVar(value="checkout-B-lane-4")
    ttk.Entry(frm, textvariable=zone_var, width=48).grid(row=row, column=1, columnspan=2, sticky=tk.EW, pady=2)
    row += 1

    ttk.Label(frm, text="Seconds").grid(row=row, column=0, sticky=tk.W, pady=2)
    sec_var = tk.StringVar(value="5")
    ttk.Entry(frm, textvariable=sec_var, width=10).grid(row=row, column=1, sticky=tk.W, pady=2)
    row += 1

    btn_frame = ttk.Frame(frm)
    btn_frame.grid(row=row, column=0, columnspan=3, pady=8)
    record_btn = ttk.Button(btn_frame, text="Record & send to server")
    open_btn = ttk.Button(btn_frame, text="Open dashboard")
    record_btn.pack(side=tk.LEFT, padx=(0, 8))
    open_btn.pack(side=tk.LEFT)
    row += 1

    log = scrolledtext.ScrolledText(frm, height=16, wrap=tk.WORD, font=("Consolas", 10))
    log.grid(row=row, column=0, columnspan=3, sticky=tk.NSEW, pady=4)
    frm.rowconfigure(row, weight=1)
    frm.columnconfigure(1, weight=1)

    status = tk.StringVar(value="Ready — start Flask with: python run.py")
    ttk.Label(frm, textvariable=status).grid(row=row + 1, column=0, columnspan=3, sticky=tk.W)

    def append_log(text: str) -> None:
        log.insert(tk.END, text + "\n")
        log.see(tk.END)

    def set_busy(busy: bool) -> None:
        record_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def do_open() -> None:
        base = base_var.get().strip().rstrip("/") or "http://127.0.0.1:5000"
        webbrowser.open(base + "/")

    def run_job() -> None:
        try:
            seconds = float(sec_var.get().strip())
        except ValueError:
            win.after(0, lambda: messagebox.showerror("Invalid input", "Seconds must be a number."))
            return

        base = base_var.get().strip().rstrip("/") or "http://127.0.0.1:5000"
        zone_id = zone_var.get().strip() or "checkout-B-lane-4"
        url = f"{base}/api/ingest/audio"

        win.after(0, lambda: status.set("Recording… speak now."))
        win.after(0, set_busy, True)

        try:
            audio, sr = record_microphone_seconds(seconds, sample_rate=None, channels=1, device=None)
            lev = mono_audio_levels(audio)
            buf = io.BytesIO()
            sf.write(buf, np.asarray(audio, dtype=np.float32), sr, format="WAV", subtype="FLOAT")
            wav_bytes = buf.getvalue()

            def log_levels() -> None:
                append_log(
                    f"Captured {len(audio) / sr:.2f}s @ {sr} Hz | "
                    f"RMS {lev['rms_dbfs']:.1f} dBFS, peak {lev['peak']:.4f}"
                )

            win.after(0, log_levels)

            win.after(0, lambda: status.set(f"Uploading {len(wav_bytes)} bytes…"))
            r = requests.post(
                url,
                files={"audio": ("mic.wav", wav_bytes, "audio/wav")},
                data={
                    "zone_id": zone_id,
                    "store_id": "store-001",
                    "device_id": "tkinter-mic-demo",
                },
                timeout=600,
            )

            def show_result() -> None:
                append_log(f"POST {url} → {r.status_code}")
                try:
                    body = r.json()
                    append_log(json.dumps(body, indent=2))
                    if r.ok and body.get("ok"):
                        status.set("Success — refresh the dashboard or open it with the button above.")
                    else:
                        status.set("Request finished — see log for errors.")
                except Exception:
                    append_log(r.text[:4000])

            win.after(0, show_result)
        except Exception as e:
            win.after(0, lambda: append_log(f"Error: {e}"))
            win.after(0, lambda: status.set("Failed — see log."))
            win.after(0, lambda: messagebox.showerror("Mic / network", str(e)))
        finally:
            win.after(0, lambda: set_busy(False))

    def on_record() -> None:
        threading.Thread(target=run_job, daemon=True).start()

    record_btn.configure(command=on_record)
    open_btn.configure(command=do_open)

    win.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
