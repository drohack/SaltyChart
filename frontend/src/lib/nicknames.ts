// Other users' nicknames for one show, as Randomize's pane and Home's pop-up
// show them: only the people chosen under "Nicknames from" (the
// `selectedUsers` store), never yourself.
import { apiJson, QUICK } from './remote';

export interface Nickname {
  userName: string;
  nickname: string | null;
  rank: number | null;
}

/**
 * Whether anyone but `me` is chosen. When nobody is, there is nothing to show,
 * so the pane does not ask: the route sits behind the public-list rate limit
 * (`publicListLimiter`).
 */
export function wantsNicknames(selected: Set<string>, me: string | null): boolean {
  return [...selected].some((u) => u !== me);
}

/** The rows to show: the chosen users', without your own. */
export function chosenNicknames(rows: Nickname[], selected: Set<string>, me: string | null): Nickname[] {
  return rows.filter((n) => selected.has(n.userName) && n.userName !== me);
}

/** Everyone's nicknames for `mediaId`; [] when the request fails (apiJson logs it). */
export async function fetchNicknames(mediaId: number): Promise<Nickname[]> {
  try {
    return await apiJson<Nickname[]>(`/api/list/nicknames?mediaId=${mediaId}`, {}, {
      timeoutMs: QUICK, label: 'nicknames'
    });
  } catch {
    return [];
  }
}
