import React from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { adminFetchSystem } from '@/services/admin';
import { JobInfo } from '@/models/AdminOps';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { KeyValue, StatGrid, StatTile } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatRelativeDate } from '@/helpers/formatters';

function ago(iso: string | null): string {
  return iso ? formatRelativeDate(iso) : 'never';
}

function inFuture(iso: string | null): string {
  if (!iso) return '—';
  const ms = new Date(iso).getTime() - Date.now();
  if (ms <= 0) return 'due';
  const min = Math.round(ms / 60000);
  if (min < 60) return `in ${min}m`;
  const hrs = Math.round(min / 60);
  if (hrs < 48) return `in ${hrs}h`;
  return `in ${Math.round(hrs / 24)}d`;
}

function JobRow({ job, last }: { job: JobInfo; last: boolean }) {
  return (
    <View style={[styles.job, !last && styles.jobDivider]} accessible accessibilityLabel={`${job.label}, ${job.enabled ? 'on' : 'off'}`}>
      <View style={styles.jobTop}>
        <View style={[styles.dot, { backgroundColor: job.last_error ? colors.danger : job.enabled ? colors.success : colors.textFaint }]} />
        <Text style={styles.jobLabel} numberOfLines={2}>
          {job.label}
        </Text>
        {!job.enabled ? <Badge label="Off" /> : null}
      </View>
      <Text style={styles.jobMeta}>
        {job.enabled ? `Next ${inFuture(job.next_run_at)}` : 'Not scheduled'}
        {job.last_run_at !== null || job.id.endsWith('_fetch') ? ` · last ${ago(job.last_run_at)}` : ''}
      </Text>
      {job.last_error ? (
        <Text style={styles.jobError} numberOfLines={2}>
          Last error: {job.last_error}
        </Text>
      ) : null}
    </View>
  );
}

export default function AdminSystemScreen() {
  const { data, isLoading, isError, isRefetching, refetch } = useQuery({
    queryKey: ['admin-system'],
    queryFn: adminFetchSystem,
    refetchInterval: 60_000,
  });

  const refresh = <RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />;

  if (isLoading) {
    return (
      <Screen title="System health">
        <SkeletonCard lines={2} />
        <SkeletonCard lines={4} />
        <SkeletonCard lines={4} />
      </Screen>
    );
  }
  if (isError || !data) {
    return (
      <Screen title="System health" refreshControl={refresh}>
        <EmptyState icon="cloud-offline-outline" title="Couldn't reach the server" message="Pull down to try again." />
      </Screen>
    );
  }

  const c = data.counts;
  const failing = data.jobs.filter((j) => j.last_error).length;

  return (
    <Screen title="System health" subtitle={`${data.env} · checked ${formatRelativeDate(data.server_time)}`} refreshControl={refresh}>
      <Reveal>
        {data.database_ok && failing === 0 ? (
          <Callout tone="success" icon="checkmark-circle-outline" title="All systems normal">
            Database reachable, no job errors.
          </Callout>
        ) : (
          <Callout tone="danger" icon="alert-circle-outline" title="Needs attention">
            {[!data.database_ok && 'Database unreachable.', failing > 0 && `${failing} job${failing === 1 ? '' : 's'} reported an error.`]
              .filter(Boolean)
              .join(' ')}
          </Callout>
        )}
      </Reveal>

      <SectionLabel>Last 24 hours</SectionLabel>
      <StatGrid>
        <StatTile label="Trades" value={String(c.trades_last_24h)} />
        <StatTile label="Failed" value={String(c.failed_trades_last_24h)} tone={c.failed_trades_last_24h ? 'danger' : 'default'} />
        <StatTile label="Rebalances" value={String(c.pending_rebalances)} hint="pending" />
      </StatGrid>

      <SectionLabel>Totals</SectionLabel>
      <StatGrid>
        <StatTile label="Users" value={String(c.users)} hint={`${c.active_users} active`} />
        <StatTile label="Subs" value={String(c.active_subscriptions)} hint="active" />
        <StatTile label="Links" value={String(c.active_connections)} hint="brokerage" />
        <StatTile label="Portfolios" value={String(c.portfolios)} hint={`${c.public_portfolios} public`} />
        <StatTile label="Drafts" value={String(c.open_drafts)} hint="to review" tone={c.open_drafts ? 'warning' : 'default'} />
      </StatGrid>

      <SectionLabel>Scheduled jobs</SectionLabel>
      <Card compact>
        {data.jobs.map((j, i) => (
          <JobRow key={j.id} job={j} last={i === data.jobs.length - 1} />
        ))}
      </Card>

      <SectionLabel>Data</SectionLabel>
      <Card>
        <KeyValue label="Database" value={data.database_ok ? 'Reachable' : 'Unreachable'} tone={data.database_ok ? 'success' : 'danger'} />
        <KeyValue label="Price provider" value={data.price_provider} tone={data.price_provider === 'none' ? 'warning' : 'default'} />
        <KeyValue label="Price histories" value={`${data.price_symbols} · ${ago(data.prices_last_fetched_at)}`} />
        <KeyValue label="Performance" value={`${data.performance_portfolios} · ${ago(data.performance_last_computed_at)}`} />
      </Card>
      <View style={styles.note}>
        <Ionicons name="information-circle-outline" size={14} color={colors.textFaint} />
        <Text style={styles.noteText}>Refreshes every minute. Feature switches are on the Settings screen.</Text>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  job: { paddingVertical: spacing.sm + 4, gap: 4 },
  jobDivider: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.borderStrong },
  jobTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  dot: { width: 8, height: 8, borderRadius: radius.pill },
  jobLabel: { ...typography.callout, color: colors.textPrimary, fontWeight: '600', flex: 1 },
  jobMeta: { ...typography.caption, color: colors.textMuted, marginLeft: spacing.md },
  jobError: { ...typography.caption, color: colors.danger, marginLeft: spacing.md },
  note: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: spacing.md },
  noteText: { ...typography.caption, color: colors.textFaint, flex: 1 },
});
