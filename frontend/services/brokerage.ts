import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import {
  BrokerageConnection,
  OAuthInitiateResponse,
  OAuthCallbackPayload,
  SnapTradePortalResponse,
  AccountBalance,
  Position,
  DirectConsent,
  DirectLinkPayload,
} from '@/models/Brokerage';

export async function fetchAvailableBrokerages(): Promise<string[]> {
  const { data } = await apiClient.get<string[]>(endpoints.availableBrokerages());
  return data;
}

export async function fetchBrokerageConnections(): Promise<BrokerageConnection[]> {
  const { data } = await apiClient.get<BrokerageConnection[]>(endpoints.brokerageConnections());
  return data;
}

export async function initiateOAuth(slug: string): Promise<OAuthInitiateResponse> {
  const { data } = await apiClient.post<OAuthInitiateResponse>(endpoints.initiateOAuth(slug), {
    brokerage_slug: slug,
  });
  return data;
}

export async function handleOAuthCallback(
  payload: OAuthCallbackPayload
): Promise<BrokerageConnection> {
  const { data } = await apiClient.post<BrokerageConnection>(endpoints.oauthCallback(), payload);
  return data;
}

export async function disconnectBrokerage(id: number): Promise<void> {
  await apiClient.delete(endpoints.disconnectBrokerage(id));
}

// ── SnapTrade ────────────────────────────────────────────────────────────────

/** Generate a fresh hosted Connection Portal URL to link a brokerage account. */
export async function openSnapTradePortal(): Promise<SnapTradePortalResponse> {
  const { data } = await apiClient.post<SnapTradePortalResponse>(endpoints.snapTradePortal());
  return data;
}

/** A portal link that re-authorises a read-only account with trading access (step-up). */
export async function openEnableTradingPortal(connectionId: number): Promise<SnapTradePortalResponse> {
  const { data } = await apiClient.post<SnapTradePortalResponse>(endpoints.snapTradeEnableTrading(connectionId));
  return data;
}

/** Pull and persist all SnapTrade-connected brokerage accounts for the user. */
export async function syncSnapTradeAccounts(): Promise<BrokerageConnection[]> {
  const { data } = await apiClient.post<BrokerageConnection[]>(endpoints.syncSnapTradeAccounts());
  return data;
}

/** Live available cash for a connected account (never cached). */
export async function fetchBrokerageBalance(connectionId: number): Promise<AccountBalance> {
  const { data } = await apiClient.get<AccountBalance>(endpoints.brokerageBalance(connectionId));
  return data;
}

export async function fetchBrokeragePositions(connectionId: number): Promise<Position[]> {
  const { data } = await apiClient.get<Position[]>(endpoints.brokeragePositions(connectionId));
  return data;
}

// ── Direct, user-present logins (Fidelity) ──────────────────────────────────

export async function fetchDirectConsent(broker: string): Promise<DirectConsent> {
  const { data } = await apiClient.get<DirectConsent>(endpoints.directConsent(broker));
  return data;
}

/** Link a direct login (step-up). The device key goes in a header and is never stored by the server. */
export async function linkDirectLogin(
  broker: string,
  payload: DirectLinkPayload,
  deviceKey: string,
): Promise<BrokerageConnection[]> {
  const { data } = await apiClient.post<BrokerageConnection[]>(endpoints.directLink(broker), payload, {
    headers: { 'X-Device-Key': deviceKey },
  });
  return data;
}
