/**
 * Start following a portfolio: plan (if needed) → brokerage account → amount → review.
 *
 * One question per step, with a thin progress bar on top. Nothing is bought here: the
 * amount step opens TradeReviewSheet (preview, acknowledgement, Face ID, swipe), and the
 * membership is created only when that batch is confirmed.
 */
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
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
import { PressableScale } from '@/components/ui/PressableScale';
import { Reveal } from '@/components/ui/Reveal';
import { Screen, BackButton, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Toast } from '@/components/ui/Toast';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { duration, easing, haptic, prefersReducedMotion } from '@/helpers/motion';
import { formatCurrency } from '@/helpers/formatters';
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
  fidelity: 'Fidelity',
  simulated: 'Simulated (Test)',
};

const DEFAULT_MIN_INVESTMENT = 100;
const QUICK_AMOUNTS = [250, 500, 1000];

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

  // ── Stepper ────────────────────────────────────────────────────────────────

  // Subscribed users skip the plan step, so their flow has two steps.
  const flow: Step[] = hasAutoStepped.current ? ['brokerage', 'invest'] : ['subscription', 'brokerage', 'invest'];
  const stepIndex = flow.indexOf(step);

  // ── Render ─────────────────────────────────────────────────────────────────

  const toastView = toast && (
    <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
  );

  const deciding = step === 'subscription' && (loadingSub || loadingEntitlement) && !hasAutoStepped.current;

  if (loadingPortfolio || !portfolio || deciding) {
    return (
      <Screen>
        <ActivityIndicator color={colors.textPrimary} style={{ marginTop: spacing.xl }} />
      </Screen>
    );
  }

  // ── STEP: subscription ─────────────────────────────────────────────────────

  if (step === 'subscription') {
    return (
      <View style={styles.fill}>
        <Screen back={false}>
          <StepHeader index={stepIndex} total={flow.length} portfolioName={portfolio.name} />
          <Reveal key="subscription">
            <Text style={styles.stepTitle}>Choose a plan</Text>
            <Text style={styles.stepSubtitle}>
              An active subscription is needed to follow a portfolio's holdings.
            </Text>

            {Platform.OS !== 'ios' ? (
              <Callout tone="neutral" icon="phone-portrait-outline">
                Subscriptions are available on iOS only, through the App Store.
              </Callout>
            ) : iapProducts.length === 0 ? (
              <Card style={styles.centerCard}>
                <ActivityIndicator color={colors.textPrimary} />
                <Text style={styles.muted}>Loading plans…</Text>
              </Card>
            ) : (
              <View style={{ gap: spacing.sm + 2 }}>
                {iapProducts.map((product: any, i: number) => (
                  <Reveal key={product.productId} delay={i * 60}>
                    <PressableScale
                      style={styles.planCard}
                      onPress={() => handlePurchase(product.productId)}
                      disabled={purchasing}
                      haptics
                      accessibilityRole="button"
                      accessibilityLabel={`${product.title}, ${product.localizedPrice ?? product.price}`}
                    >
                      <View style={{ flex: 1 }}>
                        <Text style={styles.planName}>{product.title}</Text>
                        <Text style={styles.planPrice}>{product.localizedPrice ?? product.price}</Text>
                      </View>
                      <Ionicons name="chevron-forward" size={18} color={colors.textMuted} />
                    </PressableScale>
                  </Reveal>
                ))}
              </View>
            )}

            {Platform.OS === 'ios' && (
              <PrimaryButton
                title="Restore purchases"
                variant="ghost"
                onPress={handleRestore}
                disabled={purchasing}
                style={{ marginTop: spacing.md }}
              />
            )}

            {purchasing && <ActivityIndicator color={colors.textPrimary} style={{ marginTop: spacing.md }} />}
          </Reveal>
        </Screen>
        {toastView}
      </View>
    );
  }

  // ── STEP: plan full ────────────────────────────────────────────────────────

  if (step === 'plan-full') {
    const slots = entitlement?.slots ?? 0;
    return (
      <Screen footer={<PrimaryButton title="See plans" onPress={() => router.push('/(app)/settings/subscription')} />}>
        <Reveal key="plan-full" style={styles.centered}>
          <View style={[styles.bigIcon, { backgroundColor: colors.warningSoft }]}>
            <Ionicons name="albums-outline" size={30} color={colors.warning} />
          </View>
          <Text style={[styles.stepTitle, styles.centerText]}>Your plan is full</Text>
          <Text style={[styles.stepSubtitle, styles.centerText]}>
            Your {entitlement?.tier_name} plan covers {slots} {slots === 1 ? 'portfolio' : 'portfolios'} and you
            follow {entitlement?.used}. Upgrade to follow {portfolio?.name ?? 'this one'} too, or leave a portfolio
            first.
          </Text>
        </Reveal>
      </Screen>
    );
  }

  // ── STEP: brokerage ────────────────────────────────────────────────────────

  if (step === 'brokerage') {
    const connectable = availableSlugs
      // SnapTrade always stays available so users can link additional
      // accounts (and mirror the same portfolio on different brokerages).
      .filter((slug) => slug === 'snaptrade' || !brokerages.some((c: BrokerageConnection) => c.brokerage_slug === slug));

    return (
      <View style={styles.fill}>
        <Screen
          back={false}
          footer={
            <PrimaryButton title="Continue" disabled={selectedConnectionId === null} onPress={() => setStep('invest')} />
          }
        >
          <StepHeader index={stepIndex} total={flow.length} portfolioName={portfolio.name} />
          <Reveal key="brokerage">
            <Text style={styles.stepTitle}>Which account should buy?</Text>
            <Text style={styles.stepSubtitle}>
              Pick a connected brokerage account or link a new one. Each portfolio needs at least{' '}
              {formatCurrency(MIN_INVESTMENT)}.
            </Text>

            {brokerages.length > 0 && (
              <View style={{ gap: spacing.sm }}>
                {brokerages.map((conn: BrokerageConnection, i: number) => {
                  const isSelected = selectedConnectionId === conn.id;
                  return (
                    <Reveal key={conn.id} delay={i * 50}>
                      <PressableScale
                        style={[styles.connRow, isSelected && styles.connRowSelected]}
                        scaleTo={0.985}
                        onPress={() => {
                          if (!isSelected) haptic.select();
                          setSelectedConnectionId(conn.id);
                        }}
                        accessibilityRole="radio"
                        accessibilityState={{ checked: isSelected }}
                      >
                        <View style={styles.connIcon}>
                          <Ionicons name="business-outline" size={18} color={colors.textSecondary} />
                        </View>
                        <View style={{ flex: 1 }}>
                          <Text style={styles.connSlug}>
                            {conn.brokerage_name ?? BROKERAGE_LABELS[conn.brokerage_slug] ?? conn.brokerage_slug}
                          </Text>
                          {(conn.account_name || conn.account_number_masked) && (
                            <Text style={styles.connAccount}>
                              {conn.account_name ?? 'Account'}
                              {conn.account_number_masked ? ` ${conn.account_number_masked}` : ''}
                            </Text>
                          )}
                          {conn.can_trade === false && (
                            <Badge label="Read-only" tone="warning" style={{ marginTop: 6 }} />
                          )}
                        </View>
                        <View style={[styles.radio, isSelected && styles.radioOn]}>
                          {isSelected && <View style={styles.radioDot} />}
                        </View>
                      </PressableScale>
                    </Reveal>
                  );
                })}
              </View>
            )}

            {connectable.length > 0 && (
              <>
                <SectionLabel>Link a new account</SectionLabel>
                <ListGroup>
                  {connectable.map((slug) => {
                    const connectLabel =
                      slug === 'snaptrade'
                        ? brokerages.length > 0
                          ? 'Connect another account'
                          : 'Connect a brokerage account'
                        : `Connect ${BROKERAGE_LABELS[slug] ?? slug}`;
                    const busy = connectingSlug === slug;
                    return (
                      <ListRow
                        key={slug}
                        title={busy ? 'Connecting…' : connectLabel}
                        icon="link-outline"
                        iconColor={colors.accent}
                        onPress={connectingSlug ? undefined : () => handleConnectBrokerage(slug)}
                        trailing={busy ? <ActivityIndicator color={colors.textMuted} size="small" /> : undefined}
                        chevron={!busy}
                      />
                    );
                  })}
                </ListGroup>
              </>
            )}
          </Reveal>
        </Screen>
        {toastView}
      </View>
    );
  }

  // ── STEP: invest ───────────────────────────────────────────────────────────

  if (step === 'invest') {
    const chips = Array.from(new Set([MIN_INVESTMENT, ...QUICK_AMOUNTS])).filter((v) => v >= MIN_INVESTMENT);
    const tooLow = investAmount !== '' && parsedAmount < MIN_INVESTMENT;

    return (
      <View style={styles.fill}>
        <Screen
          back={false}
          keyboard
          footer={
            <>
              <Text style={styles.reviewHint}>
                Next you'll see the exact orders, live prices and safety checks. Nothing is sent until you approve.
              </Text>
              <PrimaryButton title="Review trades" disabled={!amountValid} onPress={openReview} />
            </>
          }
        >
          <StepHeader
            index={stepIndex}
            total={flow.length}
            portfolioName={portfolio.name}
            onBack={() => setStep('brokerage')}
          />
          <Reveal key="invest">
            <Text style={styles.stepTitle}>How much to invest?</Text>
            <Text style={styles.stepSubtitle}>
              Minimum {formatCurrency(MIN_INVESTMENT)}. The money is split across the holdings by their target
              weights.
            </Text>

            <View style={styles.amountWrap}>
              <View style={styles.amountRow}>
                <Text style={[styles.currency, !investAmount && { color: colors.textFaint }]}>$</Text>
                <TextInput
                  style={styles.amountInput}
                  keyboardType="decimal-pad"
                  keyboardAppearance="dark"
                  placeholder={String(MIN_INVESTMENT)}
                  placeholderTextColor={colors.textFaint}
                  selectionColor={colors.accent}
                  value={investAmount}
                  onChangeText={setInvestAmount}
                  returnKeyType="done"
                  accessibilityLabel="Amount to invest, in dollars"
                  autoFocus
                />
              </View>

              <View style={styles.chips}>
                {chips.map((v) => {
                  const active = parsedAmount === v;
                  return (
                    <PressableScale
                      key={v}
                      onPress={() => {
                        haptic.select();
                        setInvestAmount(String(v));
                      }}
                      style={[styles.chip, active && styles.chipOn]}
                      accessibilityRole="button"
                      accessibilityState={{ selected: active }}
                      accessibilityLabel={`${formatCurrency(v)}${v === MIN_INVESTMENT ? ', the minimum' : ''}`}
                    >
                      <Text style={[styles.chipText, active && styles.chipTextOn]}>
                        {v === MIN_INVESTMENT ? `Min $${v.toLocaleString('en-US')}` : `$${v.toLocaleString('en-US')}`}
                      </Text>
                    </PressableScale>
                  );
                })}
              </View>

              {isSnapTrade && (
                <View style={styles.cashLine}>
                  {loadingBalance ? (
                    <Text style={styles.muted}>Checking available cash…</Text>
                  ) : balanceError ? (
                    <Pressable onPress={() => refetchBalance()} accessibilityRole="button" style={styles.cashRow}>
                      <Text style={styles.cashError}>Couldn't get your balance.</Text>
                      <Text style={styles.retryText}>Retry</Text>
                    </Pressable>
                  ) : availableCash === 0 ? (
                    <Text style={[styles.cashError, styles.centerText]}>
                      No available cash in this account. Add funds at your brokerage before investing.
                    </Text>
                  ) : (
                    <Text style={styles.muted}>
                      Available cash{' '}
                      <Text style={styles.cashValue}>{formatCurrency(availableCash ?? 0)}</Text>
                    </Text>
                  )}
                </View>
              )}

              {tooLow && (
                <Text style={styles.validationError}>The minimum is {formatCurrency(MIN_INVESTMENT)}.</Text>
              )}
              {exceedsBalance && (
                <Text style={styles.validationError}>
                  That's more than your available cash ({formatCurrency(availableCash ?? 0)}).
                </Text>
              )}
            </View>

            {portfolio.holdings.length > 0 && (
              <>
                <SectionLabel>How it's split</SectionLabel>
                <View style={styles.splitList}>
                  {portfolio.holdings.map((h: PortfolioHolding, i: number) => (
                    <View
                      key={h.id}
                      style={[styles.splitRow, i === portfolio.holdings.length - 1 && styles.splitRowLast]}
                    >
                      <Text style={styles.tickerText}>{h.ticker}</Text>
                      <Text style={styles.pctText}>{parseFloat(h.target_pct).toFixed(1)}%</Text>
                      <Text style={[styles.amtText, parsedAmount <= 0 && { color: colors.textFaint }]}>
                        ${getAllocation(h)}
                      </Text>
                    </View>
                  ))}
                </View>
              </>
            )}
          </Reveal>
        </Screen>

        <TradeReviewSheet
          request={reviewRequest}
          title={`Invest in ${portfolio.name}`}
          onClose={() => setReviewRequest(null)}
          onComplete={handleTradesDone}
        />

        {toastView}
      </View>
    );
  }

  // ── STEP: success ──────────────────────────────────────────────────────────

  if (step === 'success') {
    return (
      <Screen
        back={false}
        footer={<PrimaryButton title="Continue" onPress={() => router.replace('/(app)/(tabs)/marketplace')} />}
      >
        <Reveal style={styles.centered}>
          <SuccessBadge letter={portfolio.name.charAt(0).toUpperCase()} />
          <Text style={[styles.stepTitle, styles.centerText]}>{portfolio.name}</Text>
          <Text style={[styles.stepSubtitle, styles.centerText]}>
            {receipt?.message ?? 'Your orders were sent to your brokerage.'}
          </Text>
        </Reveal>

        {portfolio.holdings.length > 0 && (
          <Reveal delay={180}>
            <SectionLabel>Holdings</SectionLabel>
            <View style={styles.splitList}>
              {portfolio.holdings.map((h: PortfolioHolding, i: number) => (
                <View key={h.id} style={[styles.splitRow, i === portfolio.holdings.length - 1 && styles.splitRowLast]}>
                  <Text style={styles.tickerText}>{h.ticker}</Text>
                  <Text style={styles.amtText}>{parseFloat(h.target_pct).toFixed(1)}%</Text>
                </View>
              ))}
            </View>
          </Reveal>
        )}
      </Screen>
    );
  }

  return null;
}

