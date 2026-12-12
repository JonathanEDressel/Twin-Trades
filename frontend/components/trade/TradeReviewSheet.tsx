import React, { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  KeyboardAvoidingView,
  Easing,
  Dimensions,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Circle, Path } from 'react-native-svg';
import { AnimatedPath } from '@/components/ui/AnimatedPath';
import { Ionicons } from '@expo/vector-icons';
import { previewTrades, confirmTrades, fetchTradeReceipt } from '@/services/trade';
import { confirmDeviceOwner } from '@/services/biometrics';
import { DeviceKeyError, readDeviceKey } from '@/services/deviceKey';
import { ApiError } from '@/services/api/errors';
import { PreviewRequest, TradePreview, TradeReceipt, PreviewOrder } from '@/models/TradeBatch';
import { SwipeToConfirm } from '@/components/ui/SwipeToConfirm';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { PressableScale } from '@/components/ui/PressableScale';
import { Badge, Callout } from '@/components/ui/Card';
import { Reveal } from '@/components/ui/Reveal';
import { TickerLogo } from '@/components/ui/TickerLogo';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { duration, easing, haptic, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
import { formatCurrency } from '@/helpers/formatters';

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

type Phase =
  | { name: 'loading' }
  | { name: 'error'; message: string; canRetry: boolean }
  | { name: 'review'; preview: TradePreview; expiresAt: number }
  | { name: 'placing'; orders: PreviewOrder[]; batchId: number | null }
  | { name: 'receipt'; receipt: TradeReceipt; orders: PreviewOrder[]; batchId: number | null }
  | { name: 'unknown' };

interface TradeReviewSheetProps {
  /** Non-null opens the sheet and fetches a preview for it. */
  request: PreviewRequest | null;
  title: string;
  /** Extra context shown above the orders (e.g. what changed in a rebalance). */
  header?: ReactNode;
  /** Secondary actions under the swipe (e.g. Ignore, Remind me later). */
  footer?: ReactNode;
  onClose: () => void;
  /** Called when the user dismisses the receipt. */
  onComplete: (receipt: TradeReceipt) => void;
}

/**
 * Swipe-to-commit (LEGAL.md C). Shows the exact orders the server will send, the
 * checks it ran, and the required disclaimer. Nothing is placed until the user
 * ticks the acknowledgement, passes Face ID / passcode (where the device has one)
 * and swipes. No password is asked: approving this exact batch is the control.
 */
const CODE = /^[0-9]{6,8}$/;

export function TradeReviewSheet({ request, title, header, footer, onClose, onComplete }: TradeReviewSheetProps) {
  const [phase, setPhase] = useState<Phase>({ name: 'loading' });
  const [acknowledged, setAcknowledged] = useState(false);
  const [fillDone, setFillDone] = useState(false);
  const [swipeReset, setSwipeReset] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  // A brokerage's one-time sign-in code, asked for inside the sheet (works on every platform).
  const [codeAsk, setCodeAsk] = useState<((code: string | null) => void) | null>(null);
  const askForCode = () => new Promise<string | null>((resolve) => setCodeAsk(() => resolve));
  const [now, setNow] = useState(Date.now());
  const requestRef = useRef(request);
  requestRef.current = request;
  const insets = useSafeAreaInsets();
  // 0 = off screen, 1 = in place. Native driver: opacity and translateY only.
  const shown = useRef(new Animated.Value(0)).current;
  const leaving = useRef(false);

  useEffect(() => {
    if (!request) return;
    leaving.current = false;
    shown.setValue(0);
    if (prefersReducedMotion()) shown.setValue(1);
    else Animated.spring(shown, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 14, bounciness: 4 }).start();
  }, [request, shown]);

  /** Slide the sheet away, then hand control back. */
  function dismiss(after: () => void) {
    if (leaving.current) return;
    leaving.current = true;
    if (prefersReducedMotion()) {
      after();
      return;
    }
    Animated.timing(shown, { toValue: 0, duration: duration.base, easing: easing.inOut, useNativeDriver: NATIVE_DRIVER }).start(
      () => after(),
    );
  }

  const loadPreview = useCallback(async (note: string | null = null) => {
    const req = requestRef.current;
    if (!req) return;
    setPhase({ name: 'loading' });
    setAcknowledged(false);
    setNotice(note);
    try {
      const preview = await previewTrades(req);
      if (requestRef.current !== req) return; // sheet moved on
      setPhase({ name: 'review', preview, expiresAt: Date.now() + preview.expires_in * 1000 });
    } catch (e) {
      const message = e instanceof ApiError ? e.userMessage : 'Could not prepare the trades.';
      setPhase({ name: 'error', message, canRetry: !(e instanceof ApiError && e.statusCode === 404) });
    }
  }, []);

  useEffect(() => {
    if (request) loadPreview();
  }, [request, loadPreview]);

  // Countdown for the single-use token.
  const reviewing = phase.name === 'review' && phase.preview.batch_token !== null;
  useEffect(() => {
    if (!reviewing) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [reviewing]);

  if (!request) return null;

  const secondsLeft = phase.name === 'review' ? Math.max(0, Math.ceil((phase.expiresAt - now) / 1000)) : 0;
  const expired = phase.name === 'review' && phase.preview.batch_token !== null && secondsLeft === 0;
  const busy = phase.name === 'loading' || phase.name === 'placing';

  async function handleSwipe() {
    if (phase.name !== 'review' || !phase.preview.batch_token) return;
    const token = phase.preview.batch_token;
    const count = phase.preview.orders.length;

    const prompt = `Approve ${count} ${count === 1 ? 'order' : 'orders'}`;
    // Accounts that trade only while you're here (Fidelity): reading the device key from
    // the keychain is the Face ID check. Everything else uses the plain owner check.
    let deviceKey: string | null = null;
    if (phase.preview.needs_device_key) {
      try {
        deviceKey = await readDeviceKey(prompt);
      } catch (e) {
        setNotice(e instanceof DeviceKeyError ? e.message : "Couldn't confirm it's you. Nothing was sent.");
        setSwipeReset((n) => n + 1);
        return;
      }
      if (!deviceKey) {
        setPhase({
          name: 'error',
          message:
            Platform.OS === 'android'
              ? 'Link this account again from this phone (Account › Brokerage accounts). This happens after a new fingerprint or face is added.'
              : 'Link this account from this phone first (Account › Brokerage accounts).',
          canRetry: false,
        });
        return;
      }
    } else {
      const owner = await confirmDeviceOwner(prompt);
      if (owner === 'failed') {
        setNotice("Couldn't confirm it's you. Nothing was sent.");
        setSwipeReset((n) => n + 1);
        return;
      }
    }

    const placing = { orders: phase.preview.orders, batchId: phase.preview.batch_id ?? null };
    setFillDone(false);
    setPhase({ name: 'placing', ...placing });
    try {
      let receipt;
      try {
        receipt = await confirmTrades(token, deviceKey ? { deviceKey } : undefined);
      } catch (e) {
        // The brokerage wants a one-time code. Nothing was claimed, so ask and retry the same review.
        if (!(deviceKey && e instanceof ApiError && e.serverCode === 'DIRECT_CODE_REQUIRED')) throw e;
        const code = await askForCode();
        if (!code) {
          setPhase(phase);
          setNotice('Cancelled. Nothing was sent.');
          setSwipeReset((n) => n + 1);
          return;
        }
        receipt = await confirmTrades(token, { deviceKey, code });
      }
      setPhase({ name: 'receipt', receipt, ...placing });
    } catch (e) {
      if (e instanceof ApiError && e.serverCode === 'DIRECT_RELINK_REQUIRED') {
        // Robinhood ended the sign-in (nothing was claimed): a fresh review won't help.
        setPhase({
          name: 'error',
          message: 'Your brokerage sign-in has ended. Link the account again in Settings › Brokerages. Nothing was sent.',
          canRetry: false,
        });
        return;
      }
      if (
        e instanceof ApiError &&
        (e.serverCode === 'DIRECT_CODE_REQUIRED' || e.serverCode === 'DIRECT_APPROVAL_REQUIRED')
      ) {
        // A wrong code, or Robinhood wants the sign-in approved in its app. Nothing was
        // claimed, so the same review can be swiped again.
        setPhase(phase);
        setNotice(
          e.serverCode === 'DIRECT_APPROVAL_REQUIRED'
            ? 'Approve the sign-in in your Robinhood app, then swipe again. Nothing was sent.'
            : "That code didn't work. Swipe again to enter a new one. Nothing was sent.",
        );
        setSwipeReset((n) => n + 1);
        return;
      }
      if (e instanceof ApiError && e.serverCode === 'BATCH_EXPIRED') {
        loadPreview('That review expired, so here are fresh numbers. Nothing was sent.');
        return;
      }
      if (e instanceof ApiError && e.statusCode !== undefined && e.statusCode < 500) {
        setPhase({ name: 'error', message: e.userMessage, canRetry: true });
        return;
      }
      // Network drop or server error after the swipe: the orders may have gone out.
      // Never retry automatically.
      setPhase({ name: 'unknown' });
    }
  }

  function close() {
    if (phase.name === 'placing') return; // don't hide an in-flight placement
    if (phase.name === 'receipt') {
      const receipt = phase.receipt;
      dismiss(() => onComplete(receipt));
      return;
    }
    dismiss(onClose);
  }

  const sheetHeight = Dimensions.get('window').height;
  const backdropStyle = { opacity: shown };
  const sheetStyle = {
    transform: [{ translateY: shown.interpolate({ inputRange: [0, 1], outputRange: [sheetHeight * 0.6, 0] }) }],
  };

  return (
    <Modal visible transparent animationType="none" statusBarTranslucent onRequestClose={close}>
      <View style={styles.root}>
        <Animated.View style={[styles.backdrop, backdropStyle]}>
          <Pressable style={StyleSheet.absoluteFill} onPress={busy ? undefined : close} accessibilityLabel="Close" />
        </Animated.View>
        <Animated.View style={[styles.sheet, { paddingBottom: Math.max(insets.bottom, spacing.md) + spacing.sm }, sheetStyle]}>
          <View style={styles.handle} />
          <View style={styles.titleRow}>
            <Text style={styles.title} numberOfLines={2} accessibilityRole="header">
              {phase.name === 'receipt' && fillDone
                ? 'Orders sent'
                : phase.name === 'receipt' || phase.name === 'placing'
                  ? 'Placing your orders'
                  : title}
            </Text>
            {phase.name !== 'placing' && (
              <PressableScale onPress={close} hitSlop={12} accessibilityRole="button" accessibilityLabel="Close" style={styles.closeBtn}>
                <Ionicons name="close" size={18} color={colors.textPrimary} />
              </PressableScale>
            )}
          </View>

          {phase.name === 'loading' && (
            <View style={styles.center}>
              <ActivityIndicator color={colors.textPrimary} />
              <Text style={styles.muted}>Checking prices and your account…</Text>
            </View>
          )}

          {phase.name === 'error' && (
            <View style={styles.center}>
              <StateIcon name="alert-circle" tone={colors.danger} bg={colors.dangerSoft} />
              <Text style={styles.errorText}>{phase.message}</Text>
              {phase.canRetry && <PrimaryButton title="Try again" onPress={() => loadPreview()} style={styles.wide} />}
              {footer}
            </View>
          )}

          {(phase.name === 'placing' || phase.name === 'receipt') && (
            // One element for both phases, so the sequence carries on when the receipt arrives.
            <FillingView
              orders={phase.orders}
              batchId={phase.batchId}
              receipt={phase.name === 'receipt' ? phase.receipt : null}
              onFinished={() => setFillDone(true)}
              onDone={() => {
                if (phase.name !== 'receipt') return;
                const r = phase.receipt;
                dismiss(() => onComplete(r));
              }}
            />
          )}

          {phase.name === 'unknown' && (
            <View style={styles.center}>
              <StateIcon name="help-circle" tone={colors.warning} bg={colors.warningSoft} />
              <Text style={styles.headline}>We couldn't confirm what happened</Text>
              <Text style={styles.mutedCenter}>
                The connection dropped after you swiped, so some orders may have been sent. Check the Activity tab
                before trying again.
              </Text>
              <PrimaryButton title="Close" onPress={() => dismiss(onClose)} style={styles.wide} />
            </View>
          )}


          {phase.name === 'review' && (
            <ReviewView
              preview={phase.preview}
              header={header}
              footer={footer}
              acknowledged={acknowledged}
              onToggleAck={() => {
                haptic.select();
                setAcknowledged((a) => !a);
              }}
              secondsLeft={secondsLeft}
              expired={expired}
              notice={notice}
              swipeReset={swipeReset}
              onSwipe={handleSwipe}
              onRefresh={() => loadPreview()}
              onClose={close}
              onAligned={() => {
                const preview = phase.preview;
                // Nothing to trade, and the server has closed the update for this user.
                dismiss(() =>
                  onComplete({
                    batch_id: 0,
                    kind: preview.kind,
                    status: 'completed',
                    confirmed_at: null,
                    orders: [],
                    message: 'Your copy already matched the new targets. Nothing was traded.',
                  }),
                );
              }}
            />
          )}
          {codeAsk && (
            <CodePrompt
              onDone={(code) => {
                const resolve = codeAsk;
                setCodeAsk(null);
                resolve(code);
              }}
            />
          )}
        </Animated.View>
      </View>
    </Modal>
  );
}

/** The brokerage wants the code from the user's authenticator app or text message. */
function CodePrompt({ onDone }: { onDone: (code: string | null) => void }) {
  const [value, setValue] = useState('');
  const [error, setError] = useState<string | null>(null);
  function submit() {
    const code = value.trim();
    if (!CODE.test(code)) {
      setError('Enter the 6 to 8 digit code.');
      return;
    }
    onDone(code);
  }
  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      style={styles.codeOverlay}
      accessibilityViewIsModal
    >
      <View style={styles.codeCard}>
        <Text style={styles.codeTitle} accessibilityRole="header">Sign-in code</Text>
        <Text style={styles.muted}>Enter the code from your authenticator app or text message.</Text>
        <TextField
          label="Code"
          value={value}
          onChangeText={(t) => {
            setValue(t.replace(/[^0-9]/g, '').slice(0, 8));
            setError(null);
          }}
          error={error}
          keyboardType="number-pad"
          textContentType="oneTimeCode"
          autoComplete="one-time-code"
          autoFocus
          onSubmitEditing={submit}
          returnKeyType="done"
        />
        <PrimaryButton title="Continue" onPress={submit} style={{ marginTop: spacing.sm }} />
        <PrimaryButton title="Cancel" variant="ghost" onPress={() => onDone(null)} style={{ marginTop: spacing.xs }} />
      </View>
    </KeyboardAvoidingView>
  );
}

