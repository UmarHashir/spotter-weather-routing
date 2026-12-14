import { ROUTE_COLORS, RISK_COLORS } from "./RouteMap.jsx";

function hours(min) {
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

/** One card per route, best-first (plan.ranking), recommended highlighted.
 *  Clicking a card selects that route's checkpoints on the map. */
export default function RouteCards({ plan, selectedRouteId, onSelectRoute }) {
  return (
    <div className="cards">
      {plan.ranking.map((routeId, rank) => {
        const route = plan.routes[routeId];
        const s = route.summary;
        const recommended = routeId === plan.recommended_route_id;
        return (
          <button
            key={route.id}
            className={`card${recommended ? " recommended" : ""}${route.id === selectedRouteId ? " selected" : ""}`}
            onClick={() => onSelectRoute(route.id)}
            style={{ borderTopColor: ROUTE_COLORS[route.id % ROUTE_COLORS.length] }}
          >
            <div className="card-head">
              <strong>{route.name}</strong>
              {recommended && <span className="badge">★ Recommended</span>}
              <span className="rank">#{rank + 1}</span>
            </div>
            <div className="card-main">
              {route.distance_mi} mi · {hours(route.duration_min)} drive
            </div>
            <ul className="card-stats">
              <li><i style={{ background: RISK_COLORS["No Travel"] }} />No-Travel miles: <b>{s.no_travel_mi}</b></li>
              <li><i style={{ background: RISK_COLORS.Severe }} />Severe miles: <b>{s.severe_mi}</b></li>
              <li><i style={{ background: RISK_COLORS.High }} />High miles: <b>{s.high_mi}</b></li>
              <li>Average risk: <b>{s.avg_risk}</b> / 4</li>
              <li>Weather sampled every {route.spacing_mi} mi ({route.checkpoints.length} checkpoints)</li>
            </ul>
          </button>
        );
      })}
    </div>
  );
}
