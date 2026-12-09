import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchMyPortfolios } from '@/services/portfolio';
import { fetchEntitlement, keepPortfolios } from '@/services/subscription';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { Screen } from '@/components/ui/Screen';
import { PressableScale } from '@/components/ui/PressableScale';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';
import { confirmAction } from '@/helpers/confirm';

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
    haptic.select();
    setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : full ? cur : [...cur, id]));
  }

  async function confirm() {
    const leaving = portfolios.filter((p) => !selected.includes(p.id));
    const ok = await confirmAction({
      title: `Stop following ${leaving.length} ${leaving.length === 1 ? 'portfolio' : 'portfolios'}?`,
      message:
        `${leaving.map((p) => p.name).join(', ')}\n\nNothing is sold. Their shares stay in your brokerage account, ` +
        'and you can sell them there. You will no longer get rebalance alerts for them.',
      confirmText: 'Keep my choice',
      cancelText: 'Go back',
      destructive: true,
    });
    if (ok) save();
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
    <>
      <Screen
        title="Choose portfolios"
        subtitle={`Your ${entitlement?.tier_name ?? ''} plan covers ${
          slots == null ? 'all your portfolios' : `${slots} ${slots === 1 ? 'portfolio' : 'portfolios'}`
        }. Pick the ones to keep following.`}
        footer={
          <View style={{ gap: spacing.xs }}>
            <PrimaryButton
              title={`Keep ${selected.length} of ${slots ?? portfolios.length}`}
              onPress={confirm}
              disabled={saving || selected.length === 0}
              loading={saving}
            />
            <PrimaryButton
              title="Upgrade instead"
              variant="ghost"
              onPress={() => router.push('/(app)/settings/subscription')}
            />
          </View>
        }
      >
        {portfolios.map((p, i) => {
          const on = selected.includes(p.id);
          const dim = !on && full;
          return (
            <Reveal key={p.id} delay={40 + i * 40}>
              <PressableScale
                onPress={() => toggle(p.id)}
                scaleTo={0.985}
                accessibilityRole="checkbox"
                accessibilityState={{ checked: on, disabled: dim }}
                accessibilityLabel={p.name}
                style={[styles.row, on && styles.rowOn, dim && styles.rowDim]}
              >
                <Ionicons
                  name={on ? 'checkmark-circle' : 'ellipse-outline'}
                  size={24}
                  color={on ? colors.accent : colors.textFaint}
                />
                <Text style={styles.rowText} numberOfLines={1}>
                  {p.name}
                </Text>
              </PressableScale>
            </Reveal>
          );
        })}
        <Text style={styles.note}>
          The rest stop being followed. Nothing is sold; their shares stay in your brokerage account.
        </Text>
      </Screen>
      {toast && <Toast message={toast} variant="error" visible onHide={() => setToast(null)} />}
    </>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1.5,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm + 2,
  },
  rowOn: { borderColor: colors.accent, backgroundColor: '#111A28' },
  rowDim: { opacity: 0.45 },
  rowText: { ...typography.body, color: colors.textPrimary, flex: 1 },
  note: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 18 },
});
