import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import { User } from '@/models/User';
import {
  AdminUserUpdate,
  PaginatedUsers,
  PaginatedChangelog,
  PaginatedLogs,
  RevenueStats,
} from '@/models/Admin';
import {
  AdminPortfolio,
  CreatePortfolioPayload,
  UpdatePortfolioPayload,
  UpdateHoldingsPayload,
  PaginatedAdminPortfolios,
} from '@/models/Portfolio';
import {
  AdminBatchDetail,
  AdminBrokerages,
  AdminSettings,
  AdminSystem,
  AdminTradeSummary,
  AdminSubscriptions,
  PaginatedAdminBatches,
  PaginatedAdminRebalances,
} from '@/models/AdminOps';
import { withSafeIcon } from '@/helpers/safeUrl';

export async function adminFetchUsers(
  page = 1,
  pageSize = 20,
  search?: string,
  sortBy = 'created_at',
  sortOrder = 'desc',
  deleted = false,
): Promise<PaginatedUsers> {
  const { data } = await apiClient.get<PaginatedUsers>(
    endpoints.adminUsers(page, pageSize, search, sortBy, sortOrder, deleted),
  );
  return data;
}

/** Everything stored about a user (privacy request); site admins only. */
export async function adminExportUser(id: number): Promise<Record<string, unknown>> {
  const { data } = await apiClient.get<Record<string, unknown>>(endpoints.adminUserExport(id));
  return data;
}

/** Erase a deleted account's personal data; site admins only. */
export async function adminEraseUser(id: number): Promise<void> {
  await apiClient.post(endpoints.adminUserErase(id));
}

export async function adminUpdateUser(id: number, payload: AdminUserUpdate): Promise<User> {
  const { data } = await apiClient.patch<User>(endpoints.adminUser(id), payload);
  return data;
}

export async function adminDeleteUser(id: number): Promise<void> {
  await apiClient.delete(endpoints.adminUser(id));
}

export async function adminFetchPortfolios(page = 1, pageSize = 20): Promise<PaginatedAdminPortfolios> {
  const { data } = await apiClient.get<PaginatedAdminPortfolios>(endpoints.adminPortfolios(), {
    params: { page, page_size: pageSize },
  });
  return { ...data, portfolios: data.portfolios.map(withSafeIcon) };
}

export async function adminFetchPortfolio(id: number): Promise<AdminPortfolio> {
  const { data } = await apiClient.get<AdminPortfolio>(endpoints.adminPortfolio(id));
  return withSafeIcon(data);
}

export async function adminCreatePortfolio(payload: CreatePortfolioPayload): Promise<AdminPortfolio> {
  const { data } = await apiClient.post<AdminPortfolio>(endpoints.adminPortfolios(), payload);
  return data;
}

export async function adminUpdatePortfolio(
  id: number,
  payload: UpdatePortfolioPayload
): Promise<AdminPortfolio> {
  const { data } = await apiClient.patch<AdminPortfolio>(endpoints.adminPortfolio(id), payload);
  return data;
}

export async function adminDeletePortfolio(id: number): Promise<void> {
  await apiClient.delete(endpoints.adminPortfolio(id));
}

export async function adminUpdateHoldings(
  portfolioId: number,
  payload: UpdateHoldingsPayload
): Promise<AdminPortfolio> {
  const { data } = await apiClient.put<AdminPortfolio>(
    endpoints.adminPortfolioHoldings(portfolioId),
    payload
  );
  return data;
}

export async function adminTogglePortfolio(id: number): Promise<AdminPortfolio> {
  const { data } = await apiClient.patch<AdminPortfolio>(endpoints.adminPortfolioToggle(id));
  return data;
}

export async function adminRemoveUserFromPortfolio(
  portfolioId: number,
  userId: number
): Promise<void> {
  await apiClient.delete(endpoints.adminRemoveUserFromPortfolio(portfolioId, userId));
}

export async function adminFetchRevenue(): Promise<RevenueStats> {
  const { data } = await apiClient.get<RevenueStats>(endpoints.adminRevenue());
  return data;
}

export async function adminFetchChangelog(
  page = 1,
  pageSize = 20
): Promise<PaginatedChangelog> {
  const { data } = await apiClient.get<PaginatedChangelog>(
    endpoints.adminChangelog(page, pageSize)
  );
  return data;
}

export async function adminFetchLogs(page = 1, pageSize = 50): Promise<PaginatedLogs> {
  const { data } = await apiClient.get<PaginatedLogs>(endpoints.adminLogs(page, pageSize));
  return data;
}

// ── Operations views ─────────────────────────────────────────────────────────

export async function adminFetchBatches(
  page = 1,
  pageSize = 20,
  filters: { status?: string; kind?: string; problems?: boolean; userId?: number } = {}
): Promise<PaginatedAdminBatches> {
  const { data } = await apiClient.get<PaginatedAdminBatches>(endpoints.adminTradeBatches(), {
    params: {
      page,
      page_size: pageSize,
      status: filters.status || undefined,
      kind: filters.kind || undefined,
      problems: filters.problems || undefined,
      user_id: filters.userId || undefined,
    },
  });
  return data;
}

export async function adminFetchBatch(id: number): Promise<AdminBatchDetail> {
  const { data } = await apiClient.get<AdminBatchDetail>(endpoints.adminTradeBatch(id));
  return data;
}

export async function adminFetchTradeSummary(days = 7): Promise<AdminTradeSummary> {
  const { data } = await apiClient.get<AdminTradeSummary>(endpoints.adminTradeSummary(), { params: { days } });
  return data;
}

export async function adminFetchSystem(): Promise<AdminSystem> {
  const { data } = await apiClient.get<AdminSystem>(endpoints.adminSystem());
  return data;
}

export async function adminFetchBrokerages(): Promise<AdminBrokerages> {
  const { data } = await apiClient.get<AdminBrokerages>(endpoints.adminBrokerages());
  return data;
}

export async function adminFetchSettings(): Promise<AdminSettings> {
  const { data } = await apiClient.get<AdminSettings>(endpoints.adminSettings());
  return data;
}

export async function adminUpdateSettings(minInvestment: string): Promise<AdminSettings> {
  const { data } = await apiClient.put<AdminSettings>(endpoints.adminSettings(), { min_investment: minInvestment });
  return data;
}

export async function adminFetchRebalances(page: number, open?: boolean): Promise<PaginatedAdminRebalances> {
  const { data } = await apiClient.get<PaginatedAdminRebalances>(endpoints.adminRebalances(page, open));
  return data;
}

export async function adminFetchSubscriptions(page: number, status?: string): Promise<AdminSubscriptions> {
  const { data } = await apiClient.get<AdminSubscriptions>(endpoints.adminSubscriptions(page, status));
  return data;
}
