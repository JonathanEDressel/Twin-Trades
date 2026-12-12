import React, { useEffect, useRef, useState } from 'react';
import { Animated, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { useInfiniteQuery } from '@tanstack/react-query';
import { adminFetchRebalances } from '@/services/admin';
import { AdminRebalanceRow } from '@/models/AdminOps';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { FilterChips } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion } from '@/helpers/motion';
import { formatRelativeDate, formatTimeLeft } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

type Show = 'open' | 'closed' | 'all';
const SHOW: { value: Show; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'closed', label: 'Closed' },
  { value: 'all', label: 'All' },
];
const PAGE_SIZE = 20;

const STATUS: Record<string, { label: string; tone: 'accent' | 'success' | 'neutral' | 'danger' }> = {
  pending_confirmation: { label: 'Open', tone: 'accent' },
  confirmed: { label: 'Closed', tone: 'success' },
  completed: { label: 'Closed', tone: 'success' },
  expired: { label: 'Expired', tone: 'neutral' },
  rejected: { label: 'Rejected', tone: 'neutral' },
  failed: { label: 'Failed', tone: 'danger' },
};

/** Approved / skipped / no answer as one bar; segments grow in once. */
function ResponseBar({ row }: { row: AdminRebalanceRow }) {
  const reduced = prefersReducedMotion();
  const grow = useRef(new Animated.Value(reduced ? 1 : 0)).current;
  useEffect(() => {
    if (reduced) return;
    // Widths can't use the native driver.
    Animated.timing(grow, { toValue: 1, duration: 700, delay: 120, easing: easing.out, useNativeDriver: false }).start();
  }, []);
  const total = Math.max(row.followers, row.approved + row.skipped + row.waiting, 1);
  const seg = (n: number, color: string) =>
    n > 0 ? (
      <Animated.View
        style={{
          backgroundColor: color,
          width: grow.interpolate({ inputRange: [0, 1], outputRange: ['0%', `${(n / total) * 100}%`] }),
        }}
      />
    ) : null;
  return (
    <View style={styles.bar} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {seg(row.approved, colors.success)}
      {seg(row.skipped, colors.textFaint)}
      {seg(row.waiting, colors.warning)}
    </View>
  );
}

function Count({ color, label, n }: { color: string; label: string; n: number }) {
  return (
    <View style={styles.count}>
      <View style={[styles.dot, { backgroundColor: color }]} />
      <Text style={styles.countText}>
        <Text style={styles.countNum}>{n}</Text> {label}
      </Text>
    </View>
  );
}

function Change({ c }: { c: AdminRebalanceRow['changes'][number] }) {
  const now = Number(c.target_pct);
  const before = c.previous_target_pct === null ? null : Number(c.previous_target_pct);
  const text = before === null ? `new ${now}%` : before === now ? `${now}%` : `${before}→${now}%`;
  const tone = before === null ? colors.success : now > before ? colors.success : now < before ? colors.danger : colors.textMuted;
  return (
    <View style={styles.change}>
      <TickerLogo symbol={c.ticker} size={16} />
      <Text style={styles.changeTicker}>{c.ticker}</Text>
      <Text style={[styles.changePct, { color: tone }]}>{text}</Text>
    </View>
  );
}

