import React, { useState } from 'react';
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { MyCopy } from '@/models/Portfolio';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { colors, radius, shadow, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency, formatDate } from '@/helpers/formatters';

/** Smallest add or withdrawal; the server enforces the same. */
export const MIN_CHANGE = 10;

export type CopyChange = { kind: 'add_funds' | 'withdraw'; copy: MyCopy; amount: string };

/** The user's own copies of a portfolio, each with Add money / Withdraw. */
export function MyCopies({ copies, onChange }: { copies: MyCopy[]; onChange: (change: CopyChange) => void }) {
  const [asking, setAsking] = useState<{ kind: CopyChange['kind']; copy: MyCopy } | null>(null);

  if (copies.length === 0) return null;
  return (
    <View style={styles.wrap}>
      <Text style={styles.sectionTitle}>{copies.length === 1 ? 'Your money' : 'Your copies'}</Text>
      {copies.map((c) => (
        <View key={c.membership_id} style={styles.card}>
          <Text style={styles.account} numberOfLines={1}>
            {c.account_label ?? 'No brokerage account'}
          </Text>
          <View style={styles.statsRow}>
            <Stat label="Put in" value={c.allocated_amount != null ? formatCurrency(c.allocated_amount) : '—'} />
            <Stat label="Cost of shares" value={formatCurrency(c.cost_basis)} />
            <Stat label="Positions" value={String(c.positions)} />
          </View>
          <Text style={styles.since}>Since {formatDate(c.joined_at)}</Text>
          {c.brokerage_connection_id != null ? (
            <View style={styles.actions}>
              <TouchableOpacity
                style={styles.action}
                onPress={() => setAsking({ kind: 'add_funds', copy: c })}
                accessibilityRole="button"
              >
                <Ionicons name="add-circle-outline" size={18} color={colors.accent} />
                <Text style={styles.actionText}>Add money</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.action, c.positions === 0 && styles.disabled]}
                disabled={c.positions === 0}
                onPress={() => setAsking({ kind: 'withdraw', copy: c })}
                accessibilityRole="button"
              >
                <Ionicons name="remove-circle-outline" size={18} color={colors.accent} />
                <Text style={styles.actionText}>Withdraw</Text>
              </TouchableOpacity>
            </View>
          ) : null}
        </View>
      ))}

      <AmountModal
        kind={asking?.kind ?? null}
        onClose={() => setAsking(null)}
        onSubmit={(amount) => {
          if (asking) onChange({ kind: asking.kind, copy: asking.copy, amount });
          setAsking(null);
        }}
      />
    </View>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue} numberOfLines={1}>{value}</Text>
    </View>
  );
}

function AmountModal({
  kind,
  onClose,
  onSubmit,
}: {
  kind: CopyChange['kind'] | null;
  onClose: () => void;
  onSubmit: (amount: string) => void;
}) {
  const [text, setText] = useState('');
  const value = Number(text);
  const valid = /^\d+(\.\d{1,2})?$/.test(text) && value >= MIN_CHANGE && value <= 1_000_000;
  const adding = kind === 'add_funds';

  function close() {
    setText('');
    onClose();
  }

  return (
    <Modal visible={kind != null} transparent animationType="fade" onRequestClose={close}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.backdrop}>
        <View style={styles.sheet}>
          <Text style={styles.sheetTitle}>{adding ? 'Add money' : 'Withdraw'}</Text>
          <Text style={styles.sheetText}>
            {adding
              ? 'Buys more of this portfolio, filling the positions furthest below target first. Nothing is sold.'
              : 'Sells part of this copy, starting with positions furthest above target. The cash stays in your brokerage account.'}
          </Text>
          <View style={styles.inputRow}>
            <Text style={styles.dollar}>$</Text>
            <TextInput
              style={styles.input}
              value={text}
              onChangeText={(t) => setText(t.replace(/[^\d.]/g, '').slice(0, 10))}
              placeholder="0.00"
              placeholderTextColor={colors.textMuted}
              keyboardType="decimal-pad"
              autoFocus
              accessibilityLabel="Amount in dollars"
            />
          </View>
          {text !== '' && !valid ? (
            <Text style={styles.error}>Enter at least ${MIN_CHANGE}.</Text>
          ) : null}
          <PrimaryButton
            title="Review trades"
            disabled={!valid}
            onPress={() => {
              const amount = value.toFixed(2);
              setText('');
              onSubmit(amount);
            }}
            style={{ marginTop: spacing.md }}
          />
          <TouchableOpacity onPress={close} style={styles.cancel} hitSlop={8}>
            <Text style={styles.cancelText}>Cancel</Text>
          </TouchableOpacity>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  wrap: { marginBottom: spacing.md },
  sectionTitle: { ...typography.headline, color: colors.textPrimary, marginBottom: spacing.sm },
  card: {
    backgroundColor: colors.card,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.sm,
    ...shadow.card,
  },
  account: { ...typography.caption, color: colors.textMuted, marginBottom: spacing.sm },
  statsRow: { flexDirection: 'row', gap: spacing.sm },
  statLabel: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  statValue: { ...typography.body, fontWeight: '600', color: colors.textPrimary, marginTop: 2 },
  since: { ...typography.caption, color: colors.textMuted, fontSize: 11, marginTop: spacing.sm },
  actions: {
    flexDirection: 'row',
    gap: spacing.md,
    marginTop: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  action: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 4 },
  actionText: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  disabled: { opacity: 0.4 },
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', justifyContent: 'center', padding: spacing.lg },
  sheet: { backgroundColor: colors.surface, borderRadius: radius.lg, padding: spacing.lg },
  sheetTitle: { ...typography.headline, color: colors.textPrimary },
  sheetText: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs, lineHeight: 19 },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: spacing.md,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
  },
  dollar: { fontSize: 24, fontWeight: '600', color: colors.textMuted, marginRight: 4 },
  input: { flex: 1, fontSize: 24, fontWeight: '600', color: colors.textPrimary, paddingVertical: 10 },
  error: { ...typography.caption, color: colors.danger, marginTop: spacing.xs },
  cancel: { alignItems: 'center', marginTop: spacing.md },
  cancelText: { ...typography.body, color: colors.textMuted },
});
