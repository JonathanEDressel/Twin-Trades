export interface BrokerageConnection {
  id: number;
  brokerage_slug: string;
  account_id: string | null;
  brokerage_name: string | null;
  /** The user's own name for the account ("Roth IRA"); null = not set. */
  nickname?: string | null;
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
  /** Robinhood: the sealed step state from a 409, sent back with the code. */
  pending?: string | null;
  consent: boolean;
  consent_version: string;
}
