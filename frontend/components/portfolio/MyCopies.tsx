import React, { useState } from 'react';
import {
  ScrollView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { MyCopy } from '@/models/Portfolio';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { BottomSheet as Sheet, SheetHeader } from '@/components/ui/BottomSheet';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { PressableScale } from '@/components/ui/PressableScale';
import { SectionLabel } from '@/components/ui/Screen';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatDate } from '@/helpers/formatters';
import { haptic } from '@/helpers/motion';

/** Smallest amount to add; the server enforces the same. */
export const MIN_CHANGE = 10;

/** Add money to a copy. Money never comes out of a copy except by deleting it (and selling). */
export type CopyChange = { kind: 'add_funds'; copy: MyCopy; amount: string };
/** Stop following in that account; `sell` also sells the shares this copy bought. */
export type CopyDelete = { copy: MyCopy; sell: boolean };

/** The user's own copies of a portfolio (one per brokerage account), each with + and delete. */
export function MyCopies({
  copies,
  portfolioName,
  onChange,
  onDelete,
}: {
  copies: MyCopy[];
  portfolioName: string;
  onChange: (change: CopyChange) => void;
  onDelete: (request: CopyDelete) => void;
}) {
  const [adding, setAdding] = useState<MyCopy | null>(null);
  const [deleting, setDeleting] = useState<MyCopy | null>(null);

  if (copies.length === 0) return null;
  return (
    <View style={styles.wrap}>
      <SectionLabel>{copies.length === 1 ? 'Your money' : 'Your copies'}</SectionLabel>
      {copies.map((c) => (
        <View key={c.membership_id} style={styles.card}>
          <View style={styles.accountRow}>
            <BrokerLogo slug={c.brokerage_slug} size={34} />
            <View style={styles.flex}>
              <Text style={styles.account} numberOfLines={1}>
                {c.account_label ?? 'No brokerage account'}
              </Text>
              <Text style={styles.since}>Since {formatDate(c.joined_at)}</Text>
            </View>
            {/* The frequent, positive action: up here, labelled, in the accent colour. */}
            {c.brokerage_connection_id != null && (
              <PressableScale
                style={styles.addPill}
                onPress={() => setAdding(c)}
                accessibilityRole="button"
                accessibilityLabel={`Add money${c.account_label ? ` in ${c.account_label}` : ''}`}
                hitSlop={6}
                haptics
              >
                <Ionicons name="add" size={17} color={colors.accent} />
                <Text style={styles.addPillText}>Add</Text>
              </PressableScale>
            )}
          </View>
          <View style={styles.statsRow}>
            <Stat label="Put in" value={c.allocated_amount != null ? formatCurrency(c.allocated_amount) : '—'} big />
            <Stat label="Cost of shares" value={formatCurrency(c.cost_basis)} />
            <Stat label="Positions" value={String(c.positions)} />
          </View>
          {/* The destructive action: kept apart from Add, quieter, and it asks before doing anything. */}
          <View style={styles.cardFooter}>
            <PressableScale
              style={styles.deleteLink}
              onPress={() => setDeleting(c)}
              accessibilityRole="button"
              accessibilityLabel={`Delete portfolio${c.account_label ? ` from ${c.account_label}` : ''}`}
              hitSlop={8}
            >
              <Ionicons name="trash-outline" size={15} color={colors.danger} />
              <Text style={styles.deleteText}>Delete portfolio</Text>
            </PressableScale>
          </View>
        </View>
      ))}

      <AmountModal
        copy={adding}
        portfolioName={portfolioName}
        onClose={() => setAdding(null)}
        onSubmit={(amount) => {
          if (adding) onChange({ kind: 'add_funds', copy: adding, amount });
          setAdding(null);
        }}
      />
      <DeleteModal
        copy={deleting}
        portfolioName={portfolioName}
        onClose={() => setDeleting(null)}
        onSubmit={(sell) => {
          if (deleting) onDelete({ copy: deleting, sell });
          setDeleting(null);
        }}
      />
    </View>
  );
}

