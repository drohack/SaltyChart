// AniList relation edges as Home's grid shows them: a badge per family kind,
// and the test behind the "Hide sequels" toggle. Pure, so it is unit-tested
// (tests/relations.test.ts).

/** Relation type -> badge text. `ADULT` is the 18+ badge, not a relation. */
export const TAG_LABELS: Record<string, string> = {
  SEQUEL: 'Sequel',
  PREQUEL: 'Prequel',
  SIDE_STORY: 'Side-story',
  // AniList sends SPIN_OFF. SPINOFF stays so a spelling change upstream cannot
  // quietly drop the badge again.
  SPIN_OFF: 'Spin-off',
  SPINOFF: 'Spin-off',
  ADULT: '18+',
};

type Edge = { relationType?: string | null } | null;
type Relations = { edges?: Edge[] | null } | null | undefined;

/** The family kinds among a show's relations, each once, in edge order. */
export function relationTags(rel: Relations): string[] {
  if (!rel?.edges) return [];
  const uniq: string[] = [];
  for (const edge of rel.edges) {
    const t = edge?.relationType;
    if (t && TAG_LABELS[t] && !uniq.includes(t)) uniq.push(t);
  }
  return uniq;
}

/** What "Hide sequels" hides: any family link at all, including a first season that has a sequel. */
export function isSequel(show: { relations?: Relations }): boolean {
  return relationTags(show.relations).length > 0;
}
