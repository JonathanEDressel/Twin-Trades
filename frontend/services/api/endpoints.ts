// Typed endpoint builders matching the FastAPI backend routes exactly.

export const endpoints = {
  // Auth
  login: () => '/auth/login',
  register: () => '/auth/register',
  refresh: () => '/auth/refresh',
  logout: () => '/auth/logout',
  logoutAll: () => '/auth/logout-all',
  requestOtp: () => '/auth/request-otp',
  verifyOtp: () => '/auth/verify-otp',
  changePassword: () => '/auth/change-password',
  forgotPassword: () => '/auth/forgot-password',
  resetPassword: () => '/auth/reset-password',

  // User
  me: () => '/users/me',
  tradingSettings: () => '/users/me/trading',

  // Portfolio
  myPortfolios: () => '/portfolios/mine',
  marketplace: () => '/portfolios/marketplace',
  portfolioDetail: (id: number) => `/portfolios/${id}`,
  portfolioPerformance: (id: number) => `/portfolios/${id}/performance`,
  joinPortfolio: () => '/portfolios/join',
  leavePortfolio: (id: number, membershipId?: number) =>
    `/portfolios/${id}/leave` + (membershipId != null ? `?membership_id=${membershipId}` : ''),

  // Rebalances
  pendingRebalances: () => '/rebalances/pending',
  rejectRebalance: (id: number) => `/rebalances/${id}/reject`,

  // Trades
  tradeHistory: (page: number, pageSize: number, filter: { action?: string; status?: string } = {}) =>
    `/trades/history?page=${page}&page_size=${pageSize}` +
    (filter.action ? `&action=${encodeURIComponent(filter.action)}` : '') +
    (filter.status ? `&status=${encodeURIComponent(filter.status)}` : ''),
  tradePreview: () => '/trades/preview',
  tradeConfirm: () => '/trades/confirm',
  tradeBatch: (id: number) => `/trades/batches/${id}`,

  // Subscriptions
  subscriptionStatus: () => '/subscriptions/status',
  verifyApple: () => '/subscriptions/verify-apple',
  verifyGoogle: () => '/subscriptions/verify-google',
  storeAccountToken: () => '/subscriptions/account-token',
  cancelSubscription: () => '/subscriptions/cancel',
  subscriptionPlans: () => '/subscriptions/plans',
  entitlement: () => '/subscriptions/entitlement',
  keepPortfolios: () => '/subscriptions/keep',
  billingHistory: (page: number, pageSize: number) =>
    `/subscriptions/billing-history?page=${page}&page_size=${pageSize}`,

  // Brokerages
  availableBrokerages: () => '/brokerages/available',
  brokerageConnections: () => '/brokerages/connections',
  initiateOAuth: (slug: string) => `/brokerages/oauth/initiate`,
  oauthCallback: () => '/brokerages/oauth/callback',
  disconnectBrokerage: (id: number) => `/brokerages/connections/${id}`,
  renameBrokerage: (id: number) => `/brokerages/connections/${id}`,
  // Direct, user-present brokerages (Robinhood, Fidelity)
  directConsent: (broker: string) => `/brokerages/direct/${broker}/consent`,
  directLink: (broker: string) => `/brokerages/direct/${broker}/link`,

  // Admin
  adminUsers: (page: number, pageSize: number, search?: string, sortBy = 'created_at', sortOrder = 'desc', deleted = false) =>
    `/admin/users?page=${page}&page_size=${pageSize}&sort_by=${sortBy}&sort_order=${sortOrder}${search ? `&search=${encodeURIComponent(search)}` : ''}${deleted ? '&deleted=true' : ''}`,
  adminUser: (id: number) => `/admin/users/${id}`,
  adminUserExport: (id: number) => `/admin/users/${id}/export`,
  adminUserErase: (id: number) => `/admin/users/${id}/erase`,
  adminPortfolios: () => '/admin/portfolios',
  adminPortfolio: (id: number) => `/admin/portfolios/${id}`,
  adminPortfolioHoldings: (id: number) => `/admin/portfolios/${id}/holdings`,
  adminPortfolioToggle: (id: number) => `/admin/portfolios/${id}/toggle`,
  adminRemoveUserFromPortfolio: (portfolioId: number, userId: number) =>
    `/admin/portfolios/${portfolioId}/users/${userId}`,
  adminRevenue: () => '/admin/revenue',
  adminChangelog: (page: number, pageSize: number) =>
    `/admin/changelog?page=${page}&page_size=${pageSize}`,
  adminLogs: (page: number, pageSize: number) =>
    `/admin/logs?page=${page}&page_size=${pageSize}`,
  adminUserBillingHistory: (userId: number, page: number, pageSize: number) =>
    `/admin/users/${userId}/billing-history?page=${page}&page_size=${pageSize}`,
  adminCancelSubscription: (userId: number) =>
    `/admin/users/${userId}/subscription/cancel`,
  adminTradeBatches: () => '/admin/trades/batches',
  adminTradeBatch: (id: number) => `/admin/trades/batches/${id}`,
  adminTradeSummary: () => '/admin/trades/summary',
  adminSystem: () => '/admin/system',
  adminBrokerages: () => '/admin/brokerages',
  adminRebalances: (page: number, open?: boolean) =>
    `/admin/rebalances?page=${page}&page_size=20${open === undefined ? '' : `&open=${open}`}`,
  adminSubscriptions: (page: number, status?: string) =>
    `/admin/subscriptions?page=${page}&page_size=25${status ? `&status=${encodeURIComponent(status)}` : ''}`,
  adminSettings: () => '/admin/settings',
} as const;
