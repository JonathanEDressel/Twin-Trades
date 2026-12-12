import React, { useState } from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { adminFetchBrokerages } from '@/services/admin';
import { AdminConnectionRow, BrokerageSlugStats } from '@/models/AdminOps';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { FilterChips, StatGrid, StatTile, brokerName } from '@/components/admin/AdminKit';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatRelativeDate } from '@/helpers/formatters';

type Show = 'all' | 'linked' | 'disconnected';
const SHOW: { value: Show; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'linked', label: 'Linked' },
  { value: 'disconnected', label: 'Disconnected' },
];

function BrokerCard({ stats }: { stats: BrokerageSlugStats }) {
  return (
    <View style={styles.broker} accessible accessibilityLabel={`${brokerName(stats.brokerage_slug)}: ${stats.active} linked`}>
      <View style={styles.brokerTop}>
        <BrokerLogo slug={stats.brokerage_slug} size={32} />
        <Text style={styles.brokerName} numberOfLines={1}>
          {brokerName(stats.brokerage_slug)}
        </Text>
        <Text style={styles.brokerCount}>{stats.active}</Text>
      </View>
      <Text style={styles.brokerMeta}>
        {stats.users} user{stats.users === 1 ? '' : 's'} · {stats.trade_enabled} can trade · {stats.disconnected} disconnected
      </Text>
    </View>
  );
}

function ConnectionRow({ row }: { row: AdminConnectionRow }) {
  const linked = row.is_active;
  const time = linked ? row.created_at : row.revoked_at ?? row.created_at;
  return (
    <View style={styles.conn} accessible accessibilityLabel={`${brokerName(row.brokerage_slug)} ${linked ? 'linked' : 'disconnected'} by ${row.user.username ?? row.user.id}`}>
      <View>
        <BrokerLogo slug={row.brokerage_slug} size={32} style={!linked && { opacity: 0.45 }} />
        <View style={[styles.connDot, { backgroundColor: linked ? colors.success : colors.danger }]}>
          <Ionicons name={linked ? 'link' : 'unlink'} size={8} color={colors.background} />
        </View>
      </View>
      <View style={styles.connBody}>
        <Text style={styles.connTitle} numberOfLines={1}>
          {row.brokerage_name || brokerName(row.brokerage_slug)}
          {row.account_number_masked ? ` ${row.account_number_masked}` : ''}
        </Text>
        <Text style={styles.connMeta} numberOfLines={1}>
          @{row.user.username ?? `user${row.user.id}`} · {linked ? 'linked' : 'disconnected'} {formatRelativeDate(time)}
        </Text>
      </View>
      {row.can_trade === false ? <Badge label="Read-only" tone="warning" /> : null}
    </View>
  );
}

export default function AdminBrokeragesScreen() {
  const [show, setShow] = useState<Show>('all');
  const { data, isLoading, isError, isRefetching, refetch } = useQuery({
    queryKey: ['admin-brokerages'],
    queryFn: adminFetchBrokerages,
  });

  const totals = (data?.by_brokerage ?? []).reduce(
    (acc, r) => ({ active: acc.active + r.active, disconnected: acc.disconnected + r.disconnected, trade: acc.trade + r.trade_enabled }),
    { active: 0, disconnected: 0, trade: 0 },
  );
  const recent = (data?.recent ?? []).filter((r) => show === 'all' || (show === 'linked') === r.is_active);

  return (
    <Screen
      title="Brokerages"
      subtitle="Linked accounts by brokerage. Account numbers show the last 4 only."
      refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />}
    >
      {isLoading ? (
        <>
          <SkeletonCard lines={2} />
          <SkeletonCard lines={3} />
          <SkeletonCard lines={3} />
        </>
      ) : isError || !data ? (
        <EmptyState icon="cloud-offline-outline" title="Couldn't load connections" message="Pull down to try again." />
      ) : (
        <>
          <Reveal>
            <StatGrid>
              <StatTile label="Linked" value={String(totals.active)} tone="success" />
              <StatTile label="Can trade" value={String(totals.trade)} />
              <StatTile label="Removed" value={String(totals.disconnected)} tone="muted" />
            </StatGrid>
          </Reveal>

          <SectionLabel>By brokerage</SectionLabel>
          {data.by_brokerage.length === 0 ? (
            <EmptyState icon="link-outline" title="No connections yet" message="Accounts appear here once users link a brokerage." />
          ) : (
            data.by_brokerage.map((s) => <BrokerCard key={s.brokerage_slug} stats={s} />)
          )}

          {data.recent.length > 0 ? (
            <>
              <SectionLabel>Recent activity</SectionLabel>
              <FilterChips label="Show" options={SHOW} value={show} onChange={setShow} />
              {recent.length === 0 ? (
                <Text style={styles.empty}>Nothing in this view.</Text>
              ) : (
                <View style={styles.list}>
                  {recent.map((r) => (
                    <ConnectionRow key={r.id} row={r} />
                  ))}
                </View>
              )}
            </>
          ) : null}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  connDot: {
    position: 'absolute',
    right: -4,
    bottom: -4,
    width: 15,
    height: 15,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: colors.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  broker: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    gap: 6,
  },
  brokerTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4 },
  brokerIcon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  brokerName: { ...typography.headline, color: colors.textPrimary, flex: 1 },
  brokerCount: { ...typography.title, ...typography.number, color: colors.textPrimary },
  brokerMeta: { ...typography.caption, color: colors.textMuted },
  list: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  conn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    minHeight: 60,
    paddingVertical: spacing.sm,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  connIcon: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  connBody: { flex: 1, minWidth: 0 },
  connTitle: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  connMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  empty: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm },
});
