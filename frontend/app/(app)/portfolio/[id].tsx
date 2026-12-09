import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, Image, LayoutAnimation, Pressable, StyleSheet, Text, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  fetchPortfolioDetail,
  fetchPortfolioPerformance,
  fetchMyPortfolios,
  leavePortfolio,
  fetchPendingRebalances,
  ignoreRebalance,
} from '@/services/portfolio';
import { RebalanceConfirmSheet } from '@/components/portfolio/RebalanceConfirmSheet';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';
import { CopyChange, MyCopies } from '@/components/portfolio/MyCopies';
import { PerformanceChart } from '@/components/portfolio/PerformanceChart';
import { PortfolioAvatar } from '@/components/portfolio/PortfolioCard';
import { CommunityInvested } from '@/components/portfolio/CommunityInvested';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { Toast } from '@/components/ui/Toast';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { Reveal } from '@/components/ui/Reveal';
import { Skeleton, SkeletonCard } from '@/components/ui/Skeleton';
import { PressableScale } from '@/components/ui/PressableScale';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
import { formatCurrency, formatPercent, formatDate, formatQuarter } from '@/helpers/formatters';
import { MemberAvatar } from '@/components/congress/MemberAvatar';
import { Portfolio, TrackerInfo } from '@/models/Portfolio';
import { chooseAction } from '@/helpers/confirm';

const SOURCE_LABEL: Record<string, string> = { congress: 'Politician', sec13f: 'Hedge fund', curated: 'Curated' };

