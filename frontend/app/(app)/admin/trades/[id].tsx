import React from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { adminFetchBatch } from '@/services/admin';
import { AdminBatchOrder } from '@/models/AdminOps';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { KeyValue, brokerName, humanize, statusTone } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatDate, formatRelativeDate } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

function when(iso: string | null): string {
  if (!iso) return '—';
  return `${formatDate(iso)} · ${formatRelativeDate(iso)}`;
}

function quantity(o: AdminBatchOrder): string {
  if (o.units != null) return `${Number(o.units).toLocaleString('en-US', { maximumFractionDigits: 6 })} sh`;
  if (o.notional != null) return formatCurrency(o.notional);
  return '—';
}

function OrderCard({ order }: { order: AdminBatchOrder }) {
  const reason = order.block_reason ?? (order.trade_status === 'failed' ? order.trade_error : null);
  const filled =
    order.filled_units != null && order.filled_price != null
      ? `${Number(order.filled_units).toLocaleString('en-US', { maximumFractionDigits: 6 })} @ ${formatCurrency(order.filled_price)}`
      : null;
  const isSell = order.action === 'sell';
  return (
    <View style={styles.order} accessible accessibilityLabel={`${order.action} ${order.ticker}, ${humanize(order.status)}`}>
      <View style={styles.orderTop}>
        <View style={[styles.side, { backgroundColor: isSell ? colors.dangerSoft : colors.tealSoft }]}>
          <Text style={[styles.sideText, { color: isSell ? colors.danger : colors.success }]}>{isSell ? 'SELL' : 'BUY'}</Text>
        </View>
        <TickerLogo symbol={order.ticker} size={28} />
        <Text style={styles.ticker}>{order.ticker}</Text>
        <View style={{ flex: 1 }} />
        <Badge label={humanize(order.status)} tone={statusTone(order.status)} />
      </View>
      <View style={styles.orderRow}>
        <Text style={styles.orderMeta}>
          {quantity(order)} · est. {formatCurrency(order.est_amount)}
        </Text>
        <Text style={styles.orderMetaFaint}>#{order.seq + 1}</Text>
      </View>
      {filled ? <Text style={styles.orderMeta}>Filled {filled}</Text> : null}
      {reason ? (
        <View style={styles.reason}>
          <Ionicons name="alert-circle-outline" size={14} color={colors.danger} />
          <Text style={styles.reasonText}>{humanize(reason)}</Text>
        </View>
      ) : null}
    </View>
  );
}

export default function AdminBatchScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const batchId = Number(id);
  const { data, isLoading, isError, isRefetching, refetch } = useQuery({
    queryKey: ['admin-batch', batchId],
    queryFn: () => adminFetchBatch(batchId),
    enabled: Number.isFinite(batchId),
  });

  if (isError && !data) {
    return (
      <Screen title="Batch">
        <EmptyState icon="document-outline" title="Batch not found" message="It may have been removed." />
      </Screen>
    );
  }

  return (
    <Screen
      title={data ? `Batch #${data.id}` : 'Batch'}
      subtitle={data ? humanize(data.kind) : undefined}
      refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />}
    >
      {isLoading || !data ? (
        <>
          <SkeletonCard lines={4} />
          <SkeletonCard lines={2} />
        </>
      ) : (
        <>
          {data.problem_count > 0 ? (
            <Callout tone="danger" icon="alert-circle-outline" title={`${data.problem_count} order${data.problem_count === 1 ? '' : 's'} didn't go through`}>
              Reasons are listed on each order below.
            </Callout>
          ) : null}

          <Card style={{ marginTop: data.problem_count > 0 ? spacing.md : 0 }}>
            <View style={styles.statusRow}>
              <Badge label={humanize(data.status)} tone={statusTone(data.status)} />
              <Text style={styles.statusMeta}>{data.order_count} orders</Text>
            </View>
            <KeyValue label="User" value={`@${data.user.username ?? `user${data.user.id}`} (#${data.user.id})`} />
            <KeyValue label="Portfolio" value={data.portfolio_name ?? '—'} />
            <KeyValue label="Brokerage" value={brokerName(data.brokerage_slug)} />
            {data.amount ? <KeyValue label="Amount" value={formatCurrency(data.amount)} /> : null}
          </Card>

          <SectionLabel>Timeline</SectionLabel>
          <Card>
            <KeyValue label="Previewed" value={when(data.created_at)} />
            <KeyValue label="Confirmed" value={when(data.confirmed_at)} />
            <KeyValue label="Finished" value={when(data.completed_at)} />
            {!data.confirmed_at ? <KeyValue label="Preview expires" value={when(data.expires_at)} tone="muted" /> : null}
          </Card>

          <SectionLabel>Orders ({data.orders.length})</SectionLabel>
          {data.orders.length === 0 ? (
            <EmptyState icon="list-outline" title="No orders" message="Nothing was planned for this batch." />
          ) : (
            data.orders.map((o) => <OrderCard key={o.id} order={o} />)
          )}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  statusRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.sm },
  statusMeta: { ...typography.caption, color: colors.textMuted },
  order: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    gap: 6,
  },
  orderTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  side: { borderRadius: radius.sm, paddingHorizontal: 8, paddingVertical: 3 },
  sideText: { ...typography.overline, letterSpacing: 0.8 },
  ticker: { ...typography.headline, color: colors.textPrimary },
  orderRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  orderMeta: { ...typography.caption, ...typography.number, color: colors.textSecondary, flexShrink: 1 },
  orderMetaFaint: { ...typography.caption, color: colors.textFaint },
  reason: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  reasonText: { ...typography.caption, color: colors.danger, fontWeight: '600', flexShrink: 1 },
});
