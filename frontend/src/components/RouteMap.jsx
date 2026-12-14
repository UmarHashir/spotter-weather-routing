import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "leaflet.heat"; // registers L.heatLayer

export const ROUTE_COLORS = ["#2563eb", "#9333ea", "#0891b2"]; // blue, purple, teal
export const RISK_COLORS = {
  Low: "#16a34a",
  Moderate: "#eab308",
  High: "#f97316",
  Severe: "#dc2626",
  "No Travel": "#7f1d1d",
};

function formatEta(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short", hour: "numeric", minute: "2-digit",
    month: "short", day: "numeric",
  });
}

/** Leaflet map managed imperatively (refs + effects) rather than through
 *  react-leaflet: the heatmap layer and per-checkpoint markers update far
 *  more smoothly when we mutate Leaflet objects directly instead of
 *  re-rendering React trees on every slider tick. */
export default function RouteMap({ plan, selectedRouteId, onSelectRoute, heatHour, showHeat }) {
  const mapRef = useRef(null);
  const layersRef = useRef({ routes: null, checkpoints: null, heat: null });

  // Create the map once.
  useEffect(() => {
    if (mapRef.current) return;
    const map = L.map("map", { scrollWheelZoom: true }).setView([39.5, -98.35], 4);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 18,
    }).addTo(map);
    mapRef.current = map;
  }, []);

  // Draw routes + checkpoints whenever a new plan arrives.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !plan) return;
    const layers = layersRef.current;
    layers.routes?.remove();
    layers.checkpoints?.remove();

    const routeGroup = L.layerGroup();
    const checkpointGroup = L.layerGroup();
    const bounds = [];

    plan.routes.forEach((route) => {
      const isRecommended = route.id === plan.recommended_route_id;
      const line = L.polyline(route.geometry, {
        color: ROUTE_COLORS[route.id % ROUTE_COLORS.length],
        weight: isRecommended ? 6 : 4,
        opacity: isRecommended ? 0.95 : 0.55,
      }).addTo(routeGroup);
      line.on("click", () => onSelectRoute(route.id));
      line.bindTooltip(
        `${route.name}${isRecommended ? " ★ recommended" : ""} — ` +
        `${route.distance_mi} mi, ${Math.round(route.duration_min / 60 * 10) / 10} h`
      );
      bounds.push(...route.geometry);

      // Checkpoint markers only for the selected route keeps the map readable;
      // other routes still show as lines. Default selection = recommended.
      if (route.id === selectedRouteId) {
        route.checkpoints.forEach((cp) => {
          L.circleMarker([cp.lat, cp.lng], {
            radius: 7,
            color: "#fff",
            weight: 2,
            fillColor: RISK_COLORS[cp.risk],
            fillOpacity: 0.95,
          })
            .bindPopup(
              `<strong>Mile ${cp.miles_from_start}</strong> — ${cp.risk}<br/>` +
              `ETA: ${formatEta(cp.eta_iso)}<br/>` +
              `Wind: ${cp.wind_mph} mph<br/>` +
              `Rain: ${cp.rain_in_hr} in/hr<br/>` +
              `Snow: ${cp.snow_in_hr} in/hr`
            )
            .addTo(checkpointGroup);
        });
      }
    });

    // Origin / destination pins.
    L.marker([plan.origin.lat, plan.origin.lng]).bindPopup(`Origin: ${plan.origin.label}`).addTo(routeGroup);
    L.marker([plan.destination.lat, plan.destination.lng]).bindPopup(`Destination: ${plan.destination.label}`).addTo(routeGroup);

    routeGroup.addTo(map);
    checkpointGroup.addTo(map);
    layers.routes = routeGroup;
    layers.checkpoints = checkpointGroup;
    if (bounds.length) map.fitBounds(bounds, { padding: [30, 30] });
  }, [plan, selectedRouteId, onSelectRoute]);

  // Heatmap: intensities are precomputed server-side for hours 0-48, so the
  // slider just swaps point weights — no network, smooth at 60fps.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const layers = layersRef.current;
    if (!plan || !showHeat) {
      layers.heat?.remove();
      layers.heat = null;
      return;
    }
    const points = plan.heatmap_points
      .map((p) => [p.lat, p.lng, p.intensity[heatHour]])
      .filter((p) => p[2] > 0);
    if (layers.heat) {
      layers.heat.setLatLngs(points);
    } else {
      layers.heat = L.heatLayer(points, {
        radius: 35, blur: 25, maxZoom: 10, max: 1.0,
        gradient: { 0.25: "#eab308", 0.5: "#f97316", 0.75: "#dc2626", 1.0: "#7f1d1d" },
      }).addTo(map);
    }
  }, [plan, heatHour, showHeat]);

  return <div id="map" className="map" />;
}
