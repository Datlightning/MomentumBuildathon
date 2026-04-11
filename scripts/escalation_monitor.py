#!/usr/bin/env python3
"""Webcam + ESP32 recording trigger for customer interaction."""

from __future__ import annotations

import argparse
import asyncio
import json
import queue
import sys
import threading
import time
from dataclasses import dataclass, field

try:
    import cv2
except ImportError as exc:
    raise SystemExit("Install opencv-python: pip install opencv-python") from exc

try:
    import numpy as np
except ImportError as exc:
    raise SystemExit("Install numpy: pip install numpy") from exc

try:
    import websockets
except ImportError as exc:
    raise SystemExit("Install websockets: pip install websockets") from exc


command_queue: queue.Queue[str] = queue.Queue()


@dataclass
class Esp32State:
    connected: bool = False
    sound_level: int = 0
    triggered: bool = False
    recording: bool = False
    last_message: str = ""
    updated_at: float = field(default_factory=time.time)


class SharedState:
    def __init__(self) -> None:
        self._state = Esp32State()
        self._ws: websockets.WebSocketServerProtocol | None = None
        self._lock = threading.Lock()

    def update(self, message: str, payload: dict[str, object]) -> None:
        with self._lock:
            self._state.connected = True
            self._state.last_message = message
            self._state.sound_level = int(payload.get("sound_level", 0))
            self._state.triggered = bool(payload.get("triggered", False))
            self._state.recording = bool(payload.get("recording", False))
            self._state.updated_at = time.time()

    def disconnect(self) -> None:
        with self._lock:
            self._state.connected = False
            self._state.recording = False
            self._ws = None

    def read(self) -> Esp32State:
        with self._lock:
            return Esp32State(**self._state.__dict__)

    def set_ws(self, ws: websockets.WebSocketServerProtocol) -> None:
        with self._lock:
            self._ws = ws

    def clear_ws(self) -> None:
        with self._lock:
            self._ws = None

    def get_ws(self) -> websockets.WebSocketServerProtocol | None:
        with self._lock:
            return self._ws


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Webcam-triggered ESP32 recording monitor.")
    parser.add_argument("--camera", type=int, default=0, help="Webcam index")
    parser.add_argument("--ws-port", type=int, default=8000, help="WebSocket server port")
    parser.add_argument("--face-frames", type=int, default=5, help="Frames required to confirm interaction")
    parser.add_argument("--idle-frames", type=int, default=10, help="Frames to stop interaction")
    parser.add_argument("--frame-width", type=int, default=640, help="Webcam frame width")
    parser.add_argument("--frame-height", type=int, default=480, help="Webcam frame height")
    parser.add_argument("--sound-threshold", type=float, default=0.60, help="Normalized ESP32 sound threshold")
    return parser.parse_args()


