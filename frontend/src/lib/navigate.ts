/**
 * Client-side navigation. `App.svelte`'s router follows `popstate` only, so a
 * route change is a history entry plus that event; a plain `<a href>` would
 * reload the page and drop the lazily loaded chunks. Navigating to the page
 * already shown does nothing.
 */
export function navigate(path: string, { replace = false }: { replace?: boolean } = {}): void {
  if (window.location.pathname === path) return;
  if (replace) history.replaceState({}, '', path);
  else history.pushState({}, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}
