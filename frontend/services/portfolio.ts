import { ApiError } from '@/services/api/errors';
import { PortfolioPerformance } from '@/models/Performance';
import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import {
  Portfolio,
  CreatePortfolioPayload,
  JoinPortfolioPayload,
  PaginatedPortfolios,
} from '@/models/Portfolio';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { withSafeIcon } from '@/helpers/safeUrl';

export async function fetchMyPortfolios(): Promise<Portfolio[]> {
  const { data } = await apiClient.get<Portfolio[]>(endpoints.myPortfolios());
  return data.map(withSafeIcon);
}

export async function fetchMarketplace(page = 1, pageSize = 20): Promise<PaginatedPortfolios> {
  const { data } = await apiClient.get<PaginatedPortfolios>(
    `${endpoints.marketplace()}?page=${page}&page_size=${pageSize}`
  );
  return { ...data, portfolios: data.portfolios.map(withSafeIcon) };
}

export async function fetchPortfolioDetail(id: number): Promise<Portfolio> {
  const { data } = await apiClient.get<Portfolio>(endpoints.portfolioDetail(id));
  return withSafeIcon(data);
}

/** Null until the server has computed it (404). */
export async function fetchPortfolioPerformance(id: number): Promise<PortfolioPerformance | null> {
  try {
    const { data } = await apiClient.get<PortfolioPerformance>(endpoints.portfolioPerformance(id));
    return data;
  } catch (e) {
    if (e instanceof ApiError && e.statusCode === 404) return null;
    throw e;
  }
}

export async function joinPortfolio(payload: JoinPortfolioPayload): Promise<void> {
  await apiClient.post(endpoints.joinPortfolio(), payload);
}

/** Delete a portfolio without selling: one copy (one account) when `membershipId` is given. */
export async function leavePortfolio(portfolioId: number, membershipId?: number): Promise<void> {
  await apiClient.delete(endpoints.leavePortfolio(portfolioId, membershipId));
}

export async function fetchPendingRebalances(): Promise<PendingRebalance[]> {
  const { data } = await apiClient.get<PendingRebalance[]>(endpoints.pendingRebalances());
  return data;
}

export async function ignoreRebalance(eventId: number): Promise<void> {
  await apiClient.post(endpoints.rejectRebalance(eventId));
}
