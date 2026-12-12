export interface PortfolioHolding {
  id: number;
  ticker: string;
  target_pct: string;
}

export interface PortfolioHoldingHistory {
  id: number;
  ticker: string;
  change_type: 'added' | 'removed' | 'changed';
  target_pct: string;
  old_target_pct: string | null;
  changed_at: string;
}

export interface Portfolio {
  id: number;
  name: string;
  description: string | null;
  icon_url: string | null;
  is_active: boolean;
  total_return_pct: string | null;
  return_1w: string | null;
  return_1m: string | null;
  return_3m: string | null;
  return_6m: string | null;
  return_1y: string | null;
  return_3y: string | null;
  holdings: PortfolioHolding[];
  created_at: string;
  user_count?: number;
  /** Where the allocation comes from. Trackers follow public filings. */
  source?: PortfolioSource;
  tracker?: TrackerInfo | null;
  /** Detail only: the least needed to start a copy (decimal string). */
  min_investment?: string | null;
  /** Detail only: the signed-in user's own copies. */
  my_copies?: MyCopy[];
  /** Detail only: what members have put in, to the nearest $1,000; only above $50,000. */
  community_invested?: string | null;
}

export interface MyCopy {
  membership_id: number;
  brokerage_connection_id: number | null;
  /** For the broker's logo. */
  brokerage_slug?: string | null;
  /** The user's nickname for the account, else broker, account name and last 4. */
  account_label: string | null;
  /** Net dollars put in (start + adds; older copies may include past withdrawals); null for very old copies. */
  allocated_amount: string | null;
  cost_basis: string;
  positions: number;
  joined_at: string;
}

export type PortfolioSource = 'curated' | 'congress' | 'sec13f';

export interface TrackerInfo {
  kind: 'member' | 'group' | 'fund';
  label: string;
  party: string | null;
  chamber: string | null;
  state: string | null;
  /** Relative API path; use apiAssetUrl(). */
  photo_url: string | null;
  last_disclosed: string | null;
  /** Funds: the quarter end the 13F holdings are as of. */
  period: string | null;
  avg_lag_days: number | null;
  members_used: number | null;
  trade_count: number | null;
  window_months: number | null;
  max_positions: number | null;
  updated_at: string | null;
  disclaimer: string;
  data_limits: string;
}

export interface AdminPortfolio extends Portfolio {
  holding_history: PortfolioHoldingHistory[];
  user_count: number;
  total_invested: string;
}

export interface CreatePortfolioPayload {
  name: string;
  description?: string;
  icon_url?: string;
}

export interface UpdatePortfolioPayload {
  name?: string;
  description?: string;
  icon_url?: string;
}

export interface UpdateHoldingsPayload {
  holdings: { ticker: string; target_pct: string }[];
}

export interface JoinPortfolioPayload {
  portfolio_id: number;
  brokerage_connection_id?: number;
}

export interface PaginatedPortfolios {
  portfolios: Portfolio[];
  total: number;
  page: number;
  page_size: number;
}

export interface PaginatedAdminPortfolios {
  portfolios: AdminPortfolio[];
  total: number;
  page: number;
  page_size: number;
}
