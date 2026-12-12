/** Admin-only types (moved here from the mobile app). Shared types come from @shared/models. */
import type { UserRole } from '@shared/models/User';
import type { Portfolio, PortfolioHoldingHistory } from '@shared/models/Portfolio';

export type Store = 'apple' | 'google';

export interface ChangeLogEntry {
  id: number;
  actor_id: number | null;
  entity_type: string;
  entity_id: number | null;
  action: string;
  detail: string | null;
  created_at: string;
}

export interface PaginatedChangelog {
  entries: ChangeLogEntry[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminUserUpdate {
  role?: UserRole;
  is_active?: boolean;
  subscription_exempt?: boolean;
  sim_trading_enabled?: boolean;
  live_trading_enabled?: boolean; // site admins only
  username?: string;
  email?: string;
  display_name?: string;
  password?: string;
  reset_mfa?: boolean; // site admins only
}

/** A row in the user list. `email` is masked by the server (j***@e***.com). */
export interface AdminUser {
  id: number;
  email: string;
  username: string;
  display_name: string | null;
  avatar_url: string | null;
  role: UserRole;
  is_active: boolean;
  subscription_exempt: boolean;
  sim_trading_enabled: boolean;
  live_trading_enabled?: boolean;
  mfa_enabled?: boolean;
  created_at: string;
  deleted_at?: string | null;
  subscription_status: string | null;
  subscription_plan: string | null;
  subscription_store?: Store | null;
  portfolio_count: number;
  invested_amount: string;
}

export interface AdminFollowedPortfolio {
  portfolio_id: number;
  name: string;
  copies: number;
  joined_at: string;
}

/** One account: full email and phone. */
export interface AdminUserDetail extends AdminUser {
  phone_number: string | null;
  must_change_password: boolean;
  portfolios: AdminFollowedPortfolio[];
}

export interface PaginatedUsers {
  users: AdminUser[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminBillingEvent {
  id: number;
  event_type: string;
  amount: string;
  currency: string;
  store: Store | null;
  occurred_at: string;
}

export interface AdminBillingHistory {
  events: AdminBillingEvent[];
  total: number;
  page: number;
  page_size: number;
}

export interface CancelSubscriptionResult {
  message: string;
  store: Store | null;
  expires_at: string | null;
}

export interface ErrorLog {
  id: number;
  path: string | null;
  method: string | null;
  status_code: number | null;
  /** Exception type and request id only (never the exception text). */
  message: string;
  /** Stack frames, redacted. */
  traceback: string | null;
  created_at: string;
}

export interface PaginatedLogs {
  logs: ErrorLog[];
  total: number;
  page: number;
  page_size: number;
}

export interface RevenueStats {
  total_revenue: string;
  monthly_revenue: string;
  active_subscriptions: number;
  plan_breakdown: Record<string, number>;
}

export interface AdminPortfolio extends Portfolio {
  holding_history: PortfolioHoldingHistory[];
  user_count: number;
  total_invested: string;
}

export interface PaginatedAdminPortfolios {
  portfolios: AdminPortfolio[];
  total: number;
  page: number;
  page_size: number;
}

export interface CreatePortfolioPayload {
  name: string;
  description?: string;
  icon_url?: string;
}

export type UpdatePortfolioPayload = Partial<CreatePortfolioPayload>;

export interface HoldingInput {
  ticker: string;
  target_pct: string;
}