function StateIcon({ name, tone, bg }: { name: keyof typeof Ionicons.glyphMap; tone: string; bg: string }) {
  return (
    <View style={[styles.stateIcon, { backgroundColor: bg }]}>
      <Ionicons name={name} size={30} color={tone} />
    </View>
  );
}

// ── Review ──────────────────────────────────────────────────────────────────

interface ReviewViewProps {
  preview: TradePreview;
  header?: ReactNode;
  footer?: ReactNode;
  acknowledged: boolean;
  onToggleAck: () => void;
  secondsLeft: number;
  expired: boolean;
  notice: string | null;
  swipeReset: number;
  onSwipe: () => void;
  onRefresh: () => void;
  onClose: () => void;
  onAligned: () => void;
}

function ReviewView({
  preview,
  header,
  footer,
  acknowledged,
  onToggleAck,
  secondsLeft,
  expired,
  notice,
  swipeReset,
  onSwipe,
  onRefresh,
  onClose,
  onAligned,
}: ReviewViewProps) {
  const [showChecks, setShowChecks] = useState(false);
  const blocking = preview.checks.filter((c) => !c.ok && c.blocking);
  const warnings = preview.checks.filter((c) => !c.ok && !c.blocking);
  const passed = preview.checks.filter((c) => c.ok);
  const canConfirm = preview.batch_token !== null;
  const accounts = new Set(preview.orders.map((o) => o.account_label));
  const count = preview.orders.length;
  const lowTime = secondsLeft <= 20;

  if (count === 0) {
    // Nothing to buy or sell. A rebalance in this state is already done on the server.
    const aligned = preview.checks.some((c) => c.code === 'ALREADY_ALIGNED');
    const reason =
      preview.checks.find((c) => c.code === 'ALREADY_ALIGNED' || (!c.ok && c.blocking))?.text ??
      (preview.dropped.length ? preview.dropped.map((d) => `${d.ticker}: ${d.reason}`).join('\n') : null) ??
      'There is nothing to buy or sell right now.';
    return (
      <>
        <ScrollView style={styles.scroll} contentContainerStyle={{ paddingBottom: spacing.sm }} showsVerticalScrollIndicator={false}>
          {header}
          <NothingToTrade aligned={aligned} text={reason} />
        </ScrollView>
        <PrimaryButton title={aligned ? 'Done' : 'Close'} onPress={aligned ? onAligned : onClose} style={styles.wide} />
      </>
    );
  }

  return (
    <>
      <ScrollView style={styles.scroll} contentContainerStyle={{ paddingBottom: spacing.sm }} showsVerticalScrollIndicator={false}>
        {notice && <Callout tone="accent" icon="information-circle" style={styles.block}>{notice}</Callout>}

        {header}

        {/* Totals */}
        {count > 0 && (
          <View style={styles.totals}>
            {Number(preview.total_sell) > 0 && (
              <Total label="Sell about" value={formatCurrency(preview.total_sell)} tone={colors.danger} />
            )}
            {Number(preview.total_buy) > 0 && (
              <Total label="Buy about" value={formatCurrency(preview.total_buy)} tone={colors.success} />
            )}
            <Total label="Orders" value={String(count)} tone={colors.textPrimary} />
          </View>
        )}

        {accounts.size === 1 && (
          <View style={styles.accountRow}>
            <BrokerLogo slug={preview.orders[0]?.brokerage_slug} size={22} />
            <Text style={styles.account} numberOfLines={1}>
              In <Text style={styles.accountStrong}>{[...accounts][0]}</Text>
            </Text>
          </View>
        )}

        {/* Problems first: they decide whether the swipe is possible. */}
        {(blocking.length > 0 || warnings.length > 0) && (
          <View style={styles.checkList}>
            {blocking.map((c, i) => (
              <CheckRow key={`b${i}`} icon="close-circle" tone={colors.danger} text={c.text} />
            ))}
            {warnings.map((c, i) => (
              <CheckRow key={`w${i}`} icon="alert-circle" tone={colors.warning} text={c.text} />
            ))}
          </View>
        )}

        {count > 0 && (
          <>
            <Text style={styles.section}>Orders</Text>
            <View style={styles.orderList}>
              {preview.orders.map((o, i) => (
                <OrderRow
                  key={`${o.ticker}-${o.action}-${i}`}
                  order={o}
                  showAccount={accounts.size > 1}
                  last={i === preview.orders.length - 1}
                />
              ))}
            </View>
          </>
        )}

        {preview.dropped.length > 0 && (
          <>
            <Text style={styles.section}>Left out</Text>
            {preview.dropped.map((d, i) => (
              <View key={`${d.ticker}-${i}`} style={styles.droppedRow}>
                <TickerLogo symbol={d.ticker} size={22} />
                <Text style={[styles.dropped, styles.flexShrink]}>
                  <Text style={styles.droppedTicker}>{d.ticker}</Text> · {d.reason}
                </Text>
              </View>
            ))}
          </>
        )}

        {passed.length > 0 && (
          <Pressable
            onPress={() => setShowChecks((s) => !s)}
            style={styles.checksToggle}
            accessibilityRole="button"
            accessibilityState={{ expanded: showChecks }}
          >
            <Ionicons name="shield-checkmark" size={16} color={colors.success} />
            <Text style={styles.checksToggleText}>
              {passed.length} safety {passed.length === 1 ? 'check' : 'checks'} passed
            </Text>
            <Ionicons name={showChecks ? 'chevron-up' : 'chevron-down'} size={16} color={colors.textMuted} />
          </Pressable>
        )}
        {showChecks && (
          <View style={styles.checkList}>
            {passed.map((c, i) => (
              <CheckRow key={`p${i}`} icon="checkmark-circle" tone={colors.success} text={c.text} />
            ))}
          </View>
        )}

        {canConfirm && (
          <>
            <Text style={styles.disclaimer}>{preview.disclaimer}</Text>
            <Pressable
              onPress={onToggleAck}
              style={[styles.ackRow, acknowledged && styles.ackRowOn]}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: acknowledged }}
            >
              <View style={[styles.box, acknowledged && styles.boxOn]}>
                {acknowledged && <Ionicons name="checkmark" size={14} color={colors.onLight} />}
              </View>
              <Text style={styles.ackText}>{preview.acknowledgement}</Text>
            </Pressable>
          </>
        )}
      </ScrollView>

      {canConfirm && !expired && (
        <>
          <SwipeToConfirm
            label={acknowledged ? 'Slide to confirm' : 'Tick the box to continue'}
            disabled={!acknowledged}
            onComplete={onSwipe}
            resetKey={swipeReset}
          />
          <Text style={[styles.timer, lowTime && { color: colors.warning }]}>
            Prices held for review · {Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, '0')}
          </Text>
        </>
      )}
      {canConfirm && expired && (
        <View style={styles.expiredBox}>
          <Text style={styles.muted}>This review timed out so prices stay current.</Text>
          <PrimaryButton title="Refresh prices" onPress={onRefresh} style={styles.wide} />
        </View>
      )}
      {!canConfirm && count > 0 && <PrimaryButton title="Check again" onPress={onRefresh} style={styles.wide} />}
      {footer}
    </>
  );
}

