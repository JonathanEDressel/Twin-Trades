import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { adminFetchRevenue as fetchRevenue } from '@/services/admin';
import { formatCurrency } from '@/helpers/formatters';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Reveal } from '@/components/ui/Reveal';
import { Skeleton } from '@/components/ui/Skeleton';

function StatTile({ label, value }: { label: string; value?: string }) {
  return (
    <View style={styles.tile}>
      <Text style={styles.tileLabel}>{label}</Text>
      {value === undefined ? (
        <Skeleton width="70%" height={20} style={{ marginTop: 6 }} />
      ) : (
        <Text style={styles.tileValue} numberOfLines={1} adjustsFontSizeToFit>
          {value}
        </Text>
      )}
    </View>
  );
}

export default function AdminDashboard() {
  const { data: revenue, isError } = useQuery({
    queryKey: ['admin-revenue'],
    queryFn: fetchRevenue,
  });

  const show = !isError;

  return (
    <Screen title="Admin" subtitle="Revenue, people and portfolios.">
      {show && (
        <Reveal style={styles.tiles}>
          <StatTile label="MRR" value={revenue ? formatCurrency(parseFloat(revenue.monthly_revenue)) : undefined} />
          <StatTile label="Total" value={revenue ? formatCurrency(parseFloat(revenue.total_revenue)) : undefined} />
          <StatTile label="Subs" value={revenue ? String(revenue.active_subscriptions) : undefined} />
        </Reveal>
      )}

      <SectionLabel>Manage</SectionLabel>
      <Reveal delay={60}>
        <ListGroup>
          <ListRow title="Users" icon="people-outline" onPress={() => router.push('/(app)/admin/users')} />
          <ListRow title="Portfolios" icon="briefcase-outline" onPress={() => router.push('/(app)/admin/portfolios')} />
          <ListRow
            title="Trackers"
            subtitle="Congress and 13F drafts"
            icon="business-outline"
            onPress={() => router.push('/(app)/admin/congress' as any)}
          />
        </ListGroup>
      </Reveal>

      <SectionLabel>Logs</SectionLabel>
      <Reveal delay={120}>
        <ListGroup>
          <ListRow title="Change Logs" icon="time-outline" onPress={() => router.push('/(app)/admin/changelog')} />
          <ListRow
            title="Error Logs"
            icon="warning-outline"
            iconColor={colors.warning}
            onPress={() => router.push('/(app)/admin/logs')}
          />
        </ListGroup>
      </Reveal>
    </Screen>
  );
}

const styles = StyleSheet.create({
  tiles: { flexDirection: 'row', gap: spacing.sm },
  tile: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: spacing.sm + 6,
    paddingHorizontal: spacing.sm + 4,
  },
  tileLabel: { ...typography.overline, color: colors.textMuted },
  tileValue: { ...typography.headline, ...typography.number, color: colors.textPrimary, marginTop: 6 },
});