function Stat({ label, value, big }: { label: string; value: string; big?: boolean }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={[styles.statValue, big && styles.statBig]} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
    </View>
  );
}

// ── Sheets ──────────────────────────────────────────────────────────────────

function SummaryRow({ label, value, strong, tone }: { label: string; value: string; strong?: boolean; tone?: string }) {
  return (
    <View style={styles.summaryRow}>
      <Text style={styles.summaryLabel}>{label}</Text>
      <Text
        style={[styles.summaryValue, strong && styles.summaryStrong, tone ? { color: tone } : null]}
        numberOfLines={1}
      >
        {value}
      </Text>
    </View>
  );
}

function Note({ icon, text, tone = colors.textMuted }: { icon: keyof typeof Ionicons.glyphMap; text: string; tone?: string }) {
  return (
    <View style={styles.note}>
      <Ionicons name={icon} size={16} color={tone} style={{ marginTop: 1 }} />
      <Text style={styles.noteText}>{text}</Text>
    </View>
  );
}

const AMOUNT_FONT = 52;

function AmountModal({
  copy,
  portfolioName,
  onClose,
  onSubmit,
}: {
  copy: MyCopy | null;
  portfolioName: string;
  onClose: () => void;
  onSubmit: (amount: string) => void;
}) {
  const [text, setText] = useState('');
  const value = Number(text);
  const typed = text !== '' && value > 0;
  const valid = /^\d+(\.\d{1,2})?$/.test(text) && value >= MIN_CHANGE && value <= 1_000_000;
  const tooLow = typed && value < MIN_CHANGE;
  const putIn = copy?.allocated_amount != null ? Number(copy.allocated_amount) : null;

  function close() {
    setText('');
    onClose();
  }

  /** Digits and one decimal point with up to two decimals; no leading zeros. */
  function onType(t: string) {
    let clean = t.replace(/[^\d.]/g, '');
    const [whole, ...rest] = clean.split('.');
    clean = rest.length ? `${whole}.${rest.join('').slice(0, 2)}` : whole;
    clean = clean.replace(/^0+(?=\d)/, '');
    setText(clean.slice(0, 10));
  }

  return (
    <Sheet open={copy != null} onClose={close}>
      <SheetHeader
        icon="add"
        tone={colors.accent}
        toneBg={colors.accentSoft}
        title="Add money"
        subtitle={[portfolioName, copy?.account_label].filter(Boolean).join(' · ')}
        onClose={close}
      />

      <View style={styles.amountBlock}>
        <View style={styles.amountRow}>
          <Text style={[styles.dollar, typed && styles.dollarOn]}>$</Text>
          <TextInput
            style={[
              styles.amountInput,
              // Web inputs default to ~20 characters wide, which pushes the number off centre.
              Platform.OS === 'web' && { width: Math.max(1, (text || '0').length) * AMOUNT_FONT * 0.6 + 6, minWidth: 0 },
            ]}
            value={text}
            onChangeText={onType}
            placeholder="0"
            placeholderTextColor={colors.textFaint}
            selectionColor={colors.accent}
            keyboardAppearance="dark"
            keyboardType="decimal-pad"
            autoFocus
            accessibilityLabel="Amount to add, in dollars"
            accessibilityHint={`Minimum ${MIN_CHANGE} dollars`}
          />
        </View>
        <Text style={[styles.minHint, tooLow && styles.minHintError]} accessibilityLiveRegion="polite">
          Minimum ${MIN_CHANGE}
        </Text>
      </View>

      <View style={styles.summary}>
        {putIn !== null && <SummaryRow label="Put in so far" value={formatCurrency(putIn)} />}
        {putIn !== null && (
          <SummaryRow
            label="After this"
            value={valid ? formatCurrency(putIn + value) : '—'}
            strong
            tone={valid ? colors.textPrimary : colors.textFaint}
          />
        )}
        {putIn !== null && <View style={styles.divider} />}
        <Note icon="trending-up-outline" text="Buys the holdings furthest below their target first. Nothing is sold." />
      </View>

      <PrimaryButton
        title={valid ? `Review ${formatCurrency(value)}` : 'Review trades'}
        disabled={!valid}
        onPress={() => {
          const amount = value.toFixed(2);
          setText('');
          onSubmit(amount);
        }}
        style={styles.mainBtn}
      />
      <Text style={styles.footnote}>You'll see every order before anything is sent.</Text>
    </Sheet>
  );
}

