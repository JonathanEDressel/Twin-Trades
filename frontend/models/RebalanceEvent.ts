export interface RebalanceHoldingDiff {
  ticker: string;
  /** Target allocation after the rebalance. Null means the ticker was removed. */
  new_target_pct: string | null;
  /** Target allocation before the rebalance. Null means the ticker is newly added. */
  previous_target_pct: string | null;
}

export interface PendingRebalance {
  id: number;
  portfolio_id: number;
  deep_link: string | null;
  expires_at: string;
  holdings: RebalanceHoldingDiff[];
  created_at: string;
}

export interface ConfirmRebalanceResponse {
  event_id: number;
  status: string;
  message: string;
}
