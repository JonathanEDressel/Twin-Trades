/** Admin operations views (read-only). Users appear by id and username only. */

export interface AdminUserRef {
  id: number;
  username: string | null;
}

export type BatchStatus =
  | 'previewed'
  | 'confirmed'
  | 'executing'
  | 'completed'
  | 'partial'
  | 'failed'
  | 'expired'
  | 'cancelled';

export interface AdminBatchSummary {
  id: number;
  kind: string;
  status: BatchStatus | string;
  user: AdminUserRef;
  portfolio_id: number | null;
  portfolio_name: string | null;
  brokerage_slug: string | null;
  amount: string | null;
  order_count: number;
  problem_count: number;
  created_at: string;
  confirmed_at: string | null;
  completed_at: string | null;
}

export interface PaginatedAdminBatches {
  batches: AdminBatchSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminBatchOrder {
  id: number;
  seq: number;
  ticker: string;
  action: string;
  units: string | null;
  notional: string | null;
  est_amount: string;
  status: string;
  block_reason: string | null;
  brokerage_slug: string | null;
  trade_status: string | null;
  trade_error: string | null;
  filled_units: string | null;
  filled_price: string | null;
}

export interface AdminBatchDetail extends AdminBatchSummary {
  expires_at: string;
  orders: AdminBatchOrder[];
}

export interface CountRow {
  key: string;
  count: number;
}

export interface AdminTradeSummary {
  days: number;
  batches_by_status: CountRow[];
  problems_by_reason: CountRow[];
  trades_by_status: CountRow[];
}

export interface FeatureSwitch {
  key: string;
  label: string;
  enabled: boolean;
}

export interface JobInfo {
  id: string;
  label: string;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_error: string | null;
}

export interface SystemCounts {
  users: number;
  active_users: number;
  active_subscriptions: number;
  portfolios: number;
  public_portfolios: number;
  open_drafts: number;
  pending_rebalances: number;
  trades_last_24h: number;
  failed_trades_last_24h: number;
  active_connections: number;
}

export interface AdminSystem {
  env: string;
  server_time: string;
  database_ok: boolean;
  price_provider: string;
  switches: FeatureSwitch[];
  jobs: JobInfo[];
  counts: SystemCounts;
  performance_portfolios: number;
  performance_last_computed_at: string | null;
  price_symbols: number;
  prices_last_fetched_at: string | null;
}

export interface BrokerageSlugStats {
  brokerage_slug: string;
  active: number;
  disconnected: number;
  users: number;
  trade_enabled: number;
}

export interface AdminConnectionRow {
  id: number;
  brokerage_slug: string;
  brokerage_name: string | null;
  account_number_masked: string | null;
  user: AdminUserRef;
  is_active: boolean;
  can_trade: boolean | null;
  created_at: string;
  revoked_at: string | null;
}

export interface AdminBrokerages {
  by_brokerage: BrokerageSlugStats[];
  recent: AdminConnectionRow[];
}

export interface AdminSettings {
  min_investment: string;
}