/** A calm "all set" (or "nothing to do") state; the icon settles in with a small spring. */
function NothingToTrade({ aligned, text }: { aligned: boolean; text: string }) {
  const pop = useRef(new Animated.Value(prefersReducedMotion() ? 1 : 0.6)).current;
  useEffect(() => {
    if (aligned) haptic.success();
    if (prefersReducedMotion()) return;
    Animated.spring(pop, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 14, bounciness: 10 }).start();
  }, []);
  return (
    <View style={styles.center}>
      <Animated.View style={{ transform: [{ scale: pop }] }}>
        <StateIcon
          name={aligned ? 'checkmark-circle' : 'information-circle'}
          tone={aligned ? colors.success : colors.textSecondary}
          bg={aligned ? colors.tealSoft : colors.surfaceRaised}
        />
      </Animated.View>
      <Text style={styles.headline}>{aligned ? 'Already lined up' : 'Nothing to trade'}</Text>
      <Text style={styles.mutedCenter}>{text}</Text>
    </View>
  );
}

function Total({ label, value, tone }: { label: string; value: string; tone: string }) {
  return (
    <View style={styles.total}>
      <Text style={styles.totalLabel}>{label}</Text>
      <Text style={[styles.totalValue, { color: tone }]} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
    </View>
  );
}

