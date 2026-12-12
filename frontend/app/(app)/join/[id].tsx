/**
 * Start following a portfolio: brokerage account → amount → plan (if needed) → review.
 *
 * The plan comes last so nobody pays before their brokerage account is linked and the
 * amount is set; the server first checks the subscription at the preview.
 *
 * One question per step, with a thin progress bar on top. Nothing is bought here: the
 * amount step opens TradeReviewSheet (preview, acknowledgement, Face ID, swipe), and the
 * membership is created only when that batch is confirmed.
 */
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, Platform, StyleSheet, Text, TextInput, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchPortfolioDetail } from '@/services/portfolio';
import { fetchEntitlement, fetchSubscriptionStatus } from '@/services/subscription';
import { fetchBrokerageConnections, fetchAvailableBrokerages } from '@/services/brokerage';
import { connectBrokerage, ConnectError } from '@/services/brokerageConnect';
import { ApiError } from '@/services/api/errors';
import {
  fetchProducts,
  purchaseErrorMessage,
  purchaseProduct,
  restorePurchases,
  storeHere,
  StoreProduct,
} from '@/services/iap';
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
import { duration, easing, haptic, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
import { formatCurrency } from '@/helpers/formatters';
import { BrokerageConnection } from '@/models/Brokerage';
import { PortfolioHolding } from '@/models/Portfolio';
import { PortfolioAvatar } from '@/components/portfolio/PortfolioCard';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';
import { TickerLogo } from '@/components/ui/TickerLogo';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { connectionDetail, connectionTitle } from '@/helpers/brokerage';
import { thisDevice } from '@/helpers/platformCopy';

type Step = 'subscription' | 'plan-full' | 'brokerage' | 'invest' | 'success';

const BROKERAGE_LABELS: Record<string, string> = {
  robinhood: 'Robinhood',
  alpaca: 'Alpaca',
  schwab: 'Charles Schwab',
  webull: 'Webull',
  fidelity: 'Fidelity',
  simulated: 'Simulated (Test)',
};

const DEFAULT_MIN_INVESTMENT = 100;

/** Digits and one decimal point, at most 2 decimals and $999,999,999. */
function cleanAmount(text: string): string {
  const digits = text.replace(/[^0-9.]/g, '');
  const [whole, ...rest] = digits.split('.');
  const cents = rest.join('').slice(0, 2);
  const w = whole.replace(/^0+(?=\d)/, '').slice(0, 9);
  return rest.length ? `${w || '0'}.${cents}` : w;
}

function accountLabel(conn: BrokerageConnection): string {
  return connectionTitle(conn);
}

export default function JoinFlowScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const portfolioId = Number(id);
  const qc = useQueryClient();
  const { user } = useAuthStore();

  const [step, setStepState] = useState<Step>('brokerage');
  // Which way the next step slides in: forward from the right, back from the left.
  const direction = useRef<1 | -1>(1);
  const ORDER: Step[] = ['plan-full', 'brokerage', 'invest', 'subscription', 'success'];
  function setStep(next: Step) {
    direction.current = ORDER.indexOf(next) < ORDER.indexOf(step) ? -1 : 1;
    if (next !== step) haptic.select();
    setStepState(next);
  }
  const [selectedConnectionId, setSelectedConnectionId] = useState<number | null>(null);
  const [investAmount, setInvestAmount] = useState('');
  const [reviewRequest, setReviewRequest] = useState<PreviewRequest | null>(null);
  const [receipt, setReceipt] = useState<TradeReceipt | null>(null);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [connectingSlug, setConnectingSlug] = useState<string | null>(null);
  const [purchasing, setPurchasing] = useState(false);
  // Bought or restored in this flow (the status query may not have caught up yet).
  const [justSubscribed, setJustSubscribed] = useState(false);
  // Whether the user needed a plan when the flow opened: fixes the step count.
  const [needsPlan, setNeedsPlan] = useState<boolean | null>(null);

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

  const { data: allConnections = [], refetch: refetchBrokerages } = useQuery({
    queryKey: ['brokerage-connections'],
    queryFn: fetchBrokerageConnections,
  });
  // A simulated account isn't shown at all unless an admin turned simulated trading on.
  const brokerages = user?.sim_trading_enabled
    ? allConnections
    : allConnections.filter((c: BrokerageConnection) => c.brokerage_slug !== 'simulated');

  const { data: availableSlugs = [] } = useQuery({
    queryKey: ['brokerage-available'],
    queryFn: fetchAvailableBrokerages,
  });

  const store = storeHere();
  const { data: iapProducts = [] } = useQuery({
    queryKey: ['iap-products'],
    queryFn: fetchProducts,
    enabled: store !== null,
  });

  const isSubscribed =
    justSubscribed ||
    !!user?.subscription_exempt ||
    subscription?.status === 'active' ||
    subscription?.status === 'grace_period' ||
    (subscription?.status === 'cancelled' && !!entitlement?.active);

  // Once everything has loaded: does this user need a plan, and is a plan with limited
  // portfolios already full? (Another copy of a portfolio already followed uses no slot.)
  useEffect(() => {
    if (loadingSub || loadingEntitlement || loadingPortfolio || needsPlan !== null) return;
    setNeedsPlan(!isSubscribed);
    const alreadyFollowing = (portfolio?.my_copies?.length ?? 0) > 0;
    const full = entitlement != null && entitlement.slots != null && entitlement.used >= entitlement.slots;
    if (isSubscribed && full && !alreadyFollowing) setStep('plan-full');
  }, [subscription, loadingSub, entitlement, loadingEntitlement, portfolio, loadingPortfolio, user]);

  /** Why an account can't start this portfolio (the server would refuse it), or null. */
  function unusable(conn: BrokerageConnection): string | null {
    if (conn.can_trade === false) return 'Read-only: this account can’t place orders';
    if (portfolio?.my_copies?.some((c) => c.brokerage_connection_id === conn.id)) return 'Already following in this account';
    return null;
  }
  const usable = brokerages.filter((c: BrokerageConnection) => unusable(c) === null);
  const selectedConnection = brokerages.find((c: BrokerageConnection) => c.id === selectedConnectionId) ?? null;

  // Pick the first account that can buy (and again when the list changes, e.g. after linking).
  useEffect(() => {
    if (step !== 'brokerage') return;
    if (selectedConnection && unusable(selectedConnection) === null) return;
    setSelectedConnectionId(usable[0]?.id ?? null);
  }, [brokerages, step, portfolio]);

  /** After the amount: the plan step if one is still needed, else the order review. */
  function continueFromAmount() {
    if (isSubscribed) openReview();
    else setStep('subscription');
  }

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
    qc.invalidateQueries({ queryKey: ['marketplace-all'] });
    qc.invalidateQueries({ queryKey: ['entitlement'] });
    qc.invalidateQueries({ queryKey: ['trade-history'] });
    setStep('success');
  }

  // ── Subscription step ──────────────────────────────────────────────────────

  async function handlePurchase(productId: string) {
    setPurchasing(true);
    try {
      const result = await purchaseProduct(productId, subscription);
      if (result) {
        qc.invalidateQueries({ queryKey: ['subscription-status'] });
        qc.invalidateQueries({ queryKey: ['entitlement'] });
        subscribedNowReview();
      }
    } catch (e) {
      setToast({ message: purchaseErrorMessage(e), variant: 'error' });
    } finally {
      setPurchasing(false);
    }
  }

  async function handleRestore() {
    setPurchasing(true);
    try {
      await restorePurchases();
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
      const entitlement = await qc.fetchQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement, staleTime: 0 });
      if (entitlement.active) {
        setToast({ message: 'Purchases restored.', variant: 'success' });
        subscribedNowReview();
      } else {
        setToast({
          message: `No active plan was found for this ${store === 'google' ? 'Google account' : 'Apple ID'}.`,
          variant: 'error',
        });
      }
    } catch (e) {
      setToast({ message: e instanceof ApiError ? e.userMessage : 'Could not restore purchases.', variant: 'error' });
    } finally {
      setPurchasing(false);
    }
  }

  /** The plan is in place: back to the amount step with the order review open. */
  function subscribedNowReview() {
    setJustSubscribed(true);
    setStep('invest');
    openReview();
  }

  // ── Brokerage step ─────────────────────────────────────────────────────────

  async function handleConnectBrokerage(slug: string) {
    // Robinhood and Fidelity link on their own screens; coming back, the refreshed list includes them.
    if (slug === 'fidelity' || slug === 'robinhood') {
      router.push(`/settings/${slug}`);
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
      const message =
        e instanceof ConnectError || e instanceof ApiError ? e.message : 'Could not connect the brokerage.';
      setToast({ message, variant: 'error' });
    } finally {
      setConnectingSlug(null);
    }
  }

  // ── Invest step ────────────────────────────────────────────────────────────

  // Cash in the account is checked when the orders are previewed (and, for Robinhood
  // and Fidelity, again at approval), so the amount here is only held to the minimum.
  const MIN_INVESTMENT = Number(portfolio?.min_investment ?? DEFAULT_MIN_INVESTMENT) || DEFAULT_MIN_INVESTMENT;
  const parsedAmount = parseFloat(investAmount) || 0;
  const amountValid = parsedAmount >= MIN_INVESTMENT;

  function getAllocation(holding: PortfolioHolding): string {
    const pct = parseFloat(holding.target_pct);
    const dollars = (parsedAmount * pct) / 100;
    return dollars.toFixed(2);
  }

  // ── Stepper ────────────────────────────────────────────────────────────────

  // Users who already have a plan skip that step, so their flow has two steps.
  const flow: Step[] = needsPlan ? ['brokerage', 'invest', 'subscription'] : ['brokerage', 'invest'];
  const stepIndex = flow.indexOf(step);

  // ── Render ─────────────────────────────────────────────────────────────────

  const toastView = toast && (
    <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
  );

  const deciding = needsPlan === null;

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
          <StepHeader
            index={stepIndex}
            total={flow.length}
            portfolioName={portfolio.name}
            onBack={() => setStep('invest')}
          />
          <StepIn key="subscription" direction={direction.current}>
            <Text style={styles.stepTitle}>Choose a plan</Text>
            <Text style={styles.stepSubtitle}>
              Last step before your orders. Every plan includes unlimited portfolios; after this you'll review the
              exact trades for {formatCurrency(parsedAmount)}.
            </Text>

            {store === null ? (
              <Callout tone="neutral" icon="phone-portrait-outline">
                Subscribe in the Twin Trades app on your phone, then come back here.
              </Callout>
            ) : iapProducts.length === 0 ? (
              <Card style={styles.centerCard}>
                <ActivityIndicator color={colors.textPrimary} />
                <Text style={styles.muted}>Loading plans…</Text>
              </Card>
            ) : (
              <View style={{ gap: spacing.sm + 2 }}>
                {iapProducts.map((product: StoreProduct, i: number) => (
                  <Reveal key={product.productId} delay={i * 60}>
                    <PressableScale
                      style={styles.planCard}
                      onPress={() => handlePurchase(product.productId)}
                      disabled={purchasing}
                      haptics
                      accessibilityRole="button"
                      accessibilityLabel={`${product.title}, ${product.price}`}
                    >
                      <View style={{ flex: 1 }}>
                        <Text style={styles.planName}>{product.title}</Text>
                        <Text style={styles.planPrice}>{product.price}</Text>
                      </View>
                      <Ionicons name="chevron-forward" size={18} color={colors.textMuted} />
                    </PressableScale>
                  </Reveal>
                ))}
              </View>
            )}

            {store !== null && (
              <PrimaryButton
                title="Restore purchases"
                variant="ghost"
                onPress={handleRestore}
                disabled={purchasing}
                style={{ marginTop: spacing.md }}
              />
            )}

            {purchasing && <ActivityIndicator color={colors.textPrimary} style={{ marginTop: spacing.md }} />}
          </StepIn>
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
        <StepIn key="plan-full" direction={direction.current} style={styles.centered}>
          <View style={[styles.bigIcon, { backgroundColor: colors.warningSoft }]}>
            <Ionicons name="albums-outline" size={30} color={colors.warning} />
          </View>
          <Text style={[styles.stepTitle, styles.centerText]}>Your plan is full</Text>
          <Text style={[styles.stepSubtitle, styles.centerText]}>
            Your {entitlement?.tier_name} plan covers {slots} {slots === 1 ? 'portfolio' : 'portfolios'} and you
            follow {entitlement?.used}. Upgrade to follow {portfolio?.name ?? 'this one'} too, or leave a portfolio
            first.
          </Text>
        </StepIn>
      </Screen>
    );
  }

  // ── STEP: brokerage ────────────────────────────────────────────────────────

  if (step === 'brokerage') {
    const connectable = availableSlugs
      // Robinhood and Fidelity stay available so users can link more accounts
      // (and mirror the same portfolio in different ones).
      .filter(
        (slug) =>
          slug === 'robinhood' ||
          slug === 'fidelity' ||
          !brokerages.some((c: BrokerageConnection) => c.brokerage_slug === slug),
      );

    return (
      <View style={styles.fill}>
        <Screen
          back={false}
          footer={
            <PrimaryButton
              title="Continue"
              disabled={!selectedConnection || unusable(selectedConnection) !== null}
              onPress={() => setStep('invest')}
            />
          }
        >
          <StepHeader index={stepIndex} total={flow.length} portfolioName={portfolio.name} />
          <StepIn key="brokerage" direction={direction.current}>
            <Text style={styles.stepTitle}>Which account should buy?</Text>
            <Text style={styles.stepSubtitle}>
              {brokerages.length === 0
                ? 'Link the brokerage account the shares should be bought in. You approve every order.'
                : `Pick a connected brokerage account or link a new one. You'll need at least ${formatCurrency(MIN_INVESTMENT)} there.`}
            </Text>

            {brokerages.length > 0 && (
              <View style={{ gap: spacing.sm }}>
                {brokerages.map((conn: BrokerageConnection, i: number) => {
                  const isSelected = selectedConnectionId === conn.id;
                  const why = unusable(conn);
                  return (
                    <Reveal key={conn.id} delay={i * 50}>
                      <PressableScale
                        style={[styles.connRow, isSelected && styles.connRowSelected, why !== null && styles.connRowOff]}
                        scaleTo={0.985}
                        disabled={why !== null}
                        onPress={() => {
                          if (!isSelected) haptic.select();
                          setSelectedConnectionId(conn.id);
                        }}
                        accessibilityRole="radio"
                        accessibilityState={{ checked: isSelected, disabled: why !== null }}
                        accessibilityHint={why ?? undefined}
                      >
                        <BrokerLogo slug={conn.brokerage_slug} size={36} />
                        <View style={{ flex: 1 }}>
                          <Text style={styles.connSlug} numberOfLines={1}>
                            {connectionTitle(conn)}
                          </Text>
                          {connectionDetail(conn) && (
                            <Text style={styles.connAccount} numberOfLines={1}>
                              {connectionDetail(conn)}
                            </Text>
                          )}
                          {why !== null && <Text style={styles.connWhy}>{why}</Text>}
                        </View>
                        {why === null ? (
                          <View style={[styles.radio, isSelected && styles.radioOn]}>
                            {isSelected && <RadioDot />}
                          </View>
                        ) : (
                          <Ionicons name="remove-circle-outline" size={20} color={colors.textFaint} />
                        )}
                      </PressableScale>
                    </Reveal>
                  );
                })}
              </View>
            )}

            {connectable.length === 0 && brokerages.length === 0 && (
              <Callout tone="neutral" icon="link-outline">
                No brokerage can be linked right now. Please try again later.
              </Callout>
            )}

            {connectable.length > 0 && (
              <>
                <SectionLabel>{brokerages.length === 0 ? 'Connect an account' : 'Link a new account'}</SectionLabel>
                <ListGroup>
                  {connectable.map((slug) => {
                    const linked = brokerages.some((c: BrokerageConnection) => c.brokerage_slug === slug);
                    const connectLabel = `${linked ? 'Link another' : 'Connect'} ${BROKERAGE_LABELS[slug] ?? slug}${
                      linked ? ' account' : ''
                    }`;
                    const busy = connectingSlug === slug;
                    return (
                      <ListRow
                        key={slug}
                        title={busy ? 'Connecting…' : connectLabel}
                        subtitle={
                          slug === 'robinhood' || slug === 'fidelity'
                            ? `Sign in once; it stays locked to ${thisDevice}`
                            : slug === 'simulated'
                              ? 'Test account, no real money'
                              : undefined
                        }
                        leading={<BrokerLogo slug={slug} size={32} />}
                        onPress={connectingSlug ? undefined : () => handleConnectBrokerage(slug)}
                        trailing={busy ? <ActivityIndicator color={colors.textMuted} size="small" /> : undefined}
                        chevron={!busy}
                      />
                    );
                  })}
                </ListGroup>
              </>
            )}
          </StepIn>
        </Screen>
        {toastView}
      </View>
    );
  }

  // ── STEP: invest ───────────────────────────────────────────────────────────

  if (step === 'invest') {
    const tooLow = investAmount !== '' && parsedAmount < MIN_INVESTMENT;

    return (
      <View style={styles.fill}>
        <Screen
          back={false}
          keyboard
          footer={
            <>
              <Text style={styles.reviewHint}>
                {isSubscribed
                  ? "Next you'll see the exact orders, live prices and safety checks. Nothing is sent until you approve."
                  : "Next you'll choose a plan, then see the exact orders. Nothing is sent until you approve."}
              </Text>
              <PrimaryButton
                title={isSubscribed ? 'Review trades' : 'Continue'}
                disabled={!amountValid}
                onPress={continueFromAmount}
              />
            </>
          }
        >
          <StepHeader
            index={stepIndex}
            total={flow.length}
            portfolioName={portfolio.name}
            onBack={() => setStep('brokerage')}
          />
          <StepIn key="invest" direction={direction.current}>
            <Text style={styles.stepTitle}>How much to invest?</Text>
            <Text style={styles.stepSubtitle}>
              Enter an amount. It's split across the holdings by their target weights.
            </Text>

            <View style={styles.amountWrap}>
              <View style={styles.amountRow}>
                <Text style={[styles.currency, !investAmount && { color: colors.textFaint }]}>$</Text>
                <TextInput
                  // On web an <input> is ~20 characters wide by default, which pushed the number
                  // off screen; size it to what's typed (about 0.62em per digit at this size).
                  style={[
                    styles.amountInput,
                    Platform.OS === 'web' && { width: Math.max(2, (investAmount || '0').length + 1) * 31, minWidth: 0 },
                  ]}
                  keyboardType="decimal-pad"
                  keyboardAppearance="dark"
                  placeholder="0"
                  placeholderTextColor={colors.textFaint}
                  selectionColor={colors.accent}
                  value={investAmount}
                  onChangeText={(t) => setInvestAmount(cleanAmount(t))}
                  returnKeyType="done"
                  accessibilityLabel="Amount to invest, in dollars"
                  autoFocus
                />
              </View>

              <Text
                style={[styles.minHint, tooLow && styles.minHintError]}
                accessibilityLiveRegion="polite"
              >
                Minimum {formatCurrency(MIN_INVESTMENT).replace('.00', '')}
              </Text>
            </View>

            {selectedConnection && (
              <PressableScale
                onPress={() => setStep('brokerage')}
                style={styles.fromRow}
                accessibilityRole="button"
                accessibilityLabel={`Buying in ${accountLabel(selectedConnection)}. Change account`}
              >
                <BrokerLogo slug={selectedConnection.brokerage_slug} size={22} />
                <Text style={styles.fromText} numberOfLines={1}>
                  From <Text style={styles.fromStrong}>{accountLabel(selectedConnection)}</Text>
                </Text>
                <Text style={styles.fromChange}>Change</Text>
              </PressableScale>
            )}

            {portfolio.holdings.length > 0 && (
              <>
                <SectionLabel>How it's split</SectionLabel>
                <View style={styles.splitList}>
                  {portfolio.holdings.map((h: PortfolioHolding, i: number) => (
                    <View
                      key={h.id}
                      style={[styles.splitRow, i === portfolio.holdings.length - 1 && styles.splitRowLast]}
                    >
                      <View style={styles.tickerCell}>
                        <TickerLogo symbol={h.ticker} size={26} />
                        <Text style={styles.tickerText}>{h.ticker}</Text>
                      </View>
                      <Text style={styles.pctText}>{parseFloat(h.target_pct).toFixed(1)}%</Text>
                      <Text style={[styles.amtText, parsedAmount <= 0 && { color: colors.textFaint }]}>
                        {formatCurrency(getAllocation(h))}
                      </Text>
                    </View>
                  ))}
                </View>
              </>
            )}
          </StepIn>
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
    const invested = receipt?.orders
      .filter((o) => o.action === 'buy' && (o.status === 'filled' || o.status === 'submitted'))
      .reduce((sum, o) => sum + (Number(o.est_amount) || 0), 0);
    const placed = receipt?.orders.filter((o) => o.status === 'filled' || o.status === 'submitted').length ?? 0;
    const allPlaced = receipt != null && placed === receipt.orders.length;
    return (
      <Screen
        back={false}
        footer={
          <>
            <PrimaryButton title="View portfolio" onPress={() => router.replace(`/portfolio/${portfolioId}`)} />
            <PrimaryButton
              title="Back to Home"
              variant="ghost"
              onPress={() => router.replace('/(app)/(tabs)')}
              style={{ marginTop: spacing.xs }}
            />
          </>
        }
      >
        <StepIn key="success" direction={1} style={styles.centered}>
          <SuccessBadge tone={allPlaced ? 'success' : 'warning'}>
            <PortfolioAvatar portfolio={portfolio} size={80} />
          </SuccessBadge>
          <Text style={[styles.stepTitle, styles.centerText]}>
            {allPlaced ? `You're following ${portfolio.name}` : `${portfolio.name}: some orders need attention`}
          </Text>
          <Text style={[styles.stepSubtitle, styles.centerText]}>
            {receipt?.message ?? 'Your orders were sent to your brokerage.'}
          </Text>
        </StepIn>

        <Reveal delay={220}>
          <View style={styles.summary}>
            <SummaryRow label="Invested" value={invested ? `about ${formatCurrency(invested)}` : '—'} />
            {selectedConnection && <SummaryRow label="Account" value={accountLabel(selectedConnection)} />}
            <SummaryRow label="Orders sent" value={receipt ? `${placed} of ${receipt.orders.length}` : '—'} last />
          </View>
          <Text style={styles.successNote}>
            Fills show up in Activity. When this portfolio changes, you'll be asked to approve the new trades.
          </Text>
        </Reveal>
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

/** A step's content sliding in from the side it came from (fade only with Reduce Motion). */
function StepIn({
  children,
  direction,
  style,
}: {
  children: React.ReactNode;
  direction: 1 | -1;
  style?: object;
}) {
  const reduced = prefersReducedMotion();
  const t = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    const anim = Animated.timing(t, {
      toValue: 1,
      duration: reduced ? duration.fast : duration.slow,
      easing: easing.out,
      useNativeDriver: NATIVE_DRIVER,
    });
    anim.start();
    return () => anim.stop();
  }, []);
  const slide = reduced ? 0 : 36 * direction;
  return (
    <Animated.View
      style={[
        style,
        { opacity: t, transform: [{ translateX: t.interpolate({ inputRange: [0, 1], outputRange: [slide, 0] }) }] },
      ]}
    >
      {children}
    </Animated.View>
  );
}

/** The selected radio's dot springs in. */
function RadioDot() {
  const pop = useRef(new Animated.Value(prefersReducedMotion() ? 1 : 0.3)).current;
  useEffect(() => {
    if (prefersReducedMotion()) return;
    Animated.spring(pop, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 24, bounciness: 12 }).start();
  }, []);
  return <Animated.View style={[styles.radioDot, { transform: [{ scale: pop }] }]} />;
}

