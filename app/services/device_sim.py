"""Simulated worker devices with mock GPS coordinates."""

import time
from app.services.zone_engine import resolve_zone, recording_allowed, get_zone_by_id

DEVICES = {}


def _init_devices():
    global DEVICES
    samples = [
        ("esp32-001", "W101", "Alice Johnson", "checkout-1"),
        ("esp32-002", "W102", "Bob Martinez", "customer-service"),
        ("esp32-003", "W103", "Carol Chen", "breakroom"),
        ("esp32-004", "W104", "David Park", "pharmacy"),
    ]
    for dev_id, worker_id, name, zone_id in samples:
        zone = get_zone_by_id(zone_id)
        c = zone["center"]
        DEVICES[dev_id] = {
            "device_id": dev_id,
            "worker_id": worker_id,
            "worker_name": name,
            "lat": c["lat"],
            "lng": c["lng"],
            "zone_id": zone["id"],
            "zone_name": zone["name"],
            "zone_type": zone["type"],
            "recording_enabled": recording_allowed(zone),
            "escalation_status": "none",
            "last_update": time.time(),
        }


def _ensure():
    if not DEVICES:
        _init_devices()


def get_all_devices():
    _ensure()
    return list(DEVICES.values())


def get_device(device_id):
    _ensure()
    return DEVICES.get(device_id)


def update_location(device_id, lat, lng):
    _ensure()
    dev = DEVICES.get(device_id)
    if not dev:
        return None
    dev["lat"] = lat
    dev["lng"] = lng
    dev["last_update"] = time.time()
    zone = resolve_zone(lat, lng)
    if zone:
        dev["zone_id"] = zone["id"]
        dev["zone_name"] = zone["name"]
        dev["zone_type"] = zone["type"]
        dev["recording_enabled"] = recording_allowed(zone)
    else:
        dev["zone_id"] = "unknown"
        dev["zone_name"] = "Unknown Area"
        dev["zone_type"] = "private"
        dev["recording_enabled"] = False
    return dev


def move_to_zone(device_id, zone_id):
    _ensure()
    dev = DEVICES.get(device_id)
    if not dev:
        return None
    zone = get_zone_by_id(zone_id)
    if not zone:
        return None
    c = zone["center"]
    dev["lat"] = c["lat"]
    dev["lng"] = c["lng"]
    dev["zone_id"] = zone["id"]
    dev["zone_name"] = zone["name"]
    dev["zone_type"] = zone["type"]
    dev["recording_enabled"] = recording_allowed(zone)
    dev["last_update"] = time.time()
    dev["escalation_status"] = "none"
    return dev


def set_escalation_status(device_id, status):
    _ensure()
    dev = DEVICES.get(device_id)
    if dev:
        dev["escalation_status"] = status
    return dev