function CheckRow({ icon, tone, text }: { icon: keyof typeof Ionicons.glyphMap; tone: string; text: string }) {
  return (
    <View style={styles.checkRow}>
      <Ionicons name={icon} size={16} color={tone} style={{ marginTop: 2 }} />
      <Text style={styles.checkText}>{text}</Text>
    </View>
  );
}

function describeSize(order: { units: string | null; notional: string | null }): string {
  if (order.notional !== null) return `${formatCurrency(order.notional)} worth`;
  if (order.units !== null) {
    const n = Number(order.units);
    const shown = Number.isInteger(n) ? String(n) : n.toFixed(4).replace(/0+$/, '');
    return `${shown} ${n === 1 ? 'share' : 'shares'}`;
  }
  return '';
}

function ActionTag({ action }: { action: 'buy' | 'sell' }) {
  return <Badge label={action.toUpperCase()} tone={action === 'buy' ? 'success' : 'danger'} style={styles.tag} />;
}

function OrderRow({ order, showAccount, last }: { order: PreviewOrder; showAccount: boolean; last: boolean }) {
  return (
    <View style={[styles.orderRow, last && styles.orderRowLast]}>
      <TickerLogo symbol={order.ticker} size={34} />
      <View style={{ flex: 1 }}>
        <View style={styles.doneTickerRow}>
          <Text style={styles.ticker}>{order.ticker}</Text>
          <ActionTag action={order.action} />
        </View>
        <Text style={styles.orderMeta} numberOfLines={1}>
          {describeSize(order)}
          {order.est_price !== null ? ` · ~${formatCurrency(order.est_price)}/sh` : ''}
        </Text>
        {showAccount && (
          <View style={styles.orderAccount}>
            <BrokerLogo slug={order.brokerage_slug} size={14} />
            <Text style={styles.orderMeta} numberOfLines={1}>
              {order.account_label}
            </Text>
          </View>
        )}
      </View>
      <Text style={styles.amount}>~{formatCurrency(order.est_amount)}</Text>
    </View>
  );
}