def draw_status(frame: np.ndarray, status: str, recording_requested: bool, esp_state: Esp32State, alert: bool) -> None:
    overlay = frame.copy()
    alpha = 0.7
    cv2.rectangle(overlay, (10, 10), (frame.shape[1] - 10, 170), (16, 24, 32), -1)
    cv2.addWeighted(overlay, alpha, frame, 1 - alpha, 0, frame)

    cv2.putText(frame, status, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0) if not alert else (0, 128, 255), 2, cv2.LINE_AA)
    cv2.putText(frame, f"Recording request: {'ON' if recording_requested else 'OFF'}", (20, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 2, cv2.LINE_AA)
    cv2.putText(frame, f"ESP32 recording: {'YES' if esp_state.recording else 'NO'}", (20, 102), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 2, cv2.LINE_AA)
    cv2.putText(frame, f"ESP32 connected: {'YES' if esp_state.connected else 'NO'}", (20, 132), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 2, cv2.LINE_AA)
    cv2.putText(frame, f"Sound level: {esp_state.sound_level}", (20, 162), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 2, cv2.LINE_AA)
    cv2.putText(frame, f"Trigger: {esp_state.triggered}", (20, 188), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 2, cv2.LINE_AA)

    if alert:
        cv2.putText(frame, "POSSIBLE ESCALATION", (20, frame.shape[0] - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2, cv2.LINE_AA)


def send_record_command(start: bool) -> None:
    command = "START_RECORDING" if start else "STOP_RECORDING"
    if command_queue.empty() or command_queue.queue[-1] != command:
        command_queue.put(command)
        print(f"Queued command: {command}")


async def command_dispatcher(shared: SharedState) -> None:
    while True:
        ws = shared.get_ws()
        if ws is not None:
            try:
                command = command_queue.get_nowait()
            except queue.Empty:
                pass
            else:
                try:
                    await ws.send(command)
                    print(f"Sent command to ESP32: {command}")
                except Exception as exc:
                    print(f"Failed to send command: {exc}")
        await asyncio.sleep(0.05)


async def esp32_handler(websocket: websockets.WebSocketServerProtocol, path: str, shared: SharedState) -> None:
    if path != "/ws/audio":
        await websocket.close(code=1008, reason="Unsupported path")
        return

    peer = websocket.remote_address
    shared.set_ws(websocket)
    print(f"ESP32 connected from {peer}")
    try:
        async for message in websocket:
            payload: dict[str, object] = {"sound_level": 0, "triggered": False, "recording": False}
            if isinstance(message, str):
                try:
                    payload = json.loads(message)
                except json.JSONDecodeError:
                    parts = message.strip().split(",")
                    if len(parts) >= 2:
                        try:
                            payload = {
                                "sound_level": int(parts[0]),
                                "triggered": int(parts[1]) != 0,
                                "recording": False,
                            }
                        except ValueError:
                            payload = payload
            shared.update(message, payload)
            print(f"ESP32 -> {payload}")
    except websockets.ConnectionClosed:
        pass
    finally:
        shared.disconnect()
        print(f"ESP32 disconnected from {peer}")


def start_ws_server(shared: SharedState, port: int) -> None:
    async def server_main() -> None:
        async with websockets.serve(lambda ws, path: esp32_handler(ws, path, shared), "0.0.0.0", port):
            print(f"WebSocket server listening on ws://0.0.0.0:{port}/ws/audio")
            dispatcher_task = asyncio.create_task(command_dispatcher(shared))
            await asyncio.Future()

    asyncio.run(server_main())


def camera_monitor(args: argparse.Namespace, shared: SharedState) -> None:
    face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(args.camera)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.frame_width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.frame_height)

    if not cap.isOpened():
        print("Unable to open webcam. Check your camera index.", file=sys.stderr)
        return

    print("Starting webcam trigger monitor. Press 'q' to quit.")

    interaction_frames = 0
    idle_frames = 0
    interaction_active = False
    recording_requested = False

    while True:
        ret, frame = cap.read()
        if not ret:
            print("Failed to read frame.")
            break

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.3, minNeighbors=5)

        frame_h, frame_w = frame.shape[:2]
        face_detected = False
        for (x, y, w, h) in faces:
            if w >= frame_w * 0.15 and h >= frame_h * 0.15:
                face_detected = True
            cv2.rectangle(frame, (x, y), (x + w, y + h), (255, 0, 0), 2)

        if face_detected:
            interaction_frames += 1
            idle_frames = 0
        else:
            idle_frames += 1
            interaction_frames = 0

        if interaction_frames >= args.face_frames:
            interaction_active = True
        if idle_frames >= args.idle_frames:
            interaction_active = False

        if interaction_active and not recording_requested:
            send_record_command(True)
            recording_requested = True
        elif not interaction_active and recording_requested:
            send_record_command(False)
            recording_requested = False

        esp_state = shared.read()
        esp_sound_norm = min(1.0, esp_state.sound_level / 4095.0)
        alert = interaction_active and esp_state.connected and (esp_state.triggered or esp_sound_norm >= args.sound_threshold)

        status = "Customer interaction" if interaction_active else "No customer interaction"
        draw_status(frame, status, recording_requested, esp_state, alert)

        if alert:
            print(f"ALERT: face={face_detected}, recording_requested={recording_requested}, sound_level={esp_state.sound_level}, triggered={esp_state.triggered}")

        cv2.imshow("Escalation Monitor", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()


def main() -> int:
    args = parse_args()
    shared = SharedState()
    server_thread = threading.Thread(target=start_ws_server, args=(shared, args.ws_port), daemon=True)
    server_thread.start()

    try:
        camera_monitor(args, shared)
    except KeyboardInterrupt:
        pass

    print("Shutting down.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