// ── Pieces ───────────────────────────────────────────────────────────────────

/** Back button, "Step 2 of 3 · Portfolio", and a thin bar that glides to the current step. */
function StepHeader({
  index,
  total,
  portfolioName,
  onBack,
}: {
  index: number;
  total: number;
  portfolioName: string;
  onBack?: () => void;
}) {
  const target = total > 0 ? (Math.max(index, 0) + 1) / total : 0;
  const progress = useRef(new Animated.Value(prefersReducedMotion() ? target : Math.max(0, target - 1 / Math.max(total, 1)))).current;

  useEffect(() => {
    if (prefersReducedMotion()) {
      progress.setValue(target);
      return;
    }
    Animated.timing(progress, {
      toValue: target,
      duration: duration.slow,
      easing: easing.out,
      useNativeDriver: false,
    }).start();
  }, [target]);

  return (
    <View style={styles.stepHeader}>
      <View style={styles.stepTop}>
        <BackButton onPress={onBack} />
        <Text style={styles.stepCount} numberOfLines={1}>
          Step {Math.max(index, 0) + 1} of {total} · {portfolioName}
        </Text>
        <View style={{ width: 40 }} />
      </View>
      <View
        style={styles.progressTrack}
        accessibilityRole="progressbar"
        accessibilityValue={{ min: 0, max: total, now: Math.max(index, 0) + 1 }}
      >
        <Animated.View
          style={[
            styles.progressFill,
            { width: progress.interpolate({ inputRange: [0, 1], outputRange: ['0%', '100%'] }) },
          ]}
        />
      </View>
    </View>
  );
}

