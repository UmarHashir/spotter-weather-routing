import { useCallback, useEffect, useRef, useState } from "react";
import PlaceInput from "./components/PlaceInput.jsx";
import RouteMap, { RISK_COLORS } from "./components/RouteMap.jsx";
import RouteCards from "./components/RouteCards.jsx";
import { planTrip } from "./api.js";

// Default departure: next full hour, formatted for <input type="datetime-local">.
function defaultDeparture() {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`;
}

export default function App() {
  // Prefilled demo corridor so reviewers see results in one click.
  const [origin, setOrigin] = useState("Chicago, IL");
  const [destination, setDestination] = useState("Indianapolis, IN");
  const [departure, setDeparture] = useState(defaultDeparture());
  const [loadLb, setLoadLb] = useState(35000);

  const [plan, setPlan] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const [showHeat, setShowHeat] = useState(true);
  const [heatHour, setHeatHour] = useState(0);
  const heatTimer = useRef(null);

  const selectRoute = useCallback((id) => setSelectedRouteId(id), []);

  async function handlePlan(e) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const result = await planTrip({
        origin,
        destination,
        departureIso: new Date(departure).toISOString(),
        loadLb: Number(loadLb),
      });
      setPlan(result);
      setSelectedRouteId(result.recommended_route_id);
      setHeatHour(0);
    } catch (err) {
      setError(err.message);
      setPlan(null);
    } finally {
      setLoading(false);
    }
  }

  // Auto-run the demo corridor on first load.
  useEffect(() => {
    handlePlan({ preventDefault() {} });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Throttle slider updates so dragging stays smooth.
  function handleHeatHour(value) {
    clearTimeout(heatTimer.current);
    heatTimer.current = setTimeout(() => setHeatHour(Number(value)), 30);
  }

  const heatTime = plan
    ? new Date(new Date(plan.departure_iso).getTime() + heatHour * 3600 * 1000)
    : null;

  return (
    <div className="layout">
      <header>
        <h1>Weather-Aware Truck Routing</h1>
        <p>
          Three route options, weather sampled along each at the truck's ETA,
          risk scored with load-weight rules, best route recommended.
        </p>
      </header>

      <form className="panel" onSubmit={handlePlan}>
        <PlaceInput label="Origin" value={origin} onChange={setOrigin} placeholder="Chicago, IL" />
        <PlaceInput label="Destination" value={destination} onChange={setDestination} placeholder="Indianapolis, IN" />
        <label className="field">
          <span>Departure</span>
          <input type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} required />
        </label>
        <label className="field">
          <span>Load weight (lb)</span>
          <input type="number" min="0" max="200000" step="500" value={loadLb}
                 onChange={(e) => setLoadLb(e.target.value)} required />
        </label>
        <button className="primary" type="submit" disabled={loading}>
          {loading ? "Planning…" : "Plan routes"}
        </button>
      </form>

      {error && <div className="error" role="alert">{error}</div>}
      {loading && <div className="loading">Fetching routes and weather along the corridor…</div>}
      {plan?.note && <div className="note">{plan.note}</div>}

      <RouteMap
        plan={plan}
        selectedRouteId={selectedRouteId}
        onSelectRoute={selectRoute}
        heatHour={heatHour}
        showHeat={showHeat}
      />

      <div className="legend">
        {Object.entries(RISK_COLORS).map(([label, color]) => (
          <span key={label}><i style={{ background: color }} />{label}</span>
        ))}
      </div>

      {plan && (
        <>
          <div className="panel heat-controls">
            <label className="toggle">
              <input type="checkbox" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} />
              Weather-risk heatmap
            </label>
            <input
              type="range" min="0" max="48" step="1" defaultValue="0"
              disabled={!showHeat}
              onChange={(e) => handleHeatHour(e.target.value)}
              aria-label="Forecast hour offset"
            />
            <span className="heat-label">
              +{heatHour}h{heatTime ? ` — ${heatTime.toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}` : ""}
            </span>
          </div>

          <RouteCards plan={plan} selectedRouteId={selectedRouteId} onSelectRoute={selectRoute} />
          <p className="hint">
            Click a route card or line to inspect its checkpoints. Ranking: fewest
            No-Travel miles → fewest Severe miles → fewest High miles → lowest
            average risk → shortest drive time.
          </p>
        </>
      )}

      <footer>
        Routing © OpenStreetMap / OSRM · Weather by Open-Meteo · Built with React + Django
      </footer>
    </div>
  );
}
