"""Geocoding and location fuzzing utilities."""

import math
import random

import requests
from geopy.geocoders import Nominatim
from geopy.distance import geodesic

from config import (
    GEOCODE_USER_AGENT,
    RIVER_VALLEY_BOUNDS,
    VALLEY_JITTER_METERS,
)

_geocoder = Nominatim(user_agent=GEOCODE_USER_AGENT)


def geocode_cross_street(text: str) -> tuple[float, float] | None:
    """Geocode a cross-street description, appending Imperial Beach CA if needed."""
    query = text.strip()
    if "imperial beach" not in query.lower() and "ca" not in query.lower():
        query += ", Imperial Beach, CA"
    try:
        location = _geocoder.geocode(query, timeout=5)
        if location:
            return float(location.latitude), float(location.longitude)
    except Exception:
        pass
    return None


def is_in_river_valley(lat: float, lon: float) -> bool:
    b = RIVER_VALLEY_BOUNDS
    return b["lat_min"] <= lat <= b["lat_max"] and b["lon_min"] <= lon <= b["lon_max"]


def find_nearest_intersection(lat: float, lon: float) -> tuple[float, float, str]:
    """
    Query Overpass API for the nearest OSM road intersection.
    Returns (snap_lat, snap_lon, display_name) or the original point if lookup fails.
    """
    radius = 200  # meters
    query = f"""
    [out:json][timeout:10];
    (
      node["highway"~"traffic_signals|crossing|turning_circle|mini_roundabout"]
          (around:{radius},{lat},{lon});
    );
    out body;
    """
    try:
        resp = requests.post(
            "https://overpass-api.de/api/interpreter",
            data=query,
            timeout=12,
        )
        elements = resp.json().get("elements", [])
        if not elements:
            return lat, lon, "nearest point"
        # Pick closest
        closest = min(
            elements,
            key=lambda e: geodesic((lat, lon), (e["lat"], e["lon"])).meters,
        )
        return float(closest["lat"]), float(closest["lon"]), closest.get("tags", {}).get("name", "intersection")
    except Exception:
        return lat, lon, "nearest point"


def _add_jitter_meters(lat: float, lon: float, radius_m: float) -> tuple[float, float]:
    """Add a uniformly-random offset within a circle of radius_m meters."""
    # Random direction and distance
    angle = random.uniform(0, 2 * math.pi)
    distance = random.uniform(0, radius_m)

    # Convert meters to degrees (approximate)
    delta_lat = (distance * math.cos(angle)) / 111_320
    delta_lon = (distance * math.sin(angle)) / (111_320 * math.cos(math.radians(lat)))
    return round(lat + delta_lat, 6), round(lon + delta_lon, 6)


def fuzz_location(
    lat: float,
    lon: float,
    indoor_outdoor: str,
) -> tuple[float, float, str]:
    """
    Return (fuzzy_lat, fuzzy_lon, method) based on context.

    indoor / outdoor_street → snap to nearest road intersection
    outdoor_valley → apply 200 m random jitter
    """
    if indoor_outdoor in ("indoor", "outdoor_street"):
        snap_lat, snap_lon, _ = find_nearest_intersection(lat, lon)
        return snap_lat, snap_lon, "intersection_snap"
    else:
        # outdoor_valley — random 0–200 m jitter
        j_lat, j_lon = _add_jitter_meters(lat, lon, VALLEY_JITTER_METERS)
        return j_lat, j_lon, "jitter_200m"
