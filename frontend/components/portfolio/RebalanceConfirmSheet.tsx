import React, { useRef, useState } from 'react';
import {
  Animated,
  Modal,
  PanResponder,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatRelativeDate } from '@/helpers/formatters';

// â”€â”€ Diff helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

type DiffType = 'added' | 'removed' | 'changed' | 'unchanged';

interface HoldingDiff {
  ticker: string;
  newPct?: number;
  oldPct?: number;
  type: DiffType;
  trade: 'BUY' | 'SELL' | null;
}

// â”€â”€ Swipe-to-confirm slider â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

const THUMB_SIZE = 52;
const PADDING = 4;
const SWIPE_THRESHOLD = 0.82;

interface SwipeToConfirmProps {
  onComplete: () => void;
  disabled: boolean;
}

function SwipeToConfirm({ onComplete, disabled }: SwipeToConfirmProps) {
  // useNativeDriver: false because we interpolate this value for opacity on a
  // sibling component â€” mixing native + JS drivers on the same Animated.Value
  // silently breaks the gesture.
  const translateX = useRef(new Animated.Value(0)).current;
  const trackWidthRef = useRef(0);

  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  const panResponder = useRef(
    PanResponder.create({
      // Claim the gesture immediately on touch-down, not just on move.
      onStartShouldSetPanResponder: () => !disabledRef.current,
      onMoveShouldSetPanResponder: () => !disabledRef.current,
      onPanResponderGrant: () => {
        // Nothing to do â€” translateX is always 0 at the start of each gesture.
      },
      onPanResponderMove: (_, gs) => {
        const max = trackWidthRef.current - THUMB_SIZE - PADDING * 2;
        if (max <= 0) return;
        translateX.setValue(Math.max(0, Math.min(gs.dx, max)));
      },
      onPanResponderRelease: (_, gs) => {
        const max = trackWidthRef.current - THUMB_SIZE - PADDING * 2;
        if (max <= 0) return;
        if (gs.dx >= max * SWIPE_THRESHOLD) {
          Animated.spring(translateX, { toValue: max, useNativeDriver: false }).start();
          onCompleteRef.current();
        } else {
          Animated.spring(translateX, { toValue: 0, useNativeDriver: false }).start();
        }
      },
      onPanResponderTerminate: (_, gs) => {
        Animated.spring(translateX, { toValue: 0, useNativeDriver: false }).start();
      },
    }),
  ).current;

  const textOpacity = translateX.interpolate({
    inputRange: [0, 72],
    outputRange: [1, 0],
    extrapolate: 'clamp',
  });

  return (
    <View
      style={swipeStyles.track}
      onLayout={(e) => {
        trackWidthRef.current = e.nativeEvent.layout.width;
      }}
    >
      <Animated.Text style={[swipeStyles.trackLabel, { opacity: textOpacity }]}>
        Slide to approve
      </Animated.Text>
      <Animated.View
        style={[swipeStyles.thumb, { transform: [{ translateX }] }]}
        {...panResponder.panHandlers}
      >
        <Ionicons name="chevron-forward" size={24} color="#fff" />
      </Animated.View>
    </View>
  );
}

// â”€â”€ Sheet â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface RebalanceConfirmSheetProps {
  rebalance: PendingRebalance | null;
  visible: boolean;
  portfolioName?: string;
  onConfirm: (id: number) => Promise<void>;
  onIgnore: (id: number) => Promise<void>;
  onSnooze: (id: number) => void;
  onDismiss: () => void;
}

