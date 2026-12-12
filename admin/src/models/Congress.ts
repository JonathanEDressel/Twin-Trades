/** Admin operations views (moved here from the mobile app). */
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
    kind?: 'fund';
    cik?: number;
    period?: string | null;
    positions_reported?: number;
    coverage_pct?: number;
  };
  followers: number;
  reviewed_at: string | null;
}

export interface Sec13fStatus {
  fetch_enabled: boolean;
  /** SEC_USER_AGENT is set on the server. */
  configured: boolean;
  figi_key: boolean;
  last_fetch_at: string | null;
  last_error: string | null;
  tracked: number;
}

export interface FundPreset {
  cik: number;
  label: string;
}

export interface CreateFundTrackerPayload {
  cik: number;
  name?: string;
  description?: string;
  max_positions?: number;
}
