import rateLimit from 'express-rate-limit';

/**
 * Every limiter is off on a dev server (NODE_ENV `development` or unset), so
 * the parallel pre-deploy suite and rapid test signups don't trip it.
 * `NODE_ENV=test` and `production` both enforce.
 */
export const isDevEnv = process.env.NODE_ENV === 'development' || !process.env.NODE_ENV;

/** A per-IP limit of `max` requests a minute, answered in the API's error shape. */
export function perMinuteLimiter(max: number) {
  return rateLimit({
    windowMs: 60_000,
    max,
    message: { error: 'Too many requests, please slow down.', code: 'RATE_LIMITED' },
    standardHeaders: true,
    legacyHeaders: false,
    skip: () => isDevEnv,
  });
}