function SummaryRow({ label, value, last }: { label: string; value: string; last?: boolean }) {
  return (
    <View style={[styles.summaryRow, !last && styles.summaryBorder]}>
      <Text style={styles.summaryLabel}>{label}</Text>
      <Text style={styles.summaryValue} numberOfLines={1}>
        {value}
      </Text>
    </View>
  );
}

/** The portfolio's picture pops in, a ring ripples out once, then a tick lands on it. */
function SuccessBadge({ children, tone }: { children: React.ReactNode; tone: 'success' | 'warning' }) {
  const reduced = prefersReducedMotion();
  const pop = useRef(new Animated.Value(reduced ? 1 : 0)).current;
  const ring = useRef(new Animated.Value(reduced ? 1 : 0)).current;
  const tick = useRef(new Animated.Value(reduced ? 1 : 0)).current;
  useEffect(() => {
    if (tone === 'success') haptic.success();
    else haptic.error();
    if (reduced) return;
    Animated.sequence([
      Animated.spring(pop, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 10, bounciness: 10 }),
      Animated.parallel([
        Animated.timing(ring, { toValue: 1, duration: 700, easing: easing.out, useNativeDriver: NATIVE_DRIVER }),
        Animated.spring(tick, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 16, bounciness: 14 }),
      ]),
    ]).start();
  }, []);
  const color = tone === 'success' ? colors.success : colors.warning;
  return (
    <View style={styles.successWrap}>
      <Animated.View
        style={[
          styles.successRing,
          { borderColor: color },
          {
            opacity: ring.interpolate({ inputRange: [0, 0.2, 1], outputRange: [0, 0.6, 0] }),
            transform: [{ scale: ring.interpolate({ inputRange: [0, 1], outputRange: [1, 1.6] }) }],
          },
        ]}
      />
      <Animated.View style={[styles.successAvatar, { opacity: pop, transform: [{ scale: pop }] }]}>
        {children}
        <Animated.View style={[styles.successTick, { backgroundColor: color, transform: [{ scale: tick }] }]}>
          <Ionicons name={tone === 'success' ? 'checkmark' : 'alert'} size={16} color={colors.onLight} />
        </Animated.View>
      </Animated.View>
    </View>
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
  connRowOff: { opacity: 0.55 },
  connWhy: { ...typography.caption, color: colors.warning, marginTop: 4 },
  fromRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    alignSelf: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: 8,
    marginBottom: spacing.sm,
    maxWidth: '100%',
  },
  fromText: { ...typography.caption, color: colors.textMuted, flexShrink: 1 },
  fromStrong: { color: colors.textPrimary, fontWeight: '600' },
  fromChange: { ...typography.caption, color: colors.accent, fontWeight: '700' },
  summary: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  summaryRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 13, gap: spacing.md },
  summaryBorder: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.borderStrong },
  summaryLabel: { ...typography.callout, color: colors.textMuted },
  summaryValue: { ...typography.callout, ...typography.number, color: colors.textPrimary, fontWeight: '600', flexShrink: 1 },
  successNote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.md, lineHeight: 18 },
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
  minHint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, textAlign: 'center' },
  minHintError: { color: colors.danger, fontWeight: '600' },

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
  tickerCell: { flex: 2, flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 2 },
  tickerText: { ...typography.callout, fontWeight: '700', color: colors.textPrimary, letterSpacing: 0.3 },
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
  successWrap: { width: 96, height: 96, alignItems: 'center', justifyContent: 'center', marginBottom: spacing.lg },
  successRing: { position: 'absolute', width: 96, height: 96, borderRadius: 48, borderWidth: 2 },
  successAvatar: {
    width: 88,
    height: 88,
    borderRadius: 44,
    backgroundColor: colors.surfaceRaised,
    justifyContent: 'center',
    alignItems: 'center',
  },
  successTick: {
    position: 'absolute',
    right: -2,
    bottom: -2,
    width: 30,
    height: 30,
    borderRadius: 15,
    borderWidth: 3,
    borderColor: colors.background,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
