import React, { useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { adminFetchBatches, adminFetchTradeSummary } from '@/services/admin';
import { AdminBatchSummary } from '@/models/AdminOps';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { FilterChips, brokerName, humanize, statusTone } from '@/components/admin/AdminKit';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatRelativeDate } from '@/helpers/formatters';

const PAGE_SIZE = 20;

type Filter = 'all' | 'problems' | 'partial' | 'failed' | 'executing' | 'completed' | 'previewed' | 'expired';
const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'problems', label: 'Problems' },
  { value: 'failed', label: 'Failed' },
  { value: 'partial', label: 'Partial' },
  { value: 'executing', label: 'Executing' },
  { value: 'completed', label: 'Completed' },
  { value: 'previewed', label: 'Previewed' },
  { value: 'expired', label: 'Expired' },
];

const KIND_LABELS: Record<string, string> = {
  initial_buy: 'Start',
  rebalance: 'Rebalance',
  full_sell: 'Sell all',
  add_funds: 'Add money',
  withdraw: 'Withdraw',
};

function SummaryStrip() {
  const { data } = useQuery({ queryKey: ['admin-trade-summary', 7], queryFn: () => adminFetchTradeSummary(7) });
  if (!data) return null;
  const count = (key: string) => data.batches_by_status.find((r) => r.key === key)?.count ?? 0;
  const problems = data.problems_by_reason.reduce((n, r) => n + r.count, 0);
  const top = data.problems_by_reason.slice(0, 2).map((r) => `${humanize(r.key)} (${r.count})`).join(' · ');
  return (
    <View style={styles.summary} accessible accessibilityLabel="Last 7 days">
      <Text style={styles.summaryTitle}>Last 7 days</Text>
      <View style={styles.summaryRow}>
        <SummaryFigure label="Done" value={count('completed')} tone={colors.success} />
        <SummaryFigure label="Partial" value={count('partial')} tone={colors.warning} />
        <SummaryFigure label="Failed" value={count('failed')} tone={colors.danger} />
        <SummaryFigure label="Problem orders" value={problems} tone={problems ? colors.danger : colors.textPrimary} />
      </View>
      {top ? (
        <Text style={styles.summaryTop} numberOfLines={2}>
          Top reasons: {top}
        </Text>
      ) : null}
    </View>
  );
}

function SummaryFigure({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <View style={styles.figure}>
      <Text style={[styles.figureValue, { color: tone }]}>{value}</Text>
      <Text style={styles.figureLabel} numberOfLines={1}>
        {label}
      </Text>
    </View>
  );
}

function BatchCard({ batch }: { batch: AdminBatchSummary }) {
  return (
    <PressableScale
      onPress={() => router.push(`/(app)/admin/trades/${batch.id}` as any)}
      scaleTo={0.985}
      accessibilityRole="button"
      accessibilityLabel={`Batch ${batch.id}, ${humanize(batch.status)}`}
      style={styles.card}
    >
      <View style={styles.cardTop}>
        <Text style={styles.kind} numberOfLines={1}>
          {KIND_LABELS[batch.kind] ?? humanize(batch.kind)}
        </Text>
        <Badge label={humanize(batch.status)} tone={statusTone(batch.status)} />
        <View style={{ flex: 1 }} />
        <Ionicons name="chevron-forward" size={16} color={colors.textFaint} />
      </View>
      <View style={styles.brokerLine}>
        <BrokerLogo slug={batch.brokerage_slug} size={16} />
        <Text style={[styles.meta, { flexShrink: 1 }]} numberOfLines={1}>
          {batch.portfolio_name ?? 'No portfolio'} · {brokerName(batch.brokerage_slug)}
        </Text>
      </View>
      <View style={styles.cardBottom}>
        <Text style={styles.metaStrong} numberOfLines={1}>
          @{batch.user.username ?? `user${batch.user.id}`}
        </Text>
        <Text style={styles.meta}>
          {batch.amount ? `${formatCurrency(batch.amount)} · ` : ''}
          {batch.order_count} order{batch.order_count === 1 ? '' : 's'}
        </Text>
      </View>
      <View style={styles.cardBottom}>
        {batch.problem_count > 0 ? (
          <View style={styles.problem}>
            <Ionicons name="alert-circle" size={14} color={colors.danger} />
            <Text style={styles.problemText}>
              {batch.problem_count} problem{batch.problem_count === 1 ? '' : 's'}
            </Text>
          </View>
        ) : (
          <Text style={styles.metaFaint}>#{batch.id}</Text>
        )}
        <Text style={styles.metaFaint}>{formatRelativeDate(batch.created_at)}</Text>
      </View>
    </PressableScale>
  );
}

