export type SubscriptionPlan = 'monthly' | 'annual' | 'lifetime';
export type SubscriptionStatus = 'active' | 'expired' | 'cancelled' | 'grace_period';

export interface Subscription {
  id: number;
  plan: SubscriptionPlan;
  status: SubscriptionStatus;
  apple_transaction_id: string;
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
  apple_transaction_id: string | null;
  occurred_at: string;
}

export interface PaginatedBillingHistoryResponse {
  events: BillingEvent[];
  total: number;
  page: number;
  page_size: number;
}
