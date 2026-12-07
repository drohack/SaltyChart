/**
 * "How long ago" for the admin pages. Each page keeps the wording it has
 * always printed, so the style is chosen per call rather than unified:
 *
 * - `spaced`  just now / 5 min ago / 3 h ago / 2 d ago
 * - `compact` just now / 5 min ago / 3h ago / 2d ago
 * - `dated`   just now / 5 min ago / 3 h ago / then the date itself
 * - `days`    today / 1 day ago / 12 days ago / 3 months ago
 */
export type AgoStyle = 'spaced' | 'compact' | 'dated' | 'days';

const MINUTE = 60_000;
const DAY = 86_400_000;

/** `at` is epoch ms or an ISO string. */
export function ago(at: number | string, style: AgoStyle = 'spaced'): string {
  const t = typeof at === 'number' ? at : Date.parse(at);
  const elapsed = Date.now() - t;
  if (style === 'days') {
    const days = Math.floor(elapsed / DAY);
    if (days < 1) return 'today';
    if (days === 1) return '1 day ago';
    if (days < 60) return `${days} days ago`;
    return `${Math.floor(days / 30)} months ago`;
  }
  const mins = Math.round(elapsed / MINUTE);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const gap = style === 'compact' ? '' : ' ';
  const h = Math.round(mins / 60);
  if (h < 48) return `${h}${gap}h ago`;
  if (style === 'dated') return new Date(t).toLocaleDateString();
  return `${Math.round(h / 24)}${gap}d ago`;
}

/** `ago`'s forward twin, for "retries in ~...": in ~5 min / in ~3 h / in ~2 d. */
export function inAbout(ms: number): string {
  const m = Math.round((ms - Date.now()) / MINUTE);
  if (m < 60) return `in ~${Math.max(1, m)} min`;
  const h = Math.round(m / 60);
  if (h < 48) return `in ~${h} h`;
  return `in ~${Math.round(h / 24)} d`;
}
