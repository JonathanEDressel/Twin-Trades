import React, { useState } from 'react';
import { StyleSheet, Switch, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchTradingSettings, updateTradingSettings } from '@/services/trade';
import { ApiError } from '@/services/api/errors';
import { TradingSettings, TradingSettingsUpdate } from '@/models/TradeBatch';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { Screen } from '@/components/ui/Screen';
import { ListGroup } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { confirmAction } from '@/helpers/confirm';

export default function TradingSettingsScreen() {
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const { data: settings, isLoading, isError, refetch } = useQuery({
    queryKey: ['trading-settings'],
    queryFn: fetchTradingSettings,
  });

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

  async function toggleLive(next: boolean) {
    if (!next) {
      mutation.mutate({ live_trading_enabled: false });
      return;
    }
    const ok = await confirmAction({
      title: 'Turn on live trading?',
      message:
        'Orders you approve will be sent to your real brokerage accounts with real money. ' +
        'Each batch still needs your swipe, Face ID and password.',
      confirmText: 'Turn on',
    });
    if (ok) mutation.mutate({ live_trading_enabled: true });
  }

  return (
    <>
      <Screen
        title="Trading"
        subtitle="Nothing is ever traded without your approval of each batch."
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
          <View style={styles.note}>
            <Ionicons name="lock-closed-outline" size={14} color={colors.textMuted} />
            <Text style={styles.noteText}>Turning live trading on asks for your password.</Text>
          </View>
        </Reveal>
      </Screen>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, padding: spacing.md, minHeight: 64 },
  labelRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  label: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  help: { ...typography.caption, color: colors.textMuted, marginTop: 3, lineHeight: 18 },
  note: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.lg, paddingHorizontal: spacing.xs },
  noteText: { ...typography.caption, color: colors.textMuted, flex: 1, lineHeight: 18 },
});
