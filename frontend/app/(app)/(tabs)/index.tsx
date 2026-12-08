import React, { useEffect, useState } from 'react';
import {
  FlatList,
  Image,
  RefreshControl,
  SafeAreaView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  fetchPendingRebalances,
  ignoreRebalance,
  fetchMyPortfolios,
} from '@/services/portfolio';
import { fetchEntitlement } from '@/services/subscription';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { TradeReceipt } from '@/models/TradeBatch';
import { Portfolio } from '@/models/Portfolio';
import { RebalanceConfirmSheet } from '@/components/portfolio/RebalanceConfirmSheet';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Toast } from '@/components/ui/Toast';
import { useAuthStore } from '@/stores/authStore';
import { colors, spacing, typography, radius, shadow } from '@/helpers/designTokens';

function getGreeting(): string {
  const h = new Date().getHours();
  if (h < 12) return 'Good morning';
  if (h < 17) return 'Good afternoon';
  return 'Good evening';
}

function formatReturn(val: string | null): { label: string; color: string } {
  if (val === null) return { label: '—', color: colors.textMuted };
  const num = parseFloat(val);
  const sign = num >= 0 ? '+' : '';
  return {
    label: `${sign}${num.toFixed(2)}%`,
    color: num >= 0 ? colors.success : colors.danger,
  };
}

function DashboardPortfolioCard({
  portfolio,
  onPress,
}: {
  portfolio: Portfolio;
  onPress: () => void;
}) {
  const ret = formatReturn(portfolio.total_return_pct);
  const initials = portfolio.name.charAt(0).toUpperCase();

  return (
    <TouchableOpacity style={cardStyles.card} onPress={onPress} activeOpacity={0.85}>
      {portfolio.icon_url ? (
        <Image source={{ uri: portfolio.icon_url }} style={cardStyles.icon} />
      ) : (
        <View style={cardStyles.iconFallback}>
          <Text style={cardStyles.iconText}>{initials}</Text>
        </View>
      )}
      <View style={cardStyles.info}>
        <Text style={cardStyles.name} numberOfLines={1}>{portfolio.name}</Text>
        <Text style={cardStyles.sub}>{portfolio.holdings.length} holdings</Text>
      </View>
      <Text style={[cardStyles.return, { color: ret.color }]}>{ret.label}</Text>
    </TouchableOpacity>
  );
}

function ExploreBar() {
  return (
    <TouchableOpacity
      style={exploreStyles.bar}
      onPress={() => router.push('/(app)/(tabs)/marketplace')}
      activeOpacity={0.8}
    >
      <Ionicons name="search-outline" size={18} color={colors.textMuted} />
      <Text style={exploreStyles.text}>Explore portfolios</Text>
    </TouchableOpacity>
  );
}

