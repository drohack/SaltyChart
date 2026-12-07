// How a subtitle cue is painted from the viewer's subtitle prefs. The trailer
// player's overlay and the settings panel's preview both use these, so the
// preview shows exactly what the overlay will draw.

/** `#rrggbb` -> `r, g, b`, for an `rgba(...)` whose alpha is a separate pref. */
export function hexToRgb(hex: string): string {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `${r}, ${g}, ${b}`;
}

/** The `text-shadow` declaration for a `textBorder` pref; '' for none or an unknown value. */
export function textBorderStyle(border: string): string {
  if (border === 'light') return 'text-shadow: 1px 1px 1px rgba(0,0,0,0.5), -1px -1px 1px rgba(0,0,0,0.5);';
  if (border === 'medium') return 'text-shadow: 1px 1px 2px rgba(0,0,0,0.8), -1px -1px 2px rgba(0,0,0,0.8), 0 0 4px rgba(0,0,0,0.5);';
  if (border === 'heavy') return 'text-shadow: 2px 2px 4px #000, -2px -2px 4px #000, 0 0 6px rgba(0,0,0,0.9);';
  if (border === 'drop-shadow') return 'text-shadow: 3px 3px 4px rgba(0,0,0,0.9);';
  if (border === 'glow') return 'text-shadow: 0 0 6px rgba(255,255,255,0.8), 0 0 12px rgba(255,255,255,0.4);';
  return '';
}
