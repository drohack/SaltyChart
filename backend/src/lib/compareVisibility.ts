import type { Prisma } from '@prisma/client';

/**
 * A user who opted out of Compare (`Settings.hideFromCompare`) must not leak
 * through any unauthenticated endpoint. Visible means no settings row, or
 * hideFromCompare false. Spread it into a `User` where clause.
 */
export const notHiddenFromCompare = {
  OR: [{ settings: { hideFromCompare: false } }, { settings: null }],
} satisfies Prisma.UserWhereInput;
