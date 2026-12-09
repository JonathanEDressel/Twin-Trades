import React, { useEffect, useRef, useState } from 'react';
import {
  Animated,
  KeyboardAvoidingView,
  Modal,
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
import { PressableScale } from '@/components/ui/PressableScale';
import { SectionLabel } from '@/components/ui/Screen';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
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
      <SectionLabel>{copies.length === 1 ? 'Your money' : 'Your copies'}</SectionLabel>
      {copies.map((c) => (
        <View key={c.membership_id} style={styles.card}>
          <View style={styles.accountRow}>
            <Ionicons name="briefcase-outline" size={14} color={colors.textMuted} />
            <Text style={styles.account} numberOfLines={1}>
              {c.account_label ?? 'No brokerage account'}
            </Text>
            <Text style={styles.since}>Since {formatDate(c.joined_at)}</Text>
          </View>
          <View style={styles.statsRow}>
            <Stat label="Put in" value={c.allocated_amount != null ? formatCurrency(c.allocated_amount) : '—'} big />
            <Stat label="Cost of shares" value={formatCurrency(c.cost_basis)} />
            <Stat label="Positions" value={String(c.positions)} />
          </View>
          {c.brokerage_connection_id != null ? (
            <View style={styles.actions}>
              <PressableScale
                style={styles.action}
                onPress={() => setAsking({ kind: 'add_funds', copy: c })}
                accessibilityRole="button"
                accessibilityLabel="Add money"
                haptics
              >
                <Ionicons name="add" size={18} color={colors.textPrimary} />
                <Text style={styles.actionText}>Add money</Text>
              </PressableScale>
              <PressableScale
                style={styles.action}
                disabled={c.positions === 0}
                onPress={() => setAsking({ kind: 'withdraw', copy: c })}
                accessibilityRole="button"
                accessibilityLabel="Withdraw"
                haptics
              >
                <Ionicons name="remove" size={18} color={colors.textPrimary} />
                <Text style={styles.actionText}>Withdraw</Text>
              </PressableScale>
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
  const rise = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (kind == null) return;
    if (prefersReducedMotion()) {
      rise.setValue(1);
      return;
    }
    rise.setValue(0);
    Animated.timing(rise, { toValue: 1, duration: 320, easing: easing.out, useNativeDriver: NATIVE_DRIVER }).start();
  }, [kind]);

  function close() {
    setText('');
    onClose();
  }

  return (
    <Modal visible={kind != null} transparent animationType="fade" onRequestClose={close}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={close} accessibilityLabel="Close" />
        <Animated.View
          style={[
            styles.sheet,
            { opacity: rise, transform: [{ translateY: rise.interpolate({ inputRange: [0, 1], outputRange: [40, 0] }) }] },
          ]}
        >
          <View style={styles.grabber} />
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
              placeholder="0"
              placeholderTextColor={colors.textFaint}
              selectionColor={colors.accent}
              keyboardAppearance="dark"
              keyboardType="decimal-pad"
              autoFocus
              accessibilityLabel="Amount in dollars"
            />
          </View>
          <Text style={[styles.helper, text !== '' && !valid && { color: colors.danger }]}>
            {text !== '' && !valid ? `Enter at least $${MIN_CHANGE}.` : `Minimum $${MIN_CHANGE}. You'll review every order before anything is sent.`}
          </Text>
          <PrimaryButton
            title="Review trades"
            disabled={!valid}
            onPress={() => {
              const amount = value.toFixed(2);
              setText('');
              onSubmit(amount);
            }}
            style={{ marginTop: spacing.lg }}
          />
          <PrimaryButton title="Cancel" variant="ghost" onPress={close} style={{ marginTop: spacing.xs }} />
        </Animated.View>
      </KeyboardAvoidingView>
    </Modal>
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
  accountRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: spacing.md },
  account: { ...typography.caption, color: colors.textSecondary, flex: 1 },
  since: { ...typography.caption, color: colors.textFaint, fontSize: 12 },
  statsRow: { flexDirection: 'row', gap: spacing.md, alignItems: 'flex-end' },
  statLabel: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  statValue: { ...typography.callout, ...typography.number, fontWeight: '600', color: colors.textPrimary, marginTop: 4 },
  statBig: { fontSize: 20, fontWeight: '700', letterSpacing: -0.3 },
  actions: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.md + 4 },
  action: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 11,
    borderRadius: radius.pill,
    backgroundColor: colors.surfaceRaised,
  },
  actionText: { ...typography.callout, color: colors.textPrimary, fontWeight: '600' },
  backdrop: { flex: 1, backgroundColor: colors.overlay, justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg + 6,
    borderTopRightRadius: radius.lg + 6,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    paddingBottom: spacing.xl,
  },
  grabber: {
    alignSelf: 'center',
    width: 40,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.md,
  },
  sheetTitle: { ...typography.title, fontSize: 24, color: colors.textPrimary },
  sheetText: { ...typography.callout, color: colors.textMuted, marginTop: spacing.xs, lineHeight: 21 },
  inputRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', marginTop: spacing.lg },
  dollar: { fontSize: 40, fontWeight: '300', color: colors.textMuted, marginRight: 4 },
  input: {
    minWidth: 80,
    fontSize: 48,
    fontWeight: '700',
    letterSpacing: -1,
    color: colors.textPrimary,
    paddingVertical: 4,
    ...typography.number,
  },
  helper: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
});
