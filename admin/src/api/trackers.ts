import type {
  CongressMember,
  CongressStatus,
  CreateFundTrackerPayload,
  CreateTrackerPayload,
  DraftDetail,
  DraftSummary,
  FundPreset,
  Sec13fStatus,
  TrackerGroup,
} from '@/models/Congress';
import { api } from './client';

const congress = '/admin/congress';
const sec13f = '/admin/sec13f';

export const fetchCongressStatus = () => api.get<CongressStatus>(`${congress}/status`);
export const requestCongressFetch = () => api.post<{ message: string }>(`${congress}/fetch`);
export const fetchCongressMembers = (search?: string) =>
  api.get<CongressMember[]>(`${congress}/members`, { params: { search: search?.trim() || undefined } });
export const fetchTrackerGroups = () => api.get<TrackerGroup[]>(`${congress}/groups`);
export const createTracker = (payload: CreateTrackerPayload) =>
  api.post<{ portfolio_id: number; draft_id: number | null }>(`${congress}/trackers`, payload);
export const fetchDrafts = (status: DraftSummary['status'] = 'draft') =>
  api.get<DraftSummary[]>(`${congress}/drafts`, { params: { status } });
export const fetchDraft = (id: number) => api.get<DraftDetail>(`${congress}/drafts/${id}`);
/** Step-up: publishing triggers every follower's rebalance. */
export const publishDraft = (id: number, s: { stepUpToken: string }) =>
  api.post<{ portfolio_id: number; message: string }>(`${congress}/drafts/${id}/publish`, undefined, s);
export const discardDraft = (id: number) => api.post<{ message: string }>(`${congress}/drafts/${id}/discard`);

export const fetchSec13fStatus = () => api.get<Sec13fStatus>(`${sec13f}/status`);
export const fetchFundPresets = () => api.get<FundPreset[]>(`${sec13f}/presets`);
export const requestSec13fFetch = () => api.post<{ message: string }>(`${sec13f}/fetch`);
export const createFundTracker = (payload: CreateFundTrackerPayload) =>
  api.post<{ portfolio_id: number; message: string }>(`${sec13f}/trackers`, payload);
