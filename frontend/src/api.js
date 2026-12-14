// Thin API client. All third-party calls (routing/geocoding/weather) happen
// in the Django backend; the frontend only talks to our own API.
const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

export async function fetchSuggestions(query) {
  const res = await fetch(`${API_BASE}/api/geocode?q=${encodeURIComponent(query)}`);
  if (!res.ok) return [];
  const data = await res.json();
  return data.suggestions || [];
}

export async function planTrip({ origin, destination, departureIso, loadLb }) {
  const res = await fetch(`${API_BASE}/api/plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      origin,
      destination,
      departure_iso: departureIso,
      load_lb: loadLb,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}
