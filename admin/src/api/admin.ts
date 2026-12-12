import type { User } from '@shared/models/User';
import type {
  AdminBillingHistory,
  AdminPortfolio,
  AdminUserDetail,
  AdminUserUpdate,
  CancelSubscriptionResult,
  CreatePortfolioPayload,
  HoldingInput,
  PaginatedAdminPortfolios,
  PaginatedChangelog,
  PaginatedLogs,
  PaginatedUsers,
  RevenueStats,
  UpdatePortfolioPayload,
} from '@/models/Admin';
import type {
  AdminBatchDetail,
  AdminBrokerages,
  AdminSettings,
  AdminSubscriptions,
  AdminSystem,
  AdminTradeSummary,
  PaginatedAdminBatches,
  PaginatedAdminRebalances,
} from '@/models/AdminOps';
import { httpsOnly } from '@/lib/format';
import { api } from './client';

/** Actions marked "step-up" need a fresh authenticator code (X-Step-Up-Token, single use). */
type StepUp = { stepUpToken: string };

const safeIcon = <T extends { icon_url?: string | null }>(p: T): T => ({ ...p, icon_url: httpsOnly(p.icon_url) });

// ── Users ────────────────────────────────────────────────────────────────────

export interface UserQuery {
  page: number;
  pageSize: number;
  search?: string;
  sortBy?: string;
  sortOrder?: 'asc' | 'desc';
  deleted?: boolean;
}

export const fetchUsers = (q: UserQuery) =>
  api.get<PaginatedUsers>('/admin/users', {
    params: {
      page: q.page,
      page_size: q.pageSize,
      search: q.search?.trim() || undefined,
      sort_by: q.sortBy ?? 'created_at',
      sort_order: q.sortOrder ?? 'desc',
      deleted: q.deleted || undefined,
    },
  });
export const fetchUser = (id: number) => api.get<AdminUserDetail>(`/admin/users/${id}`);
export const updateUser = (id: number, payload: AdminUserUpdate, s: StepUp) =>
  api.patch<User>(`/admin/users/${id}`, payload, s);
export const deleteUser = (id: number, s: StepUp) => api.delete<void>(`/admin/users/${id}`, s);
export const exportUser = (id: number, s: StepUp) => api.get<Record<string, unknown>>(`/admin/users/${id}/export`, s);
export const eraseUser = (id: number, s: StepUp) => api.post<void>(`/admin/users/${id}/erase`, undefined, s);
export const fetchBillingHistory = (id: number, page = 1, pageSize = 20) =>
  api.get<AdminBillingHistory>(`/admin/users/${id}/billing-history`, { params: { page, page_size: pageSize } });
export const cancelSubscription = (id: number, s: StepUp) =>
  api.post<CancelSubscriptionResult>(`/admin/users/${id}/subscription/cancel`, undefined, s);

// ── Portfolios ───────────────────────────────────────────────────────────────

export const fetchPortfolios = async (page: number, pageSize = 20) => {
  const data = await api.get<PaginatedAdminPortfolios>('/admin/portfolios', { params: { page, page_size: pageSize } });
  return { ...data, portfolios: data.portfolios.map(safeIcon) };
};
export const fetchPortfolio = async (id: number) => safeIcon(await api.get<AdminPortfolio>(`/admin/portfolios/${id}`));
export const createPortfolio = (payload: CreatePortfolioPayload) => api.post<AdminPortfolio>('/admin/portfolios', payload);
export const updatePortfolio = (id: number, payload: UpdatePortfolioPayload) =>
  api.patch<AdminPortfolio>(`/admin/portfolios/${id}`, payload);
export const togglePortfolio = (id: number) => api.patch<AdminPortfolio>(`/admin/portfolios/${id}/toggle`);
export const deletePortfolio = (id: number, s: StepUp) => api.delete<void>(`/admin/portfolios/${id}`, s);
export const updateHoldings = (id: number, holdings: HoldingInput[], s: StepUp) =>
  api.put<AdminPortfolio>(`/admin/portfolios/${id}/holdings`, { holdings }, s);
export const removeUserFromPortfolio = (portfolioId: number, userId: number, s: StepUp) =>
  api.delete<void>(`/admin/portfolios/${portfolioId}/users/${userId}`, s);

// ── Operations ───────────────────────────────────────────────────────────────

export const fetchRevenue = () => api.get<RevenueStats>('/admin/revenue');
export const fetchChangelog = (page: number, pageSize = 50) =>
  api.get<PaginatedChangelog>('/admin/changelog', { params: { page, page_size: pageSize } });
export const fetchLogs = (page: number, pageSize = 50) =>
  api.get<PaginatedLogs>('/admin/logs', { params: { page, page_size: pageSize } });
export const fetchBatches = (
  page: number,
  filters: { status?: string; kind?: string; problems?: boolean; userId?: number } = {},
  pageSize = 25,
) =>
  api.get<PaginatedAdminBatches>('/admin/trades/batches', {
    params: {
      page,
      page_size: pageSize,
      status: filters.status,
      kind: filters.kind,
      problems: filters.problems || undefined,
      user_id: filters.userId,
    },
  });
export const fetchBatch = (id: number) => api.get<AdminBatchDetail>(`/admin/trades/batches/${id}`);
export const fetchTradeSummary = (days = 7) => api.get<AdminTradeSummary>('/admin/trades/summary', { params: { days } });
export const fetchSystem = () => api.get<AdminSystem>('/admin/system');
export const fetchBrokerages = () => api.get<AdminBrokerages>('/admin/brokerages');
export const fetchSettings = () => api.get<AdminSettings>('/admin/settings');
export const updateSettings = (minInvestment: string) =>
  api.put<AdminSettings>('/admin/settings', { min_investment: minInvestment });
export const fetchRebalances = (page: number, open?: boolean) =>
  api.get<PaginatedAdminRebalances>('/admin/rebalances', { params: { page, page_size: 20, open } });
export const fetchSubscriptions = (page: number, status?: string) =>
  api.get<AdminSubscriptions>('/admin/subscriptions', { params: { page, page_size: 25, status } });
