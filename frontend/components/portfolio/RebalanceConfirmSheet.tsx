import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { PendingRebalance } from '@/models/RebalanceEvent';
import { PreviewRequest, TradeReceipt } from '@/models/TradeBatch';
import { TradeReviewSheet } from '@/components/trade/TradeReviewSheet';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatTimeLeft } from '@/helpers/formatters';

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
          <Text style={styles.changesTitle}>
            {diffs.length === 0
              ? 'The source data changed.'
              : `${diffs.length} ${diffs.length === 1 ? 'holding' : 'holdings'} changed`}
            <Text style={styles.expiry}> · {formatTimeLeft(rebalance.expires_at)}</Text>
          </Text>
          {diffs.map((d) => (
            <DiffRow key={d.ticker} diff={d} />
          ))}
        </View>
      }
      footer={
        <View style={styles.footer}>
          <TouchableOpacity onPress={() => onSnooze(rebalance.id)} disabled={ignoring} hitSlop={8}>
            <Text style={styles.snooze}>Remind me later</Text>
          </TouchableOpacity>
          <TouchableOpacity onPress={handleIgnore} disabled={ignoring} hitSlop={8}>
            <Text style={[styles.ignore, ignoring && styles.dim]}>{ignoring ? 'Skipping…' : 'Skip this change'}</Text>
          </TouchableOpacity>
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
    diff.type === 'added' ? 'add-circle' : diff.type === 'removed' ? 'remove-circle' : up ? 'arrow-up' : 'arrow-down';
  return (
    <View style={styles.diffRow}>
      <Ionicons name={icon} size={14} color={tone} />
      <Text style={[styles.diffTicker, diff.type === 'removed' && styles.struck]}>{diff.ticker}</Text>
      <Text style={[styles.diffPct, { color: tone }]}>
        {diff.type === 'added'
          ? `new · ${diff.newPct.toFixed(1)}%`
          : diff.type === 'removed'
            ? `${diff.oldPct.toFixed(1)}% → removed`
            : `${diff.oldPct.toFixed(1)}% → ${diff.newPct.toFixed(1)}%`}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  changes: {
    backgroundColor: colors.background,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.md,
    gap: 6,
  },
  changesTitle: { ...typography.caption, color: colors.textPrimary, fontWeight: '600' },
  expiry: { fontWeight: '400', color: colors.textMuted },
  diffRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  diffTicker: { ...typography.caption, fontWeight: '600', color: colors.textPrimary, width: 64 },
  struck: { textDecorationLine: 'line-through', color: colors.textMuted },
  diffPct: { ...typography.caption, fontWeight: '500' },
  footer: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: spacing.md,
    paddingHorizontal: spacing.xs,
  },
  snooze: { ...typography.caption, color: colors.textMuted, fontWeight: '500' },
  ignore: { ...typography.caption, color: colors.danger, fontWeight: '500' },
  dim: { opacity: 0.4 },
});