export default function PortfolioDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const portfolioId = Number(id);
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const { data: portfolio, isLoading } = useQuery({
    queryKey: ['portfolio', portfolioId],
    queryFn: () => fetchPortfolioDetail(portfolioId),
    enabled: !!portfolioId,
  });

  const { data: performance } = useQuery({
    queryKey: ['portfolio-performance', portfolioId],
    queryFn: () => fetchPortfolioPerformance(portfolioId),
    enabled: !!portfolioId,
    staleTime: 60 * 60 * 1000,
  });

  const { data: myPortfolios = [] } = useQuery({
    queryKey: ['my-portfolios'],
    queryFn: fetchMyPortfolios,
  });

  const isFollowing = myPortfolios.some((p) => p.id === portfolioId);

  const leaveMutation = useMutation({
    mutationFn: () => leavePortfolio(portfolioId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['my-portfolios'] });
      qc.invalidateQueries({ queryKey: ['marketplace-all'] });
      qc.invalidateQueries({ queryKey: ['entitlement'] });
      qc.invalidateQueries({ queryKey: ['portfolio', portfolioId] });
      setToast({ message: 'Left portfolio.', variant: 'success' });
      setTimeout(() => router.back(), 1200);
    },
    onError: () => setToast({ message: 'Failed to leave portfolio.', variant: 'error' }),
  });

  const { data: pendingRebalances = [] } = useQuery({
    queryKey: ['pending-rebalances'],
    queryFn: fetchPendingRebalances,
  });

  const [showRebalanceSheet, setShowRebalanceSheet] = useState(false);

  const [sellRequest, setSellRequest] = useState<PreviewRequest | null>(null);
  const [change, setChange] = useState<CopyChange | null>(null);
  // Memoised: the review sheet starts a fresh preview whenever its request changes.
  const changeRequest: PreviewRequest | null = useMemo(
    () =>
      change
        ? {
            kind: change.kind,
            portfolio_id: portfolioId,
            brokerage_connection_id: change.copy.brokerage_connection_id ?? undefined,
            amount: change.amount,
          }
        : null,
    [change, portfolioId],
  );

  function handleChangeDone(receipt: TradeReceipt) {
    setChange(null);
    refreshAfterTrades();
    setToast({ message: receipt.message, variant: 'success' });
  }

  function refreshAfterTrades() {
    qc.invalidateQueries({ queryKey: ['pending-rebalances'] });
    qc.invalidateQueries({ queryKey: ['portfolio', portfolioId] });
    qc.invalidateQueries({ queryKey: ['my-portfolios'] });
    qc.invalidateQueries({ queryKey: ['marketplace-all'] });
    qc.invalidateQueries({ queryKey: ['entitlement'] });
    qc.invalidateQueries({ queryKey: ['trade-history'] });
  }

  function handleRebalanceDone(receipt: TradeReceipt) {
    setShowRebalanceSheet(false);
    refreshAfterTrades();
    setToast({ message: receipt.message, variant: 'success' });
  }

  function handleSellDone(receipt: TradeReceipt) {
    setSellRequest(null);
    refreshAfterTrades();
    // A completed full sell ends the membership on the server.
    setToast({ message: receipt.message, variant: 'success' });
    if (receipt.status === 'completed') setTimeout(() => router.back(), 1200);
  }

  async function askHowToLeave() {
    const choice = await chooseAction({
      title: 'Leave this portfolio?',
      message: 'You can sell the shares this portfolio bought for you, or leave and keep them in your brokerage account.',
      choices: [
        { value: 'sell', text: 'Review sale' },
        { value: 'keep', text: 'Leave, keep shares', destructive: true },
      ],
    });
    if (choice === 'sell') setSellRequest({ kind: 'full_sell', portfolio_id: portfolioId });
    else if (choice === 'keep') leaveMutation.mutate();
  }

  const ignoreFromDetailMutation = useMutation({
    mutationFn: (id: number) => ignoreRebalance(id),
    onSuccess: () => {
      setShowRebalanceSheet(false);
      qc.invalidateQueries({ queryKey: ['pending-rebalances'] });
      setToast({ message: 'Rebalance ignored.', variant: 'success' });
    },
    onError: () => setToast({ message: 'Failed to ignore rebalance.', variant: 'error' }),
  });

  const pendingRebalance = pendingRebalances.find((r) => r.portfolio_id === portfolioId) ?? null;

  const displayHoldings = useMemo(() => {
    if (!pendingRebalance || !portfolio) return portfolio?.holdings ?? [];
    const changedTickers = new Set(pendingRebalance.holdings.map((h) => h.ticker));
    return [
      // Tickers that existed before the rebalance
      ...pendingRebalance.holdings
        .filter((h) => h.previous_target_pct !== null)
        .map((h) => ({ id: 0, ticker: h.ticker, target_pct: h.previous_target_pct as string })),
      // Unchanged tickers (not in the rebalance event) — live value equals old value
      ...portfolio.holdings.filter((h) => !changedTickers.has(h.ticker)),
    ].sort((a, b) => a.ticker.localeCompare(b.ticker));
  }, [pendingRebalance, portfolio]);

  if (isLoading || !portfolio) {
    return (
      <Screen>
        <View style={{ gap: spacing.md }}>
          <Skeleton width={64} height={64} rounded={32} />
          <Skeleton width="70%" height={28} />
          <Skeleton width="90%" height={14} />
          <View style={{ height: spacing.md }} />
          <SkeletonCard lines={3} />
          <SkeletonCard lines={3} />
        </View>
      </Screen>
    );
  }

  const returnPct = portfolio.total_return_pct ? parseFloat(portfolio.total_return_pct) : null;
  const isPositive = returnPct !== null && returnPct >= 0;

  return (
    <>
      <Screen
        footer={
          !isFollowing ? (
            <PrimaryButton
              title={
                portfolio.min_investment
                  ? `Follow · from ${formatCurrency(portfolio.min_investment).replace('.00', '')}`
                  : 'Follow this portfolio'
              }
              onPress={() => router.push(`/join/${portfolioId}`)}
            />
          ) : undefined
        }
      >
        {/* Pending rebalance */}
        {pendingRebalance && (
          <Reveal>
            <Pressable onPress={() => setShowRebalanceSheet(true)} accessibilityRole="button">
              <Callout
                tone="warning"
                icon="git-compare-outline"
                title="Changes are waiting for you"
                style={{ marginBottom: spacing.lg }}
                action={<Text style={styles.calloutLink}>Review changes</Text>}
              >
                You&apos;re seeing the allocation from before this update. Nothing changes until you approve it.
              </Callout>
            </Pressable>
          </Reveal>
        )}

        {/* Hero */}
        <Reveal>
          {portfolio.icon_url ? (
            <Image
              source={{ uri: portfolio.icon_url }}
              style={styles.banner}
              resizeMode="cover"
              accessibilityIgnoresInvertColors
            />
          ) : null}
          <View style={styles.heroRow}>
            <PortfolioAvatar portfolio={portfolio} size={52} />
            <View style={styles.heroBadges}>
              <Badge label={SOURCE_LABEL[portfolio.source ?? 'curated'] ?? 'Curated'} tone={portfolio.source === 'sec13f' ? 'success' : 'accent'} />
              {isFollowing ? <Badge label="Following" /> : null}
            </View>
          </View>
          <Text style={styles.name} accessibilityRole="header">
            {portfolio.name}
          </Text>
          {portfolio.description ? <Text style={styles.description}>{portfolio.description}</Text> : null}
          {portfolio.community_invested ? <CommunityInvested amount={portfolio.community_invested} /> : null}
        </Reveal>

        {/* Key figures */}
        <Reveal delay={60}>
          <View style={styles.stats}>
            <Stat
              label="Return"
              value={returnPct !== null ? formatPercent(returnPct) : '—'}
              color={returnPct === null ? colors.textMuted : isPositive ? colors.success : colors.danger}
              caption="hypothetical"
            />
            <View style={styles.statDivider} />
            <Stat label="Holdings" value={String(displayHoldings.length)} />
            <View style={styles.statDivider} />
            <Stat label="Since" value={formatDate(portfolio.created_at)} small />
          </View>
          {!performance && returnPct !== null ? (
            <Text style={styles.fine}>Hypothetical. Past performance does not guarantee future results.</Text>
          ) : null}
        </Reveal>

        {performance ? (
          <Reveal delay={120}>
            <PerformanceChart performance={performance} />
          </Reveal>
        ) : null}

        {portfolio.my_copies?.length ? (
          <Reveal delay={160}>
            <MyCopies copies={portfolio.my_copies} onChange={setChange} />
          </Reveal>
        ) : null}

        {/* Holdings */}
        <Reveal delay={200}>
          <SectionLabel right={<Text style={styles.sectionHint}>Target</Text>}>Holdings</SectionLabel>
          <Holdings holdings={displayHoldings} />
        </Reveal>

        {portfolio.tracker ? (
          <Reveal delay={240}>
            <TrackerNotes tracker={portfolio.tracker} />
          </Reveal>
        ) : null}

        {isFollowing ? (
          <PrimaryButton
            title="Leave portfolio"
            variant="danger"
            loading={leaveMutation.isPending}
            onPress={askHowToLeave}
            style={styles.leaveBtn}
          />
        ) : null}
      </Screen>

      <TradeReviewSheet
        request={sellRequest}
        title={`Sell ${portfolio.name}`}
        onClose={() => setSellRequest(null)}
        onComplete={handleSellDone}
        footer={
          <PressableScale
            onPress={() => {
              setSellRequest(null);
              leaveMutation.mutate();
            }}
            style={styles.keepShares}
            hitSlop={8}
            accessibilityRole="button"
          >
            <Text style={styles.keepSharesText}>Leave without selling</Text>
          </PressableScale>
        }
      />

      <TradeReviewSheet
        request={changeRequest}
        title={change?.kind === 'withdraw' ? `Withdraw from ${portfolio.name}` : `Add to ${portfolio.name}`}
        onClose={() => setChange(null)}
        onComplete={handleChangeDone}
        footer={
          change?.kind === 'withdraw' ? (
            <Text style={styles.changeNote}>The cash from these sales stays in your brokerage account.</Text>
          ) : undefined
        }
      />

      {pendingRebalance && showRebalanceSheet && (
        <RebalanceConfirmSheet
          rebalance={pendingRebalance}
          portfolioName={portfolio.name}
          onComplete={handleRebalanceDone}
          onIgnore={async (id) => {
            await ignoreFromDetailMutation.mutateAsync(id);
          }}
          onSnooze={() => {
            setShowRebalanceSheet(false);
          }}
          onDismiss={() => setShowRebalanceSheet(false)}
        />
      )}

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

function Stat({
  label,
  value,
  color,
  caption,
  small,
}: {
  label: string;
  value: string;
  color?: string;
  caption?: string;
  small?: boolean;
}) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text
        style={[styles.statValue, small && styles.statSmall, color ? { color } : null]}
        numberOfLines={1}
        adjustsFontSizeToFit
      >
        {value}
      </Text>
      {caption ? <Text style={styles.statCaption}>{caption}</Text> : null}
    </View>
  );
}

