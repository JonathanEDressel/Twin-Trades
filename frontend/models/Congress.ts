export interface CongressMember {
  id: number;
  name: string;
  party: string | null;
  chamber: 'house' | 'senate';
  state: string | null;
  district: number | null;
  title: string | null;
  photo_url: string | null;
  trade_count: number;
  last_disclosed: string | null;
  last_traded: string | null;
}

export interface TrackerGroup {
  key: string;
  label: string;
}

export interface CongressStatus {
  fetch_enabled: boolean;
  senate_enabled: boolean;
  last_fetch_at: string | null;
  last_error: string | null;
  open_drafts: number;
}

export interface CreateTrackerPayload {
  source_type: 'member' | 'group';
  source_key: string;
  name?: string;
  description?: string;
  max_positions?: number;
}

export type DraftChange = 'added' | 'removed' | 'changed' | 'same';

export interface DraftSummary {
  id: number;
  portfolio_id: number;
  portfolio_name: string;
  portfolio_is_active: boolean;
  status: 'draft' | 'published' | 'discarded';
  created_at: string;
  positions: number;
  changes: number;
  warnings: number;
}

export interface DraftDetail extends DraftSummary {
  holdings: { ticker: string; target_pct: string; asset_name: string; trades: number; holders: number }[];
  diff: { ticker: string; current_pct: string | null; new_pct: string | null; change: DraftChange }[];
  warning_list: { code: string; text: string }[];
  method: {
    label?: string;
    members_used?: number;
    trade_count?: number;
    last_disclosed?: string | null;
    avg_lag_days?: number | null;
    window_months?: number;
    max_positions?: number;
    anchor?: string;
  };
  followers: number;
  reviewed_at: string | null;
}
