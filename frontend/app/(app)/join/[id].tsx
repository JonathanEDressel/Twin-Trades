import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  KeyboardAvoidingView,
  Platform,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchPortfolioDetail } from '@/services/portfolio';
import { fetchEntitlement, fetchSubscriptionStatus } from '@/services/subscription';
import { fetchBrokerageConnections, fetchAvailableBrokerages, fetchBrokerageBalance } from '@/services/brokerage';
import { connectBrokerage, ConnectError } from '@/services/brokerageConnect';
import { ApiError } from '@/services/api/errors';
import { fetchProducts, purchaseProduct, restorePurchases } from '@/services/iap';
import { setPendingJoin } from '@/services/joinContext';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { colors, radius, shadow, spacing, typography } from '@/helpers/designTokens';
import { BrokerageConnection } from '@/models/Brokerage';
import { PortfolioHolding } from '@/models/Portfolio';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';

type Step = 'subscription' | 'plan-full' | 'brokerage' | 'invest' | 'success';

const BROKERAGE_LABELS: Record<string, string> = {
  snaptrade: 'Brokerage Account',
  alpaca: 'Alpaca',
  schwab: 'Charles Schwab',
  webull: 'Webull',
  simulated: 'Simulated (Test)',
};

const DEFAULT_MIN_INVESTMENT = 100;