/** Delete a copy: the user decides whether its positions are sold too (unticked by default). */
function DeleteModal({
  copy,
  portfolioName,
  onClose,
  onSubmit,
}: {
  copy: MyCopy | null;
  portfolioName: string;
  onClose: () => void;
  onSubmit: (sell: boolean) => void;
}) {
  const [sell, setSell] = useState(false);
  const canSell = copy != null && copy.positions > 0 && copy.brokerage_connection_id != null;
  const selling = sell && canSell;
  const account = copy?.account_label ?? 'your brokerage account';
  const positions = copy?.positions ?? 0;
  const positionsText = `${positions} ${positions === 1 ? 'position' : 'positions'}`;

  function close() {
    setSell(false);
    onClose();
  }

  return (
    <Sheet open={copy != null} onClose={close}>
      <SheetHeader
        icon="trash-outline"
        tone={colors.danger}
        toneBg={colors.dangerSoft}
        title="Delete portfolio?"
        subtitle={[portfolioName, copy?.account_label].filter(Boolean).join(' · ')}
        onClose={close}
      />

      <ScrollView style={styles.sheetScroll} bounces={false} showsVerticalScrollIndicator={false}>
        {copy && (
          <View style={styles.stakes}>
            <View style={styles.stake}>
              <Text style={styles.stakeLabel}>Positions</Text>
              <Text style={styles.stakeValue}>{positions}</Text>
            </View>
            <View style={styles.stakeDivider} />
            <View style={styles.stake}>
              <Text style={styles.stakeLabel}>Cost of shares</Text>
              <Text style={styles.stakeValue} numberOfLines={1} adjustsFontSizeToFit>
                {formatCurrency(copy.cost_basis)}
              </Text>
            </View>
          </View>
        )}

        {canSell && (
          <Pressable
            onPress={() => {
              haptic.select();
              setSell((v) => !v);
            }}
            style={({ pressed }) => [styles.sellRow, sell && styles.sellRowOn, pressed && { opacity: 0.85 }]}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: sell }}
            accessibilityLabel={`Also sell my ${positionsText}`}
          >
            <View style={[styles.box, sell && styles.boxOn]}>
              {sell && <Ionicons name="checkmark" size={15} color="#FFFFFF" />}
            </View>
            <View style={styles.flex}>
              <Text style={styles.sellTitle}>Also sell my {positionsText}</Text>
              <Text style={styles.sellText}>Market orders, reviewed before anything is sent.</Text>
            </View>
          </Pressable>
        )}

        <View style={styles.notes}>
          <Note icon="eye-off-outline" text={`Twin Trades stops managing this portfolio in ${account}. No more updates.`} />
          {selling ? (
            <>
              <Note icon="swap-horizontal-outline" text={`Your ${positionsText} are sold at market price. The cash stays in your account.`} />
              <Note icon="time-outline" text="It's removed once every sale fills." />
            </>
          ) : (
            <Note
              icon="briefcase-outline"
              text={positions > 0 ? `Your ${positionsText} stay in ${account}, as they are.` : 'This copy holds no shares.'}
            />
          )}
        </View>
      </ScrollView>

      <PrimaryButton
        title={selling ? `Review sale of ${positionsText}` : 'Delete portfolio'}
        variant={selling ? 'primary' : 'destructive'}
        onPress={() => {
          const choice = selling;
          setSell(false);
          onSubmit(choice);
        }}
        style={styles.mainBtn}
      />
      <PrimaryButton title="Keep portfolio" variant="ghost" onPress={close} style={styles.keepBtn} />
    </Sheet>
  );
}

