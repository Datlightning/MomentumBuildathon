"""Zone engine — loads zones from JSON config, resolves coordinates, enforces privacy."""

import json
from pathlib import Path

ZONES_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "zones.json"
_zones_cache = None


def load_zones():
    global _zones_cache
    if _zones_cache is None:
        with open(ZONES_PATH) as f:
            data = json.load(f)
        _zones_cache = data["zones"]
    return _zones_cache


def reload_zones():
    global _zones_cache
    _zones_cache = None
    return load_zones()


def get_zone_by_id(zone_id):
    for z in load_zones():
        if z["id"] == zone_id:
            return z
    return None


def resolve_zone(lat, lng):
    """Find which zone contains a lat/lng point. Returns zone dict or None."""
    for z in load_zones():
        b = z["bounds"]
        if b["min_lat"] <= lat <= b["max_lat"] and b["min_lng"] <= lng <= b["max_lng"]:
            return z
    return None


def is_customer_zone(zone):
    if zone is None:
        return False
    return zone["type"] == "customer"


def is_private_zone(zone):
    if zone is None:
        return True
    return zone["type"] == "private"


def recording_allowed(zone):
    return is_customer_zone(zone)