export default function JoinFlowScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const portfolioId = Number(id);
  const qc = useQueryClient();
  const { user } = useAuthStore();

  const [step, setStep] = useState<Step>('subscription');
  const [selectedConnectionId, setSelectedConnectionId] = useState<number | null>(null);
  const [investAmount, setInvestAmount] = useState('');
  const [reviewRequest, setReviewRequest] = useState<PreviewRequest | null>(null);
  const [receipt, setReceipt] = useState<TradeReceipt | null>(null);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [connectingSlug, setConnectingSlug] = useState<string | null>(null);
  const [purchasing, setPurchasing] = useState(false);

  const hasAutoStepped = useRef(false);

  const { data: portfolio, isLoading: loadingPortfolio } = useQuery({
    queryKey: ['portfolio', portfolioId],
    queryFn: () => fetchPortfolioDetail(portfolioId),
    enabled: !!portfolioId,
  });

  const { data: subscription, isLoading: loadingSub } = useQuery({
    queryKey: ['subscription-status'],
    queryFn: fetchSubscriptionStatus,
  });

  const { data: entitlement, isLoading: loadingEntitlement } = useQuery({
    queryKey: ['entitlement'],
    queryFn: fetchEntitlement,
  });

  const { data: brokerages = [], refetch: refetchBrokerages } = useQuery({
    queryKey: ['brokerage-connections'],
    queryFn: fetchBrokerageConnections,
  });

  const { data: availableSlugs = [] } = useQuery({
    queryKey: ['brokerage-available'],
    queryFn: fetchAvailableBrokerages,
  });

  const { data: iapProducts = [] } = useQuery({
    queryKey: ['iap-products'],
    queryFn: fetchProducts,
    enabled: Platform.OS === 'ios',
  });

  // Live available cash for the selected brokerage — fetched on the invest step
  // and used to cap the contribution. Never cached server-side (Feature #8).
  const {
    data: balance,
    isLoading: loadingBalance,
    isError: balanceError,
    refetch: refetchBalance,
  } = useQuery({
    queryKey: ['brokerage-balance', selectedConnectionId],
    queryFn: () => fetchBrokerageBalance(selectedConnectionId as number),
    enabled: selectedConnectionId != null && step === 'invest',
  });

  const availableCash = balance ? parseFloat(balance.available_cash) : null;

  // Auto-advance past subscription step if already subscribed or exempt.
  useEffect(() => {
    if (loadingSub || loadingEntitlement || loadingPortfolio || hasAutoStepped.current) return;
    const isSubscribed =
      user?.subscription_exempt ||
      subscription?.status === 'active' ||
      subscription?.status === 'grace_period' ||
      (subscription?.status === 'cancelled' && entitlement?.active);
    if (isSubscribed) {
      hasAutoStepped.current = true;
      // Another copy of a portfolio already followed uses no new slot.
      const alreadyFollowing = (portfolio?.my_copies?.length ?? 0) > 0;
      const full =
        entitlement != null && entitlement.slots != null && entitlement.used >= entitlement.slots;
      setStep(full && !alreadyFollowing ? 'plan-full' : 'brokerage');
    }
  }, [subscription, loadingSub, entitlement, loadingEntitlement, portfolio, loadingPortfolio, user]);

  // After returning from OAuth, the brokerage connections list will refresh.
  // If a new connection appeared, auto-select it.
  useEffect(() => {
    if (step !== 'brokerage' || brokerages.length === 0) return;
    if (selectedConnectionId == null) {
      setSelectedConnectionId(brokerages[0].id);
    }
  }, [brokerages, step]);

  function openReview() {
    if (selectedConnectionId == null) return;
    // Sent as a decimal string; the server does all money math in Decimal.
    setReviewRequest({
      kind: 'initial_buy',
      portfolio_id: portfolioId,
      brokerage_connection_id: selectedConnectionId,
      amount: parsedAmount.toFixed(2),
    });
  }

  function handleTradesDone(result: TradeReceipt) {
    // The membership is created when the batch is confirmed.
    setReviewRequest(null);
    setReceipt(result);
    qc.invalidateQueries({ queryKey: ['my-portfolios'] });
    qc.invalidateQueries({ queryKey: ['marketplace'] });
    qc.invalidateQueries({ queryKey: ['trade-history'] });
    setStep('success');
  }

  // ── Subscription step ──────────────────────────────────────────────────────

  async function handlePurchase(productId: string) {
    setPurchasing(true);
    try {
      const result = await purchaseProduct(productId);
      if (result) {
        qc.invalidateQueries({ queryKey: ['subscription-status'] });
        setStep('brokerage');
      }
    } catch {
      setToast({ message: 'Purchase failed. Please try again.', variant: 'error' });
    } finally {
      setPurchasing(false);
    }
  }

  async function handleRestore() {
    setPurchasing(true);
    try {
      await restorePurchases();
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
      setToast({ message: 'Purchases restored.', variant: 'success' });
      // Small delay so the subscription query can refetch before we check.
      setTimeout(() => setStep('brokerage'), 800);
    } catch {
      setToast({ message: 'Could not restore purchases.', variant: 'error' });
    } finally {
      setPurchasing(false);
    }
  }

  // ── Brokerage step ─────────────────────────────────────────────────────────

  async function handleConnectBrokerage(slug: string) {
    // Fidelity links on its own screen; coming back, the refreshed list includes it.
    if (slug === 'fidelity') {
      router.push('/settings/fidelity');
      return;
    }
    setConnectingSlug(slug);
    // If the redirect comes back as a deep link, oauth/callback returns here.
    setPendingJoin(portfolioId);
    try {
      const outcome = await connectBrokerage(slug);
      // 'cancelled' may still finish through the deep-link route, which needs to know to come back here.
      if (outcome === 'connected') setPendingJoin(null);
      const { data } = await refetchBrokerages();
      // Select the account that was just linked.
      const newest = data?.reduce<BrokerageConnection | null>((a, c) => (!a || c.id > a.id ? c : a), null);
      if (newest) setSelectedConnectionId(newest.id);
    } catch (e) {
      setPendingJoin(null);
      if (!(e instanceof ApiError && e.code === 'STEP_UP_CANCELLED')) {
        const message =
          e instanceof ConnectError || e instanceof ApiError ? e.message : 'Could not connect the brokerage.';
        setToast({ message, variant: 'error' });
      }
    } finally {
      setConnectingSlug(null);
    }
  }

  // ── Invest step ────────────────────────────────────────────────────────────

  const selectedConn = brokerages.find((c: BrokerageConnection) => c.id === selectedConnectionId);
  const isSnapTrade = selectedConn?.brokerage_slug === 'snaptrade';

  const MIN_INVESTMENT = Number(portfolio?.min_investment ?? DEFAULT_MIN_INVESTMENT) || DEFAULT_MIN_INVESTMENT;
  const parsedAmount = parseFloat(investAmount) || 0;
  const exceedsBalance = isSnapTrade && availableCash != null && parsedAmount > availableCash;
  // For SnapTrade we must have a live balance > 0 before allowing a contribution.
  const balanceReady = !isSnapTrade || (availableCash != null && availableCash > 0);
  const amountValid =
    parsedAmount >= MIN_INVESTMENT &&
    !exceedsBalance &&
    balanceReady &&
    !(isSnapTrade && balanceError);

  function getAllocation(holding: PortfolioHolding): string {
    const pct = parseFloat(holding.target_pct);
    const dollars = (parsedAmount * pct) / 100;
    return dollars.toFixed(2);
  }

  // ── Render helpers ─────────────────────────────────────────────────────────

  if (loadingPortfolio || !portfolio) {
    return (
      <SafeAreaView style={styles.safe}>
        <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />
      </SafeAreaView>
    );
  }

  // ── STEP: subscription ─────────────────────────────────────────────────────

  if (step === 'subscription') {
    return (
      <SafeAreaView style={styles.safe}>
        <ScrollView contentContainerStyle={styles.container}>
          <TouchableOpacity onPress={() => router.back()} style={styles.backBtn}>
            <Text style={styles.backText}>← Back</Text>
          </TouchableOpacity>

          <Text style={styles.stepTitle}>Subscribe to Continue</Text>
          <Text style={styles.stepSubtitle}>
            An active subscription is required to clone a portfolio's holdings.
          </Text>

          {Platform.OS !== 'ios' ? (
            <View style={styles.card}>
              <Text style={styles.cardText}>
                Subscriptions are available on iOS only via the App Store.
              </Text>
            </View>
          ) : iapProducts.length === 0 ? (
            <View style={styles.card}>
              <Text style={styles.cardText}>Loading available plans…</Text>
              <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.sm }} />
            </View>
          ) : (
            iapProducts.map((product: any) => (
              <TouchableOpacity
                key={product.productId}
                style={styles.planCard}
                onPress={() => handlePurchase(product.productId)}
                disabled={purchasing}
              >
                <View>
                  <Text style={styles.planName}>{product.title}</Text>
                  <Text style={styles.planPrice}>{product.localizedPrice ?? product.price}</Text>
                </View>
                <Text style={styles.planArrow}>→</Text>
              </TouchableOpacity>
            ))
          )}

          {Platform.OS === 'ios' && (
            <TouchableOpacity style={styles.restoreBtn} onPress={handleRestore} disabled={purchasing}>
              <Text style={styles.restoreText}>Restore Purchases</Text>
            </TouchableOpacity>
          )}

          {purchasing && <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.md }} />}
        </ScrollView>

        {toast && (
          <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
        )}
      </SafeAreaView>
    );
  }

  // ── STEP: plan full ────────────────────────────────────────────────────────

  if (step === 'plan-full') {
    const slots = entitlement?.slots ?? 0;
    return (
      <SafeAreaView style={styles.safe}>
        <ScrollView contentContainerStyle={styles.container}>
          <TouchableOpacity onPress={() => router.back()} style={styles.backBtn}>
            <Text style={styles.backText}>← Back</Text>
          </TouchableOpacity>
          <Text style={styles.stepTitle}>Your plan is full</Text>
          <Text style={styles.stepSubtitle}>
            Your {entitlement?.tier_name} plan covers {slots} {slots === 1 ? 'portfolio' : 'portfolios'} and you
            follow {entitlement?.used}. Upgrade to follow {portfolio?.name ?? 'this one'} too, or leave a portfolio
            first.
          </Text>
          <PrimaryButton title="See plans" onPress={() => router.push('/(app)/settings/subscription')} />
        </ScrollView>
      </SafeAreaView>
    );
  }

  // ── STEP: brokerage ────────────────────────────────────────────────────────

  if (step === 'brokerage') {
    return (
      <SafeAreaView style={styles.safe}>
        <ScrollView contentContainerStyle={styles.container}>
          <TouchableOpacity onPress={() => router.back()} style={styles.backBtn}>
            <Text style={styles.backText}>← Back</Text>
          </TouchableOpacity>

          <Text style={styles.stepTitle}>Connect a Brokerage</Text>
          <Text style={styles.stepSubtitle}>
            Select an existing connection or link a new brokerage account. A $
            {MIN_INVESTMENT} minimum investment applies per portfolio.
          </Text>

          {brokerages.length > 0 && (
            <View style={styles.section}>
              <Text style={styles.sectionLabel}>Your Connections</Text>
              {brokerages.map((conn: BrokerageConnection) => {
                const isSelected = selectedConnectionId === conn.id;
                return (
                  <TouchableOpacity
                    key={conn.id}
                    style={[styles.connRow, isSelected && styles.connRowSelected]}
                    onPress={() => setSelectedConnectionId(conn.id)}
                  >
                    <View>
                      <Text style={styles.connSlug}>
                        {conn.brokerage_name ?? BROKERAGE_LABELS[conn.brokerage_slug] ?? conn.brokerage_slug}
                      </Text>
                      {(conn.account_name || conn.account_number_masked) && (
                        <Text style={styles.connAccount}>
                          {conn.account_name ?? 'Account'}
                          {conn.account_number_masked ? ` ${conn.account_number_masked}` : ''}
                        </Text>
                      )}
                    </View>
                    {isSelected && <Text style={styles.checkmark}>✓</Text>}
                  </TouchableOpacity>
                );
              })}
            </View>
          )}

          <View style={styles.section}>
            <Text style={styles.sectionLabel}>Connect New Brokerage</Text>
            {availableSlugs
              // SnapTrade always stays available so users can link additional
              // accounts (and mirror the same portfolio on different brokerages).
              .filter((slug) => slug === 'snaptrade' || !brokerages.some((c: BrokerageConnection) => c.brokerage_slug === slug))
              .map((slug) => {
                const connectLabel =
                  slug === 'snaptrade'
                    ? brokerages.length > 0
                      ? 'Connect Another Account'
                      : 'Connect a Brokerage Account'
                    : `Connect ${BROKERAGE_LABELS[slug] ?? slug}`;
                return (
                  <PrimaryButton
                    key={slug}
                    title={connectingSlug === slug ? 'Connecting…' : connectLabel}
                    variant="ghost"
                    loading={connectingSlug === slug}
                    onPress={() => handleConnectBrokerage(slug)}
                    style={styles.brokerageBtn}
                  />
                );
              })}
          </View>

          <PrimaryButton
            title="Continue"
            disabled={selectedConnectionId === null}
            onPress={() => setStep('invest')}
            style={styles.actionBtn}
          />
        </ScrollView>

        {toast && (
          <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
        )}
      </SafeAreaView>
    );
  }

  // ── STEP: invest ───────────────────────────────────────────────────────────

  if (step === 'invest') {
    return (
      <SafeAreaView style={styles.safe}>
        <KeyboardAvoidingView
          style={{ flex: 1 }}
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        >
          <ScrollView contentContainerStyle={styles.container}>
            <TouchableOpacity onPress={() => setStep('brokerage')} style={styles.backBtn}>
              <Text style={styles.backText}>← Back</Text>
            </TouchableOpacity>

            <Text style={styles.stepTitle}>Investment Amount</Text>
            <Text style={styles.stepSubtitle}>
              Minimum ${MIN_INVESTMENT}. Funds are split across holdings based on their target
              allocations.
            </Text>

            {isSnapTrade && (
              <View style={styles.balanceBox}>
                {loadingBalance ? (
                  <Text style={styles.balanceText}>Checking available cash…</Text>
                ) : balanceError ? (
                  <View>
                    <Text style={styles.balanceError}>Couldn't retrieve your balance.</Text>
                    <TouchableOpacity onPress={() => refetchBalance()}>
                      <Text style={styles.retryText}>Retry</Text>
                    </TouchableOpacity>
                  </View>
                ) : availableCash === 0 ? (
                  <Text style={styles.balanceError}>
                    No available cash in this account. Add funds at your brokerage before investing.
                  </Text>
                ) : (
                  <Text style={styles.balanceText}>
                    Available cash: ${availableCash?.toFixed(2)}
                  </Text>
                )}
              </View>
            )}

            <View style={styles.inputRow}>
              <Text style={styles.currencySymbol}>$</Text>
              <TextInput
                style={styles.amountInput}
                keyboardType="decimal-pad"
                placeholder="100.00"
                placeholderTextColor={colors.textMuted}
                value={investAmount}
                onChangeText={setInvestAmount}
                returnKeyType="done"
              />
            </View>
            {investAmount !== '' && parsedAmount < MIN_INVESTMENT && (
              <Text style={styles.validationError}>
                Minimum investment is ${MIN_INVESTMENT}.
              </Text>
            )}
            {exceedsBalance && (
              <Text style={styles.validationError}>
                Amount exceeds your available cash (${availableCash?.toFixed(2)}).
              </Text>
            )}

            {/* Allocation table */}
            {portfolio.holdings.length > 0 && (
              <View style={styles.allocationTable}>
                <View style={styles.tableHeader}>
                  <Text style={[styles.tableCell, styles.tableCellTicker, styles.tableHeaderText]}>
                    Ticker
                  </Text>
                  <Text style={[styles.tableCell, styles.tableCellPct, styles.tableHeaderText]}>
                    Allocation
                  </Text>
                  <Text style={[styles.tableCell, styles.tableCellAmt, styles.tableHeaderText]}>
                    Est. Amount
                  </Text>
                </View>
                {portfolio.holdings.map((h: PortfolioHolding) => (
                  <View key={h.id} style={styles.tableRow}>
                    <Text style={[styles.tableCell, styles.tableCellTicker, styles.tickerText]}>
                      {h.ticker}
                    </Text>
                    <Text style={[styles.tableCell, styles.tableCellPct, styles.pctText]}>
                      {parseFloat(h.target_pct).toFixed(1)}%
                    </Text>
                    <Text style={[styles.tableCell, styles.tableCellAmt, styles.amtText]}>
                      ${getAllocation(h)}
                    </Text>
                  </View>
                ))}
              </View>
            )}

            <Text style={styles.reviewHint}>
              Next you'll see the exact orders, live prices and safety checks. Nothing is sent until you approve.
            </Text>
            <PrimaryButton
              title="Review Trades"
              disabled={!amountValid}
              onPress={openReview}
              style={styles.actionBtn}
            />
          </ScrollView>
        </KeyboardAvoidingView>

        <TradeReviewSheet
          request={reviewRequest}
          title={`Invest in ${portfolio.name}`}
          onClose={() => setReviewRequest(null)}
          onComplete={handleTradesDone}
        />

        {toast && (
          <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
        )}
      </SafeAreaView>
    );
  }

  // ── STEP: success ──────────────────────────────────────────────────────────

  if (step === 'success') {
    return (
      <SafeAreaView style={styles.safe}>
        <ScrollView contentContainerStyle={[styles.container, styles.centeredContent]}>
          {/* Portfolio icon / avatar */}
          <View style={[styles.portfolioAvatar, { backgroundColor: colors.accent }]}>
            <Text style={styles.portfolioAvatarLetter}>
              {portfolio.name.charAt(0).toUpperCase()}
            </Text>
          </View>

          <Text style={styles.successTitle}>{portfolio.name}</Text>
          <Text style={styles.successSubtitle}>
            {receipt?.message ?? 'Your orders were sent to your brokerage.'}
          </Text>

          {/* Holdings summary */}
          <View style={styles.holdingsSummary}>
            {portfolio.holdings.map((h: PortfolioHolding) => (
              <View key={h.id} style={styles.holdingRow}>
                <Text style={styles.holdingTicker}>{h.ticker}</Text>
                <Text style={styles.holdingPct}>{parseFloat(h.target_pct).toFixed(1)}%</Text>
              </View>
            ))}
          </View>

          <PrimaryButton
            title="Continue"
            onPress={() => router.replace('/(app)/(tabs)/marketplace')}
            style={styles.actionBtn}
          />
        </ScrollView>
      </SafeAreaView>
    );
  }

  return null;
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  reviewHint: {
    ...typography.caption,
    color: colors.textMuted,
    textAlign: 'center',
    marginTop: spacing.lg,
  },
  container: { padding: spacing.md, paddingBottom: spacing.xl },
  centeredContent: { alignItems: 'center' },

  backBtn: { marginBottom: spacing.md },
  backText: { ...typography.body, color: colors.accent },

  stepTitle: {
    ...typography.title,
    color: colors.textPrimary,
    marginBottom: spacing.xs,
  },
  stepSubtitle: {
    ...typography.body,
    color: colors.textMuted,
    marginBottom: spacing.lg,
    lineHeight: 22,
  },

  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  cardText: { ...typography.body, color: colors.textMuted },

  planCard: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    ...shadow.card,
  },
  planName: { ...typography.headline, color: colors.textPrimary },
  planPrice: { ...typography.body, color: colors.textMuted, marginTop: 2 },
  planArrow: { ...typography.headline, color: colors.accent },

  restoreBtn: { alignItems: 'center', paddingVertical: spacing.md },
  restoreText: { ...typography.body, color: colors.accent },

  section: { marginBottom: spacing.lg },
  sectionLabel: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    marginBottom: spacing.sm,
  },

  connRow: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  connRowSelected: { borderColor: colors.accent },
  connSlug: { ...typography.headline, color: colors.textPrimary },
  connAccount: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  checkmark: { ...typography.headline, color: colors.accent },

  brokerageBtn: { marginBottom: spacing.sm },
  actionBtn: { marginTop: spacing.lg },

  // Invest step
  inputRow: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.xs,
  },
  currencySymbol: { ...typography.headline, color: colors.textPrimary, marginRight: spacing.xs },
  amountInput: {
    flex: 1,
    ...typography.headline,
    color: colors.textPrimary,
    paddingVertical: spacing.md,
  },
  validationError: { ...typography.caption, color: colors.danger, marginBottom: spacing.md },

  balanceBox: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  balanceText: { ...typography.body, color: colors.textPrimary },
  balanceError: { ...typography.body, color: colors.danger },
  retryText: { ...typography.body, color: colors.accent, marginTop: spacing.xs },

  allocationTable: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
    marginTop: spacing.md,
  },
  tableHeader: {
    flexDirection: 'row',
    backgroundColor: colors.card,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  tableHeaderText: { ...typography.caption, color: colors.textMuted, fontWeight: '600' },
  tableRow: {
    flexDirection: 'row',
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  tableCell: { flex: 1 },
  tableCellTicker: { flex: 2 },
  tableCellPct: { flex: 1.5, textAlign: 'center' },
  tableCellAmt: { flex: 2, textAlign: 'right' },
  tickerText: { ...typography.body, color: colors.textPrimary, fontWeight: '600' },
  pctText: { ...typography.body, color: colors.textMuted, textAlign: 'center' },
  amtText: { ...typography.body, color: colors.accent, textAlign: 'right' },

  // Loading step
  centeredFull: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: spacing.lg,
    gap: spacing.sm,
  },
  loadingText: { ...typography.headline, color: colors.textPrimary },
  loadingSubtext: { ...typography.body, color: colors.textMuted },

  // Success step
  portfolioAvatar: {
    width: 80,
    height: 80,
    borderRadius: 40,
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: spacing.md,
    marginTop: spacing.xl,
  },
  portfolioAvatarLetter: { fontSize: 36, fontWeight: '700', color: '#fff' },
  successTitle: {
    ...typography.title,
    color: colors.textPrimary,
    marginBottom: spacing.xs,
    textAlign: 'center',
  },
  successSubtitle: {
    ...typography.body,
    color: colors.textMuted,
    textAlign: 'center',
    marginBottom: spacing.lg,
    lineHeight: 22,
  },
  holdingsSummary: {
    width: '100%',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
    marginBottom: spacing.md,
  },
  holdingRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  holdingTicker: { ...typography.body, color: colors.textPrimary, fontWeight: '600' },
  holdingPct: { ...typography.body, color: colors.accent },

  // Failure step
  failureIcon: { fontSize: 48, color: colors.danger, marginBottom: spacing.sm },
  failureTitle: { ...typography.headline, color: colors.textPrimary },
  failureMessage: {
    ...typography.body,
    color: colors.textMuted,
    textAlign: 'center',
    lineHeight: 22,
    marginVertical: spacing.sm,
  },
  goBackLink: { marginTop: spacing.md, padding: spacing.sm },
  goBackText: { ...typography.body, color: colors.textMuted },
});
