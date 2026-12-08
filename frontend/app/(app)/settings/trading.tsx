import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  KeyboardAvoidingView,
  Platform,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchTradingSettings, updateTradingSettings } from '@/services/trade';
import { ApiError } from '@/services/api/errors';
import { TradingSettings, TradingSettingsUpdate } from '@/models/TradeBatch';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { colors, radius, shadow, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency } from '@/helpers/formatters';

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
      <SafeAreaView style={styles.safe}>
        <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />
      </SafeAreaView>
    );
  }

  if (isError || !settings) {
    return (
      <SafeAreaView style={styles.safe}>
        <Header />
        <View style={styles.center}>
          <Text style={styles.muted}>Couldn't load your trading settings.</Text>
          <PrimaryButton title="Try again" onPress={() => refetch()} style={{ marginTop: spacing.md }} />
        </View>
      </SafeAreaView>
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

  function toggleLive(next: boolean) {
    if (!next) {
      mutation.mutate({ live_trading_enabled: false });
      return;
    }
    Alert.alert(
      'Turn on live trading?',
      'Orders you approve will be sent to your real brokerage accounts with real money. ' +
        'Each batch still needs your swipe, Face ID and password, and your limits below still apply.',
      [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Turn on', onPress: () => mutation.mutate({ live_trading_enabled: true }) },
      ],
    );
  }

  function saveLimits() {
    if (limitError || !limitsChanged) return;
    mutation.mutate({ per_order_limit: perOrderNum.toFixed(2), daily_limit: dailyNum.toFixed(2) });
  }

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
          <Header />

          <View style={styles.card}>
            <View style={styles.switchRow}>
              <View style={{ flex: 1 }}>
                <Text style={styles.label}>Live trading</Text>
                <Text style={styles.help}>
                  {settings.live_trading_enabled
                    ? 'On. Approved orders go to your real brokerage accounts.'
                    : 'Off. Real-money orders are blocked, even after you approve them.'}
                </Text>
              </View>
              <Switch
                value={settings.live_trading_enabled}
                onValueChange={toggleLive}
                disabled={mutation.isPending}
                trackColor={{ true: colors.success, false: colors.border }}
                accessibilityLabel="Live trading"
              />
            </View>
          </View>

          <Text style={styles.section}>Limits</Text>
          <View style={styles.card}>
            <LimitInput
              label="Per order"
              help="No single order can be larger than this."
              value={perOrder}
              onChange={setPerOrder}
            />
            <View style={styles.divider} />
            <LimitInput
              label="Per day"
              help="Total of all orders sent in one day (UTC)."
              value={daily}
              onChange={setDaily}
            />
          </View>
          {limitsChanged && limitError && <Text style={styles.error}>{limitError}</Text>}

          <PrimaryButton
            title="Save limits"
            onPress={saveLimits}
            disabled={!limitsChanged || !!limitError}
            loading={mutation.isPending}
            style={{ marginTop: spacing.lg }}
          />

          <View style={styles.note}>
            <Ionicons name="lock-closed-outline" size={14} color={colors.textMuted} />
            <Text style={styles.noteText}>
              Changing these asks for your password. Twin Trades never trades without your approval of each batch.
            </Text>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </SafeAreaView>
  );
}

function Header() {
  return (
    <View style={styles.header}>
      <TouchableOpacity onPress={() => router.back()} hitSlop={12} accessibilityLabel="Back">
        <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
      </TouchableOpacity>
      <Text style={styles.title}>Trading</Text>
      <View style={{ width: 24 }} />
    </View>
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
  return (
    <View style={styles.limitRow}>
      <View style={{ flex: 1 }}>
        <Text style={styles.label}>{label}</Text>
        <Text style={styles.help}>{help}</Text>
      </View>
      <View style={styles.inputWrap}>
        <Text style={styles.dollar}>$</Text>
        <TextInput
          style={styles.input}
          value={value}
          onChangeText={(t) => onChange(t.replace(/[^0-9.]/g, ''))}
          keyboardType="decimal-pad"
          accessibilityLabel={`${label} limit in dollars`}
          maxLength={12}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  container: { padding: spacing.md, paddingBottom: spacing.xl },
  center: { alignItems: 'center', padding: spacing.lg },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.lg,
  },
  title: { ...typography.headline, color: colors.textPrimary },
  section: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginTop: spacing.lg,
    marginBottom: spacing.sm,
    marginLeft: spacing.xs,
  },
  card: { backgroundColor: colors.card, borderRadius: radius.md, padding: spacing.md, ...shadow.card },
  switchRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  limitRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: colors.border, marginVertical: spacing.md },
  label: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  help: { ...typography.caption, color: colors.textMuted, marginTop: 2, lineHeight: 18 },
  inputWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm,
    minWidth: 120,
  },
  dollar: { ...typography.body, color: colors.textMuted },
  input: { ...typography.body, color: colors.textPrimary, paddingVertical: spacing.sm, flex: 1, textAlign: 'right' },
  error: { ...typography.caption, color: colors.danger, marginTop: spacing.sm, marginLeft: spacing.xs },
  muted: { ...typography.body, color: colors.textMuted },
  note: { flexDirection: 'row', gap: spacing.xs, marginTop: spacing.lg, paddingHorizontal: spacing.xs },
  noteText: { ...typography.caption, color: colors.textMuted, flex: 1, lineHeight: 18 },
});
