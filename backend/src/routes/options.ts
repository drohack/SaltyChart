import { Router } from 'express';
import { Prisma } from '@prisma/client';
import prisma from '../db';
import { requireAuth, AuthRequest } from '../middleware/auth';

const router = Router();

// Returned to a signed-in user who has no Settings row yet
const DEFAULT_OPTIONS = {
  theme: 'SYSTEM',
  titleLanguage: 'ENGLISH',
  videoAutoplay: true,
  hideFromCompare: false,
  nicknameUserSel: [],
  addWatchedTo: 'BOTTOM',
  addToListAt: 'BOTTOM'
}; 

/**
 * GET /api/options
 * Fetch user-specific display options.
 */
router.get('/', requireAuth, async (req: AuthRequest, res) => {
  const userId = req.userId!;
  // Use raw SELECT so we always retrieve every column even if Prisma client
  // types are out-of-sync with the actual DB schema (e.g. missing future
  // columns).
  const rows: any[] = await prisma.$queryRaw`
    SELECT * FROM "Settings" WHERE userId = ${userId} LIMIT 1;
  `;
  if (!rows || rows.length === 0) {
    // Return defaults if no record exists
    return res.json({ userId, ...DEFAULT_OPTIONS });
  }
  const s = rows[0];
  return res.json({
    ...s,
    nicknameUserSel: s.nicknameUserSel ? JSON.parse(s.nicknameUserSel) : [],
    subtitlePrefs: s.subtitlePrefs ? JSON.parse(s.subtitlePrefs) : undefined,
  });
});

/**
 * PUT /api/options
 * Update or create user-specific display options.
 */
router.put('/', requireAuth, async (req: AuthRequest, res) => {
  const userId = req.userId!;
  let { theme, titleLanguage, videoAutoplay, hideFromCompare, nicknameUserSel, addWatchedTo, addToListAt, subtitlePrefs } = req.body as {
    theme?: string;
    titleLanguage?: string;
    videoAutoplay?: boolean;
    hideFromCompare?: boolean;
    nicknameUserSel?: string[];
    addWatchedTo?: string;
    addToListAt?: string;
    subtitlePrefs?: object;
  };

  if (!Array.isArray(nicknameUserSel)) nicknameUserSel = [];
  if (!addWatchedTo) addWatchedTo = 'BOTTOM';
  // Anything but the two ends is a client bug; store the default rather than
  // a value Home would have to guess about.
  if (addToListAt !== 'TOP') addToListAt = 'BOTTOM';

  // Basic validation
  if (!theme || !titleLanguage || typeof videoAutoplay !== 'boolean' || typeof hideFromCompare !== 'boolean') {
    return res.status(400).json({ error: 'Invalid options payload', code: 'BAD_REQUEST' });
  }
  try {
    // Upsert *known* columns using Prisma, then update the nickname JSON,
    // addWatchedTo, addToListAt and subtitlePrefs separately via raw SQL - the columns the
    // raw-SQL bootstrap adds, written the same way they are created.
    const createData: Prisma.SettingsCreateInput = {
      theme, titleLanguage, videoAutoplay, hideFromCompare,
      user: { connect: { id: userId } }
    };
    const updateData: Prisma.SettingsUpdateInput = { theme, titleLanguage, videoAutoplay, hideFromCompare };

    await prisma.settings.upsert({
      where: { userId },
      create: createData,
      update: updateData
    });

    // Persist nicknameUserSel, addWatchedTo, addToListAt, subtitlePrefs via raw UPDATE
    await prisma.$executeRawUnsafe(
      `UPDATE "Settings" SET "nicknameUserSel" = ?, "addWatchedTo" = ?, "addToListAt" = ?, "subtitlePrefs" = ? WHERE "userId" = ?`,
      JSON.stringify(nicknameUserSel),
      addWatchedTo,
      addToListAt,
      subtitlePrefs ? JSON.stringify(subtitlePrefs) : null,
      userId
    );

    // Fetch fresh row to return
    const rows: any[] = await prisma.$queryRaw`
      SELECT * FROM "Settings" WHERE userId = ${userId} LIMIT 1;
    `;
    const s = rows[0];
    return res.json({
      ...s,
      nicknameUserSel,
      subtitlePrefs: s.subtitlePrefs ? JSON.parse(s.subtitlePrefs) : undefined,
    });
  } catch (err) {
    console.error('[options] failed to upsert settings', err);
    return res.status(500).json({ error: 'Failed to save options', code: 'SERVER_ERROR' });
  }
});

export default router;
