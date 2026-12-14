# Weather-Aware Truck Routing

A React + Django web app that plans truck trips around the weather. Enter an
origin, destination, departure time, and load weight; the app generates
**three route options**, samples the forecast along each route at the truck's
**estimated arrival time per checkpoint**, scores every checkpoint's risk
(wind / rain / snow thresholds plus load-weight overrides), and **recommends
the safest route**. A corridor heatmap with a **0–48 hour slider** shows how
risk evolves over the next two days.

Built as a coding assessment for Spotter AI (Full Stack Developer).

## How it works

```
React (Vite + Leaflet)                Django API                    Third parties
──────────────────────                ──────────                    ─────────────
form + autocomplete ─── GET /api/geocode ────────────────► Nominatim (OSM)
plan request ────────── POST /api/plan ─┬─ geocode origin/destination
                                        ├─ 3 routes ─────► OSRM (alternatives=3,
                                        │                   offset-waypoint fallback)
                                        ├─ checkpoints every 10/25/50 mi,
                                        │   ETA interpolated from OSRM
                                        │   per-segment durations
                                        ├─ weather at each ETA ─► Open-Meteo (batched)
                                        │                          └─ fallback: NWS API
                                        ├─ risk per checkpoint (thresholds
                                        │   + load overrides)
                                        └─ summaries, ranking, recommendation,
                                            heatmap intensities (0–48h)
map, route cards, heatmap slider ◄──────┘  (one JSON response)
```

All third-party calls happen **server-side** in Django: one place controls
headers (Nominatim usage policy), batching, caching, and fallbacks. No API
keys are needed for any service used. There is no database — the API is
stateless with an in-memory cache.

### Risk rules (exactly as specified)

| Hazard | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | <25 | 25–34 | 35–44 | 45–54 | ≥55 |
| Rain (in/hr) | <0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00 |
| Snow (in/hr) | <0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | >3.0 |

Load overrides: ≥55 mph is No Travel for any load; 45–54 mph with load
>30,000 lb is No Travel; 35–44 mph with load >40,000 lb is Severe.
A checkpoint's risk is the **worst** of the three hazards after overrides.

### Recommendation ranking

Fewest **No-Travel miles** → fewest **Severe miles** → fewest **High miles**
→ lowest **average risk** → shortest **travel time**.

> Assumption (documented): the brief lists Severe miles first; No-Travel
> miles are ranked ahead of Severe because a route that cannot be driven
> should never beat a merely severe one. Everything after that follows the
> brief's order exactly.

### Checkpoint spacing

Chosen by route length: ≤150 mi → every 10 mi; ≤600 mi → every 25 mi;
longer → every 50 mi. Each checkpoint represents one spacing segment when
computing miles-at-risk.

### Weather sources & fallback

Primary: **Open-Meteo** hourly forecast, batched across all checkpoints in
one call, units requested directly in mph and inches (rain/snowfall are
preceding-hour sums = in/hr). If Open-Meteo is rate-limited (its free tier
is per-IP and shared hosting IPs can exhaust it), the backend automatically
falls back to the **US National Weather Service API** (`api.weather.gov`),
converting km/h → mph and mm-per-interval → in/hr, approximating rain as
total precipitation minus snow water-equivalent (10:1) so snow isn't
double-counted. This was not theoretical: it triggered during development
and the app kept working.

### Heatmap

Every checkpoint is a corridor sample point. The backend precomputes risk
intensity for each hour 0–48 from departure (same thresholds + load rules;
continuous intensity so calm-but-windy corridors still show gradient), so
the slider updates the Leaflet heat layer locally with no network calls.

## Run locally

Backend (Python 3.12):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver        # http://localhost:8000
python manage.py test             # 14 unit tests: every threshold boundary,
                                  # load rule, spacing, summary, ranking step
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm run dev                       # http://localhost:5173
```

The form is prefilled with a demo corridor (Chicago, IL → Indianapolis, IN,
35,000 lb) and auto-plans on load, so results are visible in one click.
Set `VITE_API_BASE` (see `frontend/.env.example`) if the API runs elsewhere.

## Deploy

- **Backend → Render** (`render.yaml` included): gunicorn, env vars
  `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `ALLOWED_HOSTS`,
  `CORS_ALLOWED_ORIGINS` (the frontend URL).
- **Frontend → Vercel** (`frontend/vercel.json` included): Vite build,
  env var `VITE_API_BASE` = the Render backend URL.

## Project structure

```
backend/
  config/            Django settings/urls (no DB, in-memory cache, CORS)
  api/
    risk.py          Pure risk thresholds, load rules, spacing, ranking
    services.py      Nominatim / OSRM / Open-Meteo + NWS fallback clients,
                     checkpoint sampling with ETA interpolation
    views.py         /api/plan pipeline, /api/geocode, /api/health
    tests.py         Boundary tests for every rule in the brief
frontend/src/
  App.jsx            Form, state, heatmap slider, layout
  components/
    PlaceInput.jsx   Debounced autocomplete
    RouteMap.jsx     Leaflet map: routes, checkpoint markers, heat layer
    RouteCards.jsx   Ranked route summary cards
  api.js             API client
```

## Limitations / trade-offs

- **OSRM public demo** is testing-grade with no SLA and sometimes returns
  fewer than 3 alternatives; the backend then forces distinct options via
  offset waypoints and labels honestly if fewer genuinely exist. Production
  would use a hosted routing engine (or self-host OSRM/Valhalla) with
  truck profiles (height/weight restrictions) — the demo profile is car-based.
- **NWS fallback is US-only** and slower (2 calls per gridpoint, parallelised
  and cached); Open-Meteo is the global primary.
- Weather is sampled at the nearest forecast hour to each ETA; no en-route
  delay modelling (a severe checkpoint doesn't push later ETAs).
- Departure is limited to the forecast window (≤5 days out, so the +48h
  heatmap always has data).

## Data attribution

Routing/geocoding © OpenStreetMap contributors (OSRM, Nominatim) · Weather
by Open-Meteo / US National Weather Service.