export function RebalanceConfirmSheet({
  rebalance,
  visible,
  portfolioName,
  onConfirm,
  onIgnore,
  onSnooze,
  onDismiss,
}: RebalanceConfirmSheetProps) {
  const [loading, setLoading] = useState<'confirm' | 'ignore' | null>(null);

  if (!rebalance) return null;

  const expiresIn = formatRelativeDate(rebalance.expires_at);
  const title = portfolioName ? `${portfolioName} Rebalance` : 'Portfolio Rebalance';

  const diffOrder: Record<DiffType, number> = { changed: 0, added: 1, removed: 2, unchanged: 3 };
  const diffRows: HoldingDiff[] = rebalance.holdings
    .map((h): HoldingDiff => {
      const newPct = h.new_target_pct !== null ? parseFloat(h.new_target_pct) : null;
      const oldPct = h.previous_target_pct !== null ? parseFloat(h.previous_target_pct) : null;
      if (newPct === null || newPct === 0) {
        return { ticker: h.ticker, oldPct: oldPct ?? 0, type: 'removed', trade: 'SELL' };
      }
      if (oldPct === null) {
        return { ticker: h.ticker, newPct, type: 'added', trade: 'BUY' };
      }
      if (Math.abs(oldPct - newPct) > 0.01) {
        return { ticker: h.ticker, newPct, oldPct, type: 'changed', trade: newPct > oldPct ? 'BUY' : 'SELL' };
      }
      return { ticker: h.ticker, newPct, oldPct, type: 'unchanged', trade: null };
    })
    .sort((a, b) => diffOrder[a.type] - diffOrder[b.type] || a.ticker.localeCompare(b.ticker));

  async function handleSwipeComplete() {
    if (loading !== null) return;
    setLoading('confirm');
    try {
      await onConfirm(rebalance!.id);
    } finally {
      setLoading(null);
    }
  }

  async function handleIgnore() {
    if (loading !== null) return;
    setLoading('ignore');
    try {
      await onIgnore(rebalance!.id);
    } finally {
      setLoading(null);
    }
  }

  function handleSnooze() {
    if (loading !== null) return;
    onSnooze(rebalance!.id);
  }

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onDismiss}>
      <View style={styles.backdrop}>
        <View style={styles.sheet}>
          <View style={styles.handle} />

          <Text style={styles.title}>{title}</Text>
          <Text style={styles.expiry}>Expires {expiresIn}</Text>

          <ScrollView style={styles.holdings} showsVerticalScrollIndicator={false}>
            <Text style={styles.holdingsHeader}>Allocation Changes</Text>
            {diffRows.map((row) => (
              <HoldingDiffRow key={row.ticker} row={row} />
            ))}
          </ScrollView>

          <Text style={styles.prompt}>
            Approving will execute trades on your connected brokerage account.
          </Text>

          {loading === 'confirm' ? (
            <View style={[swipeStyles.track, swipeStyles.trackLoading]}>
              <Text style={swipeStyles.trackLabelConfirmed}>Approvingâ€¦</Text>
            </View>
          ) : (
            <SwipeToConfirm onComplete={handleSwipeComplete} disabled={loading !== null} />
          )}

          <TouchableOpacity
            style={styles.rejectBtn}
            onPress={handleIgnore}
            disabled={loading !== null}
            activeOpacity={0.6}
          >
            <Text style={[styles.rejectText, loading !== null && styles.rejectDisabled]}>
              {loading === 'ignore' ? 'Ignoring…' : 'Ignore'}
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.snoozeBtn}
            onPress={handleSnooze}
            disabled={loading !== null}
            activeOpacity={0.6}
          >
            <Text style={[styles.snoozeText, loading !== null && styles.rejectDisabled]}>
              Remind Me Later
            </Text>
          </TouchableOpacity>
        </View>
      </View>
    </Modal>
  );
}

