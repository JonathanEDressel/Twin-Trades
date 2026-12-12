// Swipe-to-commit: the backend's /trades/preview and /trades/confirm shapes.
// Money and share amounts arrive as decimal strings; never do math on them as floats
// beyond display formatting.

/** `withdraw` is history only: the server refuses new withdrawals. */
export type TradeBatchKind = 'initial_buy' | 'rebalance' | 'full_sell' | 'add_funds' | 'withdraw';

export interface PreviewRequest {
  kind: TradeBatchKind;
  portfolio_id?: number;
  rebalance_event_id?: number;
  brokerage_connection_id?: number;
  /** Decimal string, e.g. "250.00". Required for initial_buy, add_funds and withdraw. */
  amount?: string;
}

export interface PreviewOrder {
  ticker: string;
  action: 'buy' | 'sell';
  units: string | null;
  notional: string | null;
  est_price: string | null;
  est_amount: string;
  account_label: string;
  /** The simulated (test) broker: its fill animation is paced slower. */
  simulated?: boolean;
  /** For the broker's logo. */
  brokerage_slug?: string | null;
}

export interface PreviewCheck {
  ok: boolean;
  text: string;
  /** Blocking failures stop the batch; non-blocking ones are warnings. */
  blocking: boolean;
  code: string | null;
}

export interface TradePreview {
  kind: TradeBatchKind;
  portfolio_id: number | null;
  portfolio_name: string | null;
  /** Null when a blocking check failed: there is nothing to confirm. */
  batch_token: string | null;
  /** Set with a token: the app polls this batch's receipt while it's placed, to show progress. */
  batch_id?: number | null;
  expires_in: number;
  orders: PreviewOrder[];
  checks: PreviewCheck[];
  dropped: { ticker: string; reason: string }[];
  total_buy: string;
  total_sell: string;
  disclaimer: string;
  acknowledgement: string;
  disclaimer_version: string;
  /** An account here only trades while you approve: send the phone's device key. */
  needs_device_key?: boolean;
}

export type BatchOrderStatus =
  | 'planned'
  | 'submitting'
  | 'submitted'
  | 'filled'
  | 'deferred'
  | 'blocked'
  | 'failed'
  | 'cancelled';

export interface ReceiptOrder {
  ticker: string;
  action: 'buy' | 'sell';
  units: string | null;
  notional: string | null;
  est_amount: string;
  status: BatchOrderStatus;
  reason: string | null;
}

export interface TradeReceipt {
  batch_id: number;
  kind: TradeBatchKind;
  status: string;
  confirmed_at: string | null;
  orders: ReceiptOrder[];
  message: string;
}

export interface TradingSettings {
  live_trading_enabled: boolean;
  /** Set by an admin; read-only for the user. */
  sim_trading_enabled: boolean;
}

