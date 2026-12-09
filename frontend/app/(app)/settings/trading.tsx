import React, { useEffect, useState } from 'react';
import { StyleSheet, Switch, Text, TextInput, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchTradingSettings, updateTradingSettings } from '@/services/trade';
import { ApiError } from '@/services/api/errors';
import { TradingSettings, TradingSettingsUpdate } from '@/models/TradeBatch';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency } from '@/helpers/formatters';
import { confirmAction } from '@/helpers/confirm';

/** Whole dollars or cents only: "2500", "2500.5", "2500.50". */
const MONEY = /^\d{1,9}(\.\d{1,2})?$/;

function toInput(value: string): string {
  const n = Number(value);
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}

export default function TradingSettingsScreen() {
  const qc = useQueryClient();
  const [perOrder, setPerOrder] = useState('');
  const [daily, setDaily] = useState('');
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const { data: settings, isLoading, isError, refetch } = useQuery({
    queryKey: ['trading-settings'],
    queryFn: fetchTradingSettings,
  });

  useEffect(() => {
    if (settings) {
      setPerOrder(toInput(settings.per_order_limit));
      setDaily(toInput(settings.daily_limit));
    }
  }, [settings]);

  const mutation = useMutation({
    mutationFn: (update: TradingSettingsUpdate) => updateTradingSettings(update),
    onSuccess: (data: TradingSettings) => {
      qc.setQueryData(['trading-settings'], data);
      setToast({ message: 'Saved.', variant: 'success' });
    },
    onError: (e: unknown) => {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
      setToast({ message: e instanceof ApiError ? e.userMessage : 'Could not save.', variant: 'error' });
    },
  });

  if (isLoading) {
    return (
      <Screen title="Trading">
        <View style={{ gap: spacing.md }}>
          <Skeleton height={84} rounded={radius.lg} />
          <Skeleton height={150} rounded={radius.lg} />
        </View>
      </Screen>
    );
  }

  if (isError || !settings) {
    return (
      <Screen title="Trading">
        <EmptyState
          icon="cloud-offline-outline"
          title="Couldn't load your trading settings"
          action={<PrimaryButton title="Try again" variant="secondary" onPress={() => refetch()} />}
        />
      </Screen>
    );
  }

  const maxPerOrder = Number(settings.max_per_order_limit);
  const maxDaily = Number(settings.max_daily_limit);
  const perOrderNum = Number(perOrder);
  const dailyNum = Number(daily);

  let limitError: string | null = null;
  if (!MONEY.test(perOrder) || perOrderNum <= 0) limitError = 'Enter a per-order limit above $0.';
  else if (!MONEY.test(daily) || dailyNum <= 0) limitError = 'Enter a daily limit above $0.';
  else if (perOrderNum > maxPerOrder) limitError = `The per-order limit can be at most ${formatCurrency(maxPerOrder)}.`;
  else if (dailyNum > maxDaily) limitError = `The daily limit can be at most ${formatCurrency(maxDaily)}.`;
  else if (perOrderNum > dailyNum) limitError = "The per-order limit can't be more than the daily limit.";

  const limitsChanged =
    perOrderNum !== Number(settings.per_order_limit) || dailyNum !== Number(settings.daily_limit);

  async function toggleLive(next: boolean) {
    if (!next) {
      mutation.mutate({ live_trading_enabled: false });
      return;
    }
    const ok = await confirmAction({
      title: 'Turn on live trading?',
      message:
        'Orders you approve will be sent to your real brokerage accounts with real money. ' +
        'Each batch still needs your swipe, Face ID and password, and your limits below still apply.',
      confirmText: 'Turn on',
    });
    if (ok) mutation.mutate({ live_trading_enabled: true });
  }

  function saveLimits() {
    if (limitError || !limitsChanged) return;
    mutation.mutate({ per_order_limit: perOrderNum.toFixed(2), daily_limit: dailyNum.toFixed(2) });
  }

  return (
    <>
      <Screen
        title="Trading"
        subtitle="Nothing is ever traded without your approval of each batch."
        keyboard
        footer={
          limitsChanged ? (
            <PrimaryButton
              title="Save limits"
              onPress={saveLimits}
              disabled={!!limitError}
              loading={mutation.isPending}
            />
          ) : undefined
        }
      >
        <Reveal delay={40}>
          <ListGroup>
            <View style={styles.row}>
              <View style={{ flex: 1 }}>
                <View style={styles.labelRow}>
                  <Text style={styles.label}>Live trading</Text>
                  <Badge
                    label={settings.live_trading_enabled ? 'On' : 'Off'}
                    tone={settings.live_trading_enabled ? 'success' : 'neutral'}
                  />
                </View>
                <Text style={styles.help}>
                  {settings.live_trading_enabled
                    ? 'Approved orders go to your real brokerage accounts.'
                    : 'Real-money orders are blocked, even after you approve them.'}
                </Text>
              </View>
              <Switch
                value={settings.live_trading_enabled}
                onValueChange={toggleLive}
                disabled={mutation.isPending}
                trackColor={{ true: colors.success, false: colors.surfacePressed }}
                ios_backgroundColor={colors.surfacePressed}
                accessibilityLabel="Live trading"
              />
            </View>
          </ListGroup>
        </Reveal>

        <Reveal delay={65}>
          <ListGroup>
            <View style={styles.row}>
              <View style={{ flex: 1 }}>
                <View style={styles.labelRow}>
                  <Text style={styles.label}>Simulated trading</Text>
                  <Badge
                    label={settings.sim_trading_enabled ? 'On' : 'Off'}
                    tone={settings.sim_trading_enabled ? 'accent' : 'neutral'}
                  />
                </View>
                <Text style={styles.help}>
                  {settings.sim_trading_enabled
                    ? 'You can link the Simulated (Test) brokerage. Its orders use no real money.'
                    : 'The Simulated (Test) brokerage is off for your account. An admin can turn it on.'}
                </Text>
              </View>
            </View>
          </ListGroup>
        </Reveal>

        <Reveal delay={90}>
          <SectionLabel>Limits</SectionLabel>
          <ListGroup>
            <LimitInput
              label="Per order"
              help={`No single order above this. Up to ${formatCurrency(maxPerOrder)}.`}
              value={perOrder}
              onChange={setPerOrder}
            />
            <LimitInput
              label="Per day"
              help={`Total of all orders in one day (UTC). Up to ${formatCurrency(maxDaily)}.`}
              value={daily}
              onChange={setDaily}
            />
          </ListGroup>
          {limitsChanged && limitError && <Text style={styles.error}>{limitError}</Text>}
        </Reveal>

        <Reveal delay={140}>
          <View style={styles.note}>
            <Ionicons name="lock-closed-outline" size={14} color={colors.textMuted} />
            <Text style={styles.noteText}>Changing these asks for your password.</Text>
          </View>
        </Reveal>
      </Screen>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

function LimitInput({
  label,
  help,
  value,
  onChange,
}: {
  label: string;
  help: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.row}>
      <View style={{ flex: 1 }}>
        <Text style={styles.label}>{label}</Text>
        <Text style={styles.help}>{help}</Text>
      </View>
      <View style={[styles.inputWrap, focused && { borderColor: colors.accent }]}>
        <Text style={styles.dollar}>$</Text>
        <TextInput
          style={styles.input}
          value={value}
          onChangeText={(t) => onChange(t.replace(/[^0-9.]/g, ''))}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          keyboardType="decimal-pad"
          keyboardAppearance="dark"
          selectionColor={colors.accent}
          accessibilityLabel={`${label} limit in dollars`}
          maxLength={12}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, padding: spacing.md, minHeight: 64 },
  labelRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  label: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  help: { ...typography.caption, color: colors.textMuted, marginTop: 3, lineHeight: 18 },
  inputWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surfaceRaised,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.sm + 4,
    minWidth: 124,
  },
  dollar: { ...typography.body, color: colors.textMuted },
  input: {
    ...typography.body,
    ...typography.number,
    color: colors.textPrimary,
    paddingVertical: 10,
    flex: 1,
    textAlign: 'right',
  },
  error: { ...typography.caption, color: colors.danger, marginTop: spacing.sm, marginLeft: spacing.xs },
  note: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.lg, paddingHorizontal: spacing.xs },
  noteText: { ...typography.caption, color: colors.textMuted, flex: 1, lineHeight: 18 },
});