// â”€â”€ Holding diff row â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function HoldingDiffRow({ row }: { row: HoldingDiff }) {
  if (row.type === 'removed') {
    return (
      <View style={styles.holdingRow}>
        <View style={styles.holdingLeft}>
          <View style={[styles.badge, { backgroundColor: colors.danger + '22' }]}>
            <Text style={[styles.badgeText, { color: colors.danger }]}>âˆ’</Text>
          </View>
          <Text style={[styles.ticker, { color: colors.textMuted, textDecorationLine: 'line-through' }]}>
            {row.ticker}
          </Text>
        </View>
        <View style={styles.holdingRight}>
          <Text style={[styles.pct, { color: colors.danger }]}>{row.oldPct!.toFixed(1)}%</Text>
          <View style={[styles.tradeBadge, { backgroundColor: colors.danger }]}>
            <Text style={styles.tradeBadgeText}>SELL</Text>
          </View>
        </View>
      </View>
    );
  }

  if (row.type === 'added') {
    return (
      <View style={styles.holdingRow}>
        <View style={styles.holdingLeft}>
          <View style={[styles.badge, { backgroundColor: colors.success + '22' }]}>
            <Text style={[styles.badgeText, { color: colors.success }]}>+</Text>
          </View>
          <Text style={[styles.ticker, { color: colors.success }]}>{row.ticker}</Text>
        </View>
        <View style={styles.holdingRight}>
          <Text style={[styles.pct, { color: colors.success }]}>{row.newPct!.toFixed(1)}%</Text>
          <View style={[styles.tradeBadge, { backgroundColor: colors.success }]}>
            <Text style={styles.tradeBadgeText}>BUY</Text>
          </View>
        </View>
      </View>
    );
  }

  if (row.type === 'changed') {
    const up = row.newPct! > row.oldPct!;
    const arrowColor = up ? colors.success : colors.danger;
    return (
      <View style={styles.holdingRow}>
        <View style={styles.holdingLeft}>
          <Ionicons
            name={up ? 'arrow-up' : 'arrow-down'}
            size={14}
            color={arrowColor}
            style={styles.arrowIcon}
          />
          <Text style={styles.ticker}>{row.ticker}</Text>
        </View>
        <View style={styles.holdingRight}>
          <Text style={[styles.changeSummary, { color: arrowColor }]}>
            {row.oldPct!.toFixed(1)}{'%'}{' → '}{row.newPct!.toFixed(1)}{'%'}
          </Text>
          <View style={[styles.tradeBadge, { backgroundColor: arrowColor }]}>
            <Text style={styles.tradeBadgeText}>{row.trade}</Text>
          </View>
        </View>
      </View>
    );
  }

  // unchanged
  return (
    <View style={styles.holdingRow}>
      <View style={styles.holdingLeft}>
        <View style={styles.badgePlaceholder} />
        <Text style={styles.ticker}>{row.ticker}</Text>
      </View>
      <Text style={styles.pct}>{row.newPct!.toFixed(1)}%</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.55)',
    justifyContent: 'flex-end',
  },
  sheet: {
    backgroundColor: colors.card,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    padding: spacing.lg,
    paddingBottom: spacing.xl,
  },
  handle: {
    width: 36,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.border,
    alignSelf: 'center',
    marginBottom: spacing.md,
  },
  title: {
    ...typography.title,
    color: colors.textPrimary,
    marginBottom: spacing.xs,
  },
  expiry: {
    ...typography.caption,
    color: colors.textMuted,
    marginBottom: spacing.md,
  },
  holdingsHeader: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: spacing.xs,
  },
  holdings: {
    maxHeight: 220,
    marginBottom: spacing.md,
  },
  holdingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  holdingLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  changeSummary: {
    ...typography.body,
    fontWeight: '600',
  },
  badge: {
    width: 18,
    height: 18,
    borderRadius: 9,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgePlaceholder: {
    width: 18,
  },
  badgeText: {
    fontSize: 12,
    fontWeight: '700',
    lineHeight: 14,
  },
  arrowIcon: {
    width: 18,
    textAlign: 'center',
  },
  ticker: {
    ...typography.body,
    color: colors.textPrimary,
    fontWeight: '600',
  },
  pct: {
    ...typography.body,
    color: colors.accent,
  },

  prompt: {
    ...typography.caption,
    color: colors.textMuted,
    textAlign: 'center',
    marginBottom: spacing.md,
  },
  rejectBtn: {
    alignItems: 'center',
    paddingTop: spacing.md,
  },
  rejectText: {
    ...typography.body,
    color: colors.danger,
    fontWeight: '500',
  },
  rejectDisabled: {
    opacity: 0.35,
  },
  snoozeBtn: {
    alignItems: 'center',
    paddingTop: spacing.sm,
  },
  snoozeText: {
    ...typography.caption,
    color: colors.textMuted,
    fontWeight: '500',
  },
  holdingRight: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  tradeBadge: {
    paddingHorizontal: 5,
    paddingVertical: 2,
    borderRadius: 3,
  },
  tradeBadgeText: {
    fontSize: 9,
    fontWeight: '700',
    letterSpacing: 0.5,
    color: '#fff',
  },
});

const swipeStyles = StyleSheet.create({
  track: {
    height: THUMB_SIZE + PADDING * 2,
    backgroundColor: colors.success + '22',
    borderRadius: (THUMB_SIZE + PADDING * 2) / 2,
    borderWidth: 1.5,
    borderColor: colors.success + '55',
    justifyContent: 'center',
    alignItems: 'center',
    overflow: 'hidden',
  },
  trackLoading: {
    backgroundColor: colors.success + '33',
  },
  trackLabel: {
    ...typography.body,
    color: colors.success,
    fontWeight: '600',
    position: 'absolute',
  },
  trackLabelConfirmed: {
    ...typography.body,
    color: colors.success,
    fontWeight: '600',
  },
  thumb: {
    position: 'absolute',
    left: PADDING,
    width: THUMB_SIZE,
    height: THUMB_SIZE,
    borderRadius: THUMB_SIZE / 2,
    backgroundColor: colors.success,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.18,
    shadowRadius: 4,
    elevation: 4,
  },
});