/** The portfolio's letter in a circle that pops in, with a small tick badge. */
function SuccessBadge({ letter }: { letter: string }) {
  const pop = useRef(new Animated.Value(prefersReducedMotion() ? 1 : 0)).current;
  useEffect(() => {
    haptic.success();
    if (prefersReducedMotion()) return;
    Animated.spring(pop, { toValue: 1, useNativeDriver: true, speed: 10, bounciness: 10 }).start();
  }, []);
  return (
    <Animated.View style={[styles.successAvatar, { opacity: pop, transform: [{ scale: pop }] }]}>
      <Text style={styles.successLetter}>{letter}</Text>
      <View style={styles.successTick}>
        <Ionicons name="checkmark" size={16} color={colors.onLight} />
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1, backgroundColor: colors.background },
  centered: { alignItems: 'center', paddingTop: spacing.lg },
  centerText: { textAlign: 'center' },
  centerCard: { alignItems: 'center', gap: spacing.sm },
  muted: { ...typography.callout, color: colors.textMuted },

  stepHeader: { marginBottom: spacing.lg },
  stepTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  stepCount: { ...typography.caption, color: colors.textMuted, fontWeight: '600', flex: 1, textAlign: 'center' },
  progressTrack: {
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.surfaceRaised,
    marginTop: spacing.md,
    overflow: 'hidden',
  },
  progressFill: { height: '100%', borderRadius: 2, backgroundColor: colors.accent },

  stepTitle: { ...typography.title, color: colors.textPrimary, marginBottom: spacing.sm },
  stepSubtitle: { ...typography.callout, color: colors.textMuted, marginBottom: spacing.lg, lineHeight: 22 },

  planCard: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md + 4,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  planName: { ...typography.headline, color: colors.textPrimary },
  planPrice: { ...typography.callout, color: colors.textMuted, marginTop: 2 },

  bigIcon: {
    width: 64,
    height: 64,
    borderRadius: 32,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.lg,
  },

  connRow: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
  },
  connRowSelected: { borderColor: colors.accent, backgroundColor: colors.surfaceRaised },
  connIcon: {
    width: 36,
    height: 36,
    borderRadius: 12,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  connSlug: { ...typography.headline, color: colors.textPrimary },
  connAccount: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 2,
    borderColor: colors.borderStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { borderColor: colors.accent },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.accent },

  // Invest step
  amountWrap: { alignItems: 'center', paddingVertical: spacing.md },
  amountRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center' },
  currency: { fontSize: 40, fontWeight: '300', color: colors.textSecondary, marginRight: 4 },
  amountInput: {
    ...typography.number,
    fontSize: 52,
    fontWeight: '700',
    letterSpacing: -1.2,
    color: colors.textPrimary,
    minWidth: 120,
    paddingVertical: spacing.sm,
    textAlign: 'left',
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: spacing.sm, marginTop: spacing.md },
  chip: {
    paddingHorizontal: spacing.md,
    paddingVertical: 9,
    borderRadius: radius.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  chipOn: { backgroundColor: colors.textPrimary, borderColor: colors.textPrimary },
  chipText: { ...typography.caption, ...typography.number, fontWeight: '600', color: colors.textSecondary },
  chipTextOn: { color: colors.onLight },
  cashLine: { marginTop: spacing.lg, alignItems: 'center' },
  cashRow: { flexDirection: 'row', gap: spacing.sm, alignItems: 'center' },
  cashValue: { ...typography.number, color: colors.textPrimary, fontWeight: '600' },
  cashError: { ...typography.callout, color: colors.danger },
  retryText: { ...typography.callout, color: colors.accent, fontWeight: '600' },
  validationError: { ...typography.caption, color: colors.danger, marginTop: spacing.sm, textAlign: 'center' },

  splitList: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  splitRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: spacing.sm + 4,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.borderStrong,
  },
  splitRowLast: { borderBottomWidth: 0 },
  tickerText: { ...typography.callout, fontWeight: '700', color: colors.textPrimary, flex: 2, letterSpacing: 0.3 },
  pctText: { ...typography.callout, ...typography.number, color: colors.textMuted, flex: 1.5, textAlign: 'center' },
  amtText: { ...typography.callout, ...typography.number, color: colors.textPrimary, flex: 2, textAlign: 'right' },

  reviewHint: {
    ...typography.caption,
    color: colors.textMuted,
    textAlign: 'center',
    marginBottom: spacing.sm + 2,
    lineHeight: 18,
  },

  // Success step
  successAvatar: {
    width: 88,
    height: 88,
    borderRadius: 44,
    backgroundColor: colors.surfaceRaised,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: spacing.lg,
  },
  successLetter: { fontSize: 38, fontWeight: '700', color: colors.textPrimary },
  successTick: {
    position: 'absolute',
    right: -2,
    bottom: -2,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: colors.success,
    borderWidth: 3,
    borderColor: colors.background,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
