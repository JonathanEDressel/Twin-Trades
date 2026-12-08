import React, { useState } from 'react';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { fetchBrokerageConnections, disconnectBrokerage, fetchAvailableBrokerages } from '@/services/brokerage';
import { connectBrokerage, ConnectError, enableTrading } from '@/services/brokerageConnect';
import { ApiError } from '@/services/api/errors';
import { BrokerageConnection } from '@/models/Brokerage';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

function connectionName(b: BrokerageConnection): string {
  if (b.brokerage_name) return `${b.brokerage_name}${b.account_number_masked ? ` ${b.account_number_masked}` : ''}`;
  if (b.brokerage_slug === 'simulated') return 'Simulated (Test)';
  return b.brokerage_slug.charAt(0).toUpperCase() + b.brokerage_slug.slice(1);
}

export default function BrokeragesScreen() {
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const {
    data: brokerages = [],
    refetch: refetchBrokerages,
    isLoading,
  } = useQuery({
    queryKey: ['brokerage-connections'],
    queryFn: fetchBrokerageConnections,
  });

  const { data: availableSlugs = [] } = useQuery({
    queryKey: ['brokerage-available'],
    queryFn: fetchAvailableBrokerages,
  });

  async function handleConnect(slug: string) {
    // Fidelity has no OAuth: its own screen takes the login and seals it with this phone's key.
    if (slug === 'fidelity') {
      router.push('/settings/fidelity');
      return;
    }
    setLoading(true);
    try {
      const outcome = await connectBrokerage(slug);
      await refetchBrokerages();
      if (outcome === 'connected') setToast({ message: 'Brokerage accounts updated.', variant: 'success' });
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
      const message =
        e instanceof ConnectError || e instanceof ApiError ? e.message : 'Could not connect the brokerage.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleEnableTrading(connection: BrokerageConnection) {
    setLoading(true);
    try {
      await enableTrading(connection.id);
      const { data } = await refetchBrokerages();
      const now = data?.find((b) => b.id === connection.id);
      setToast(
        now?.can_trade
          ? { message: 'Trading is on for this account.', variant: 'success' }
          : { message: 'This account is still read-only. Your brokerage may not offer trading here yet.', variant: 'error' },
      );
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
      setToast({ message: e instanceof ApiError || e instanceof ConnectError ? e.message : 'Could not reconnect.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleDisconnect(connection: BrokerageConnection) {
    Alert.alert('Disconnect', `Disconnect ${connectionName(connection)}?`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Disconnect',
        style: 'destructive',
        onPress: async () => {
          try {
            await disconnectBrokerage(connection.id);
            refetchBrokerages();
          } catch (e) {
            if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
            setToast({ message: 'Failed to disconnect brokerage.', variant: 'error' });
          }
        },
      },
    ]);
  }

  const connectedSlugs = new Set(brokerages.map((b) => b.brokerage_slug));
  // SnapTrade (and Fidelity, to link more accounts) stay available.
  const unconnectedSlugs = availableSlugs.filter(
    (slug) => slug === 'snaptrade' || slug === 'fidelity' || !connectedSlugs.has(slug),
  );

  function connectTitle(slug: string): string {
    if (slug === 'snaptrade') return brokerages.length > 0 ? 'Connect another account' : 'Connect a brokerage account';
    if (slug === 'fidelity') return connectedSlugs.has('fidelity') ? 'Link Fidelity again' : 'Connect Fidelity (trading)';
    return `Connect ${slug.charAt(0).toUpperCase() + slug.slice(1)}`;
  }

  return (
    <>
      <Screen title="Brokerages" subtitle="Accounts Twin Trades can place your approved orders in.">
        {isLoading ? (
          <View style={{ gap: spacing.sm + 4 }}>
            <Skeleton height={64} rounded={radius.lg} />
            <Skeleton height={64} rounded={radius.lg} />
          </View>
        ) : brokerages.length > 0 ? (
          <Reveal delay={40}>
            <ListGroup>
              {brokerages.map((b) => (
                <View key={b.id}>
                  <View style={styles.row}>
                    <View style={styles.icon}>
                      <Ionicons name="business-outline" size={18} color={colors.textSecondary} />
                    </View>
                    <View style={{ flex: 1 }}>
                      <Text style={styles.name} numberOfLines={1}>
                        {connectionName(b)}
                      </Text>
                      {b.account_name ? (
                        <Text style={styles.sub} numberOfLines={1}>
                          {b.account_name}
                        </Text>
                      ) : null}
                    </View>
                    <Badge
                      label={b.can_trade === false ? 'Read-only' : 'Connected'}
                      tone={b.can_trade === false ? 'warning' : 'success'}
                    />
                  </View>
                  {b.can_trade === false && (
                    <View style={styles.readOnly}>
                      <Text style={styles.readOnlyText}>Holdings show here, but orders can't be placed.</Text>
                      {b.brokerage_slug === 'snaptrade' && (
                        <Pressable onPress={() => handleEnableTrading(b)} hitSlop={8} accessibilityRole="button">
                          <Text style={styles.enable}>Enable trading</Text>
                        </Pressable>
                      )}
                    </View>
                  )}
                  <Pressable
                    onPress={() => handleDisconnect(b)}
                    hitSlop={6}
                    style={styles.disconnect}
                    accessibilityRole="button"
                    accessibilityLabel={`Disconnect ${connectionName(b)}`}
                  >
                    <Text style={styles.disconnectText}>Disconnect</Text>
                  </Pressable>
                </View>
              ))}
            </ListGroup>
          </Reveal>
        ) : (
          <EmptyState
            icon="link-outline"
            title="No brokerages connected"
            message="Connect an account so approved orders have somewhere to go."
          />
        )}

        {unconnectedSlugs.length > 0 && (
          <Reveal delay={100}>
            <SectionLabel>Connect</SectionLabel>
            <ListGroup>
              {unconnectedSlugs.map((slug) => (
                <ListRow
                  key={slug}
                  icon="add-circle-outline"
                  iconColor={colors.accent}
                  title={connectTitle(slug)}
                  subtitle={slug === 'fidelity' ? 'Your login stays locked to this iPhone' : undefined}
                  onPress={() => handleConnect(slug)}
                />
              ))}
            </ListGroup>
          </Reveal>
        )}
      </Screen>
      {loading && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4, paddingHorizontal: spacing.md, paddingTop: 14 },
  icon: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  name: { ...typography.body, color: colors.textPrimary },
  sub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  readOnly: { paddingLeft: 60, paddingRight: spacing.md, paddingTop: spacing.sm, gap: 6 },
  readOnlyText: { ...typography.caption, color: colors.textMuted, lineHeight: 18 },
  enable: { ...typography.caption, color: colors.accent, fontWeight: '700' },
  disconnect: { paddingLeft: 60, paddingTop: spacing.sm, paddingBottom: 14, alignSelf: 'flex-start' },
  disconnectText: { ...typography.caption, color: colors.danger, fontWeight: '600' },
});