// ── Receipt ─────────────────────────────────────────────────────────────────

const RECEIPT_STATUS: Record<string, { label: string; tone: string; icon: keyof typeof Ionicons.glyphMap }> = {
  filled: { label: 'Filled', tone: colors.success, icon: 'checkmark-circle' },
  submitted: { label: 'Sent', tone: colors.success, icon: 'paper-plane' },
  submitting: { label: 'Sending', tone: colors.accent, icon: 'time' },
  deferred: { label: 'Waiting', tone: colors.warning, icon: 'hourglass' },
  planned: { label: 'Queued', tone: colors.textMuted, icon: 'time' },
  blocked: { label: 'Not placed', tone: colors.danger, icon: 'close-circle' },
  failed: { label: 'Failed', tone: colors.danger, icon: 'close-circle' },
  cancelled: { label: 'Cancelled', tone: colors.textMuted, icon: 'remove-circle' },
};

const CHECK_LENGTH = 40;

/** A circle that pops in, then a tick that draws itself. */
function SuccessCheck({ ok }: { ok: boolean }) {
  const pop = useRef(new Animated.Value(0)).current;
  const draw = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (ok) haptic.success();
    else haptic.error();
    if (prefersReducedMotion()) {
      pop.setValue(1);
      draw.setValue(1);
      return;
    }
    Animated.sequence([
      Animated.spring(pop, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 12, bounciness: 10 }),
      Animated.timing(draw, { toValue: 1, duration: 320, easing: easing.out, useNativeDriver: false }),
    ]).start();
  }, []);

  const tone = ok ? colors.success : colors.warning;
  return (
    <Animated.View
      style={[
        styles.successCircle,
        { backgroundColor: ok ? colors.tealSoft : colors.warningSoft, opacity: pop, transform: [{ scale: pop }] },
      ]}
    >
      {ok ? (
        <Svg width={36} height={36} viewBox="0 0 36 36">
          <AnimatedPath
            d="M9 18.5 L15.5 25 L27.5 11.5"
            stroke={tone}
            strokeWidth={3.5}
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
            strokeDasharray={`${CHECK_LENGTH}`}
            strokeDashoffset={draw.interpolate({ inputRange: [0, 1], outputRange: [CHECK_LENGTH, 0] })}
          />
        </Svg>
      ) : (
        <Ionicons name="alert" size={32} color={tone} />
      )}
    </Animated.View>
  );
}

// ── Orders filling ──────────────────────────────────────────────────────────
// One order at a time, in the order the server places them (sells first, by seq).
// While /trades/confirm runs, the batch's receipt is polled, so each order resolves
// when the brokerage has really answered for it; once the confirm returns, its receipt
// is the final word. Nothing is shown as sent or filled before the server says so, and
// the next order never comes on stage until the current one has its answer.
// Real accounts move on as soon as the brokerage answers (after a short minimum, so the
// result can be read). Simulated orders fill instantly, so they're paced slower on
// purpose. "Show all" skips the pauses (still in order, still waiting on answers);
// Reduce Motion shows the list only.

/** Statuses that mean the brokerage has answered for that order (during placement). */
const ANSWERED = new Set(['submitted', 'filled', 'deferred', 'blocked', 'failed', 'cancelled']);
const BAD = new Set(['failed', 'blocked']);
const POLL_MS = 1000;

const STATUS_DETAIL: Record<string, string> = {
  filled: 'Filled at your brokerage',
  submitted: 'Accepted by your brokerage',
  deferred: 'Waiting for sale proceeds to settle',
  planned: 'Not sent',
  blocked: 'Not placed',
  failed: 'Failed at your brokerage',
  cancelled: 'Cancelled',
};

/**
 * Minimum time an order spends being placed, then showing its result (ms). Real orders
 * usually take longer than `work` anyway: the stage waits for the brokerage's answer.
 * Simulated ones answer at once, so these pauses are what the user sees: about 1.9 s an
 * order, shortened for long batches so the whole run stays under about 30 s.
 */
function stepTimes(total: number, simulated: boolean) {
  if (!simulated) return { work: 600, hold: 500 };
  const per = Math.max(900, Math.min(1900, 30000 / Math.max(total, 1)));
  return { work: Math.round(per * 0.6), hold: Math.round(per * 0.4) };
}

function humanReason(reason: string | null): string | null {
  if (!reason) return null;
  const text = reason.replace(/_/g, ' ').replace(/:.*/, '');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Polls the batch's receipt while it's being placed; null entries are orders not answered yet. */
function useLiveStatuses(batchId: number | null, active: boolean) {
  const [live, setLive] = useState<{ status: string; reason: string | null }[] | null>(null);
  useEffect(() => {
    if (!batchId || !active) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const r = await fetchTradeReceipt(batchId);
        if (!stopped) setLive(r.orders.map((o) => ({ status: o.status, reason: o.reason })));
      } catch {
        // Progress only; the confirm's own answer decides what's shown in the end.
      }
      if (!stopped) timer = setTimeout(tick, POLL_MS);
    };
    timer = setTimeout(tick, POLL_MS / 2);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [batchId, active]);
  return live;
}

