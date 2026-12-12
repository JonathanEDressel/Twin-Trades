import { Navigate, Route } from 'react-router';
import { DashboardPage } from '@/pages/DashboardPage';
import { UsersPage } from '@/pages/users/UsersPage';
import { UserDetailPage } from '@/pages/users/UserDetailPage';
import { PortfoliosPage } from '@/pages/portfolios/PortfoliosPage';
import { PortfolioDetailPage } from '@/pages/portfolios/PortfolioDetailPage';
import { TradesPage } from '@/pages/trades/TradesPage';
import { TradeDetailPage } from '@/pages/trades/TradeDetailPage';
import { RebalancesPage } from '@/pages/RebalancesPage';
import { BrokeragesPage } from '@/pages/BrokeragesPage';
import { SubscriptionsPage } from '@/pages/SubscriptionsPage';
import { TrackersPage } from '@/pages/trackers/TrackersPage';
import { SettingsPage } from '@/pages/SettingsPage';
import { SystemPage } from '@/pages/SystemPage';
import { ChangelogPage } from '@/pages/ChangelogPage';
import { LogsPage } from '@/pages/LogsPage';

export const AppRoutes = (
  <>
    <Route index element={<DashboardPage />} />
    <Route path="users" element={<UsersPage />} />
    <Route path="users/:id" element={<UserDetailPage />} />
    <Route path="portfolios" element={<PortfoliosPage />} />
    <Route path="portfolios/:id" element={<PortfolioDetailPage />} />
    <Route path="trades" element={<TradesPage />} />
    <Route path="trades/:id" element={<TradeDetailPage />} />
    <Route path="rebalances" element={<RebalancesPage />} />
    <Route path="brokerages" element={<BrokeragesPage />} />
    <Route path="subscriptions" element={<SubscriptionsPage />} />
    <Route path="trackers" element={<TrackersPage />} />
    <Route path="settings" element={<SettingsPage />} />
    <Route path="system" element={<SystemPage />} />
    <Route path="changelog" element={<ChangelogPage />} />
    <Route path="logs" element={<LogsPage />} />
    <Route path="*" element={<Navigate to="/" replace />} />
  </>
);