/** Target weights as bars that grow in, scaled so the largest fills the row. */
function Holdings({ holdings }: { holdings: Portfolio['holdings'] }) {
  const grow = useRef(new Animated.Value(prefersReducedMotion() ? 1 : 0)).current;
  const max = Math.max(1, ...holdings.map((h) => parseFloat(h.target_pct) || 0));

  useEffect(() => {
    if (prefersReducedMotion()) return;
    const anim = Animated.timing(grow, { toValue: 1, duration: 700, delay: 250, easing: easing.out, useNativeDriver: NATIVE_DRIVER });
    anim.start();
    return () => anim.stop();
  }, []);

  if (holdings.length === 0) {
    return (
      <Card compact>
        <Text style={styles.muted}>No holdings yet.</Text>
      </Card>
    );
  }

  return (
    <View style={styles.holdings}>
      {holdings.map((h, i) => {
        const pct = parseFloat(h.target_pct) || 0;
        return (
          <View key={h.ticker} style={[styles.holdingRow, i > 0 && styles.holdingBorder]} accessibilityLabel={`${h.ticker}, ${pct.toFixed(1)} percent`}>
            <Text style={styles.ticker}>{h.ticker}</Text>
            <View style={styles.track}>
              <Animated.View
                style={[
                  styles.bar,
                  { width: `${(pct / max) * 100}%`, transformOrigin: 'left', transform: [{ scaleX: grow }] },
                ]}
              />
            </View>
            <Text style={styles.pct}>{pct.toFixed(1)}%</Text>
          </View>
        );
      })}
    </View>
  );
}

