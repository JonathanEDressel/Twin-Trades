import React, { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { previewTrades, confirmTrades } from '@/services/trade';
import { confirmDeviceOwner } from '@/services/biometrics';
import { DeviceKeyError, readDeviceKey } from '@/services/deviceKey';
import { ApiError } from '@/services/api/errors';
import { PreviewRequest, TradePreview, TradeReceipt, PreviewOrder, ReceiptOrder } from '@/models/TradeBatch';
import { SwipeToConfirm } from '@/components/ui/SwipeToConfirm';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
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
/** iOS text prompt for a brokerage's one-time sign-in code. */
function askForCode(): Promise<string | null> {
  return new Promise((resolve) => {
    Alert.prompt(
      'Sign-in code',
      'Enter the code from your authenticator app or text message.',
      [
        { text: 'Cancel', style: 'cancel', onPress: () => resolve(null) },
        { text: 'Continue', onPress: (value?: string) => resolve(value && /^[0-9]{6,8}$/.test(value.trim()) ? value.trim() : null) },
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
      if (e instanceof ApiError && (e.serverCode === 'BATCH_EXPIRED' || e.statusCode === 409)) {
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
      onComplete(phase.receipt);
      return;
    }
    onClose();
  }

  return (
    <Modal visible transparent animationType="slide" onRequestClose={close}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={busy ? undefined : close} accessibilityLabel="Close" />
        <View style={styles.sheet}>
          <View style={styles.handle} />
          <View style={styles.titleRow}>
            <Text style={styles.title} numberOfLines={2}>
              {phase.name === 'receipt' ? 'Orders sent' : title}
            </Text>
            {phase.name !== 'placing' && (
              <TouchableOpacity onPress={close} hitSlop={12} accessibilityLabel="Close">
                <Ionicons name="close" size={24} color={colors.textMuted} />
              </TouchableOpacity>
            )}
          </View>

          {phase.name === 'loading' && (
            <View style={styles.center}>
              <ActivityIndicator color={colors.accent} />
              <Text style={styles.muted}>Checking prices and your account…</Text>
            </View>
          )}

          {phase.name === 'error' && (
            <View style={styles.center}>
              <Ionicons name="alert-circle-outline" size={36} color={colors.danger} />
              <Text style={styles.errorText}>{phase.message}</Text>
              {phase.canRetry && <PrimaryButton title="Try again" onPress={() => loadPreview()} style={styles.wide} />}
              {footer}
            </View>
          )}

          {phase.name === 'placing' && (
            <View style={styles.center}>
              <ActivityIndicator size="large" color={colors.success} />
              <Text style={styles.headline}>Sending your orders…</Text>
              <Text style={styles.muted}>Keep the app open. This can take a few seconds.</Text>
            </View>
          )}

          {phase.name === 'unknown' && (
            <View style={styles.center}>
              <Ionicons name="help-circle-outline" size={36} color={colors.warning} />
              <Text style={styles.headline}>We couldn't confirm what happened</Text>
              <Text style={styles.mutedCenter}>
                The connection dropped after you swiped, so some orders may have been sent. Check the Trades tab
                before trying again.
              </Text>
              <PrimaryButton title="Close" onPress={onClose} style={styles.wide} />
            </View>
          )}

          {phase.name === 'receipt' && <ReceiptView receipt={phase.receipt} onDone={() => onComplete(phase.receipt)} />}

          {phase.name === 'review' && (
            <ReviewView
              preview={phase.preview}
              header={header}
              footer={footer}
              acknowledged={acknowledged}
              onToggleAck={() => setAcknowledged((a) => !a)}
              secondsLeft={secondsLeft}
              expired={expired}
              notice={notice}
              swipeReset={swipeReset}
              onSwipe={handleSwipe}
              onRefresh={() => loadPreview()}
            />
          )}
        </View>
      </View>
    </Modal>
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
}: ReviewViewProps) {
  const [showChecks, setShowChecks] = useState(false);
  const blocking = preview.checks.filter((c) => !c.ok && c.blocking);
  const warnings = preview.checks.filter((c) => !c.ok && !c.blocking);
  const passed = preview.checks.filter((c) => c.ok);
  const canConfirm = preview.batch_token !== null;
  const accounts = new Set(preview.orders.map((o) => o.account_label));
  const count = preview.orders.length;

  return (
    <>
      <ScrollView style={styles.scroll} contentContainerStyle={{ paddingBottom: spacing.sm }} showsVerticalScrollIndicator={false}>
        {notice && (
          <View style={styles.notice}>
            <Ionicons name="information-circle" size={16} color={colors.accent} />
            <Text style={styles.noticeText}>{notice}</Text>
          </View>
        )}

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
        {blocking.map((c, i) => (
          <CheckRow key={`b${i}`} icon="close-circle" tone={colors.danger} text={c.text} />
        ))}
        {warnings.map((c, i) => (
          <CheckRow key={`w${i}`} icon="alert-circle" tone={colors.warning} text={c.text} />
        ))}

        {count > 0 && (
          <>
            <Text style={styles.section}>Orders</Text>
            {preview.orders.map((o, i) => (
              <OrderRow key={`${o.ticker}-${o.action}-${i}`} order={o} showAccount={accounts.size > 1} />
            ))}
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
          <TouchableOpacity onPress={() => setShowChecks((s) => !s)} style={styles.checksToggle} accessibilityRole="button">
            <Ionicons name="shield-checkmark-outline" size={16} color={colors.success} />
            <Text style={styles.checksToggleText}>
              {passed.length} safety {passed.length === 1 ? 'check' : 'checks'} passed
            </Text>
            <Ionicons name={showChecks ? 'chevron-up' : 'chevron-down'} size={16} color={colors.textMuted} />
          </TouchableOpacity>
        )}
        {showChecks && passed.map((c, i) => <CheckRow key={`p${i}`} icon="checkmark-circle" tone={colors.success} text={c.text} />)}

        {canConfirm && (
          <>
            <Text style={styles.disclaimer}>{preview.disclaimer}</Text>
            <Pressable
              onPress={onToggleAck}
              style={styles.ackRow}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: acknowledged }}
            >
              <View style={[styles.box, acknowledged && styles.boxOn]}>
                {acknowledged && <Ionicons name="checkmark" size={14} color="#fff" />}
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
          <Text style={styles.timer}>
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
      {!canConfirm && count > 0 && (
        <PrimaryButton title="Check again" onPress={onRefresh} style={styles.wide} />
      )}
      {footer}
    </>
  );
}

function Total({ label, value, tone }: { label: string; value: string; tone: string }) {
  return (
    <View style={styles.total}>
      <Text style={styles.totalLabel}>{label}</Text>
      <Text style={[styles.totalValue, { color: tone }]}>{value}</Text>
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
  const tone = action === 'buy' ? colors.success : colors.danger;
  return (
    <View style={[styles.tag, { backgroundColor: tone + '1F' }]}>
      <Text style={[styles.tagText, { color: tone }]}>{action.toUpperCase()}</Text>
    </View>
  );
}

function OrderRow({ order, showAccount }: { order: PreviewOrder; showAccount: boolean }) {
  return (
    <View style={styles.orderRow}>
      <ActionTag action={order.action} />
      <View style={{ flex: 1 }}>
        <Text style={styles.ticker}>{order.ticker}</Text>
        <Text style={styles.orderMeta}>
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

function ReceiptView({ receipt, onDone }: { receipt: TradeReceipt; onDone: () => void }) {
  return (
    <>
      <Text style={styles.receiptMessage}>{receipt.message}</Text>
      <ScrollView style={styles.scroll} showsVerticalScrollIndicator={false}>
        {receipt.orders.map((o: ReceiptOrder, i) => {
          const s = RECEIPT_STATUS[o.status] ?? RECEIPT_STATUS.planned;
          return (
            <View key={`${o.ticker}-${i}`} style={styles.orderRow}>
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
        <Text style={styles.receiptNote}>
          Market orders fill at the brokerage's price, which may differ from these estimates. Final details appear
          in the Trades tab.
        </Text>
      </ScrollView>
      <PrimaryButton title="Done" onPress={onDone} style={styles.wide} />
    </>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(10,12,30,0.5)', justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: colors.card,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    padding: spacing.lg,
    paddingBottom: spacing.xl,
    maxHeight: '92%',
  },
  handle: {
    width: 36,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.border,
    alignSelf: 'center',
    marginBottom: spacing.md,
  },
  titleRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm, marginBottom: spacing.md },
  title: { ...typography.headline, fontSize: 20, color: colors.textPrimary, flex: 1 },
  headline: { ...typography.headline, color: colors.textPrimary, textAlign: 'center' },
  center: { alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.lg },
  muted: { ...typography.caption, color: colors.textMuted },
  mutedCenter: { ...typography.caption, color: colors.textMuted, textAlign: 'center', lineHeight: 19 },
  errorText: { ...typography.body, color: colors.textPrimary, textAlign: 'center' },
  wide: { alignSelf: 'stretch', marginTop: spacing.sm },
  scroll: { flexGrow: 0, marginBottom: spacing.md },

  notice: {
    flexDirection: 'row',
    gap: spacing.xs,
    backgroundColor: colors.accent + '14',
    borderRadius: radius.sm,
    padding: spacing.sm,
    marginBottom: spacing.md,
  },
  noticeText: { ...typography.caption, color: colors.textPrimary, flex: 1 },

  totals: {
    flexDirection: 'row',
    backgroundColor: colors.background,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  total: { flex: 1 },
  totalLabel: { ...typography.caption, color: colors.textMuted },
  totalValue: { ...typography.headline, marginTop: 2 },

  section: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginTop: spacing.md,
    marginBottom: spacing.xs,
  },
  orderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.sm + 2,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  tag: { paddingHorizontal: 6, paddingVertical: 3, borderRadius: 4, minWidth: 40, alignItems: 'center' },
  tagText: { fontSize: 10, fontWeight: '700', letterSpacing: 0.5 },
  ticker: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  orderMeta: { ...typography.caption, color: colors.textMuted, marginTop: 1 },
  amount: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  account: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs },

  dropped: { ...typography.caption, color: colors.textMuted, paddingVertical: 2 },
  droppedTicker: { fontWeight: '600', color: colors.textPrimary },

  checkRow: { flexDirection: 'row', gap: spacing.xs, paddingVertical: 4 },
  checkText: { ...typography.caption, color: colors.textPrimary, flex: 1, lineHeight: 19 },
  checksToggle: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.md, paddingVertical: 4 },
  checksToggleText: { ...typography.caption, color: colors.textPrimary, flex: 1 },

  disclaimer: {
    ...typography.caption,
    color: colors.textPrimary,
    lineHeight: 19,
    marginTop: spacing.lg,
  },
  ackRow: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.md, alignItems: 'flex-start' },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: colors.textMuted,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  boxOn: { backgroundColor: colors.success, borderColor: colors.success },
  ackText: { ...typography.caption, color: colors.textPrimary, flex: 1, lineHeight: 19 },

  timer: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
  expiredBox: { alignItems: 'center', gap: spacing.xs },

  receiptMessage: { ...typography.body, color: colors.textPrimary, marginBottom: spacing.md },
  statusPill: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  statusText: { ...typography.caption, fontWeight: '600' },
  receiptNote: { ...typography.caption, color: colors.textMuted, marginTop: spacing.md, lineHeight: 19 },
});
