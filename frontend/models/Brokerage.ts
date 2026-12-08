export interface BrokerageConnection {
  id: number;
  brokerage_slug: string;
  account_id: string | null;
  brokerage_name: string | null;
  account_name: string | null;
  account_number_masked: string | null;
  /** false = connected read-only (orders refused); null = not known yet. */
  can_trade?: boolean | null;
  is_active: boolean;
  token_expires_at: string | null;
  created_at: string;
}

export interface OAuthInitiateResponse {
  auth_url: string;
  state: string;
}

export interface OAuthCallbackPayload {
  code: string;
  state: string;
  brokerage_slug: string;
}

export interface SnapTradePortalResponse {
  portal_url: string;
}

export interface AccountBalance {
  connection_id: number;
  available_cash: string;
}

export interface Position {
  ticker: string;
  quantity: string;
  market_value: string;
  price: string | null;
}

/** The notice shown before linking a direct (user-present) brokerage login. */
export interface DirectConsent {
  broker: string;
  version: string;
  text: string;
  enabled: boolean;
}

export interface DirectLinkPayload {
  username: string;
  password: string;
  totp_secret?: string | null;
  code?: string | null;
  consent: boolean;
  consent_version: string;
}
