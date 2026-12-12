import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import {
  BrokerageConnection,
  OAuthInitiateResponse,
  OAuthCallbackPayload,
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

/** Set the account's nickname; null or blank clears it. */
export async function renameBrokerage(id: number, nickname: string | null): Promise<BrokerageConnection> {
  const { data } = await apiClient.patch<BrokerageConnection>(endpoints.renameBrokerage(id), { nickname });
  return data;
}

export async function disconnectBrokerage(id: number): Promise<void> {
  await apiClient.delete(endpoints.disconnectBrokerage(id));
}

// ── Direct, user-present logins (Robinhood, Fidelity) ──────────────────────────────────

export async function fetchDirectConsent(broker: string): Promise<DirectConsent> {
  const { data } = await apiClient.get<DirectConsent>(endpoints.directConsent(broker));
  return data;
}

/** Link a direct login. The device key goes in a header and is never stored by the server. */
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