function EventCard({ row }: { row: AdminRebalanceRow }) {
  const status = STATUS[row.status] ?? { label: row.status, tone: 'neutral' as const };
  const open = row.status === 'pending_confirmation';
  const changed = row.changes.filter((c) => c.previous_target_pct === null || Number(c.previous_target_pct) !== Number(c.target_pct));
  return (
    <PressableScale
      style={styles.card}
      scaleTo={0.985}
      onPress={() => router.push(`/(app)/admin/portfolios/${row.portfolio_id}`)}
      accessibilityRole="button"
      accessibilityLabel={`${row.portfolio_name ?? 'Portfolio'} update, ${status.label}. ${row.approved} approved, ${row.skipped} skipped, ${row.waiting} no answer, of ${row.followers} followers.`}
    >
      <View style={styles.top}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={styles.name} numberOfLines={1}>
            {row.portfolio_name ?? `Portfolio ${row.portfolio_id}`}
          </Text>
          <Text style={styles.meta} numberOfLines={1}>
            Sent {formatRelativeDate(row.created_at)}
            {row.triggered_by ? ` by @${row.triggered_by}` : ''}
            {open ? ` · ${formatTimeLeft(row.expires_at)} left` : ''}
          </Text>
        </View>
        <Badge label={status.label} tone={status.tone} />
      </View>

      {row.followers > 0 ? (
        <>
          <ResponseBar row={row} />
          <View style={styles.counts}>
            <Count color={colors.success} label="approved" n={row.approved} />
            <Count color={colors.textFaint} label="skipped" n={row.skipped} />
            <Count color={colors.warning} label={open ? 'waiting' : 'no answer'} n={row.waiting} />
          </View>
          <Text style={styles.meta}>
            {row.followers} follower{row.followers === 1 ? '' : 's'} when sent · {row.traded} traded
          </Text>
        </>
      ) : (
        <Text style={styles.meta}>Nobody followed this portfolio when it was sent.</Text>
      )}

      {changed.length > 0 && (
        <View style={styles.changes}>
          {changed.slice(0, 8).map((c) => (
            <Change key={c.ticker} c={c} />
          ))}
          {changed.length > 8 && <Text style={styles.meta}>+{changed.length - 8} more</Text>}
        </View>
      )}
    </PressableScale>
  );
}

export default function AdminRebalancesScreen() {
  const [show, setShow] = useState<Show>('open');
  const open = show === 'all' ? undefined : show === 'open';
  const { data, isLoading, isError, isRefetching, refetch, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useInfiniteQuery({
      queryKey: ['admin-rebalances', show],
      queryFn: ({ pageParam }) => adminFetchRebalances(pageParam, open),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.events.length === PAGE_SIZE ? all.length + 1 : undefined),
    });
  const events = data?.pages.flatMap((p) => p.events) ?? [];
  const total = data?.pages[0]?.total ?? 0;

  return (
    <Screen
      title="Rebalances"
      subtitle="Each portfolio update and how its followers answered. Counts only."
      refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />}
    >
      <FilterChips label="Show" options={SHOW} value={show} onChange={setShow} />
      {isLoading ? (
        <>
          <SkeletonCard lines={3} />
          <SkeletonCard lines={3} />
        </>
      ) : isError ? (
        <EmptyState icon="cloud-offline-outline" title="Couldn't load updates" message="Pull down to try again." />
      ) : events.length === 0 ? (
        <EmptyState
          icon="git-compare-outline"
          title={show === 'open' ? 'No open updates' : 'No updates yet'}
          message="An update is sent to followers when a portfolio's holdings change."
        />
      ) : (
        <>
          <Text style={styles.total}>
            {total} update{total === 1 ? '' : 's'}
          </Text>
          {events.map((e, i) => (
            <Reveal key={e.id} delay={Math.min(i, 8) * 40}>
              <EventCard row={e} />
            </Reveal>
          ))}
          {hasNextPage && (
            <PrimaryButton
              title="Load more"
              variant="ghost"
              loading={isFetchingNextPage}
              onPress={() => fetchNextPage()}
            />
          )}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  total: { ...typography.caption, color: colors.textMuted, marginBottom: spacing.sm, marginTop: spacing.xs },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    gap: spacing.sm,
  },
  top: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  name: { ...typography.headline, color: colors.textPrimary },
  meta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  bar: {
    flexDirection: 'row',
    height: 8,
    borderRadius: 4,
    overflow: 'hidden',
    backgroundColor: colors.surfaceRaised,
    gap: 2,
  },
  counts: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md },
  count: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  countText: { ...typography.caption, color: colors.textSecondary },
  countNum: { ...typography.number, color: colors.textPrimary, fontWeight: '700' },
  changes: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  change: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.pill,
    paddingLeft: 5,
    paddingRight: 10,
    paddingVertical: 4,
  },
  changeTicker: { ...typography.caption, color: colors.textPrimary, fontWeight: '700' },
  changePct: { ...typography.caption, ...typography.number },
});