/** A thin bar: `value` 0–1 fills it. Used instead of segments for very long batches. */
function ProgressBar({ value }: { value: number }) {
  const fill = useRef(new Animated.Value(value)).current;
  useEffect(() => {
    const anim = Animated.timing(fill, {
      toValue: value,
      duration: prefersReducedMotion() ? 1 : 260,
      easing: easing.out,
      useNativeDriver: false,
    });
    anim.start();
    return () => anim.stop();
  }, [value]);
  return (
    <View style={styles.progressTrack}>
      <Animated.View
        style={[styles.progressFill, { width: fill.interpolate({ inputRange: [0, 1], outputRange: ['0%', '100%'] }) }]}
      />
    </View>
  );
}

/** One segment per order: grey waiting, pulsing blue on stage, then its result's colour. */
function Segments({ tones, current }: { tones: (string | null)[]; current: number }) {
  const pulse = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (prefersReducedMotion()) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 0.35, duration: 420, useNativeDriver: NATIVE_DRIVER }),
        Animated.timing(pulse, { toValue: 1, duration: 420, useNativeDriver: NATIVE_DRIVER }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, []);
  if (tones.length > 40) {
    return <ProgressBar value={tones.filter(Boolean).length / tones.length} />;
  }
  return (
    <View style={styles.segments}>
      {tones.map((tone, i) =>
        i === current && !tone ? (
          <Animated.View key={i} style={[styles.segment, { backgroundColor: colors.accent, opacity: pulse }]} />
        ) : (
          <View key={i} style={[styles.segment, tone ? { backgroundColor: tone } : null]} />
        ),
      )}
    </View>
  );
}

const RING = 104;
const RING_STROKE = 3;
const RING_R = (RING - RING_STROKE) / 2;
const RING_LEN = 2 * Math.PI * RING_R;

/** The order on stage: big logo in a spinning ring that closes into its result. */
function StageCard({
  order,
  index,
  total,
  status,
  reason,
}: {
  order: PreviewOrder;
  index: number;
  total: number;
  status: string | null;
  reason: string | null;
}) {
  const reduced = prefersReducedMotion();
  const enter = useRef(new Animated.Value(reduced ? 1 : 0)).current;
  const spin = useRef(new Animated.Value(0)).current;
  const close = useRef(new Animated.Value(0)).current;
  const badge = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (reduced) return;
    Animated.spring(enter, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 16, bounciness: 6 }).start();
    const loop = Animated.loop(
      Animated.timing(spin, { toValue: 1, duration: 900, easing: Easing.linear, useNativeDriver: NATIVE_DRIVER }),
    );
    loop.start();
    return () => loop.stop();
  }, []);

  useEffect(() => {
    if (status === null) return;
    if (BAD.has(status)) haptic.error();
    else haptic.tap();
    if (reduced) {
      close.setValue(1);
      badge.setValue(1);
      return;
    }
    Animated.parallel([
      Animated.timing(close, { toValue: 1, duration: 260, easing: easing.out, useNativeDriver: false }),
      Animated.sequence([
        Animated.delay(120),
        Animated.spring(badge, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 16, bounciness: 12 }),
      ]),
    ]).start();
  }, [status]);

  const s = status ? RECEIPT_STATUS[status] ?? RECEIPT_STATUS.planned : null;
  const tone = s?.tone ?? colors.accent;
  const isBuy = order.action === 'buy';
  const detail = status
    ? humanReason(reason) ?? STATUS_DETAIL[status] ?? s?.label
    : order.simulated
      ? `Placing with ${order.account_label}…`
      : `Waiting for ${order.account_label} to answer…`;

  return (
    <Animated.View
      style={[
        styles.stage,
        {
          opacity: enter,
          transform: [
            { translateX: enter.interpolate({ inputRange: [0, 1], outputRange: [48, 0] }) },
            { scale: enter.interpolate({ inputRange: [0, 1], outputRange: [0.94, 1] }) },
          ],
        },
      ]}
      accessible
      accessibilityLiveRegion="polite"
      accessibilityLabel={`Order ${index + 1} of ${total}: ${order.action} ${order.ticker}, ${describeSize(order)}. ${
        s ? s.label : 'Placing'
      }`}
    >
      <View style={styles.ringWrap}>
        {status === null ? (
          <Animated.View
            style={[
              StyleSheet.absoluteFill,
              { transform: [{ rotate: spin.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '360deg'] }) }] },
            ]}
          >
            <Svg width={RING} height={RING}>
              <Path
                d={`M ${RING / 2} ${RING_STROKE / 2} A ${RING_R} ${RING_R} 0 0 1 ${RING - RING_STROKE / 2} ${RING / 2}`}
                stroke={colors.accent}
                strokeWidth={RING_STROKE}
                strokeLinecap="round"
                fill="none"
              />
            </Svg>
          </Animated.View>
        ) : (
          <Svg width={RING} height={RING} style={StyleSheet.absoluteFill}>
            <AnimatedCircle
              cx={RING / 2}
              cy={RING / 2}
              r={RING_R}
              stroke={tone}
              strokeWidth={RING_STROKE}
              fill="none"
              strokeDasharray={`${RING_LEN}`}
              strokeDashoffset={close.interpolate({ inputRange: [0, 1], outputRange: [RING_LEN * 0.75, 0] })}
              transform={`rotate(-90 ${RING / 2} ${RING / 2})`}
            />
          </Svg>
        )}
        <TickerLogo symbol={order.ticker} size={72} />
        {s && (
          <Animated.View
            style={[
              styles.stageBadge,
              { backgroundColor: tone, opacity: badge, transform: [{ scale: badge }] },
            ]}
          >
            <Ionicons name={BAD.has(status as string) ? 'close' : status === 'deferred' ? 'hourglass' : 'checkmark'} size={16} color={colors.background} />
          </Animated.View>
        )}
      </View>
      <View style={styles.stageText}>
        <View style={styles.stageTickerRow}>
          <Text style={styles.stageTicker}>{order.ticker}</Text>
          <ActionTag action={order.action} />
        </View>
        <Text style={[styles.stageSize, typography.number]}>
          {isBuy ? 'Buying' : 'Selling'} {describeSize(order)} · ~{formatCurrency(order.est_amount)}
        </Text>
        <Text style={[styles.stageStatus, { color: s ? tone : colors.textSecondary }]} numberOfLines={2}>
          {s ? `${s.label} · ${detail}` : detail}
        </Text>
      </View>
    </Animated.View>
  );
}

