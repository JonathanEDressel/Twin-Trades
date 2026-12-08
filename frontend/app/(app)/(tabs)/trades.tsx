import React, { useMemo, useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { useInfiniteQuery } from '@tanstack/react-query';
import { fetchTradeHistory } from '@/services/trade';
import { Trade } from '@/models/Trade';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { ListGroup } from '@/components/ui/ListRow';
import { Reveal } from '@/components/ui/Reveal';
import { SkeletonCard, EmptyState } from '@/components/ui/Skeleton';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { colors, layout, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency } from '@/helpers/formatters';

const PAGE_SIZE = 20;

type Tone = 'neutral' | 'accent' | 'success' | 'danger' | 'warning';

/** Status from the server → a short label and tone. Unknown statuses show as-is. */
function statusLook(status: string): { label: string; tone: Tone } {
  switch (status) {
    case 'filled':
      return { label: 'Filled', tone: 'success' };
    case 'failed':
      return { label: 'Failed', tone: 'danger' };
    case 'cancelled':
      return { label: 'Cancelled', tone: 'neutral' };
    case 'submitting':
    case 'submitted':
    case 'pending':
      return { label: 'Pending', tone: 'warning' };
    default:
      return { label: status.charAt(0).toUpperCase() + status.slice(1), tone: 'neutral' };
  }
}

function dayKey(iso: string): string {
  const d = new Date(iso);
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

function dayLabel(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (dayKey(iso) === dayKey(today.toISOString())) return 'Today';
  if (dayKey(iso) === dayKey(yesterday.toISOString())) return 'Yesterday';
  return d.toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== today.getFullYear() ? { year: 'numeric' } : {}),
  });
}

function formatQty(q: string): string {
  const n = parseFloat(q);
  if (isNaN(n)) return q;
  return n.toLocaleString('en-US', { maximumFractionDigits: 6 });
}

function TradeRow({ trade }: { trade: Trade }) {
  const isBuy = trade.action === 'buy';
  const status = statusLook(trade.status);
  const time = new Date(trade.created_at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
  const detail = trade.price
    ? `${formatQty(trade.quantity)} × ${formatCurrency(trade.price)}`
    : `${formatQty(trade.quantity)} ${parseFloat(trade.quantity) === 1 ? 'share' : 'shares'}`;
  return (
    <View
      style={styles.row}
      accessible
      accessibilityLabel={`${trade.action} ${trade.ticker}, ${detail}, ${status.label}, ${time}`}
    >
      <Badge label={isBuy ? 'BUY' : 'SELL'} tone={isBuy ? 'success' : 'danger'} style={styles.action} />
      <View style={styles.flex}>
        <Text style={styles.ticker}>{trade.ticker}</Text>
        <Text style={[styles.detail, typography.number]} numberOfLines={1}>
          {detail} · {time}
        </Text>
      </View>
      <Badge label={status.label} tone={status.tone} />
    </View>
  );
}

interface DayGroup {
  key: string;
  label: string;
  trades: Trade[];
}

export default function TradesScreen() {
  const [refreshing, setRefreshing] = useState(false);
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, refetch } = useInfiniteQuery({
    queryKey: ['trade-history'],
    queryFn: ({ pageParam = 1 }) => fetchTradeHistory(pageParam as number, PAGE_SIZE),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (last.trades.length === PAGE_SIZE ? all.length + 1 : undefined),
  });

  const trades = data?.pages.flatMap((p) => p.trades) ?? [];

  // Newest first, as the server sends them; one group per calendar day.
  const groups = useMemo<DayGroup[]>(() => {
    const out: DayGroup[] = [];
    for (const t of trades) {
      const key = dayKey(t.created_at);
      const last = out[out.length - 1];
      if (last && last.key === key) last.trades.push(t);
      else out.push({ key, label: dayLabel(t.created_at), trades: [t] });
    }
    return out;
  }, [data]);

  async function onRefresh() {
    setRefreshing(true);
    try {
      await refetch();
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <Screen tab scroll={false} title="Activity" subtitle="Every order placed for you, newest first.">
      <FlatList
        data={isLoading ? [] : groups}
        keyExtractor={(g) => g.key}
        style={styles.list}
        contentContainerStyle={styles.listContent}
        showsVerticalScrollIndicator={false}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.textMuted} />}
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        onEndReachedThreshold={0.4}
        renderItem={({ item, index }) => (
          <Reveal delay={index * 50}>
            <SectionLabel>{item.label}</SectionLabel>
            <ListGroup>
              {item.trades.map((t) => (
                <TradeRow key={t.id} trade={t} />
              ))}
            </ListGroup>
          </Reveal>
        )}
        ListEmptyComponent={
          isLoading ? (
            <View style={{ marginTop: spacing.md }}>
              <SkeletonCard />
              <SkeletonCard />
              <SkeletonCard />
            </View>
          ) : (
            <EmptyState
              icon="pulse-outline"
              title="No trades yet"
              message="Orders show up here once you approve them in a review."
              action={
                <PrimaryButton
                  title="Explore portfolios"
                  variant="secondary"
                  onPress={() => router.push('/(app)/(tabs)/marketplace')}
                />
              }
            />
          )
        }
        ListFooterComponent={
          isFetchingNextPage ? <ActivityIndicator color={colors.textMuted} style={{ marginTop: spacing.lg }} /> : null
        }
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  // Screen pads the sides; the list fills the rest and scrolls under the tab bar.
  list: { flex: 1, marginHorizontal: -layout.screenPadding },
  listContent: { paddingHorizontal: layout.screenPadding, paddingBottom: layout.tabBarClearance },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    paddingHorizontal: spacing.md,
    paddingVertical: 14,
    minHeight: 60,
  },
  action: { alignSelf: 'center', minWidth: 46, alignItems: 'center' },
  ticker: { ...typography.callout, fontWeight: '700', color: colors.textPrimary },
  detail: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
});
