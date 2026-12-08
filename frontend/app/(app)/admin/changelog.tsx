import React from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useInfiniteQuery } from '@tanstack/react-query';
import { adminFetchChangelog as listChangelog } from '@/services/admin';
import { ChangeLogEntry } from '@/models/Admin';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatDate } from '@/helpers/formatters';

const PAGE_SIZE = 20;

function actionTone(action: string): 'success' | 'danger' | 'accent' | 'neutral' {
  const a = action.toLowerCase();
  if (a.includes('delete') || a.includes('remove')) return 'danger';
  if (a.includes('create') || a.includes('publish')) return 'success';
  if (a.includes('update') || a.includes('edit') || a.includes('toggle')) return 'accent';
  return 'neutral';
}

export default function AdminChangelogScreen() {
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isRefetching, refetch } =
    useInfiniteQuery({
      queryKey: ['admin-changelog'],
      queryFn: ({ pageParam = 1 }) => listChangelog(pageParam as number, PAGE_SIZE),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.entries.length === PAGE_SIZE ? all.length + 1 : undefined),
    });

  const entries = data?.pages.flatMap((p) => p.entries) ?? [];

  return (
    <Screen title="Changelog" subtitle="Every admin action, newest first." scroll={false}>
      <FlatList
        data={entries}
        keyExtractor={(e) => String(e.id)}
        refreshControl={
          <RefreshControl refreshing={isRefetching && !isFetchingNextPage} onRefresh={() => refetch()} tintColor={colors.textMuted} />
        }
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        onEndReachedThreshold={0.4}
        showsVerticalScrollIndicator={false}
        renderItem={({ item }: { item: ChangeLogEntry }) => (
          <View style={styles.row}>
            <View style={styles.rowHeader}>
              <Badge label={item.action.toUpperCase()} tone={actionTone(item.action)} />
              <Text style={styles.date}>{formatDate(item.created_at)}</Text>
            </View>
            <Text style={styles.entity}>
              {item.entity_type} <Text style={styles.id}>#{item.entity_id}</Text>
            </Text>
            {item.detail ? <Text style={styles.detail}>{item.detail}</Text> : null}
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
            <EmptyState icon="time-outline" title="No changelog entries" message="Admin actions will show up here." />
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
  rowHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: spacing.sm },
  entity: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  id: { color: colors.textMuted, fontWeight: '400', ...typography.number },
  detail: { ...typography.caption, color: colors.textSecondary, marginTop: spacing.xs, lineHeight: 18 },
  date: { ...typography.caption, color: colors.textMuted },
  more: { marginVertical: spacing.md },
});
