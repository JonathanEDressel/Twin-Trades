import React, { useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Image,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  adminFetchPortfolios,
  adminCreatePortfolio,
  adminTogglePortfolio,
  adminDeletePortfolio,
} from '@/services/admin';
import { AdminPortfolio } from '@/models/Portfolio';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Toast } from '@/components/ui/Toast';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { TextField } from '@/components/ui/TextField';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { AdminSheet, FilterChips, TAP, confirmAction, errorMessage } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatPercent } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

const PAGE_SIZE = 20;

type Visibility = 'all' | 'public' | 'private';
const VISIBILITY: { value: Visibility; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'public', label: 'Public' },
  { value: 'private', label: 'Private' },
];

export default function AdminPortfoliosScreen() {
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [draftName, setDraftName] = useState('');
  const [draftDescription, setDraftDescription] = useState('');
  const [draftIconUrl, setDraftIconUrl] = useState('');
  const [visibility, setVisibility] = useState<Visibility>('all');

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isRefetching, refetch } =
    useInfiniteQuery({
      queryKey: ['admin-portfolios'],
      queryFn: ({ pageParam = 1 }) => adminFetchPortfolios(pageParam as number, PAGE_SIZE),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.portfolios.length === PAGE_SIZE ? all.length + 1 : undefined),
    });

  const allPortfolios = data?.pages.flatMap((p) => p.portfolios) ?? [];
  const total = data?.pages[0]?.total;
  const portfolios =
    visibility === 'all' ? allPortfolios : allPortfolios.filter((p) => p.is_active === (visibility === 'public'));

  const createMutation = useMutation({
    mutationFn: () =>
      adminCreatePortfolio({
        name: draftName.trim(),
        description: draftDescription.trim() || undefined,
        icon_url: draftIconUrl.trim() || undefined,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setShowCreate(false);
      resetDraft();
      router.push(`/(app)/admin/portfolios/${created.id}` as any);
    },
    onError: (e) => setToast({ message: errorMessage(e, 'Failed to create portfolio') ?? 'Cancelled', variant: 'error' }),
  });

  const toggleMutation = useMutation({
    mutationFn: (id: number) => adminTogglePortfolio(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin-portfolios'] }),
    onError: (e) => setToast({ message: errorMessage(e, 'Failed to update portfolio') ?? 'Cancelled', variant: 'error' }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => adminDeletePortfolio(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setToast({ message: 'Portfolio deleted', variant: 'success' });
    },
    onError: (e) => {
      const message = errorMessage(e, 'Failed to delete portfolio');
      if (message) setToast({ message, variant: 'error' });
    },
  });

  function resetDraft() {
    setDraftName('');
    setDraftDescription('');
    setDraftIconUrl('');
  }

  async function confirmDelete(p: AdminPortfolio) {
    const ok = await confirmAction({
      title: 'Delete portfolio',
      message: `Delete "${p.name}"? This removes all ${p.user_count} follower(s) and cannot be undone.`,
      confirmText: 'Delete',
      destructive: true,
    });
    if (ok) deleteMutation.mutate(p.id);
  }

  function closeCreate() {
    setShowCreate(false);
    resetDraft();
  }

  function renderItem({ item: p }: { item: AdminPortfolio }) {
    const topHoldings = p.holdings
      .slice(0, 4)
      .map((h) => `${h.ticker} ${h.target_pct}%`)
      .join(' · ');
    const moreCount = p.holdings.length > 4 ? p.holdings.length - 4 : 0;
    const ret = p.return_1m != null ? parseFloat(p.return_1m) : null;

    return (
      <View style={styles.card}>
        <PressableScale
          onPress={() => router.push(`/(app)/admin/portfolios/${p.id}` as any)}
          scaleTo={0.985}
          accessibilityRole="button"
          accessibilityLabel={`Edit ${p.name}`}
        >
          <View style={styles.cardTop}>
            {p.icon_url ? (
              <Image source={{ uri: p.icon_url }} style={styles.icon} resizeMode="cover" />
            ) : (
              <View style={styles.iconFallback}>
                <Text style={styles.iconLetter}>{p.name.charAt(0).toUpperCase()}</Text>
              </View>
            )}
            <View style={{ flex: 1 }}>
              <View style={styles.titleRow}>
                <Text style={styles.portfolioName} numberOfLines={1}>
                  {p.name}
                </Text>
                <Badge label={p.is_active ? 'Public' : 'Private'} tone={p.is_active ? 'success' : 'neutral'} />
              </View>
              {p.description ? (
                <Text style={styles.description} numberOfLines={2}>
                  {p.description}
                </Text>
              ) : null}
            </View>
            <Ionicons name="chevron-forward" size={16} color={colors.textFaint} />
          </View>

          {topHoldings ? (
            <View style={styles.holdingsLine}>
              <View style={styles.logoStack}>
                {p.holdings.slice(0, 4).map((h, i) => (
                  <TickerLogo
                    key={h.ticker}
                    symbol={h.ticker}
                    size={20}
                    style={[styles.stackedLogo, i > 0 && { marginLeft: -6 }]}
                  />
                ))}
              </View>
              <Text style={[styles.holdingsSummary, styles.flexShrink]} numberOfLines={1}>
                {topHoldings}
                {moreCount > 0 ? ` +${moreCount} more` : ''}
              </Text>
            </View>
          ) : (
            <Text style={styles.noHoldings}>No holdings set</Text>
          )}

          <View style={styles.statsRow}>
            <View style={styles.stat}>
              <Text style={styles.statLabel}>Users</Text>
              <Text style={styles.statValue}>{p.user_count}</Text>
            </View>
            <View style={styles.stat}>
              <Text style={styles.statLabel}>Invested</Text>
              <Text style={styles.statValue}>{formatCurrency(p.total_invested)}</Text>
            </View>
            {ret !== null ? (
              <View style={styles.stat}>
                <Text style={styles.statLabel}>1M Return</Text>
                <Text style={[styles.statValue, { color: ret >= 0 ? colors.success : colors.danger }]}>
                  {formatPercent(p.return_1m!)}
                </Text>
              </View>
            ) : null}
          </View>
        </PressableScale>

        <View style={styles.cardActions}>
          <Pressable
            style={({ pressed }) => [styles.actionBtn, pressed && styles.actionPressed]}
            onPress={() => toggleMutation.mutate(p.id)}
            accessibilityRole="button"
            accessibilityLabel={`${p.is_active ? 'Make private' : 'Make public'}: ${p.name}`}
          >
            <Ionicons
              name={p.is_active ? 'eye-off-outline' : 'eye-outline'}
              size={15}
              color={p.is_active ? colors.warning : colors.success}
            />
            <Text style={[styles.actionText, { color: p.is_active ? colors.warning : colors.success }]}>
              {p.is_active ? 'Make private' : 'Make public'}
            </Text>
          </Pressable>
          <View style={styles.actionDivider} />
          <Pressable
            style={({ pressed }) => [styles.actionBtn, pressed && styles.actionPressed]}
            onPress={() => confirmDelete(p)}
            accessibilityRole="button"
            accessibilityLabel={`Delete ${p.name}`}
          >
            <Ionicons name="trash-outline" size={15} color={colors.danger} />
            <Text style={[styles.actionText, { color: colors.danger }]}>Delete</Text>
          </Pressable>
        </View>
      </View>
    );
  }

  const isBusy = createMutation.isPending || toggleMutation.isPending || deleteMutation.isPending;

  return (
    <Screen
      title="Portfolios"
      subtitle={total != null ? `${total} portfolio${total === 1 ? '' : 's'}` : undefined}
      scroll={false}
      footer={<PrimaryButton title="New portfolio" onPress={() => setShowCreate(true)} />}
    >
      <FilterChips label="Visibility" options={VISIBILITY} value={visibility} onChange={setVisibility} />
      <FlatList
        data={portfolios}
        keyExtractor={(p) => String(p.id)}
        renderItem={renderItem}
        contentContainerStyle={styles.list}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={isRefetching && !isFetchingNextPage} onRefresh={refetch} tintColor={colors.textMuted} />
        }
        onEndReached={() => {
          if (hasNextPage && !isFetchingNextPage) fetchNextPage();
        }}
        onEndReachedThreshold={0.3}
        ListEmptyComponent={
          isLoading ? (
            <View>
              {[0, 1, 2].map((i) => (
                <SkeletonCard key={i} lines={3} />
              ))}
            </View>
          ) : (
            <EmptyState
              icon="briefcase-outline"
              title={visibility === 'all' ? 'No portfolios yet' : `No ${visibility} portfolios`}
              message={visibility === 'all' ? 'Create one to start building its holdings.' : 'Try another filter.'}
            />
          )
        }
        ListFooterComponent={isFetchingNextPage ? <ActivityIndicator color={colors.textMuted} style={styles.more} /> : null}
      />

      <AdminSheet
        visible={showCreate}
        title="New portfolio"
        subtitle="Starts private. Add holdings, then make it public."
        onClose={closeCreate}
        footer={
          <PrimaryButton
            title="Create"
            loading={createMutation.isPending}
            disabled={!draftName.trim() || createMutation.isPending}
            onPress={() => {
              if (draftName.trim()) createMutation.mutate();
            }}
          />
        }
      >
        <TextField label="Name" value={draftName} onChangeText={setDraftName} placeholder="e.g. Tech Growth" maxLength={200} />
        <TextField
          label="Description"
          value={draftDescription}
          onChangeText={setDraftDescription}
          placeholder="Optional"
          multiline
          numberOfLines={3}
          style={styles.multiline}
        />
        <TextField
          label="Image URL"
          value={draftIconUrl}
          onChangeText={setDraftIconUrl}
          placeholder="https://…"
          autoCapitalize="none"
          keyboardType="url"
          hint="Must be https."
        />
      </AdminSheet>

      {isBusy && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { paddingTop: spacing.xs, paddingBottom: spacing.lg },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm + 4,
  },
  cardTop: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm + 4 },
  icon: { width: 40, height: 40, borderRadius: 20, backgroundColor: colors.surfaceRaised },
  iconFallback: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconLetter: { ...typography.headline, color: colors.textSecondary },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  portfolioName: { ...typography.headline, color: colors.textPrimary, flexShrink: 1 },
  description: { ...typography.caption, color: colors.textMuted, marginTop: 4, lineHeight: 18 },
  holdingsSummary: { ...typography.caption, color: colors.textSecondary },
  holdingsLine: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.sm + 4 },
  logoStack: { flexDirection: 'row' },
  stackedLogo: { borderWidth: 1.5, borderColor: colors.surface },
  flexShrink: { flexShrink: 1 },
  noHoldings: { ...typography.caption, color: colors.textMuted, fontStyle: 'italic', marginTop: spacing.sm + 4 },
  statsRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    marginTop: spacing.sm + 4,
    paddingTop: spacing.sm + 4,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
  },
  stat: { flex: 1 },
  statLabel: { ...typography.overline, color: colors.textMuted },
  statValue: { ...typography.callout, ...typography.number, color: colors.textPrimary, fontWeight: '600', marginTop: 3 },
  cardActions: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: spacing.sm,
    paddingTop: spacing.xs,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
  },
  actionBtn: {
    flex: 1,
    minHeight: TAP,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    borderRadius: radius.sm,
  },
  actionPressed: { backgroundColor: colors.surfacePressed },
  actionDivider: { width: StyleSheet.hairlineWidth, alignSelf: 'stretch', backgroundColor: colors.borderStrong },
  actionText: { ...typography.caption, fontWeight: '600' },
  more: { marginVertical: spacing.md },

  multiline: { minHeight: 80, textAlignVertical: 'top' },
});
