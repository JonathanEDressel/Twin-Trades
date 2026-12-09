import React from 'react';
import { RefreshControl } from 'react-native';
import { router } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { adminFetchRevenue as fetchRevenue, adminFetchSystem } from '@/services/admin';
import { formatCurrency } from '@/helpers/formatters';
import { colors } from '@/helpers/designTokens';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Reveal } from '@/components/ui/Reveal';
import { StatGrid, StatTile } from '@/components/admin/AdminKit';

const go = (path: string) => () => router.push(path as any);

export default function AdminDashboard() {
  const revenue = useQuery({ queryKey: ['admin-revenue'], queryFn: fetchRevenue });
  const system = useQuery({ queryKey: ['admin-system'], queryFn: adminFetchSystem });

  const r = revenue.data;
  const c = system.data?.counts;
  const jobErrors = system.data?.jobs.filter((j) => j.last_error).length ?? 0;
  const healthy = system.data ? system.data.database_ok && jobErrors === 0 : undefined;

  return (
    <Screen
      title="Admin"
      subtitle="Revenue, people, portfolios and operations."
      refreshControl={
        <RefreshControl
          refreshing={revenue.isRefetching || system.isRefetching}
          onRefresh={() => {
            revenue.refetch();
            system.refetch();
          }}
          tintColor={colors.textMuted}
        />
      }
    >
      {!revenue.isError && (
        <Reveal>
          <StatGrid>
            <StatTile label="MRR" value={r ? formatCurrency(r.monthly_revenue) : '…'} />
            <StatTile label="Total" value={r ? formatCurrency(r.total_revenue) : '…'} />
            <StatTile label="Subs" value={r ? String(r.active_subscriptions) : '…'} />
          </StatGrid>
        </Reveal>
      )}

      <SectionLabel>Manage</SectionLabel>
      <Reveal delay={60}>
        <ListGroup>
          <ListRow
            title="Users"
            subtitle={c ? `${c.users} accounts · ${c.active_users} active` : undefined}
            icon="people-outline"
            onPress={go('/(app)/admin/users')}
          />
          <ListRow
            title="Portfolios"
            subtitle={c ? `${c.portfolios} total · ${c.public_portfolios} public` : undefined}
            icon="briefcase-outline"
            onPress={go('/(app)/admin/portfolios')}
          />
          <ListRow
            title="Trackers"
            subtitle="Congress and 13F drafts"
            icon="business-outline"
            trailing={c && c.open_drafts > 0 ? <Badge label={`${c.open_drafts} to review`} tone="warning" /> : undefined}
            onPress={go('/(app)/admin/congress')}
          />
          <ListRow
            title="Rebalances"
            subtitle="Updates sent and how followers answered"
            icon="git-compare-outline"
            onPress={go('/(app)/admin/rebalances')}
          />
          <ListRow
            title="Subscriptions"
            subtitle={r ? `${r.active_subscriptions} paying · plans and App Store notices` : 'Plans and App Store notices'}
            icon="card-outline"
            onPress={go('/(app)/admin/subscriptions')}
          />
        </ListGroup>
      </Reveal>

      <SectionLabel>Operations</SectionLabel>
      <Reveal delay={100}>
        <ListGroup>
          <ListRow
            title="Trades"
            subtitle="Order batches, failures and reasons"
            icon="swap-vertical-outline"
            trailing={
              c && c.failed_trades_last_24h > 0 ? <Badge label={`${c.failed_trades_last_24h} failed`} tone="danger" /> : undefined
            }
            onPress={go('/(app)/admin/trades')}
          />
          <ListRow
            title="Brokerages"
            subtitle={c ? `${c.active_connections} linked accounts` : 'Linked accounts by brokerage'}
            icon="link-outline"
            onPress={go('/(app)/admin/brokerages')}
          />
          <ListRow
            title="System health"
            subtitle="Jobs, database and data freshness"
            icon="pulse-outline"
            iconColor={healthy === false ? colors.danger : undefined}
            trailing={
              healthy === undefined ? undefined : (
                <Badge label={healthy ? 'OK' : 'Check'} tone={healthy ? 'success' : 'danger'} />
              )
            }
            onPress={go('/(app)/admin/system')}
          />
          <ListRow title="Settings" subtitle="Minimum to start, feature switches" icon="options-outline" onPress={go('/(app)/admin/settings')} />
        </ListGroup>
      </Reveal>

      <SectionLabel>Logs</SectionLabel>
      <Reveal delay={140}>
        <ListGroup>
          <ListRow title="Change log" subtitle="Every admin action" icon="time-outline" onPress={go('/(app)/admin/changelog')} />
          <ListRow
            title="Error logs"
            subtitle="Server errors by request"
            icon="warning-outline"
            iconColor={colors.warning}
            onPress={go('/(app)/admin/logs')}
          />
        </ListGroup>
      </Reveal>
    </Screen>
  );
}
