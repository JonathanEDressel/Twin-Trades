import React, { useMemo } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Image,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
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
import { PendingRebalance } from '@/models/RebalanceEvent';
import { RebalanceConfirmSheet } from '@/components/portfolio/RebalanceConfirmSheet';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';
import { CopyChange, MyCopies } from '@/components/portfolio/MyCopies';
import { PerformanceChart } from '@/components/portfolio/PerformanceChart';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { Toast } from '@/components/ui/Toast';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { colors, radius, spacing, typography, shadow } from '@/helpers/designTokens';
import { formatPercent, formatDate, formatQuarter } from '@/helpers/formatters';
import { MemberAvatar } from '@/components/congress/MemberAvatar';
import { TrackerInfo } from '@/models/Portfolio';
import { useState } from 'react';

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
      qc.invalidateQueries({ queryKey: ['marketplace'] });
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
  const changeRequest: PreviewRequest | null = change
    ? {
        kind: change.kind,
        portfolio_id: portfolioId,
        brokerage_connection_id: change.copy.brokerage_connection_id ?? undefined,
        amount: change.amount,
      }
    : null;

  function handleChangeDone(receipt: TradeReceipt) {
    setChange(null);
    refreshAfterTrades();
    setToast({ message: receipt.message, variant: 'success' });
  }

  function refreshAfterTrades() {
    qc.invalidateQueries({ queryKey: ['pending-rebalances'] });
    qc.invalidateQueries({ queryKey: ['portfolio', portfolioId] });
    qc.invalidateQueries({ queryKey: ['my-portfolios'] });
    qc.invalidateQueries({ queryKey: ['marketplace'] });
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

  function askHowToLeave() {
    Alert.alert(
      'Leave this portfolio?',
      'You can sell the shares this portfolio bought for you, or leave and keep them in your brokerage account.',
      [
        { text: 'Review sale', onPress: () => setSellRequest({ kind: 'full_sell', portfolio_id: portfolioId }) },
        { text: 'Leave, keep shares', style: 'destructive', onPress: () => leaveMutation.mutate() },
        { text: 'Cancel', style: 'cancel' },
      ],
    );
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
      <SafeAreaView style={styles.safe}>
        <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />
      </SafeAreaView>
    );
  }

  const returnPct = portfolio.total_return_pct ? parseFloat(portfolio.total_return_pct) : null;
  const isPositive = returnPct !== null && returnPct >= 0;

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.container}>
        {/* Back */}
        <TouchableOpacity onPress={() => router.back()} style={styles.backBtn}>
          <Text style={styles.backText}>← Back</Text>
        </TouchableOpacity>

        {/* Pending rebalance banner */}
        {pendingRebalance && (
          <TouchableOpacity
            style={styles.rebalanceBanner}
            onPress={() => setShowRebalanceSheet(true)}
            activeOpacity={0.8}
          >
            <Ionicons name="alert-circle-outline" size={16} color={colors.warning} />
            <Text style={styles.rebalanceBannerText}>
              A rebalance is pending — you&apos;re viewing pre-rebalance allocations. Tap to review.
            </Text>
          </TouchableOpacity>
        )}

        {/* Portfolio Image */}
        {portfolio.icon_url ? (
          <Image
            source={{ uri: portfolio.icon_url }}
            style={styles.portfolioImage}
            resizeMode="cover"
          />
        ) : null}

        {/* Header */}
        <Text style={styles.name}>{portfolio.name}</Text>
        {portfolio.description ? (
          <Text style={styles.description}>{portfolio.description}</Text>
        ) : null}

        {portfolio.tracker ? <TrackerNotes tracker={portfolio.tracker} /> : null}

        {performance ? <PerformanceChart performance={performance} /> : null}

        {portfolio.my_copies?.length ? <MyCopies copies={portfolio.my_copies} onChange={setChange} /> : null}

        {/* Stats row */}
        <View style={styles.statsRow}>
          <View style={styles.statBox}>
            <Text style={styles.statLabel}>Return</Text>
            <Text
              style={[
                styles.statValue,
                { color: returnPct === null ? colors.textMuted : isPositive ? colors.success : colors.danger },
              ]}
            >
              {returnPct !== null ? formatPercent(returnPct) : '—'}
            </Text>
          </View>
          <View style={styles.statBox}>
            <Text style={styles.statLabel}>Holdings</Text>
            <Text style={styles.statValue}>{displayHoldings.length}</Text>
          </View>
          <View style={styles.statBox}>
            <Text style={styles.statLabel}>Created</Text>
            <Text style={styles.statValue}>{formatDate(portfolio.created_at)}</Text>
          </View>
        </View>

        {/* Holdings */}
        <Text style={styles.sectionTitle}>Holdings</Text>
        {displayHoldings.map((h) => (
          <View key={h.ticker} style={styles.holdingRow}>
            <Text style={styles.holdingTicker}>{h.ticker}</Text>
            <Text style={styles.holdingPct}>{parseFloat(h.target_pct).toFixed(1)}%</Text>
          </View>
        ))}

        {/* Action buttons */}
        {isFollowing ? (
          <PrimaryButton
            title="Leave Portfolio"
            variant="danger"
            loading={leaveMutation.isPending}
            onPress={askHowToLeave}
            style={styles.leaveBtn}
          />
        ) : (
          <PrimaryButton
            title="Clone Holdings"
            onPress={() => router.push(`/join/${portfolioId}`)}
            style={styles.leaveBtn}
          />
        )}
      </ScrollView>

      <TradeReviewSheet
        request={sellRequest}
        title={`Sell ${portfolio.name}`}
        onClose={() => setSellRequest(null)}
        onComplete={handleSellDone}
        footer={
          <TouchableOpacity
            onPress={() => {
              setSellRequest(null);
              leaveMutation.mutate();
            }}
            style={styles.keepShares}
            hitSlop={8}
          >
            <Text style={styles.keepSharesText}>Leave without selling</Text>
          </TouchableOpacity>
        }
      />

      <TradeReviewSheet
        request={changeRequest}
        title={
          change?.kind === 'withdraw'
            ? `Withdraw from ${portfolio.name}`
            : `Add to ${portfolio.name}`
        }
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
          onIgnore={async (id) => { await ignoreFromDetailMutation.mutateAsync(id); }}
          onSnooze={() => { setShowRebalanceSheet(false); }}
          onDismiss={() => setShowRebalanceSheet(false)}
        />
      )}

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
    <View style={styles.tracker}>
      <View style={styles.trackerHead}>
        <MemberAvatar name={tracker.label} party={tracker.party} photoUrl={tracker.photo_url} size={40} />
        <View style={{ flex: 1 }}>
          <Text style={styles.trackerLabel} numberOfLines={1}>{tracker.label}</Text>
          <Text style={styles.trackerMeta}>
            {meta}
            {tracker.last_disclosed ? ` · last filing ${formatDate(tracker.last_disclosed)}` : ''}
          </Text>
        </View>
      </View>
      <TouchableOpacity onPress={() => setOpen((o) => !o)} style={styles.trackerToggle} accessibilityRole="button">
        <Text style={styles.trackerToggleText}>How this portfolio is built</Text>
        <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={16} color={colors.accent} />
      </TouchableOpacity>
      {open && facts.map((f) => <Text key={f} style={styles.trackerFact}>• {f}</Text>)}
      <Text style={styles.trackerFine}>{tracker.data_limits}</Text>
      <Text style={styles.trackerFine}>{tracker.disclaimer}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  changeNote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
  tracker: {
    backgroundColor: colors.card,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.md,
    ...shadow.card,
  },
  trackerHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  trackerLabel: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  trackerMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  trackerToggle: { flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: spacing.md },
  trackerToggleText: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  trackerFact: { ...typography.caption, color: colors.textPrimary, marginTop: spacing.xs, lineHeight: 19 },
  trackerFine: { ...typography.caption, color: colors.textMuted, fontSize: 11, lineHeight: 16, marginTop: spacing.sm },
  keepShares: { alignItems: 'center', marginTop: spacing.md },
  keepSharesText: { ...typography.caption, color: colors.textMuted, fontWeight: '500' },
  safe: { flex: 1, backgroundColor: colors.background },
  container: { padding: spacing.md, paddingBottom: spacing.xl },
  backBtn: { marginBottom: spacing.md },
  backText: { ...typography.body, color: colors.accent },
  name: { ...typography.title, color: colors.textPrimary, marginBottom: spacing.xs },
  description: { ...typography.body, color: colors.textMuted, marginBottom: spacing.md },
  statsRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    marginBottom: spacing.lg,
  },
  statBox: {
    flex: 1,
    backgroundColor: colors.card,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm,
    alignItems: 'center',
    ...shadow.card,
  },
  statLabel: { ...typography.caption, color: colors.textMuted, marginBottom: 2 },
  statValue: { ...typography.headline, color: colors.textPrimary },
  sectionTitle: {
    ...typography.headline,
    color: colors.textPrimary,
    marginBottom: spacing.sm,
  },
  holdingRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  holdingTicker: { ...typography.body, color: colors.textPrimary, fontWeight: '600' },
  holdingPct: { ...typography.body, color: colors.accent },
  leaveBtn: { marginTop: spacing.xl },
  portfolioImage: {
    width: '100%',
    height: 200,
    borderRadius: radius.md,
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
    gap: spacing.xs,
  },
  rebalanceBannerText: {
    ...typography.caption,
    color: colors.textPrimary,
    flex: 1,
  },
});
