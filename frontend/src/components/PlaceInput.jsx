import { useEffect, useRef, useState } from "react";
import { fetchSuggestions } from "../api.js";

/** Text input with debounced place autocomplete (via our Django proxy to
 *  Nominatim, so the browser never calls Nominatim directly). */
export default function PlaceInput({ label, value, onChange, placeholder }) {
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const timer = useRef(null);

  useEffect(() => () => clearTimeout(timer.current), []);

  function handleChange(text) {
    onChange(text);
    clearTimeout(timer.current);
    if (text.trim().length < 3) {
      setSuggestions([]);
      setOpen(false);
      return;
    }
    // Debounce: one request after 350ms of no typing (Nominatim is a free
    // community service; be polite).
    timer.current = setTimeout(async () => {
      const results = await fetchSuggestions(text.trim());
      setSuggestions(results);
      setOpen(results.length > 0);
    }, 350);
  }

  return (
    <label className="field">
      <span>{label}</span>
      <div className="place-input">
        <input
          value={value}
          placeholder={placeholder}
          onChange={(e) => handleChange(e.target.value)}
          onFocus={() => suggestions.length && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          autoComplete="off"
        />
        {open && (
          <ul className="suggestions">
            {suggestions.map((s, i) => (
              <li key={i} onMouseDown={() => { onChange(s.label); setOpen(false); }}>
                {s.label}
              </li>
            ))}
          </ul>
        )}
      </div>
    </label>
  );
}
