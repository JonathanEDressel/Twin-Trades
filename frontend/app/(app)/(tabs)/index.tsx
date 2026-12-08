import React, { useEffect, useState } from 'react';
import { Image, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { fetchPendingRebalances, ignoreRebalance, fetchMyPortfolios } from '@/services/portfolio';
import { fetchEntitlement } from '@/services/subscription';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { TradeReceipt } from '@/models/TradeBatch';
import { Portfolio } from '@/models/Portfolio';
import { RebalanceConfirmSheet } from '@/components/portfolio/RebalanceConfirmSheet';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Card, Badge, Callout } from '@/components/ui/Card';
import { PressableScale } from '@/components/ui/PressableScale';
import { Reveal } from '@/components/ui/Reveal';
import { Skeleton, SkeletonCard, EmptyState } from '@/components/ui/Skeleton';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { useAuthStore } from '@/stores/authStore';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatTimeLeft } from '@/helpers/formatters';

function getGreeting(): string {
  const h = new Date().getHours();
  if (h < 12) return 'Good morning';
  if (h < 17) return 'Good afternoon';
  return 'Good evening';
}

function todayLine(): string {
  return new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' });
}

function formatReturn(val: string | null): { label: string; color: string } {
  if (val === null) return { label: '—', color: colors.textMuted };
  const num = parseFloat(val);
  if (isNaN(num)) return { label: '—', color: colors.textMuted };
  return {
    label: `${num >= 0 ? '+' : ''}${num.toFixed(2)}%`,
    color: num >= 0 ? colors.success : colors.danger,
  };
}

function PortfolioAvatar({ portfolio }: { portfolio: Portfolio }) {
  const [failed, setFailed] = useState(false);
  if (portfolio.icon_url && !failed) {
    return <Image source={{ uri: portfolio.icon_url }} style={styles.avatar} onError={() => setFailed(true)} />;
  }
  return (
    <View style={[styles.avatar, styles.avatarFallback]}>
      <Text style={styles.avatarText}>{portfolio.name.charAt(0).toUpperCase()}</Text>
    </View>
  );
}

function PortfolioRow({ portfolio, onPress }: { portfolio: Portfolio; onPress: () => void }) {
  const ret = formatReturn(portfolio.total_return_pct);
  const count = portfolio.holdings.length;
  return (
    <Card compact onPress={onPress} style={styles.portfolioCard} accessibilityLabel={`${portfolio.name}, ${ret.label}`}>
      <View style={styles.portfolioRow}>
        <PortfolioAvatar portfolio={portfolio} />
        <View style={styles.flex}>
          <Text style={styles.portfolioName} numberOfLines={1}>
            {portfolio.name}
          </Text>
          <Text style={styles.portfolioSub}>
            {count} {count === 1 ? 'holding' : 'holdings'}
          </Text>
        </View>
        <Text style={[styles.portfolioReturn, typography.number, { color: ret.color }]}>{ret.label}</Text>
        <Ionicons name="chevron-forward" size={16} color={colors.textFaint} />
      </View>
    </Card>
  );
}

function ApprovalRow({
  label,
  rebalance,
  onReview,
  onIgnore,
  snoozed,
}: {
  label: string;
  rebalance: PendingRebalance;
  onReview: () => void;
  onIgnore?: () => void;
  snoozed?: boolean;
}) {
  return (
    <PressableScale onPress={onReview} scaleTo={0.985} accessibilityRole="button" accessibilityLabel={`Review ${label}`}>
      <View style={[styles.approval, snoozed && styles.approvalQuiet]}>
        <View style={[styles.approvalIcon, snoozed && styles.approvalIconQuiet]}>
          <Ionicons name="swap-vertical" size={18} color={snoozed ? colors.textSecondary : colors.accent} />
        </View>
        <View style={styles.flex}>
          <Text style={styles.approvalTitle} numberOfLines={1}>
            {label}
          </Text>
          <Text style={styles.approvalSub}>
            {snoozed ? 'Snoozed' : 'Holdings changed'} · {formatTimeLeft(rebalance.expires_at)}
          </Text>
        </View>
        {snoozed && onIgnore ? (
          <PressableScale onPress={onIgnore} hitSlop={8} accessibilityRole="button" accessibilityLabel={`Ignore ${label}`}>
            <Text style={styles.ignore}>Ignore</Text>
          </PressableScale>
        ) : null}
        <Text style={[styles.review, snoozed && { color: colors.textPrimary }]}>Review</Text>
      </View>
    </PressableScale>
  );
}