export default function AdminTradesScreen() {
  const [filter, setFilter] = useState<Filter>('all');
  const query = useInfiniteQuery({
    queryKey: ['admin-batches', filter],
    queryFn: ({ pageParam = 1 }) =>
      adminFetchBatches(pageParam as number, PAGE_SIZE, {
        status: filter !== 'all' && filter !== 'problems' ? filter : undefined,
        problems: filter === 'problems',
      }),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (last.batches.length === PAGE_SIZE ? all.length + 1 : undefined),
  });
  const batches = query.data?.pages.flatMap((p) => p.batches) ?? [];
  const total = query.data?.pages[0]?.total;

  return (
    <Screen
      title="Trades"
      subtitle={total != null ? `${total} batch${total === 1 ? '' : 'es'}` : 'Order batches across users'}
      scroll={false}
    >
      <FilterChips label="Batch status" options={FILTERS} value={filter} onChange={setFilter} />
      <FlatList
        data={batches}
        keyExtractor={(b) => String(b.id)}
        renderItem={({ item }) => <BatchCard batch={item} />}
        ListHeaderComponent={filter === 'all' ? <SummaryStrip /> : null}
        contentContainerStyle={styles.list}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl
            refreshing={query.isRefetching && !query.isFetchingNextPage}
            onRefresh={() => query.refetch()}
            tintColor={colors.textMuted}
          />
        }
        onEndReached={() => query.hasNextPage && !query.isFetchingNextPage && query.fetchNextPage()}
        onEndReachedThreshold={0.4}
        ListEmptyComponent={
          query.isLoading ? (
            <View>
              {[0, 1, 2, 3].map((i) => (
                <SkeletonCard key={i} lines={3} />
              ))}
            </View>
          ) : query.isError ? (
            <EmptyState icon="cloud-offline-outline" title="Couldn't load batches" message="Pull down to try again." />
          ) : (
            <EmptyState
              icon="swap-vertical-outline"
              title={filter === 'all' ? 'No batches yet' : 'Nothing here'}
              message={filter === 'problems' ? 'No failed or blocked orders.' : 'Batches appear once users preview orders.'}
            />
          )
        }
        ListFooterComponent={query.isFetchingNextPage ? <ActivityIndicator color={colors.textMuted} style={styles.more} /> : null}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  brokerLine: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  list: { paddingTop: spacing.xs, paddingBottom: spacing.xl },
  more: { marginVertical: spacing.md },
  summary: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  summaryTitle: { ...typography.overline, color: colors.textMuted },
  summaryRow: { flexDirection: 'row', marginTop: spacing.sm, gap: spacing.sm },
  figure: { flex: 1, minWidth: 0 },
  figureValue: { ...typography.title, ...typography.number },
  figureLabel: { ...typography.caption, color: colors.textMuted },
  summaryTop: { ...typography.caption, color: colors.textSecondary, marginTop: spacing.sm },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    gap: 6,
  },
  cardTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  kind: { ...typography.headline, color: colors.textPrimary, flexShrink: 1 },
  cardBottom: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  meta: { ...typography.caption, color: colors.textMuted, flexShrink: 1 },
  metaStrong: { ...typography.caption, color: colors.textSecondary, fontWeight: '600', flexShrink: 1 },
  metaFaint: { ...typography.caption, color: colors.textFaint },
  problem: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  problemText: { ...typography.caption, color: colors.danger, fontWeight: '600' },
});