const CHAMBER: Record<string, string> = { house: 'House', senate: 'Senate' };

/** Where a tracker's allocation comes from, its limits, and the required disclaimers. */
function TrackerNotes({ tracker }: { tracker: TrackerInfo }) {
  const [open, setOpen] = useState(false);
  const meta =
    tracker.kind === 'member'
      ? [tracker.party, tracker.chamber ? CHAMBER[tracker.chamber] : null, tracker.state].filter(Boolean).join(' · ')
      : tracker.kind === 'fund'
        ? `Hedge fund${tracker.period ? ` · ${formatQuarter(tracker.period)} holdings` : ''}`
        : 'Group of members';
  const facts: string[] = [];
  if (tracker.kind === 'fund') {
    if (tracker.period) facts.push(`Built from the fund's 13F filing for the quarter ending ${formatDate(tracker.period)}.`);
    facts.push('Weighted by the value of each stock position. Options, bonds and preferred shares are left out.');
  }
  if (tracker.trade_count != null) {
    facts.push(
      `Estimated from ${tracker.trade_count} disclosed trades` +
        (tracker.kind === 'group' && tracker.members_used ? ` by ${tracker.members_used} members` : '') +
        (tracker.window_months ? `, weighted toward the last ${tracker.window_months} months.` : '.'),
    );
  }
  if (tracker.max_positions) {
    const cap = tracker.kind === 'fund' ? '25%' : '15%';
    facts.push(`Keeps the top ${tracker.max_positions} positions; no single one above ${cap}.`);
  }
  if (tracker.avg_lag_days != null) {
    facts.push(
      tracker.kind === 'fund'
        ? `Filed ${tracker.avg_lag_days} days after the quarter ended.`
        : `Trades were disclosed ${tracker.avg_lag_days} days after they happened, on average.`,
    );
  }
  if (tracker.updated_at) facts.push(`Allocation last updated ${formatDate(tracker.updated_at)}.`);

  return (
    <View>
      <SectionLabel>About the source</SectionLabel>
      <Card>
        <View style={styles.trackerHead}>
          <MemberAvatar name={tracker.label} party={tracker.party} photoUrl={tracker.photo_url} size={40} />
          <View style={{ flex: 1 }}>
            <Text style={styles.trackerLabel} numberOfLines={1}>
              {tracker.label}
            </Text>
            <Text style={styles.trackerMeta}>
              {meta}
              {tracker.last_disclosed ? ` · last filing ${formatDate(tracker.last_disclosed)}` : ''}
            </Text>
          </View>
        </View>
        <PressableScale
          onPress={() => {
            LayoutAnimation.configureNext(LayoutAnimation.Presets.easeInEaseOut);
            setOpen((o) => !o);
          }}
          style={styles.trackerToggle}
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
        >
          <Text style={styles.trackerToggleText}>How this portfolio is built</Text>
          <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={16} color={colors.accent} />
        </PressableScale>
        {open &&
          facts.map((f) => (
            <View key={f} style={styles.factRow}>
              <View style={styles.dot} />
              <Text style={styles.trackerFact}>{f}</Text>
            </View>
          ))}
        <View style={styles.fineBox}>
          <Text style={styles.trackerFine}>{tracker.data_limits}</Text>
          <Text style={styles.trackerFine}>{tracker.disclaimer}</Text>
        </View>
      </Card>
    </View>
  );
}