export default function DashboardScreen() {
  const qc = useQueryClient();
  const { user } = useAuthStore();
  const [activeRebalance, setActiveRebalance] = useState<PendingRebalance | null>(null);
  const [snoozedIds, setSnoozedIds] = useState<number[]>([]);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [refreshing, setRefreshing] = useState(false);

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

  async function onRefresh() {
    setRefreshing(true);
    qc.invalidateQueries({ queryKey: ['entitlement'] });
    try {
      await Promise.all([refetchRebalances(), refetchPortfolios()]);
    } finally {
      setRefreshing(false);
    }
  }

  const isLoading = loadingRebalances || loadingPortfolios;
  const firstName = (user?.display_name ?? user?.username ?? '').split(' ')[0];

  const activeRebalances = rebalances.filter((r) => !snoozedIds.includes(r.id));
  const snoozedRebalances = rebalances.filter((r) => snoozedIds.includes(r.id));
  const nameOf = (id: number) => portfolios.find((x) => x.id === id)?.name ?? `Portfolio #${id}`;

  const activePortfolio = activeRebalance
    ? (portfolios.find((p) => p.id === activeRebalance.portfolio_id) ?? null)
    : null;

  const following = portfolios.length;
  const planLine = entitlement
    ? entitlement.slots === null
      ? `${entitlement.tier_name ?? 'Unlimited'} plan · no portfolio limit`
      : `${entitlement.used} of ${entitlement.slots} plan ${entitlement.slots === 1 ? 'slot' : 'slots'} used`
    : null;

  return (
    <>
      <Screen
        tab
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.textMuted} />}
      >
        <Reveal offset={8} style={styles.greetingWrap}>
          <Text style={styles.date}>{todayLine()}</Text>
          <Text style={styles.greeting} accessibilityRole="header">
            {getGreeting()}
            {firstName ? `, ${firstName}` : ''}
          </Text>
        </Reveal>

        {/* One summary: how much you follow, and whether anything is waiting on you. */}
        <Reveal delay={60}>
          <Card style={styles.hero}>
            {isLoading ? (
              <View style={{ gap: 10 }}>
                <Skeleton width={90} height={12} />
                <Skeleton width={70} height={36} />
                <Skeleton width="60%" height={12} />
              </View>
            ) : (
              <>
                <Text style={styles.heroLabel}>Following</Text>
                <View style={styles.heroRow}>
                  <Text style={[styles.heroNumber, typography.number]}>{following}</Text>
                  <Text style={styles.heroUnit}>{following === 1 ? 'portfolio' : 'portfolios'}</Text>
                </View>
                <View style={styles.heroMeta}>
                  {planLine ? <Text style={styles.heroSub}>{planLine}</Text> : null}
                  {rebalances.length > 0 ? (
                    <Badge
                      tone="accent"
                      label={`${rebalances.length} to approve`}
                    />
                  ) : following > 0 ? (
                    <Badge tone="success" label="All up to date" />
                  ) : null}
                </View>
              </>
            )}
          </Card>
        </Reveal>

        {entitlement && entitlement.over_limit > 0 && (
          <Reveal delay={100}>
            <Callout
              tone="warning"
              icon="layers-outline"
              title="Choose which portfolios to keep"
              style={styles.callout}
              action={
                <PressableScale
                  onPress={() => router.push('/(app)/settings/choose-portfolios')}
                  accessibilityRole="button"
                  hitSlop={8}
                >
                  <Text style={styles.calloutAction}>Choose portfolios</Text>
                </PressableScale>
              }
            >
              {`Your ${entitlement.tier_name} plan covers ${entitlement.slots} ${
                entitlement.slots === 1 ? 'portfolio' : 'portfolios'
              }. Nothing is sold; you just pick which to keep following.`}
            </Callout>
          </Reveal>
        )}

        {(activeRebalances.length > 0 || snoozedRebalances.length > 0) && (
          <Reveal delay={120}>
            <SectionLabel>Needs your approval</SectionLabel>
            <View style={styles.approvals}>
              {activeRebalances.map((r) => (
                <ApprovalRow
                  key={r.id}
                  label={nameOf(r.portfolio_id)}
                  rebalance={r}
                  onReview={() => setActiveRebalance(r)}
                />
              ))}
              {snoozedRebalances.map((r) => (
                <ApprovalRow
                  key={r.id}
                  snoozed
                  label={nameOf(r.portfolio_id)}
                  rebalance={r}
                  onReview={() => setActiveRebalance(r)}
                  onIgnore={() => ignoreMutation.mutate(r.id)}
                />
              ))}
            </View>
          </Reveal>
        )}

        <SectionLabel>Your portfolios</SectionLabel>
        {isLoading ? (
          <>
            <SkeletonCard />
            <SkeletonCard />
          </>
        ) : portfolios.length === 0 ? (
          <EmptyState
            icon="briefcase-outline"
            title="No portfolios yet"
            message="Follow a portfolio and approve each trade before it's placed in your brokerage account."
            action={
              <PrimaryButton
                title="Explore portfolios"
                variant="secondary"
                onPress={() => router.push('/(app)/(tabs)/marketplace')}
              />
            }
          />
        ) : (
          <>
            {portfolios.map((p, i) => (
              <Reveal key={p.id} delay={160 + i * 50}>
                <PortfolioRow portfolio={p} onPress={() => router.push(`/portfolio/${p.id}`)} />
              </Reveal>
            ))}
            <PressableScale
              onPress={() => router.push('/(app)/(tabs)/marketplace')}
              style={styles.explore}
              accessibilityRole="button"
              accessibilityLabel="Explore more portfolios"
            >
              <Ionicons name="compass-outline" size={18} color={colors.textMuted} />
              <Text style={styles.exploreText}>Explore more portfolios</Text>
            </PressableScale>
          </>
        )}
      </Screen>

      <RebalanceConfirmSheet
        rebalance={activeRebalance}
        portfolioName={activePortfolio?.name}
        onComplete={handleRebalanceDone}
        onIgnore={async (id) => {
          await ignoreMutation.mutateAsync(id);
        }}
        onSnooze={(id) => {
          setSnoozedIds((prev) => [...prev, id]);
          setActiveRebalance(null);
        }}
        onDismiss={() => setActiveRebalance(null)}
      />

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

