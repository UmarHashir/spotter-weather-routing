"""External API clients: Nominatim (geocoding), OSRM (routing),
Open-Meteo (weather). All third-party calls happen server-side so we control
headers (Nominatim usage policy), batching, and caching in one place.
No API keys are required for any of these services.
"""
import math
import time
from datetime import datetime, timedelta, timezone

import requests
from django.core.cache import cache

USER_AGENT = "SpotterWeatherRouting/1.0 (coding assessment; contact: rhashir87@gmail.com)"
TIMEOUT = 20
MILES_PER_METER = 1 / 1609.344


class ServiceError(Exception):
    """User-facing error with an HTTP status for the API response."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# Geocoding (Nominatim)
# ---------------------------------------------------------------------------

def geocode(query: str) -> dict:
    """Resolve a place name to {lat, lng, label}. Raises ServiceError."""
    key = f"geocode:{query.strip().lower()}"
    cached = cache.get(key)
    if cached:
        return cached
    results = None
    for attempt in range(2):  # Nominatim occasionally 503s; one retry
        try:
            resp = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": query, "format": "jsonv2", "limit": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            results = resp.json()
            break
        except requests.RequestException:
            if attempt == 1:
                raise ServiceError("Geocoding service unavailable right now — please try again.")
            time.sleep(2)
    if not results:
        raise ServiceError(f"Place not found: “{query}”. Try adding a state, e.g. “Chicago, IL”.", 404)
    place = {
        "lat": float(results[0]["lat"]),
        "lng": float(results[0]["lon"]),
        "label": results[0]["display_name"],
    }
    cache.set(key, place, 60 * 60 * 24)
    return place


def geocode_suggestions(query: str) -> list[dict]:
    """Autocomplete suggestions (max 5), US-biased for truck corridors."""
    key = f"suggest:{query.strip().lower()}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "jsonv2", "limit": 5, "countrycodes": "us"},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        suggestions = [
            {"lat": float(r["lat"]), "lng": float(r["lon"]), "label": r["display_name"]}
            for r in resp.json()
        ]
    except requests.RequestException:
        suggestions = []  # autocomplete must never break the form
    cache.set(key, suggestions, 60 * 60)
    return suggestions


# ---------------------------------------------------------------------------
# Routing (OSRM public demo)
# ---------------------------------------------------------------------------

def _osrm_route(coords: list[tuple[float, float]], alternatives: int) -> list[dict]:
    """One OSRM call. coords are (lng, lat). Returns raw route dicts."""
    path = ";".join(f"{lng},{lat}" for lng, lat in coords)
    try:
        resp = requests.get(
            f"https://router.project-osrm.org/route/v1/driving/{path}",
            params={
                "alternatives": alternatives,
                "geometries": "geojson",
                "overview": "full",
                # Per-segment duration/distance lets us compute an ETA at any
                # point along the route instead of assuming constant speed.
                "annotations": "duration,distance",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        raise ServiceError("Routing service unavailable right now — please try again.") from exc
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ServiceError("No driving route found between those places.", 404)
    return data["routes"]


def _route_signature(route: dict) -> tuple:
    """Cheap identity for de-duplicating near-identical alternatives."""
    return (round(route["distance"] / 1000), round(route["duration"] / 300))


def fetch_routes(origin: dict, destination: dict, wanted: int = 3) -> list[dict]:
    """Up to `wanted` distinct routes origin -> destination.

    OSRM's alternatives are best-effort: on some corridors it returns fewer
    than 3. Fallback: re-route via a waypoint offset perpendicular to the
    direct line (both sides) to force genuinely different options. If still
    fewer, we return what exists and the UI labels it honestly.
    """
    start = (origin["lng"], origin["lat"])
    end = (destination["lng"], destination["lat"])
    routes = _osrm_route([start, end], alternatives=wanted)
    seen = {_route_signature(r) for r in routes}

    if len(routes) < wanted:
        # Midpoint offset ~15% of the trip length, perpendicular to travel.
        mid_lat = (origin["lat"] + destination["lat"]) / 2
        mid_lng = (origin["lng"] + destination["lng"]) / 2
        d_lat = destination["lat"] - origin["lat"]
        d_lng = destination["lng"] - origin["lng"]
        for sign in (1, -1):
            if len(routes) >= wanted:
                break
            waypoint = (mid_lng - sign * d_lat * 0.15, mid_lat + sign * d_lng * 0.15)
            try:
                extra = _osrm_route([start, waypoint, end], alternatives=1)
            except ServiceError:
                continue
            for route in extra:
                if _route_signature(route) not in seen:
                    routes.append(route)
                    seen.add(_route_signature(route))
    return routes[:wanted]


# ---------------------------------------------------------------------------
# Geometry helpers: checkpoints with ETAs along a route
# ---------------------------------------------------------------------------

def build_checkpoints(route: dict, spacing_mi: float, departure: datetime) -> list[dict]:
    """Sample points every `spacing_mi` along the route geometry, each with
    the truck's estimated arrival time.

    ETA interpolation: OSRM annotations give duration+distance for every
    geometry segment. We walk the segments accumulating distance and time;
    when a checkpoint distance falls inside a segment we interpolate linearly
    within that segment. This respects real speed variation (highway vs city)
    instead of assuming one average speed for the whole trip.
    """
    coords = route["geometry"]["coordinates"]  # [lng, lat] pairs
    legs = route.get("legs", [{}])
    annotations = legs[0].get("annotation", {}) if legs else {}
    seg_dist = annotations.get("distance") or []
    seg_dur = annotations.get("duration") or []

    # Fallback if annotations are missing: haversine distances + speed from
    # the route's overall average.
    if len(seg_dist) != len(coords) - 1:
        seg_dist = [_haversine_m(coords[i], coords[i + 1]) for i in range(len(coords) - 1)]
        avg_speed = route["distance"] / route["duration"] if route["duration"] else 25
        seg_dur = [d / avg_speed for d in seg_dist]

    total_mi = route["distance"] * MILES_PER_METER
    targets = []
    mile = 0.0
    while mile < total_mi:
        targets.append(mile)
        mile += spacing_mi
    targets.append(total_mi)  # always include the destination

    checkpoints = []
    seg_index = 0
    seg_start_mi = 0.0
    seg_start_sec = 0.0
    for target_mi in targets:
        # Advance to the segment containing this checkpoint.
        while seg_index < len(seg_dist):
            seg_len_mi = seg_dist[seg_index] * MILES_PER_METER
            if seg_start_mi + seg_len_mi >= target_mi or seg_index == len(seg_dist) - 1:
                break
            seg_start_mi += seg_len_mi
            seg_start_sec += seg_dur[seg_index]
            seg_index += 1
        seg_len_mi = seg_dist[seg_index] * MILES_PER_METER if seg_dist else 0
        fraction = ((target_mi - seg_start_mi) / seg_len_mi) if seg_len_mi > 0 else 0
        fraction = min(max(fraction, 0.0), 1.0)
        lng1, lat1 = coords[seg_index]
        lng2, lat2 = coords[seg_index + 1]
        eta = departure + timedelta(
            seconds=seg_start_sec + fraction * (seg_dur[seg_index] if seg_dur else 0)
        )
        checkpoints.append({
            "lat": round(lat1 + fraction * (lat2 - lat1), 6),
            "lng": round(lng1 + fraction * (lng2 - lng1), 6),
            "miles_from_start": round(target_mi, 1),
            "eta": eta,
        })
    return checkpoints


def _haversine_m(a: list, b: list) -> float:
    lng1, lat1 = a
    lng2, lat2 = b
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ---------------------------------------------------------------------------
# Weather (Open-Meteo hourly forecast)
# ---------------------------------------------------------------------------

def fetch_weather(points: list[tuple[float, float]]) -> list[dict]:
    """Hourly forecast for many points. Primary source Open-Meteo (batched);
    automatic fallback to the US National Weather Service API if Open-Meteo
    is rate-limited/unavailable (its free tier is per-IP, and shared hosting
    IPs can exhaust it — the fallback keeps the app working regardless).

    Routes share origin/destination checkpoints, so points are de-duplicated
    (rounded to ~1 km) before calling, then mapped back. Returns one
    {times, wind, rain, snow} dict per input point, in order. All values are
    already in mph and inches/hour, matching the brief's thresholds.
    """
    if not points:
        return []
    unique = list(dict.fromkeys((round(lat, 2), round(lng, 2)) for lat, lng in points))
    key = "weather:" + ";".join(f"{lat},{lng}" for lat, lng in unique)
    by_point = cache.get(key)
    if by_point is None:
        by_point = _fetch_open_meteo(unique) or _fetch_nws(unique)
        if by_point is None:
            raise ServiceError(
                "Weather services are unavailable right now — please try again in a minute."
            )
        cache.set(key, by_point, 60 * 30)
    return [by_point[(round(lat, 2), round(lng, 2))] for lat, lng in points]


def _fetch_open_meteo(unique):
    """Batched Open-Meteo call(s). Units requested explicitly (wind mph,
    precipitation inches); rain/snowfall are preceding-hour sums = in/hr.
    Returns {point: forecast} or None on any failure (caller falls back)."""
    by_point = {}
    for i in range(0, len(unique), 20):
        chunk = unique[i:i + 20]
        try:
            resp = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": ",".join(str(lat) for lat, _ in chunk),
                    "longitude": ",".join(str(lng) for _, lng in chunk),
                    "hourly": "wind_speed_10m,rain,snowfall",
                    "wind_speed_unit": "mph",
                    "precipitation_unit": "inch",
                    "forecast_days": 7,
                    "timezone": "UTC",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError):
            return None
        locations = data if isinstance(data, list) else [data]
        if len(locations) != len(chunk):
            return None
        for point, loc in zip(chunk, locations):
            hourly = loc["hourly"]
            by_point[point] = {
                "times": [datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
                          for t in hourly["time"]],
                "wind": hourly["wind_speed_10m"],
                "rain": hourly["rain"],
                "snow": hourly["snowfall"],
            }
    return by_point


def _nws_hourly_series(values, convert):
    """Expand NWS interval values ("2026-12-14T18:00:00+00:00/PT6H") into an
    hourly {datetime: value} dict. `convert(value, interval_hours)` maps the
    raw amount to a per-hour rate in target units."""
    series = {}
    for entry in values or []:
        if entry.get("value") is None:
            continue
        start_raw, _, duration = entry["validTime"].partition("/")
        start = datetime.fromisoformat(start_raw)
        hours = 1
        if duration.startswith("PT") and duration.endswith("H"):
            hours = max(1, int(duration[2:-1]))
        elif duration.startswith("P") and "DT" in duration:  # e.g. P1DT6H
            days, _, rest = duration[1:].partition("DT")
            hours = int(days) * 24 + (int(rest[:-1]) if rest.endswith("H") else 0)
        for h in range(hours):
            series[start + timedelta(hours=h)] = convert(entry["value"], hours)
    return series


def _fetch_nws_point(point):
    """One NWS gridpoint forecast. NWS reports wind in km/h and precipitation
    / snowfall amounts in mm over intervals; we convert to mph and in/hr.
    Rain is approximated as total precip minus snow water-equivalent (10:1),
    so snow is not double-counted as rain."""
    lat, lng = point
    headers = {"User-Agent": USER_AGENT}
    meta = requests.get(f"https://api.weather.gov/points/{lat},{lng}",
                        headers=headers, timeout=TIMEOUT)
    meta.raise_for_status()
    grid_url = meta.json()["properties"]["forecastGridData"]
    grid = requests.get(grid_url, headers=headers, timeout=TIMEOUT)
    grid.raise_for_status()
    props = grid.json()["properties"]

    wind = _nws_hourly_series(props.get("windSpeed", {}).get("values"),
                              lambda v, _h: v * 0.621371)          # km/h -> mph
    precip = _nws_hourly_series(props.get("quantitativePrecipitation", {}).get("values"),
                                lambda v, h: v / h / 25.4)          # mm/interval -> in/hr
    snow = _nws_hourly_series(props.get("snowfallAmount", {}).get("values"),
                              lambda v, h: v / h / 25.4)
    times = sorted(set(wind) | set(precip) | set(snow))
    if not times:
        raise ValueError("empty NWS forecast")
    return {
        "times": times,
        "wind": [wind.get(t, 0.0) for t in times],
        "rain": [max(0.0, precip.get(t, 0.0) - snow.get(t, 0.0) / 10) for t in times],
        "snow": [snow.get(t, 0.0) for t in times],
    }


def _fetch_nws(unique):
    """NWS fallback for all points, fetched concurrently (2 calls per point).
    US-only coverage, which matches the truck-corridor use case."""
    from concurrent.futures import ThreadPoolExecutor

    def fetch_with_retry(point):
        for attempt in range(2):
            try:
                return _fetch_nws_point(point)
            except Exception:
                if attempt == 1:
                    return None
                time.sleep(1)

    with ThreadPoolExecutor(max_workers=8) as pool:
        forecasts = list(pool.map(fetch_with_retry, unique))
    if all(f is None for f in forecasts):
        return None
    # A single failed gridpoint shouldn't sink the whole plan: reuse the
    # nearest successful forecast (checkpoints are 10-50 mi apart, and NWS
    # grid cells are ~2.5 km, so neighbours share near-identical weather).
    for i, forecast in enumerate(forecasts):
        if forecast is None:
            lat, lng = unique[i]
            nearest = min(
                (j for j, f in enumerate(forecasts) if f is not None),
                key=lambda j: (unique[j][0] - lat) ** 2 + (unique[j][1] - lng) ** 2,
            )
            forecasts[i] = forecasts[nearest]
    return dict(zip(unique, forecasts))


def weather_at(forecast: dict, when: datetime) -> tuple[float, float, float]:
    """(wind_mph, rain_in_hr, snow_in_hr) at the forecast hour nearest `when`.
    Values beyond the forecast range clamp to the last available hour."""
    times = forecast["times"]
    # Binary search would be faster; hourly lists are ~168 long, linear is fine
    # and easier to explain. (Called once per checkpoint.)
    idx = min(range(len(times)), key=lambda i: abs((times[i] - when).total_seconds()))
    return (
        forecast["wind"][idx] or 0.0,
        forecast["rain"][idx] or 0.0,
        forecast["snow"][idx] or 0.0,
    )
