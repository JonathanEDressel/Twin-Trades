/**
 * joinContext — remembers which portfolio's join flow started a brokerage
 * connection, so that if the provider's redirect arrives as a deep link
 * (oauth/callback.tsx) the user lands back in that join flow.
 */

let _pendingJoinPortfolioId: number | null = null;

export function setPendingJoin(portfolioId: number | null): void {
  _pendingJoinPortfolioId = portfolioId;
}

export function getPendingJoin(): number | null {
  return _pendingJoinPortfolioId;
}
