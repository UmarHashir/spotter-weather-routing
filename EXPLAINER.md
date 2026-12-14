# EXPLAINER — learn this before the Loom / interview

Plain-language walkthrough so you can explain every part yourself. If they
ask a question, the answer is almost certainly in here.

## The 30-second pitch

"A dispatcher enters origin, destination, departure time, and load weight.
My Django backend geocodes both places, asks OSRM for three route options,
samples checkpoints every 10, 25, or 50 miles depending on trip length,
fetches the weather forecast for each checkpoint **at the time the truck
will actually be there**, scores each checkpoint with the wind/rain/snow
thresholds and load-weight rules from the brief, then ranks the routes and
recommends the safest. The React frontend draws everything on a Leaflet map
with a 0–48 hour heatmap slider."

## Architecture in one breath

React frontend → one Django API → three free third-party services
(Nominatim for place names, OSRM for routes, Open-Meteo for weather, with
the US National Weather Service as automatic fallback). No database, no API
keys. All third-party calls are server-side so I control headers, batching,
caching, and fallbacks in one place — the browser only talks to my API.

## Key files (know these cold)

- `backend/api/risk.py` — ALL the brief's rules as pure functions, no I/O.
  Thresholds, load overrides, spacing choice, route summary, ranking.
  Pure = trivially unit-testable. This is the 40% logic score.
- `backend/api/tests.py` — 14 tests hitting every boundary (24.9 vs 25 mph,
  exactly 1.00 in/hr rain = Severe not No Travel, exactly 30,000 lb does
  NOT trigger the override because the rule says *greater than* 30,000…).
- `backend/api/services.py` — external clients + checkpoint sampling.
- `backend/api/views.py` — the `/api/plan` pipeline, step by step.
- `frontend/src/components/RouteMap.jsx` — Leaflet managed imperatively
  (refs/effects) because the heatmap slider updates far more smoothly by
  mutating Leaflet layers than re-rendering React on every tick.
- `frontend/src/App.jsx` — form state, auto-run demo corridor, slider.

## How ETAs work (likely question)

OSRM returns per-segment distance **and duration** annotations. I walk the
segments accumulating miles and seconds; when a checkpoint's mile marker
falls inside a segment, I interpolate linearly within that segment for both
position and arrival time. So ETAs respect real speed variation (highway vs
city) instead of assuming one average speed. Weather is then read at the
forecast hour nearest that ETA — the truck meets the weather when it gets
there, not the weather at departure.

## How ranking works

Each checkpoint represents one spacing segment, so "Severe miles" =
severe checkpoints × spacing. Routes sort by: fewest No-Travel miles,
fewest Severe miles, fewest High miles, lowest average risk (mean of the
0–4 levels), shortest drive time. **My documented assumption:** the brief
starts at Severe miles; I rank No-Travel first because an undrivable route
should never beat a severe one. Say this out loud in the Loom — it shows
judgement, and it's in the README.

## The weather fallback story (great interview material)

Open-Meteo's free tier is rate-limited **per IP**. During development my
machine's shared IP hit the daily limit and the app broke. So the backend
now falls back automatically to the National Weather Service API: different
units (km/h, mm over intervals), different shape (interval values like
`PT6H`), US-only. I convert everything to mph and in/hr, and approximate
rain as total precipitation minus snow water-equivalent (10:1) so snow
isn't double-counted as rain. One failed gridpoint reuses its nearest
neighbour's forecast instead of failing the whole plan. Lesson: free APIs
fail; design for it.

## Heatmap smoothness

The backend precomputes intensity for every corridor point for hours 0–48
(same risk rules, continuous intensity). The slider therefore never hits
the network — it just swaps point weights in the Leaflet heat layer
(throttled 30ms). That's why it feels instant.

## Likely questions + short answers

- **Why Django + plain JsonResponse, no DRF?** Two endpoints, no models,
  no auth. DRF would add weight without value here; the structure still
  separates pure logic / services / views cleanly.
- **Why no database?** Nothing to persist. Stateless API + in-memory cache
  (geocodes 24h, weather 30min). A DB would be ceremony.
- **OSRM alternatives < 3?** Best-effort API. I re-route via waypoints
  offset perpendicular to the direct line to force distinct options, dedupe
  by distance/duration signature, and label honestly if fewer exist.
- **Truck restrictions (height/weight)?** OSRM demo is car-profile.
  Production: hosted routing with truck profiles (e.g. Valhalla/HERE) —
  the pipeline wouldn't change, only the routing client.
- **What if weather is calm everywhere?** All routes Low; ranking falls
  through to average risk then drive time, so the fastest safe route wins.
  Heatmap still shows wind gradient via continuous intensity.
- **Scaling?** Cache is per-process; production would use Redis, a queue
  for long routes, and self-hosted routing. Checkpoint count is bounded by
  spacing choice, so cost grows slowly with distance.
- **Testing?** Boundary unit tests for every rule; live end-to-end checks
  against real corridors (Chicago→Indianapolis, Chicago→Minneapolis).

## Loom script (5–8 min)

1. (30s) Problem + pitch above.
2. (2m) Demo: prefilled Chicago→Indianapolis auto-plans. Point at 3 route
   cards, recommended badge, click a checkpoint popup (ETA, wind/rain/snow,
   risk). Change load to 45,000 and re-plan — explain load rules.
3. (1m) Drag the 0–48h heatmap slider; explain precomputed intensities.
4. (2m) Code: `risk.py` thresholds + one boundary test; `views.py`
   pipeline; ETA interpolation in `services.py`.
5. (1m) Trade-offs: OSRM demo limits, NWS fallback story, No-Travel-first
   assumption, what production would change.
