import React from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useInfiniteQuery } from '@tanstack/react-query';
import { adminFetchLogs as listLogs } from '@/services/admin';
import { ErrorLog } from '@/models/Admin';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

const PAGE_SIZE = 20;

function levelTone(level: string): 'danger' | 'warning' | 'accent' | 'neutral' {
  const l = level.toLowerCase();
  if (l === 'error' || l === 'critical' || l === 'fatal') return 'danger';
  if (l === 'warning' || l === 'warn') return 'warning';
  if (l === 'info') return 'accent';
  return 'neutral';
}

export default function AdminLogsScreen() {
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isRefetching, refetch } =
    useInfiniteQuery({
      queryKey: ['admin-logs'],
      queryFn: ({ pageParam = 1 }) => listLogs(pageParam as number, PAGE_SIZE),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.logs.length === PAGE_SIZE ? all.length + 1 : undefined),
    });

  const logs = data?.pages.flatMap((p) => p.logs) ?? [];

  return (
    <Screen title="Error Logs" subtitle="Server errors with their request details." scroll={false}>
      <FlatList
        data={logs}
        keyExtractor={(l) => String(l.id)}
        refreshControl={
          <RefreshControl refreshing={isRefetching && !isFetchingNextPage} onRefresh={() => refetch()} tintColor={colors.textMuted} />
        }
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        onEndReachedThreshold={0.4}
        showsVerticalScrollIndicator={false}
        renderItem={({ item }: { item: ErrorLog }) => (
          <View style={styles.row}>
            <View style={styles.rowHeader}>
              <Badge label={item.level.toUpperCase()} tone={levelTone(item.level)} />
              <Text style={styles.date} numberOfLines={1}>
                {item.timestamp}
              </Text>
            </View>
            <Text style={styles.message}>{item.message}</Text>
            {item.detail ? (
              <Text style={styles.detail} numberOfLines={3}>
                {item.detail}
              </Text>
            ) : null}
          </View>
        )}
        ListEmptyComponent={
          isLoading ? (
            <View>
              {[0, 1, 2, 3].map((i) => (
                <SkeletonCard key={i} />
              ))}
            </View>
          ) : (
            <EmptyState icon="checkmark-circle-outline" title="No error logs" message="Nothing has gone wrong lately." />
          )
        }
        ListFooterComponent={isFetchingNextPage ? <ActivityIndicator color={colors.textMuted} style={styles.more} /> : null}
        contentContainerStyle={styles.list}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { paddingBottom: spacing.xl },
  row: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  rowHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.sm },
  date: { ...typography.caption, color: colors.textMuted, flexShrink: 1 },
  message: { ...typography.callout, color: colors.textPrimary },
  detail: { ...typography.mono, fontSize: 12, color: colors.textSecondary, marginTop: spacing.xs, lineHeight: 17 },
  more: { marginVertical: spacing.md },
});
