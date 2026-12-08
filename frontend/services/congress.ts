import apiClient from '@/services/api/client';
import {
  CongressMember,
  CongressStatus,
  CreateTrackerPayload,
  DraftDetail,
  DraftSummary,
  TrackerGroup,
} from '@/models/Congress';

const base = '/admin/congress';

export async function fetchCongressStatus(): Promise<CongressStatus> {
  return (await apiClient.get<CongressStatus>(`${base}/status`)).data;
}

export async function requestCongressFetch(): Promise<void> {
  await apiClient.post(`${base}/fetch`);
}

export async function fetchCongressMembers(search?: string): Promise<CongressMember[]> {
  return (await apiClient.get<CongressMember[]>(`${base}/members`, { params: search ? { search } : {} })).data;
}

export async function fetchTrackerGroups(): Promise<TrackerGroup[]> {
  return (await apiClient.get<TrackerGroup[]>(`${base}/groups`)).data;
}

export async function createTracker(payload: CreateTrackerPayload): Promise<{ portfolio_id: number; draft_id: number | null }> {
  return (await apiClient.post(`${base}/trackers`, payload)).data;
}

export async function fetchDrafts(status: 'draft' | 'published' | 'discarded' = 'draft'): Promise<DraftSummary[]> {
  return (await apiClient.get<DraftSummary[]>(`${base}/drafts`, { params: { status } })).data;
}

export async function fetchDraft(id: number): Promise<DraftDetail> {
  return (await apiClient.get<DraftDetail>(`${base}/drafts/${id}`)).data;
}

/** Needs a step-up (the API client asks for the password). */
export async function publishDraft(id: number): Promise<{ message: string }> {
  return (await apiClient.post(`${base}/drafts/${id}/publish`)).data;
}

export async function discardDraft(id: number): Promise<{ message: string }> {
  return (await apiClient.post(`${base}/drafts/${id}/discard`)).data;
}
