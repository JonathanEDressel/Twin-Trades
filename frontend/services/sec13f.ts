import apiClient from '@/services/api/client';
import { CreateFundTrackerPayload, FundPreset, Sec13fStatus } from '@/models/Congress';

const base = '/admin/sec13f';

export async function fetchSec13fStatus(): Promise<Sec13fStatus> {
  return (await apiClient.get<Sec13fStatus>(`${base}/status`)).data;
}

export async function fetchFundPresets(): Promise<FundPreset[]> {
  return (await apiClient.get<FundPreset[]>(`${base}/presets`)).data;
}

export async function requestSec13fFetch(): Promise<void> {
  await apiClient.post(`${base}/fetch`);
}

/** The draft arrives after the server fetches the fund's filing. */
export async function createFundTracker(payload: CreateFundTrackerPayload): Promise<{ portfolio_id: number; message: string }> {
  return (await apiClient.post(`${base}/trackers`, payload)).data;
}
