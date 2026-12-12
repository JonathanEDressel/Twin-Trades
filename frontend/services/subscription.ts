import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import {
  Entitlement,
  KeepPortfoliosResult,
  PaginatedBillingHistoryResponse,
  PlanOption,
  StoreAccountToken,
  Subscription,
  VerifyApplePayload,
  VerifyGooglePayload,
} from '@/models/Subscription';

export async function fetchPlans(): Promise<PlanOption[]> {
  const { data } = await apiClient.get<PlanOption[]>(endpoints.subscriptionPlans());
  return data;
}

export async function fetchEntitlement(): Promise<Entitlement> {
  const { data } = await apiClient.get<Entitlement>(endpoints.entitlement());
  return data;
}

/** After a downgrade: keep these portfolios and stop following the rest (nothing is sold). */
export async function keepPortfolios(portfolioIds: number[]): Promise<KeepPortfoliosResult> {
  const { data } = await apiClient.post<KeepPortfoliosResult>(endpoints.keepPortfolios(), {
    portfolio_ids: portfolioIds,
  });
  return data;
}

export async function fetchSubscriptionStatus(): Promise<Subscription | null> {
  const { data } = await apiClient.get<Subscription | null>(endpoints.subscriptionStatus());
  return data;
}

export async function verifyApplePurchase(payload: VerifyApplePayload): Promise<Subscription> {
  const { data } = await apiClient.post<Subscription>(endpoints.verifyApple(), payload);
  return data;
}

export async function verifyGooglePurchase(payload: VerifyGooglePayload): Promise<Subscription> {
  const { data } = await apiClient.post<Subscription>(endpoints.verifyGoogle(), payload);
  return data;
}

export async function fetchStoreAccountToken(): Promise<StoreAccountToken> {
  const { data } = await apiClient.get<StoreAccountToken>(endpoints.storeAccountToken());
  return data;
}

export async function cancelSubscription(): Promise<Subscription> {
  const { data } = await apiClient.post<Subscription>(endpoints.cancelSubscription());
  return data;
}

export async function fetchBillingHistory(
  page = 1,
  pageSize = 20,
): Promise<PaginatedBillingHistoryResponse> {
  const { data } = await apiClient.get<PaginatedBillingHistoryResponse>(
    endpoints.billingHistory(page, pageSize),
  );
  return data;
}
