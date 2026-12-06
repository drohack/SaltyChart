// How a show is named on screen. Every surface - Home's grid, My List and
// pop-up, Randomize's wheel, lists and pane, the expanded ranking, Compare -
// goes through these, so the title-language option means the same everywhere.

export interface Titles {
  english?: string | null;
  romaji?: string | null;
  native?: string | null;
}

/**
 * The title in `lang` ('ENGLISH' | 'ROMAJI' | 'NATIVE'), falling back to
 * English, then romaji, then native. Many shows have no English title until
 * they air, so the fallback is the common case, not an edge.
 */
export function titleIn(t: Titles | null | undefined, lang: string): string {
  if (!t) return '';
  if (lang === 'ROMAJI') return t.romaji || t.english || t.native || '';
  if (lang === 'NATIVE') return t.native || t.english || t.romaji || '';
  return t.english || t.romaji || t.native || '';
}

/** What a list shows for a show: the viewer's own name for it, else its title in `lang`. */
export function displayTitle(
  item: { customName?: string | null; title?: Titles | null } | null | undefined,
  lang: string
): string {
  return item?.customName || titleIn(item?.title, lang);
}
