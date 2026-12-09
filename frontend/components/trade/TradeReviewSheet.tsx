import React, { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Animated,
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
import Svg, { Path } from 'react-native-svg';
import { AnimatedPath } from '@/components/ui/AnimatedPath';
import { Ionicons } from '@expo/vector-icons';
import { previewTrades, confirmTrades } from '@/services/trade';
import { confirmDeviceOwner } from '@/services/biometrics';
import { DeviceKeyError, readDeviceKey } from '@/services/deviceKey';
import { ApiError } from '@/services/api/errors';
import { PreviewRequest, TradePreview, TradeReceipt, PreviewOrder, ReceiptOrder } from '@/models/TradeBatch';
import { SwipeToConfirm } from '@/components/ui/SwipeToConfirm';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { PressableScale } from '@/components/ui/PressableScale';
import { Badge, Callout } from '@/components/ui/Card';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { duration, easing, haptic, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
import { formatCurrency } from '@/helpers/formatters';

type Phase =
  | { name: 'loading' }
  | { name: 'error'; message: string; canRetry: boolean }
  | { name: 'review'; preview: TradePreview; expiresAt: number }
  | { name: 'placing' }
  | { name: 'receipt'; receipt: TradeReceipt }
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
 * ticks the acknowledgement, passes Face ID / passcode, swipes, and confirms
 * their password (step-up, handled by the API client).
 */
const CODE = /^[0-9]{6,8}$/;

/** Text prompt for a brokerage's one-time sign-in code (Alert.prompt is iOS only). */
function askForCode(): Promise<string | null> {
  if (Platform.OS !== 'ios') {
    const value = typeof window !== 'undefined' && typeof window.prompt === 'function'
      ? window.prompt('Enter the sign-in code from your authenticator app or text message.')
      : null;
    return Promise.resolve(value && CODE.test(value.trim()) ? value.trim() : null);
  }
  return new Promise((resolve) => {
    Alert.prompt(
      'Sign-in code',
      'Enter the code from your authenticator app or text message.',
      [
        { text: 'Cancel', style: 'cancel', onPress: () => resolve(null) },
        { text: 'Continue', onPress: (value?: string) => resolve(value && CODE.test(value.trim()) ? value.trim() : null) },
      ],
      'plain-text',
      '',
      'number-pad',
    );
  });
}

export function TradeReviewSheet({ request, title, header, footer, onClose, onComplete }: TradeReviewSheetProps) {
  const [phase, setPhase] = useState<Phase>({ name: 'loading' });
  const [acknowledged, setAcknowledged] = useState(false);
  const [swipeReset, setSwipeReset] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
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
        setPhase({ name: 'error', message: 'Link this account from this phone first (Settings › Brokerages).', canRetry: false });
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

    setPhase({ name: 'placing' });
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
      setPhase({ name: 'receipt', receipt });
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') {
        // Refused before anything was claimed: the same review is still good if time remains.
        setPhase(phase);
        setNotice('Cancelled. Nothing was sent.');
        setSwipeReset((n) => n + 1);
        return;
      }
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
              {phase.name === 'receipt' ? 'Orders sent' : title}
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

          {phase.name === 'placing' && (
            <View style={styles.center}>
              <ActivityIndicator size="large" color={colors.textPrimary} />
              <Text style={styles.headline}>Sending your orders…</Text>
              <Text style={styles.muted}>Keep the app open. This can take a few seconds.</Text>
            </View>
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

          {phase.name === 'receipt' && (
            <ReceiptView receipt={phase.receipt} onDone={() => { const r = phase.receipt; dismiss(() => onComplete(r)); }} />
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
        </Animated.View>
      </View>
    </Modal>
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
            {accounts.size === 1 && <Text style={styles.account}>From {[...accounts][0]}</Text>}
          </>
        )}

        {preview.dropped.length > 0 && (
          <>
            <Text style={styles.section}>Left out</Text>
            {preview.dropped.map((d, i) => (
              <Text key={`${d.ticker}-${i}`} style={styles.dropped}>
                <Text style={styles.droppedTicker}>{d.ticker}</Text> · {d.reason}
              </Text>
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
            label={acknowledged ? `Slide to send ${count} ${count === 1 ? 'order' : 'orders'}` : 'Tick the box to continue'}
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
      <ActionTag action={order.action} />
      <View style={{ flex: 1 }}>
        <Text style={styles.ticker}>{order.ticker}</Text>
        <Text style={styles.orderMeta} numberOfLines={1}>
          {describeSize(order)}
          {order.est_price !== null ? ` · ~${formatCurrency(order.est_price)}/sh` : ''}
          {showAccount ? ` · ${order.account_label}` : ''}
        </Text>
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

function ReceiptView({ receipt, onDone }: { receipt: TradeReceipt; onDone: () => void }) {
  const ok = !receipt.orders.some((o) => o.status === 'failed' || o.status === 'blocked');
  return (
    <>
      <View style={styles.receiptHead}>
        <SuccessCheck ok={ok} />
        <Text style={styles.receiptMessage}>{receipt.message}</Text>
      </View>
      <ScrollView style={styles.scroll} showsVerticalScrollIndicator={false}>
        <View style={styles.orderList}>
          {receipt.orders.map((o: ReceiptOrder, i) => {
            const s = RECEIPT_STATUS[o.status] ?? RECEIPT_STATUS.planned;
            return (
              <View key={`${o.ticker}-${i}`} style={[styles.orderRow, i === receipt.orders.length - 1 && styles.orderRowLast]}>
                <ActionTag action={o.action} />
                <View style={{ flex: 1 }}>
                  <Text style={styles.ticker}>{o.ticker}</Text>
                  <Text style={styles.orderMeta}>{o.reason ?? describeSize(o)}</Text>
                </View>
                <View style={styles.statusPill}>
                  <Ionicons name={s.icon} size={14} color={s.tone} />
                  <Text style={[styles.statusText, { color: s.tone }]}>{s.label}</Text>
                </View>
              </View>
            );
          })}
        </View>
        <Text style={styles.receiptNote}>
          Market orders fill at the brokerage's price, which may differ from these estimates. Final details appear
          in the Activity tab.
        </Text>
      </ScrollView>
      <PrimaryButton title="Done" onPress={onDone} style={styles.wide} />
    </>
  );
}

const styles = StyleSheet.create({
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
  account: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm },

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

  receiptHead: { alignItems: 'center', gap: spacing.md, marginBottom: spacing.lg },
  successCircle: { width: 72, height: 72, borderRadius: 36, alignItems: 'center', justifyContent: 'center' },
  receiptMessage: { ...typography.body, color: colors.textPrimary, textAlign: 'center', lineHeight: 22 },
  statusPill: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  statusText: { ...typography.caption, fontWeight: '600' },
  receiptNote: { ...typography.caption, color: colors.textMuted, marginTop: spacing.md, lineHeight: 19 },
});