const AVATAR = 42;

const styles = StyleSheet.create({
  flex: { flex: 1 },
  greetingWrap: { marginTop: spacing.md, marginBottom: spacing.lg },
  date: { ...typography.overline, color: colors.textMuted, marginBottom: 6 },
  greeting: { ...typography.title, color: colors.textPrimary },
  hero: { paddingVertical: spacing.lg },
  heroLabel: { ...typography.caption, color: colors.textMuted, fontWeight: '500' },
  heroRow: { flexDirection: 'row', alignItems: 'baseline', gap: spacing.sm, marginTop: 4 },
  heroNumber: { ...typography.display, fontSize: 44, color: colors.textPrimary },
  heroUnit: { ...typography.headline, color: colors.textSecondary, fontWeight: '500' },
  heroMeta: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: spacing.sm,
    marginTop: spacing.md,
  },
  heroSub: { ...typography.caption, color: colors.textMuted },
  callout: { marginTop: spacing.md },
  calloutAction: { ...typography.caption, color: colors.warning, fontWeight: '700', marginTop: 4 },
  approvals: { gap: spacing.sm },
  approval: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.accentSoft,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: 'rgba(76, 147, 247, 0.28)',
    paddingVertical: 14,
    paddingHorizontal: spacing.md,
  },
  approvalQuiet: { backgroundColor: colors.surface, borderColor: colors.border },
  approvalIcon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: 'rgba(76, 147, 247, 0.18)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  approvalIconQuiet: { backgroundColor: colors.surfaceRaised },
  approvalTitle: { ...typography.callout, fontWeight: '600', color: colors.textPrimary },
  approvalSub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  review: { ...typography.caption, fontWeight: '700', color: colors.accent },
  ignore: { ...typography.caption, fontWeight: '600', color: colors.textMuted, marginRight: spacing.sm },
  portfolioCard: { marginBottom: spacing.sm },
  portfolioRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4 },
  avatar: { width: AVATAR, height: AVATAR, borderRadius: AVATAR / 2, backgroundColor: colors.surfaceRaised },
  avatarFallback: { alignItems: 'center', justifyContent: 'center' },
  avatarText: { fontSize: 17, fontWeight: '700', color: colors.textSecondary },
  portfolioName: { ...typography.callout, fontWeight: '600', color: colors.textPrimary },
  portfolioSub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  portfolioReturn: { ...typography.callout, fontWeight: '700' },
  explore: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.md,
    marginTop: spacing.xs,
  },
  exploreText: { ...typography.callout, color: colors.textMuted, fontWeight: '500' },
});
