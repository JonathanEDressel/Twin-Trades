export type SubscriptionPlan = 'monthly' | 'annual' | 'lifetime';
export type SubscriptionStatus = 'active' | 'expired' | 'cancelled' | 'grace_period';

export type SubscriptionStore = 'apple' | 'google';

export interface Subscription {
  id: number;
  plan: SubscriptionPlan;
  status: SubscriptionStatus;
  /** Where it was bought; null for subscription-exempt accounts. */
  store?: SubscriptionStore | null;
  apple_transaction_id?: string | null;
  amount_paid: string;
  currency: string;
  expires_at: string | null;
  created_at: string;
  product_id?: string | null;
  /** Portfolios this plan covers; null = unlimited. */
  portfolio_slots?: number | null;
}

/** Only 'unlimited' is on sale; limited tiers may come back later. */
export type PlanTier = 'starter' | 'plus' | 'unlimited';

export interface PlanOption {
  product_id: string;
  tier: PlanTier;
  tier_name: string;
  plan: SubscriptionPlan;
  price: string;
  slots: number | null;
}

export interface Entitlement {
  active: boolean;
  tier: PlanTier | null;
  tier_name: string | null;
  /** null = unlimited */
  slots: number | null;
  used: number;
  /** How many portfolios to let go of after a downgrade. */
  over_limit: number;
  exempt: boolean;
  renews_to_tier: PlanTier | null;
}

export interface KeepPortfoliosResult {
  kept: number[];
  left: { id: number; name: string | null }[];
}

export interface VerifyApplePayload {
  transaction_id: string;
  product_id?: string;
}

export interface VerifyGooglePayload {
  purchase_token: string;
  product_id: string;
}

/** Ties a store purchase to this account (Google obfuscatedAccountId, Apple appAccountToken). */
export interface StoreAccountToken {
  google_account_id: string;
  apple_app_account_token: string;
}

export type BillingEventType =
  | 'payment_success'
  | 'payment_failed'
  | 'renewal'
  | 'refund'
  | 'cancellation';

export interface BillingEvent {
  id: number;
  event_type: BillingEventType;
  amount: string;
  currency: string;
  store?: SubscriptionStore | null;
  apple_transaction_id?: string | null;
  google_order_id?: string | null;
  occurred_at: string;
}

export interface PaginatedBillingHistoryResponse {
  events: BillingEvent[];
  total: number;
  page: number;
  page_size: number;
}
