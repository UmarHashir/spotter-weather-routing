"""Pure risk-classification and route-ranking logic.

This module has NO I/O and NO Django imports on purpose: every rule from the
assessment brief lives here as a small pure function so it can be unit-tested
exhaustively (see tests.py) and explained line-by-line in an interview.

Risk levels, worst last:
    Low < Moderate < High < Severe < No Travel
"""
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return {
            Risk.LOW: "Low",
            Risk.MODERATE: "Moderate",
            Risk.HIGH: "High",
            Risk.SEVERE: "Severe",
            Risk.NO_TRAVEL: "No Travel",
        }[self]


# ---------------------------------------------------------------------------
# Per-hazard thresholds (assessment brief, verbatim)
# ---------------------------------------------------------------------------

def wind_risk(wind_mph: float) -> Risk:
    """Wind: Low <25, Moderate 25-34, High 35-44, Severe 45-54, No Travel >=55."""
    if wind_mph >= 55:
        return Risk.NO_TRAVEL
    if wind_mph >= 45:
        return Risk.SEVERE
    if wind_mph >= 35:
        return Risk.HIGH
    if wind_mph >= 25:
        return Risk.MODERATE
    return Risk.LOW


def rain_risk(rain_in_hr: float) -> Risk:
    """Rain: Low <0.10, Moderate 0.10-0.25, High 0.25-0.50,
    Severe 0.50-1.00, No Travel >1.00 (note: exactly 1.00 is still Severe)."""
    if rain_in_hr > 1.00:
        return Risk.NO_TRAVEL
    if rain_in_hr >= 0.50:
        return Risk.SEVERE
    if rain_in_hr >= 0.25:
        return Risk.HIGH
    if rain_in_hr >= 0.10:
        return Risk.MODERATE
    return Risk.LOW


def snow_risk(snow_in_hr: float) -> Risk:
    """Snow: Low <0.5, Moderate 0.5-1.0, High 1.0-2.0,
    Severe 2.0-3.0, No Travel >3.0 (exactly 3.0 is still Severe)."""
    if snow_in_hr > 3.0:
        return Risk.NO_TRAVEL
    if snow_in_hr >= 2.0:
        return Risk.SEVERE
    if snow_in_hr >= 1.0:
        return Risk.HIGH
    if snow_in_hr >= 0.5:
        return Risk.MODERATE
    return Risk.LOW


# ---------------------------------------------------------------------------
# Load-weight overrides (assessment brief, verbatim)
# ---------------------------------------------------------------------------

def apply_load_rules(wind_mph: float, load_lb: float, base: Risk) -> Risk:
    """Escalate `base` risk when wind + load combine dangerously:

    - wind >= 55 mph            -> No Travel for ANY load
      (already true from wind_risk alone; kept explicit for clarity)
    - 45-54 mph and load > 30,000 lb -> No Travel
    - 35-44 mph and load > 40,000 lb -> Severe

    Overrides only ever escalate, never downgrade (e.g. heavy rain that is
    already No Travel stays No Travel).
    """
    if wind_mph >= 55:
        return Risk.NO_TRAVEL
    if 45 <= wind_mph < 55 and load_lb > 30_000:
        return Risk.NO_TRAVEL
    if 35 <= wind_mph < 45 and load_lb > 40_000:
        return max(base, Risk.SEVERE)
    return base


def checkpoint_risk(wind_mph: float, rain_in_hr: float, snow_in_hr: float,
                    load_lb: float) -> Risk:
    """A checkpoint's risk is the WORST of wind/rain/snow, then load rules."""
    base = max(wind_risk(wind_mph), rain_risk(rain_in_hr), snow_risk(snow_in_hr))
    return apply_load_rules(wind_mph, load_lb, base)


# ---------------------------------------------------------------------------
# Checkpoint spacing + route summary + ranking
# ---------------------------------------------------------------------------

def checkpoint_spacing_miles(route_miles: float) -> float:
    """Brief allows sampling every 10 / 25 / 50 miles; pick by route length
    so short hops stay detailed and cross-country routes stay fast:
        <= 150 mi -> every 10 mi
        <= 600 mi -> every 25 mi
        longer    -> every 50 mi
    """
    if route_miles <= 150:
        return 10.0
    if route_miles <= 600:
        return 25.0
    return 50.0


def summarize_route(checkpoints: list[dict], spacing_mi: float,
                    duration_min: float) -> dict:
    """Aggregate checkpoint risks into miles-at-risk + average risk.

    Each checkpoint "represents" one spacing segment of road, so miles at a
    given level = (checkpoints at that level) x spacing. The first checkpoint
    (origin, mile 0) represents the first segment; the destination checkpoint
    represents the final partial segment and is counted the same way, which
    slightly over-counts total miles but keeps comparisons between routes
    consistent. Average risk is the mean of the numeric risk levels.
    """
    counts = {risk: 0 for risk in Risk}
    for cp in checkpoints:
        counts[Risk(cp["risk_level"])] += 1
    avg = (sum(cp["risk_level"] for cp in checkpoints) / len(checkpoints)
           if checkpoints else 0.0)
    return {
        "no_travel_mi": round(counts[Risk.NO_TRAVEL] * spacing_mi, 1),
        "severe_mi": round(counts[Risk.SEVERE] * spacing_mi, 1),
        "high_mi": round(counts[Risk.HIGH] * spacing_mi, 1),
        "moderate_mi": round(counts[Risk.MODERATE] * spacing_mi, 1),
        "avg_risk": round(avg, 3),
        "duration_min": round(duration_min, 1),
    }


def rank_routes(summaries: list[dict]) -> list[int]:
    """Return route indexes best-first.

    Brief order: fewest Severe miles -> fewest High miles -> lowest average
    risk -> shortest travel time. We rank fewest No-Travel miles FIRST
    (documented assumption): a route you legally/safely cannot drive should
    never beat a merely Severe one. After that, the brief's order applies.
    """
    return sorted(
        range(len(summaries)),
        key=lambda i: (
            summaries[i]["no_travel_mi"],
            summaries[i]["severe_mi"],
            summaries[i]["high_mi"],
            summaries[i]["avg_risk"],
            summaries[i]["duration_min"],
        ),
    )