const styles = StyleSheet.create({
  calloutLink: { ...typography.caption, color: colors.warning, fontWeight: '700', marginTop: 4 },
  banner: {
    width: '100%',
    height: 150,
    borderRadius: radius.lg,
    marginBottom: spacing.lg,
    backgroundColor: colors.surface,
  },
  heroRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.md },
  heroBadges: { flexDirection: 'row', gap: spacing.xs },
  name: { ...typography.title, color: colors.textPrimary },
  description: { ...typography.callout, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 22 },

  stats: {
    flexDirection: 'row',
    alignItems: 'stretch',
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: spacing.md,
    marginTop: spacing.lg,
    marginBottom: spacing.md,
  },
  stat: { flex: 1, alignItems: 'center', paddingHorizontal: spacing.xs },
  statDivider: { width: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong },
  statLabel: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  statValue: { fontSize: 20, fontWeight: '700', letterSpacing: -0.3, color: colors.textPrimary, marginTop: 4, ...typography.number },
  statSmall: { fontSize: 15, marginTop: 7 },
  statCaption: { fontSize: 10, color: colors.textFaint, marginTop: 2 },
  fine: { ...typography.caption, color: colors.textFaint, fontSize: 11, marginTop: -spacing.xs, marginBottom: spacing.md },

  sectionHint: { ...typography.caption, color: colors.textFaint, fontSize: 12 },
  holdings: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  holdingRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4, paddingVertical: 13 },
  holdingBorder: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.borderStrong },
  ticker: { ...typography.callout, fontWeight: '700', color: colors.textPrimary, width: 64 },
  track: { flex: 1, height: 6, borderRadius: 3, backgroundColor: colors.surfaceRaised, overflow: 'hidden' },
  bar: { height: 6, borderRadius: 3, backgroundColor: colors.accent },
  pct: { ...typography.callout, ...typography.number, color: colors.textSecondary, width: 56, textAlign: 'right' },
  muted: { ...typography.callout, color: colors.textMuted },

  trackerHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4 },
  trackerLabel: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  trackerMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  trackerToggle: { flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: spacing.md, alignSelf: 'flex-start' },
  trackerToggleText: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  factRow: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.sm },
  dot: { width: 4, height: 4, borderRadius: 2, backgroundColor: colors.textMuted, marginTop: 8 },
  trackerFact: { ...typography.caption, color: colors.textSecondary, lineHeight: 19, flex: 1 },
  fineBox: {
    marginTop: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
  },
  trackerFine: { ...typography.caption, color: colors.textMuted, fontSize: 11, lineHeight: 16, marginTop: spacing.sm },

  leaveBtn: { marginTop: spacing.xl },
  keepShares: { alignItems: 'center', marginTop: spacing.md, paddingVertical: spacing.xs },
  keepSharesText: { ...typography.caption, color: colors.textMuted, fontWeight: '500' },
  changeNote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
});
