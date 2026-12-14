"""API views.

POST /api/plan     {origin, destination, departure_iso, load_lb}
GET  /api/geocode?q=Chicago   (autocomplete suggestions)
GET  /api/health

The plan endpoint runs the whole pipeline in one request:
geocode -> 3 routes -> checkpoints with ETAs -> batched weather at each ETA
-> per-checkpoint risk -> route summaries -> ranking/recommendation
-> heatmap corridor intensities for the 0-48h slider.
"""
import json
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from . import services
from .risk import Risk, checkpoint_risk, checkpoint_spacing_miles, rank_routes, summarize_route

ROUTE_NAMES = ["Route A", "Route B", "Route C"]
HEATMAP_HOURS = 49  # 0..48 inclusive


def health(_request):
    return JsonResponse({"status": "ok"})


@require_GET
def geocode(request):
    query = request.GET.get("q", "").strip()
    if len(query) < 3:
        return JsonResponse({"suggestions": []})
    return JsonResponse({"suggestions": services.geocode_suggestions(query)})


def _parse_departure(raw: str) -> datetime:
    try:
        departure = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise services.ServiceError("Departure time is not a valid date/time.", 400)
    if departure.tzinfo is None:
        departure = departure.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if departure < now - timedelta(hours=1):
        raise services.ServiceError("Departure time is in the past — pick a future time.", 400)
    # Open-Meteo hourly forecast covers ~7 days; the heatmap needs +48h more.
    if departure > now + timedelta(days=5):
        raise services.ServiceError(
            "Departure is beyond the 7-day weather forecast range — pick a sooner time.", 400
        )
    return departure


@require_POST
def plan(request):
    try:
        body = json.loads(request.body or "{}")
        origin_text = str(body.get("origin", "")).strip()
        destination_text = str(body.get("destination", "")).strip()
        load_lb = float(body.get("load_lb", 0))
        if not origin_text or not destination_text:
            raise services.ServiceError("Origin and destination are both required.", 400)
        if load_lb < 0 or load_lb > 200_000:
            raise services.ServiceError("Load weight must be between 0 and 200,000 lb.", 400)
        departure = _parse_departure(str(body.get("departure_iso", "")))

        origin = services.geocode(origin_text)
        destination = services.geocode(destination_text)
        raw_routes = services.fetch_routes(origin, destination, wanted=3)

        # 1) Checkpoints (with ETAs) for every route.
        routes = []
        all_points: list[tuple[float, float]] = []
        for index, raw in enumerate(raw_routes):
            distance_mi = raw["distance"] * services.MILES_PER_METER
            spacing = checkpoint_spacing_miles(distance_mi)
            checkpoints = services.build_checkpoints(raw, spacing, departure)
            routes.append({
                "id": index,
                "name": ROUTE_NAMES[index],
                "distance_mi": round(distance_mi, 1),
                "duration_min": round(raw["duration"] / 60, 1),
                "spacing_mi": spacing,
                # GeoJSON is [lng, lat]; Leaflet wants [lat, lng].
                "geometry": [[lat, lng] for lng, lat in raw["geometry"]["coordinates"]],
                "checkpoints": checkpoints,
            })
            all_points.extend((cp["lat"], cp["lng"]) for cp in checkpoints)

        # 2) ONE batched weather call for every checkpoint of every route.
        forecasts = services.fetch_weather(all_points)
        cursor = 0
        for route in routes:
            for cp in route["checkpoints"]:
                forecast = forecasts[cursor]
                cursor += 1
                wind, rain, snow = services.weather_at(forecast, cp["eta"])
                risk = checkpoint_risk(wind, rain, snow, load_lb)
                cp.update({
                    "wind_mph": round(wind, 1),
                    "rain_in_hr": round(rain, 3),
                    "snow_in_hr": round(snow, 3),
                    "risk": risk.label,
                    "risk_level": int(risk),
                    "eta_iso": cp.pop("eta").isoformat(),
                    "_forecast": forecast,  # internal, stripped before response
                })

        # 3) Summaries + ranking (brief order, No-Travel miles first).
        summaries = [
            summarize_route(r["checkpoints"], r["spacing_mi"], r["duration_min"])
            for r in routes
        ]
        ranking = rank_routes(summaries)
        for route, summary in zip(routes, summaries):
            route["summary"] = {**summary, "distance_mi": route["distance_mi"]}
        recommended_id = ranking[0]

        # 4) Heatmap corridor: every checkpoint is a corridor sample point;
        #    intensity per hour 0-48 from departure = risk level / 4, using
        #    the same load rules, so the slider shows how danger evolves.
        heatmap_points = []
        for route in routes:
            for cp in route["checkpoints"]:
                forecast = cp.pop("_forecast")
                intensity = []
                for hour in range(HEATMAP_HOURS):
                    wind, rain, snow = services.weather_at(
                        forecast, departure + timedelta(hours=hour)
                    )
                    # Continuous intensity: risk level dominates, but wind/rain/
                    # snow fractions keep the heatmap informative even when
                    # every checkpoint is merely "Low".
                    level = int(checkpoint_risk(wind, rain, snow, load_lb)) / 4
                    intensity.append(round(min(1.0, max(
                        level, wind / 55, rain / 1.0, snow / 3.0)), 2))
                heatmap_points.append({
                    "lat": cp["lat"], "lng": cp["lng"], "intensity": intensity,
                })

        return JsonResponse({
            "origin": origin,
            "destination": destination,
            "departure_iso": departure.isoformat(),
            "load_lb": load_lb,
            "routes": routes,
            "ranking": ranking,
            "recommended_route_id": recommended_id,
            "heatmap_points": heatmap_points,
            "note": (None if len(routes) == 3 else
                     f"Only {len(routes)} genuinely distinct route(s) exist for this corridor."),
        })
    except services.ServiceError as exc:
        return JsonResponse({"error": str(exc)}, status=exc.status)
    except Exception as exc:  # never leak a stack trace to the UI
        return JsonResponse({"error": f"Unexpected error: {exc}"}, status=500)
