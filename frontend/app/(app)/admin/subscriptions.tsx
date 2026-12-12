import React, { useState } from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useInfiniteQuery } from '@tanstack/react-query';
import { adminFetchSubscriptions } from '@/services/admin';
import { AdminAppleNotice, AdminSubscriptionRow } from '@/models/AdminOps';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { FilterChips, StatGrid, StatTile, humanize } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatDate, formatRelativeDate } from '@/helpers/formatters';

type Show = 'all' | 'active' | 'grace_period' | 'cancelled' | 'expired';
const SHOW: { value: Show; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'active', label: 'Active' },
  { value: 'grace_period', label: 'Grace' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'expired', label: 'Expired' },
];
const PAGE_SIZE = 25;
const PLAN_LABEL: Record<string, string> = { monthly: 'Monthly', annual: 'Yearly', lifetime: 'Lifetime' };

function tone(status: string): 'success' | 'warning' | 'neutral' | 'danger' {
  if (status === 'active') return 'success';
  if (status === 'grace_period') return 'warning';
  if (status === 'cancelled') return 'danger';
  return 'neutral';
}

const storeLabel = (store?: 'apple' | 'google') => (store === 'google' ? 'Google Play' : 'App Store');

function SubRow({ row }: { row: AdminSubscriptionRow }) {
  const plan = PLAN_LABEL[row.plan] ?? humanize(row.plan);
  const ends = row.expires_at
    ? `${row.status === 'active' ? 'renews' : 'ends'} ${formatDate(row.expires_at)}`
    : 'never expires';
  return (
    <View
      style={styles.row}
      accessible
      accessibilityLabel={`@${row.user.username ?? row.user.id}, ${plan}, ${storeLabel(row.store)}, ${humanize(row.status)}, ${ends}`}
    >
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>
          @{row.user.username ?? `user${row.user.id}`}
        </Text>
        <Text style={styles.rowMeta} numberOfLines={1}>
          {plan} · {storeLabel(row.store)} · {formatCurrency(row.amount_paid)} · {ends}
          {row.renews_to_product_id ? ' · downgrade pending' : ''}
        </Text>
      </View>
      <Badge label={humanize(row.status)} tone={tone(row.status)} />
    </View>
  );
}

function Notice({ n }: { n: AdminAppleNotice }) {
  // Outcomes come from SubscriptionService._apply_notification.
  // Outcomes for Google come from SubscriptionService.handle_google_notification.
  const problem = ['wrong_bundle', 'wrong_package', 'unknown_subscription', 'unknown_product'].includes(n.outcome);
  const skipped = ['ignored', 'stale', 'test', 'received', 'duplicate', 'pending'].includes(n.outcome);
  return (
    <View style={styles.row}>
      <Ionicons
        name={problem ? 'alert-circle-outline' : skipped ? 'ellipse-outline' : 'checkmark-circle-outline'}
        size={18}
        color={problem ? colors.warning : skipped ? colors.textMuted : colors.success}
      />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>
          {humanize(n.notification_type.toLowerCase())}
          {n.subtype ? ` · ${humanize(n.subtype.toLowerCase())}` : ''}
        </Text>
        <Text style={styles.rowMeta} numberOfLines={1}>
          {storeLabel(n.store)} · {n.user ? `@${n.user.username ?? n.user.id} · ` : ''}
          {humanize(n.outcome)} · {formatRelativeDate(n.received_at)}
        </Text>
      </View>
    </View>
  );
}

export default function AdminSubscriptionsScreen() {
  const [show, setShow] = useState<Show>('all');
  const { data, isLoading, isError, isRefetching, refetch, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useInfiniteQuery({
      queryKey: ['admin-subscriptions', show],
      queryFn: ({ pageParam }) => adminFetchSubscriptions(pageParam, show === 'all' ? undefined : show),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.subscriptions.length === PAGE_SIZE ? all.length + 1 : undefined),
    });
  const first = data?.pages[0];
  const rows = data?.pages.flatMap((p) => p.subscriptions) ?? [];
  const paying = first ? Object.values(first.by_plan).reduce((a, b) => a + b, 0) : 0;

  return (
    <Screen
      title="Subscriptions"
      subtitle="App Store and Google Play purchases. Transaction ids stay on the server."
      refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />}
    >
      {isLoading ? (
        <>
          <SkeletonCard lines={2} />
          <SkeletonCard lines={4} />
        </>
      ) : isError || !first ? (
        <EmptyState icon="cloud-offline-outline" title="Couldn't load subscriptions" message="Pull down to try again." />
      ) : (
        <>
          <Reveal>
            <StatGrid>
              <StatTile label="Paying" value={String(paying)} tone="success" />
              <StatTile label="Renew ≤7d" value={String(first.renewing_soon)} />
              <StatTile label="Exempt" value={String(first.exempt_users)} tone="muted" />
            </StatGrid>
          </Reveal>

          <Reveal delay={50}>
            <View style={styles.plans}>
              {(['monthly', 'annual', 'lifetime'] as const).map((p) => (
                <View key={p} style={styles.plan}>
                  <Text style={styles.planNum}>{first.by_plan[p] ?? 0}</Text>
                  <Text style={styles.planLabel}>{PLAN_LABEL[p]}</Text>
                </View>
              ))}
            </View>
          </Reveal>

          <SectionLabel>Purchases</SectionLabel>
          <FilterChips label="Status" options={SHOW} value={show} onChange={setShow} />
          {rows.length === 0 ? (
            <Text style={styles.empty}>Nothing in this view.</Text>
          ) : (
            <View style={styles.list}>
              {rows.map((r) => (
                <SubRow key={r.id} row={r} />
              ))}
            </View>
          )}
          {hasNextPage && (
            <PrimaryButton title="Load more" variant="ghost" loading={isFetchingNextPage} onPress={() => fetchNextPage()} />
          )}

          <SectionLabel>Store notices</SectionLabel>
          {first.notices.length === 0 ? (
            <Text style={styles.empty}>No notices received yet.</Text>
          ) : (
            <View style={styles.list}>
              {first.notices.map((n, i) => (
                <Notice key={`${n.received_at}-${i}`} n={n} />
              ))}
            </View>
          )}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  plans: {
    flexDirection: 'row',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    marginTop: spacing.sm,
  },
  plan: { flex: 1, alignItems: 'center', paddingVertical: spacing.sm + 4 },
  planNum: { ...typography.title, ...typography.number, color: colors.textPrimary },
  planLabel: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  list: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    minHeight: 58,
    paddingVertical: spacing.sm,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  rowTitle: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  rowMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  empty: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm },
});
