import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';
import { PressableScale } from '@/components/ui/PressableScale';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatTimeLeft } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

type DiffType = 'added' | 'removed' | 'changed';

interface HoldingDiff {
  ticker: string;
  oldPct: number;
  newPct: number;
  type: DiffType;
}

interface RebalanceConfirmSheetProps {
  rebalance: PendingRebalance | null;
  portfolioName?: string;
  onIgnore: (id: number) => Promise<void>;
  onSnooze: (id: number) => void;
  onDismiss: () => void;
  onComplete: (receipt: TradeReceipt) => void;
}

/** A pending rebalance: what changed in the portfolio, then the exact orders to swipe. */
export function RebalanceConfirmSheet({
  rebalance,
  portfolioName,
  onIgnore,
  onSnooze,
  onDismiss,
  onComplete,
}: RebalanceConfirmSheetProps) {
  const [ignoring, setIgnoring] = useState(false);

  const request = useMemo<PreviewRequest | null>(
    () => (rebalance ? { kind: 'rebalance', rebalance_event_id: rebalance.id } : null),
    [rebalance?.id], // eslint-disable-line react-hooks/exhaustive-deps
  );

  if (!rebalance) return null;

  const diffs = buildDiffs(rebalance);

  async function handleIgnore() {
    if (ignoring) return;
    setIgnoring(true);
    try {
      await onIgnore(rebalance!.id);
    } finally {
      setIgnoring(false);
    }
  }

  return (
    <TradeReviewSheet
      request={request}
      title={portfolioName ? `Realign ${portfolioName}` : 'Realign portfolio'}
      onClose={onDismiss}
      onComplete={onComplete}
      header={
        <View style={styles.changes}>
          <View style={styles.changesHead}>
            <Text style={styles.changesTitle}>
              {diffs.length === 0
                ? 'The source data changed'
                : `${diffs.length} ${diffs.length === 1 ? 'holding' : 'holdings'} changed`}
            </Text>
            <View style={styles.expiryPill}>
              <Ionicons name="time-outline" size={12} color={colors.textMuted} />
              <Text style={styles.expiry}>{formatTimeLeft(rebalance.expires_at)}</Text>
            </View>
          </View>
          {diffs.map((d, i) => (
            <View key={d.ticker}>
              {i > 0 && <View style={styles.hairline} />}
              <DiffRow diff={d} />
            </View>
          ))}
        </View>
      }
      footer={
        <View style={styles.footer}>
          <PressableScale
            onPress={() => onSnooze(rebalance.id)}
            disabled={ignoring}
            hitSlop={8}
            style={styles.footerBtn}
            accessibilityRole="button"
          >
            <Ionicons name="alarm-outline" size={16} color={colors.textSecondary} />
            <Text style={styles.snooze}>Remind me later</Text>
          </PressableScale>
          <PressableScale
            onPress={handleIgnore}
            disabled={ignoring}
            hitSlop={8}
            style={styles.footerBtn}
            accessibilityRole="button"
          >
            <Ionicons name="close-circle-outline" size={16} color={colors.danger} />
            <Text style={styles.ignore}>{ignoring ? 'Skipping…' : 'Skip this change'}</Text>
          </PressableScale>
        </View>
      }
    />
  );
}

function buildDiffs(rebalance: PendingRebalance): HoldingDiff[] {
  const order: Record<DiffType, number> = { changed: 0, added: 1, removed: 2 };
  return rebalance.holdings
    .map((h) => {
      const newPct = h.new_target_pct !== null ? parseFloat(h.new_target_pct) : 0;
      const oldPct = h.previous_target_pct !== null ? parseFloat(h.previous_target_pct) : 0;
      let type: DiffType | null = null;
      if (newPct === 0 && oldPct > 0) type = 'removed';
      else if (h.previous_target_pct === null) type = 'added';
      else if (Math.abs(oldPct - newPct) > 0.01) type = 'changed';
      return type ? { ticker: h.ticker, oldPct, newPct, type } : null;
    })
    .filter((d): d is HoldingDiff => d !== null)
    .sort((a, b) => order[a.type] - order[b.type] || a.ticker.localeCompare(b.ticker));
}

function DiffRow({ diff }: { diff: HoldingDiff }) {
  const up = diff.newPct > diff.oldPct;
  const tone = diff.type === 'removed' ? colors.danger : up ? colors.success : colors.danger;
  const icon: keyof typeof Ionicons.glyphMap =
    diff.type === 'added' ? 'add' : diff.type === 'removed' ? 'remove' : up ? 'arrow-up' : 'arrow-down';
  const label =
    diff.type === 'added'
      ? `New · ${diff.newPct.toFixed(1)}%`
      : diff.type === 'removed'
        ? `${diff.oldPct.toFixed(1)}% → removed`
        : `${diff.oldPct.toFixed(1)}% → ${diff.newPct.toFixed(1)}%`;
  return (
    <View style={styles.diffRow} accessible accessibilityLabel={`${diff.ticker}: ${label}`}>
      <View style={[styles.diffIcon, { backgroundColor: tone === colors.success ? colors.tealSoft : colors.dangerSoft }]}>
        <Ionicons name={icon} size={13} color={tone} />
      </View>
      <TickerLogo symbol={diff.ticker} size={22} style={diff.type === 'removed' ? { opacity: 0.5 } : undefined} />
      <Text style={[styles.diffTicker, diff.type === 'removed' && styles.struck]}>{diff.ticker}</Text>
      <Text style={[styles.diffPct, typography.number, { color: tone }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  changes: {
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
    marginBottom: spacing.md,
  },
  changesHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.xs,
  },
  changesTitle: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  expiryPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  expiry: { ...typography.caption, fontSize: 12, color: colors.textMuted },
  hairline: { height: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong, marginLeft: 32 },
  diffRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 2, paddingVertical: 9 },
  diffIcon: { width: 22, height: 22, borderRadius: 11, alignItems: 'center', justifyContent: 'center' },
  diffTicker: { ...typography.callout, fontWeight: '600', color: colors.textPrimary, flex: 1 },
  struck: { textDecorationLine: 'line-through', color: colors.textMuted },
  diffPct: { ...typography.caption, fontWeight: '600' },
  footer: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: spacing.md,
    gap: spacing.sm,
  },
  footerBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  snooze: { ...typography.caption, color: colors.textSecondary, fontWeight: '600' },
  ignore: { ...typography.caption, color: colors.danger, fontWeight: '600' },
});