export default function DashboardScreen() {
  const qc = useQueryClient();
  const { user } = useAuthStore();
  const [activeRebalance, setActiveRebalance] = useState<PendingRebalance | null>(null);
  const [snoozedIds, setSnoozedIds] = useState<number[]>([]);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const {
    data: rebalances = [],
    isLoading: loadingRebalances,
    refetch: refetchRebalances,
  } = useQuery({ queryKey: ['pending-rebalances'], queryFn: fetchPendingRebalances });

  const {
    data: portfolios = [],
    isLoading: loadingPortfolios,
    refetch: refetchPortfolios,
  } = useQuery({ queryKey: ['my-portfolios'], queryFn: fetchMyPortfolios });

  const { data: entitlement } = useQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement });

  function handleRebalanceDone(receipt: TradeReceipt) {
    setActiveRebalance(null);
    qc.invalidateQueries({ queryKey: ['pending-rebalances'] });
    qc.invalidateQueries({ queryKey: ['my-portfolios'] });
    qc.invalidateQueries({ queryKey: ['trade-history'] });
    setToast({ message: receipt.message, variant: 'success' });
  }

  const ignoreMutation = useMutation({
    mutationFn: (id: number) => ignoreRebalance(id),
    onSuccess: (_, id) => {
      setActiveRebalance(null);
      setSnoozedIds((prev) => prev.filter((sId) => sId !== id));
      qc.invalidateQueries({ queryKey: ['pending-rebalances'] });
    },
    onError: () => setToast({ message: 'Failed to ignore rebalance.', variant: 'error' }),
  });

  // Opened from a twintrades://rebalance/{id} link: show that rebalance once it loads.
  const { rebalance: linkedRebalance } = useLocalSearchParams<{ rebalance?: string }>();
  useEffect(() => {
    if (!linkedRebalance || rebalances.length === 0) return;
    const match = rebalances.find((r) => String(r.id) === linkedRebalance);
    if (match) setActiveRebalance(match);
    router.setParams({ rebalance: undefined });
  }, [linkedRebalance, rebalances]);

  const isLoading = loadingRebalances || loadingPortfolios;
  const firstName = (user?.display_name ?? user?.username ?? '').split(' ')[0];

  const activeRebalances = rebalances.filter((r) => !snoozedIds.includes(r.id));
  const snoozedRebalances = rebalances.filter((r) => snoozedIds.includes(r.id));

  const activePortfolio = activeRebalance
    ? (portfolios.find((p) => p.id === activeRebalance.portfolio_id) ?? null)
    : null;

  return (
    <SafeAreaView style={styles.safe}>
      {isLoading && <LoadingOverlay />}

      <FlatList
        data={portfolios}
        keyExtractor={(p) => String(p.id)}
        refreshControl={
          <RefreshControl
            refreshing={false}
            onRefresh={() => {
              refetchRebalances();
              refetchPortfolios();
              qc.invalidateQueries({ queryKey: ['entitlement'] });
            }}
            tintColor={colors.accent}
          />
        }
        ListHeaderComponent={
          <View style={styles.header}>
            <Text style={styles.greeting}>{getGreeting()}{firstName ? `, ${firstName}` : ''}</Text>

            {entitlement && entitlement.over_limit > 0 && (
              <TouchableOpacity
                style={styles.rebalanceBanner}
                onPress={() => router.push('/(app)/settings/choose-portfolios')}
                accessibilityRole="button"
              >
                <Ionicons name="layers-outline" size={16} color={colors.warning} />
                <Text style={[styles.rebalanceText, { flex: 1, marginLeft: spacing.xs }]}>
                  Your {entitlement.tier_name} plan covers {entitlement.slots}{' '}
                  {entitlement.slots === 1 ? 'portfolio' : 'portfolios'}. Choose which to keep{' '}
                  <Text style={styles.reviewLink}>→ Choose</Text>
                </Text>
              </TouchableOpacity>
            )}

            {activeRebalances.length > 0 && (
              <View style={styles.rebalanceBanner}>
                <Ionicons name="alert-circle-outline" size={16} color={colors.warning} />
                <View style={{ flex: 1, marginLeft: spacing.xs }}>
                  {activeRebalances.map((r) => {
                    const p = portfolios.find((x) => x.id === r.portfolio_id);
                    const label = p ? p.name : `Portfolio #${r.portfolio_id}`;
                    return (
                      <TouchableOpacity key={r.id} onPress={() => setActiveRebalance(r)}>
                        <Text style={styles.rebalanceText}>
                          {label} needs review{' '}
                          <Text style={styles.reviewLink}>→ Review</Text>
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>
              </View>
            )}

            {snoozedRebalances.length > 0 && (
              <View style={styles.pendingActionsSection}>
                <Text style={styles.pendingActionsTitle}>Pending Actions</Text>
                {snoozedRebalances.map((r) => {
                  const p = portfolios.find((x) => x.id === r.portfolio_id);
                  const label = p ? p.name : `Portfolio #${r.portfolio_id}`;
                  return (
                    <View key={r.id} style={styles.pendingActionRow}>
                      <Text style={styles.pendingActionLabel} numberOfLines={1}>{label}</Text>
                      <View style={styles.pendingActionBtns}>
                        <TouchableOpacity onPress={() => setActiveRebalance(r)}>
                          <Text style={styles.pendingActionReview}>Review</Text>
                        </TouchableOpacity>
                        <TouchableOpacity onPress={() => ignoreMutation.mutate(r.id)}>
                          <Text style={styles.pendingActionIgnore}>Ignore</Text>
                        </TouchableOpacity>
                      </View>
                    </View>
                  );
                })}
              </View>
            )}

            <Text style={styles.sectionLabel}>Your Portfolios</Text>
          </View>
        }
        renderItem={({ item }: { item: Portfolio }) => (
          <DashboardPortfolioCard
            portfolio={item}
            onPress={() => router.push(`/portfolio/${item.id}`)}
          />
        )}
        ListEmptyComponent={
          !isLoading ? (
            <View style={styles.emptyState}>
              <Ionicons name="briefcase-outline" size={48} color={colors.textMuted} />
              <Text style={styles.emptyTitle}>No portfolios yet</Text>
              <Text style={styles.emptyText}>Follow a portfolio to get started with automated investing.</Text>
            </View>
          ) : null
        }
        ListFooterComponent={
          <View style={styles.footerWrap}>
            <ExploreBar />
          </View>
        }
        contentContainerStyle={styles.list}
      />

      <RebalanceConfirmSheet
        rebalance={activeRebalance}
        portfolioName={activePortfolio?.name}
        onComplete={handleRebalanceDone}
        onIgnore={async (id) => { await ignoreMutation.mutateAsync(id); }}
        onSnooze={(id) => {
          setSnoozedIds((prev) => [...prev, id]);
          setActiveRebalance(null);
        }}
        onDismiss={() => setActiveRebalance(null)}
      />

      {toast && (
        <Toast
          message={toast.message}
          variant={toast.variant}
          visible
          onHide={() => setToast(null)}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  list: { padding: spacing.md, paddingBottom: spacing.xl },
  header: { marginBottom: spacing.md },
  greeting: {
    fontSize: 26,
    fontWeight: '700',
    color: colors.textPrimary,
    marginBottom: spacing.md,
  },
  rebalanceBanner: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    backgroundColor: '#FFF8E7',
    borderRadius: radius.md,
    padding: spacing.sm + 2,
    marginBottom: spacing.md,
    borderWidth: 1,
    borderColor: colors.warning,
  },
  rebalanceText: { ...typography.caption, color: colors.textPrimary, paddingVertical: 2 },
  reviewLink: { color: colors.accent, fontWeight: '600' },
  pendingActionsSection: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    padding: spacing.sm + 2,
    marginBottom: spacing.md,
    borderWidth: 1,
    borderColor: colors.border,
  },
  pendingActionsTitle: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: spacing.xs,
  },
  pendingActionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: spacing.xs,
  },
  pendingActionLabel: {
    ...typography.body,
    color: colors.textPrimary,
    flex: 1,
    marginRight: spacing.sm,
  },
  pendingActionBtns: {
    flexDirection: 'row',
    gap: spacing.md,
  },
  pendingActionReview: {
    ...typography.caption,
    color: colors.accent,
    fontWeight: '600',
  },
  pendingActionIgnore: {
    ...typography.caption,
    color: colors.danger,
    fontWeight: '500',
  },
  sectionLabel: {
    ...typography.headline,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    fontSize: 12,
    marginBottom: spacing.xs,
  },
  emptyState: {
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.xl,
    gap: spacing.sm,
  },
  emptyTitle: { ...typography.headline, color: colors.textPrimary },
  emptyText: { ...typography.body, color: colors.textMuted, textAlign: 'center' },
  footerWrap: { marginTop: spacing.lg },
});

const cardStyles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.sm,
    borderWidth: 1,
    borderColor: colors.border,
    ...shadow.card,
  },
  icon: { width: 44, height: 44, borderRadius: 22 },
  iconFallback: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: colors.accent + '22',
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconText: { fontSize: 18, fontWeight: '700', color: colors.accent },
  info: { flex: 1, marginLeft: spacing.sm },
  name: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  sub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  return: { fontSize: 15, fontWeight: '700' },
});

const exploreStyles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingVertical: spacing.sm + 4,
    paddingHorizontal: spacing.md,
    borderWidth: 1,
    borderColor: colors.border,
    gap: spacing.sm,
    ...shadow.card,
  },
  text: { ...typography.body, color: colors.textMuted },
});


