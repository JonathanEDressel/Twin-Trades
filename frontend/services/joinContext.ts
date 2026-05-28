/**
 * joinContext — module-level singleton that survives the OAuth browser redirect.
 *
 * When the user initiates a brokerage OAuth connection from inside the join flow,
 * we store the target portfolio ID here before opening the external browser.
 * After the OAuth callback lands, `oauth/callback.tsx` reads this value and
 * navigates back to `/join/<portfolioId>` instead of to Settings.
 *
 * We also store the pending brokerage slug here because Webull (and other
 * brokerages) only return `code` and `state` in the redirect — not the slug.
 * The callback screen reads this as a fallback when the slug is not in the URL.
 */

let _pendingJoinPortfolioId: number | null = null;
let _pendingSlug: string | null = null;

export function setPendingJoin(portfolioId: number | null): void {
  _pendingJoinPortfolioId = portfolioId;
}

export function getPendingJoin(): number | null {
  return _pendingJoinPortfolioId;
}

export function setPendingSlug(slug: string | null): void {
  _pendingSlug = slug;
}

export function getPendingSlug(): string | null {
  return _pendingSlug;
}