/** A finished order in the list under the stage. */
function DoneRow({ order, status, reason, last }: { order: PreviewOrder; status: string; reason: string | null; last: boolean }) {
  const s = RECEIPT_STATUS[status] ?? RECEIPT_STATUS.planned;
  return (
    <Reveal offset={-10}>
      <View
        style={[styles.orderRow, last && styles.orderRowLast]}
        accessible
        accessibilityLabel={`${order.action} ${order.ticker}, ${s.label}`}
      >
        <TickerLogo symbol={order.ticker} size={34} />
        <View style={{ flex: 1 }}>
          <View style={styles.doneTickerRow}>
            <Text style={styles.ticker}>{order.ticker}</Text>
            <ActionTag action={order.action} />
          </View>
          <Text style={styles.orderMeta} numberOfLines={1}>
            {humanReason(reason) ?? describeSize(order)}
          </Text>
        </View>
        <View style={styles.statusPill}>
          <Ionicons name={s.icon} size={14} color={s.tone} />
          <Text style={[styles.statusText, { color: s.tone }]}>{s.label}</Text>
        </View>
      </View>
    </Reveal>
  );
}

function FillingView({
  orders,
  batchId,
  receipt,
  onFinished,
  onDone,
}: {
  orders: PreviewOrder[];
  batchId: number | null;
  receipt: TradeReceipt | null;
  onFinished: () => void;
  onDone: () => void;
}) {
  const total = orders.length;
  const reduced = prefersReducedMotion();
  const live = useLiveStatuses(batchId, receipt === null);
  const [cursor, setCursor] = useState(0);
  const [resolved, setResolved] = useState(false);
  const [fast, setFast] = useState(reduced);
  const stageStart = useRef(Date.now());

  // The latest known answer for each order: the final receipt, else what polling saw.
  const statusOf = (i: number): string | null => {
    if (receipt) return receipt.orders[i]?.status ?? 'planned';
    const l = live?.[i];
    return l && ANSWERED.has(l.status) ? l.status : null;
  };
  const reasonOf = (i: number): string | null =>
    receipt ? receipt.orders[i]?.reason ?? null : live?.[i]?.reason ?? null;

  const current = cursor < total ? statusOf(cursor) : null;
  const { work, hold } = stepTimes(total, !!orders[Math.min(cursor, total - 1)]?.simulated);

  // Working → resolved once the server has answered and the order has been on stage long enough.
  useEffect(() => {
    if (cursor >= total || resolved || current === null) return;
    const wait = fast ? 0 : Math.max(0, work - (Date.now() - stageStart.current));
    const id = setTimeout(() => setResolved(true), wait);
    return () => clearTimeout(id);
  }, [cursor, resolved, current, fast]);

  // Resolved → next order after a short hold.
  useEffect(() => {
    if (!resolved) return;
    const id = setTimeout(() => {
      stageStart.current = Date.now();
      setResolved(false);
      setCursor((c) => c + 1);
    }, fast ? 0 : hold);
    return () => clearTimeout(id);
  }, [resolved, fast]);

  const finished = cursor >= total && receipt !== null;
  useEffect(() => {
    if (finished) onFinished();
  }, [finished]);
  const ok = finished && !receipt!.orders.some((o) => BAD.has(o.status));
  const tones = orders.map((_, i) => {
    if (i > cursor || (i === cursor && !resolved)) return null;
    const st = statusOf(i);
    return st ? (RECEIPT_STATUS[st] ?? RECEIPT_STATUS.planned).tone : null;
  });

  // Finished orders: newest first while running, in placement order at the end.
  const doneIdx = orders.map((_, i) => i).filter((i) => i < cursor);
  const listed = finished ? doneIdx : [...doneIdx].reverse();

  return (
    <>
      <View style={styles.fillHead} accessibilityLiveRegion="polite">
        {finished ? (
          <>
            <SuccessCheck ok={ok} />
            <Text style={styles.receiptMessage}>{receipt!.message}</Text>
          </>
        ) : (
          <>
            <Text style={styles.overline}>
              {cursor < total ? `Order ${cursor + 1} of ${total}` : 'Finishing up'}
            </Text>
            <Text style={styles.muted}>Keep the app open while your orders are placed.</Text>
          </>
        )}
      </View>
      {total > 0 && <Segments tones={tones} current={resolved ? -1 : cursor} />}

      {!finished && !fast && cursor < total && (
        <StageCard
          key={cursor}
          order={orders[cursor]}
          index={cursor}
          total={total}
          status={resolved ? current : null}
          reason={resolved ? reasonOf(cursor) : null}
        />
      )}
      {!finished && cursor >= total && (
        <View style={styles.finishing}>
          <ActivityIndicator color={colors.textMuted} />
          <Text style={styles.muted}>Checking the final results…</Text>
        </View>
      )}

      <ScrollView style={styles.scroll} showsVerticalScrollIndicator={false}>
        {listed.length > 0 && (
          <View style={styles.orderList}>
            {listed.map((i, k) => (
              <DoneRow
                key={i}
                order={orders[i]}
                status={statusOf(i) ?? 'planned'}
                reason={reasonOf(i)}
                last={k === listed.length - 1}
              />
            ))}
          </View>
        )}
        {fast && !finished && cursor < total && (
          <View style={styles.finishing}>
            <ActivityIndicator color={colors.textMuted} />
            <Text style={styles.muted}>
              Waiting on {total - cursor} {total - cursor === 1 ? 'order' : 'orders'}…
            </Text>
          </View>
        )}
        {finished && (
          <Text style={styles.receiptNote}>
            Market orders fill at the brokerage's price, which may differ from these estimates. Final details appear in
            the Activity tab.
          </Text>
        )}
      </ScrollView>
      {finished ? (
        <PrimaryButton title="Done" onPress={onDone} style={styles.wide} />
      ) : (
        !fast &&
        total > 1 && (
          <PrimaryButton title="Show all" variant="ghost" onPress={() => setFast(true)} style={styles.wide} />
        )
      )}
    </>
  );
}

