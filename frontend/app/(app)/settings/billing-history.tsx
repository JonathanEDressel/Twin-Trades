import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useQuery } from '@tanstack/react-query';
import { fetchBillingHistory } from '@/services/subscription';
import { BillingEvent, BillingEventType } from '@/models/Subscription';
import { Screen } from '@/components/ui/Screen';
import { ListGroup } from '@/components/ui/ListRow';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, spacing, typography } from '@/helpers/designTokens';

const EVENT_LABELS: Record<BillingEventType, string> = {
  payment_success: 'Payment',
  payment_failed: 'Payment failed',
  renewal: 'Renewal',
  refund: 'Refund',
  cancellation: 'Cancelled',
};

const EVENT_COLORS: Record<BillingEventType, string> = {
  payment_success: colors.textPrimary,
  payment_failed: colors.danger,
  renewal: colors.textPrimary,
  refund: colors.warning,
  cancellation: colors.textMuted,
};

const DOT_COLORS: Record<BillingEventType, string> = {
  payment_success: colors.success,
  payment_failed: colors.danger,
  renewal: colors.success,
  refund: colors.warning,
  cancellation: colors.warning,
};

function formatAmount(event: BillingEvent): string {
  const prefix = event.event_type === 'refund' ? '-' : '';
  return `${prefix}$${parseFloat(event.amount).toFixed(2)} ${event.currency}`;
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
}

export default function BillingHistoryScreen() {
  const { data, isLoading } = useQuery({
    queryKey: ['billing-history'],
    queryFn: () => fetchBillingHistory(1, 50),
  });

  const events = data?.events ?? [];

  return (
    <Screen title="Billing history">
      {isLoading ? (
        <View style={{ gap: spacing.sm + 4 }}>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={56} rounded={14} />
          ))}
        </View>
      ) : events.length === 0 ? (
        <EmptyState icon="receipt-outline" title="No billing events yet" message="Payments and renewals show up here." />
      ) : (
        <Reveal delay={40}>
          <ListGroup>
            {events.map((event) => (
              <View key={event.id} style={styles.row}>
                <View style={[styles.dot, { backgroundColor: DOT_COLORS[event.event_type] }]} />
                <View style={styles.rowContent}>
                  <Text style={styles.eventLabel}>{EVENT_LABELS[event.event_type]}</Text>
                  <Text style={styles.eventDate}>{formatDate(event.occurred_at)}</Text>
                </View>
                <Text style={[styles.amount, { color: EVENT_COLORS[event.event_type] }]}>{formatAmount(event)}</Text>
              </View>
            ))}
          </ListGroup>
        </Reveal>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: spacing.md, paddingVertical: 14, gap: spacing.sm + 4 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  rowContent: { flex: 1 },
  eventLabel: { ...typography.body, color: colors.textPrimary },
  eventDate: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  amount: { ...typography.callout, ...typography.number, fontWeight: '600' },
});
