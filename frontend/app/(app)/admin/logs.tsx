import React from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useInfiniteQuery } from '@tanstack/react-query';
import { adminFetchLogs as listLogs } from '@/services/admin';
import { ErrorLog } from '@/models/Admin';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatDate } from '@/helpers/formatters';

const PAGE_SIZE = 20;
const NEWLINE = '\n';

/** The deepest frame in the app's own code (backend/app/...), else the last frame. */
function whereItFailed(traceback: string): string {
  const lines = traceback.trim().split(NEWLINE);
  const frames = lines.filter((l) => l.trimStart().startsWith('File "'));
  const own = frames.filter((l) => /[\/]app[\/]/.test(l) && !/site-packages/.test(l));
  const frame = (own.length ? own[own.length - 1] : frames[frames.length - 1]) ?? '';
  const short = frame.trim().replace(/^File ".*?[\/](app[\/][^"]+)"/, 'File "$1"');
  const errorType = lines[lines.length - 1]?.trim() ?? '';
  return [short, errorType].filter(Boolean).join(NEWLINE);
}

function statusTone(status: number | null): 'danger' | 'warning' | 'neutral' {
  if (status == null) return 'neutral';
  return status >= 500 ? 'danger' : status >= 400 ? 'warning' : 'neutral';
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
              <Badge label={item.status_code != null ? String(item.status_code) : 'ERROR'} tone={statusTone(item.status_code)} />
              <Text style={styles.date} numberOfLines={1}>
                {formatDate(item.created_at)}
              </Text>
            </View>
            <Text style={styles.message}>{item.message}</Text>
            {item.path ? (
              <Text style={styles.detail} numberOfLines={1}>
                {[item.method, item.path].filter(Boolean).join(' ')}
              </Text>
            ) : null}
            {item.traceback ? (
              <Text style={styles.detail} numberOfLines={3}>
                {whereItFailed(item.traceback)}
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
