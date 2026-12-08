import React, { useMemo, useState } from 'react';
import { Alert, SafeAreaView, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchMyPortfolios } from '@/services/portfolio';
import { fetchEntitlement, keepPortfolios } from '@/services/subscription';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

/**
 * After a downgrade: the user picks which portfolios their plan keeps. The others stop
 * being followed; nothing is sold and their shares stay in the brokerage account.
 */
export default function ChoosePortfoliosScreen() {
  const qc = useQueryClient();
  const { data: entitlement } = useQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement });
  const { data: mine = [] } = useQuery({ queryKey: ['my-portfolios'], queryFn: fetchMyPortfolios });
  const portfolios = useMemo(() => [...new Map(mine.map((p) => [p.id, p])).values()], [mine]);
  const [selected, setSelected] = useState<number[]>([]);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const slots = entitlement?.slots ?? null;
  const full = slots != null && selected.length >= slots;

  function toggle(id: number) {
    setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : full ? cur : [...cur, id]));
  }

  function confirm() {
    const leaving = portfolios.filter((p) => !selected.includes(p.id));
    Alert.alert(
      `Stop following ${leaving.length} ${leaving.length === 1 ? 'portfolio' : 'portfolios'}?`,
      `${leaving.map((p) => p.name).join(', ')}\n\nNothing is sold. Their shares stay in your brokerage account, ` +
        'and you can sell them there. You will no longer get rebalance alerts for them.',
      [
        { text: 'Go back', style: 'cancel' },
        { text: 'Keep my choice', style: 'destructive', onPress: save },
      ],
    );
  }

  async function save() {
    setSaving(true);
    try {
      await keepPortfolios(selected);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['entitlement'] }),
        qc.invalidateQueries({ queryKey: ['my-portfolios'] }),
      ]);
      router.back();
    } catch (e) {
      setToast(e instanceof ApiError ? e.message : 'Could not save your choice. Please try again.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.scroll}>
        <View style={styles.header}>
          <TouchableOpacity onPress={() => router.back()} hitSlop={12} accessibilityLabel="Back">
            <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
          </TouchableOpacity>
          <Text style={styles.title}>Choose portfolios</Text>
          <View style={{ width: 24 }} />
        </View>

        <Text style={styles.lead}>
          Your {entitlement?.tier_name ?? ''} plan covers{' '}
          {slots == null ? 'all your portfolios' : `${slots} ${slots === 1 ? 'portfolio' : 'portfolios'}`}. Pick the
          ones to keep following.
        </Text>
        <Text style={styles.counter}>
          {selected.length} of {slots ?? portfolios.length} chosen
        </Text>

        {portfolios.map((p) => {
          const on = selected.includes(p.id);
          return (
            <TouchableOpacity
              key={p.id}
              style={[styles.row, on && styles.rowOn, !on && full && styles.rowDim]}
              onPress={() => toggle(p.id)}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: on, disabled: !on && full }}
            >
              <Ionicons
                name={on ? 'checkmark-circle' : 'ellipse-outline'}
                size={22}
                color={on ? colors.accent : colors.textMuted}
              />
              <Text style={styles.rowText}>{p.name}</Text>
            </TouchableOpacity>
          );
        })}

        <PrimaryButton
          title="Save"
          onPress={confirm}
          disabled={saving || selected.length === 0}
          loading={saving}
          style={{ marginTop: spacing.lg }}
        />
        <PrimaryButton
          title="Upgrade instead"
          variant="ghost"
          onPress={() => router.push('/(app)/settings/subscription')}
          style={{ marginTop: spacing.sm }}
        />
      </ScrollView>
      {toast && <Toast message={toast} variant="error" visible onHide={() => setToast(null)} />}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  scroll: { padding: spacing.md, paddingBottom: spacing.xl },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg },
  title: { ...typography.headline, color: colors.textPrimary },
  lead: { ...typography.body, color: colors.textPrimary, lineHeight: 22 },
  counter: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, marginBottom: spacing.md },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  rowOn: { borderColor: colors.accent },
  rowDim: { opacity: 0.5 },
  rowText: { ...typography.body, color: colors.textPrimary, flex: 1 },
});