const styles = StyleSheet.create({
  wrap: { marginBottom: spacing.sm },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md + 4,
    marginBottom: spacing.sm,
  },
  flex: { flex: 1 },
  accountRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4, marginBottom: spacing.md },
  account: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  since: { ...typography.caption, color: colors.textFaint, fontSize: 12, marginTop: 1 },
  addPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    height: 34,
    paddingLeft: 10,
    paddingRight: 14,
    borderRadius: radius.pill,
    backgroundColor: colors.accentSoft,
  },
  addPillText: { ...typography.callout, fontWeight: '700', color: colors.accent },
  cardFooter: {
    marginTop: spacing.md,
    paddingTop: spacing.sm + 2,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
    flexDirection: 'row',
  },
  deleteLink: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 4 },
  deleteText: { ...typography.caption, fontWeight: '600', color: colors.danger },
  statsRow: { flexDirection: 'row', gap: spacing.md, alignItems: 'flex-end' },
  statLabel: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  statValue: { ...typography.callout, ...typography.number, fontWeight: '600', color: colors.textPrimary, marginTop: 4 },
  statBig: { fontSize: 20, fontWeight: '700', letterSpacing: -0.3 },
  sheetScroll: { flexGrow: 0 },

  amountBlock: { alignItems: 'center', paddingTop: spacing.xl, paddingBottom: spacing.lg },
  amountRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'center' },
  dollar: { fontSize: 28, fontWeight: '600', color: colors.textFaint, marginTop: 10, marginRight: 2 },
  dollarOn: { color: colors.textSecondary },
  amountInput: {
    ...typography.number,
    fontSize: AMOUNT_FONT,
    fontWeight: '700',
    letterSpacing: -1.5,
    color: colors.textPrimary,
    padding: 0,
    minWidth: 40,
    textAlign: 'center',
  },
  minHint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs },
  minHintError: { color: colors.danger, fontWeight: '600' },

  summary: {
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    padding: spacing.md,
    gap: spacing.sm,
  },
  summaryRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  summaryLabel: { ...typography.callout, color: colors.textMuted },
  summaryValue: { ...typography.callout, ...typography.number, color: colors.textSecondary },
  summaryStrong: { fontWeight: '700' },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong, marginVertical: 2 },
  note: { flexDirection: 'row', gap: spacing.sm, alignItems: 'flex-start' },
  noteText: { ...typography.caption, color: colors.textSecondary, flex: 1, lineHeight: 18 },
  notes: { gap: spacing.sm + 2, marginTop: spacing.md, paddingHorizontal: 2 },

  stakes: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: spacing.lg,
    paddingVertical: spacing.md,
    borderRadius: radius.md,
    backgroundColor: colors.surfaceRaised,
  },
  stake: { flex: 1, alignItems: 'center', paddingHorizontal: spacing.sm },
  stakeDivider: { width: StyleSheet.hairlineWidth, alignSelf: 'stretch', backgroundColor: colors.borderStrong },
  stakeLabel: { ...typography.caption, color: colors.textMuted },
  stakeValue: { ...typography.headline, ...typography.number, color: colors.textPrimary, marginTop: 2 },

  sellRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    marginTop: spacing.md,
    padding: spacing.md,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: colors.border,
  },
  sellRowOn: { borderColor: colors.accent, backgroundColor: colors.accentSoft },
  box: {
    width: 24,
    height: 24,
    borderRadius: 7,
    borderWidth: 1.5,
    borderColor: colors.textFaint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boxOn: { backgroundColor: colors.accent, borderColor: colors.accent },
  sellTitle: { ...typography.callout, fontWeight: '600', color: colors.textPrimary },
  sellText: { ...typography.caption, color: colors.textMuted, marginTop: 2 },

  mainBtn: { marginTop: spacing.lg },
  keepBtn: { marginTop: spacing.xs },
  footnote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
});