const styles = StyleSheet.create({
  codeOverlay: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: colors.overlay,
    justifyContent: 'center',
    padding: spacing.md,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
  },
  codeCard: {
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  codeTitle: { ...typography.headline, color: colors.textPrimary },
  root: { flex: 1, justifyContent: 'flex-end' },
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: colors.overlay },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg + 6,
    borderTopRightRadius: radius.lg + 6,
    borderWidth: 1,
    borderBottomWidth: 0,
    borderColor: colors.borderStrong,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm + 2,
    maxHeight: '92%',
  },
  handle: {
    width: 40,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.borderStrong,
    alignSelf: 'center',
    marginBottom: spacing.md,
  },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  title: { ...typography.headline, fontSize: 21, letterSpacing: -0.4, color: colors.textPrimary, flex: 1 },
  closeBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headline: { ...typography.headline, color: colors.textPrimary, textAlign: 'center' },
  center: { alignItems: 'center', gap: spacing.sm + 2, paddingVertical: spacing.lg },
  stateIcon: { width: 60, height: 60, borderRadius: 30, alignItems: 'center', justifyContent: 'center' },
  muted: { ...typography.caption, color: colors.textMuted, textAlign: 'center' },
  mutedCenter: { ...typography.caption, color: colors.textMuted, textAlign: 'center', lineHeight: 19 },
  errorText: { ...typography.body, color: colors.textPrimary, textAlign: 'center', lineHeight: 22 },
  wide: { alignSelf: 'stretch', marginTop: spacing.sm },
  scroll: { flexGrow: 0, marginBottom: spacing.md },
  block: { marginBottom: spacing.md },

  totals: {
    flexDirection: 'row',
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.md,
    gap: spacing.sm,
  },
  total: { flex: 1 },
  totalLabel: { ...typography.caption, color: colors.textMuted },
  totalValue: { ...typography.headline, ...typography.number, fontSize: 19, marginTop: 2 },

  section: { ...typography.overline, color: colors.textMuted, marginTop: spacing.md, marginBottom: spacing.sm },
  orderList: {
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
  },
  orderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    paddingVertical: spacing.sm + 4,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.borderStrong,
  },
  orderRowLast: { borderBottomWidth: 0 },
  tag: { minWidth: 48, alignItems: 'center' },
  ticker: { ...typography.callout, fontWeight: '700', color: colors.textPrimary, letterSpacing: 0.3 },
  orderMeta: { ...typography.caption, color: colors.textMuted, marginTop: 1 },
  amount: { ...typography.callout, ...typography.number, fontWeight: '600', color: colors.textPrimary },
  accountRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.md },
  orderAccount: { flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 3 },
  account: { ...typography.caption, color: colors.textMuted, flexShrink: 1 },
  accountStrong: { color: colors.textPrimary, fontWeight: '600' },

  dropped: { ...typography.caption, color: colors.textMuted, paddingVertical: 2 },
  droppedTicker: { fontWeight: '600', color: colors.textPrimary },

  checkList: { gap: 2, marginBottom: spacing.xs },
  checkRow: { flexDirection: 'row', gap: spacing.sm, paddingVertical: 4 },
  checkText: { ...typography.caption, color: colors.textSecondary, flex: 1, lineHeight: 19 },
  checksToggle: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.md, paddingVertical: 6 },
  checksToggleText: { ...typography.caption, color: colors.textSecondary, flex: 1, fontWeight: '600' },

  disclaimer: {
    ...typography.caption,
    color: colors.textSecondary,
    lineHeight: 19,
    marginTop: spacing.lg,
  },
  ackRow: {
    flexDirection: 'row',
    gap: spacing.sm + 4,
    marginTop: spacing.md,
    alignItems: 'flex-start',
    padding: spacing.md,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surfaceRaised,
  },
  ackRowOn: { borderColor: colors.borderStrong },
  box: {
    width: 22,
    height: 22,
    borderRadius: 7,
    borderWidth: 1.5,
    borderColor: colors.textMuted,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  boxOn: { backgroundColor: colors.textPrimary, borderColor: colors.textPrimary },
  ackText: { ...typography.caption, color: colors.textPrimary, flex: 1, lineHeight: 19 },

  timer: { ...typography.caption, ...typography.number, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
  expiredBox: { alignItems: 'center', gap: spacing.xs },

  fillHead: { alignItems: 'center', justifyContent: 'center', gap: spacing.xs, marginBottom: spacing.md },
  overline: { ...typography.overline, color: colors.accent },
  segments: { flexDirection: 'row', gap: 3, marginBottom: spacing.md },
  segment: { flex: 1, height: 5, borderRadius: 3, backgroundColor: colors.borderStrong },
  stage: {
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.lg,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.md,
    borderRadius: radius.lg,
    backgroundColor: colors.surfaceRaised,
    borderWidth: 1,
    borderColor: colors.border,
  },
  ringWrap: { width: RING, height: RING, alignItems: 'center', justifyContent: 'center' },
  stageBadge: {
    position: 'absolute',
    right: 6,
    bottom: 6,
    width: 28,
    height: 28,
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 3,
    borderColor: colors.surfaceRaised,
  },
  stageText: { alignItems: 'center', gap: 4 },
  stageTickerRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  stageTicker: { ...typography.title, color: colors.textPrimary },
  stageSize: { ...typography.callout, color: colors.textSecondary },
  stageStatus: { ...typography.callout, fontWeight: '600', textAlign: 'center', marginTop: 2 },
  finishing: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm, paddingVertical: spacing.md },
  doneTickerRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  droppedRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingVertical: 2 },
  flexShrink: { flexShrink: 1 },
  progressTrack: {
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.surfacePressed,
    overflow: 'hidden',
    marginBottom: spacing.md,
  },
  progressFill: { height: 4, borderRadius: 2, backgroundColor: colors.success },
  sendingDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.accent },
  successCircle: { width: 72, height: 72, borderRadius: 36, alignItems: 'center', justifyContent: 'center' },
  receiptMessage: { ...typography.body, color: colors.textPrimary, textAlign: 'center', lineHeight: 22 },
  statusPill: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  statusText: { ...typography.caption, fontWeight: '600' },
  receiptNote: { ...typography.caption, color: colors.textMuted, marginTop: spacing.md, lineHeight: 19 },
});
