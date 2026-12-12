import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { fetchTradingSettings } from '@/services/trade';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Screen } from '@/components/ui/Screen';
import { ListGroup } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { unlockMethod } from '@/helpers/platformCopy';

/** Read-only: live trading is on for everyone and only a site admin turns it off;
 * simulated trading is also an admin's call. */
export default function TradingSettingsScreen() {

  const { data: settings, isLoading, isError, refetch } = useQuery({
    queryKey: ['trading-settings'],
    queryFn: fetchTradingSettings,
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

  return (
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
                    ? `Orders you approve go to your real brokerage accounts. Each batch still needs your swipe and ${unlockMethod}.`
                    : 'Turned off for your account by Twin Trades: real-money orders are blocked, even after you approve them.'}
                </Text>
              </View>
            </View>
          </ListGroup>
        </Reveal>

        {/* Simulated trading is shown only to users an admin turned it on for. */}
        {settings.sim_trading_enabled ? (
          <Reveal delay={65}>
            <ListGroup>
              <View style={styles.row}>
                <View style={{ flex: 1 }}>
                  <View style={styles.labelRow}>
                    <Text style={styles.label}>Simulated trading</Text>
                    <Badge label="On" tone="accent" />
                  </View>
                  <Text style={styles.help}>
                    You can link the Simulated (Test) brokerage. Its orders use no real money.
                  </Text>
                </View>
              </View>
            </ListGroup>
          </Reveal>
        ) : null}

        <Reveal delay={90}>
          <View style={styles.note}>
            <Ionicons name="lock-closed-outline" size={14} color={colors.textMuted} />
            <Text style={styles.noteText}>Managed by Twin Trades. Contact support to change it.</Text>
          </View>
        </Reveal>
    </Screen>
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
