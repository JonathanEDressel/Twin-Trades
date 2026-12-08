import React, { useState } from 'react';
import {
  Alert,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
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
import { colors, spacing, typography, radius, shadow } from '@/helpers/designTokens';

function ScreenHeader({ title }: { title: string }) {
  return (
    <View style={headerStyles.row}>
      <TouchableOpacity onPress={() => router.back()} hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}>
        <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
      </TouchableOpacity>
      <Text style={headerStyles.title}>{title}</Text>
      <View style={{ width: 24 }} />
    </View>
  );
}

export default function BrokeragesScreen() {
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const { data: brokerages = [], refetch: refetchBrokerages } = useQuery({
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
          : { message: "This account is still read-only. Your brokerage may not offer trading here yet.", variant: 'error' },
      );
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
      setToast({ message: e instanceof ApiError || e instanceof ConnectError ? e.message : 'Could not reconnect.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleDisconnect(connection: BrokerageConnection) {
    Alert.alert('Disconnect', `Disconnect from ${connection.brokerage_slug}?`, [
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
  // SnapTrade stays available so users can link additional brokerage accounts.
  const unconnectedSlugs = availableSlugs.filter(
    (slug) => slug === 'snaptrade' || slug === 'fidelity' || !connectedSlugs.has(slug)
  );

  return (
    <SafeAreaView style={styles.safe}>
      {loading && <LoadingOverlay />}
      <ScrollView contentContainerStyle={styles.scroll}>
        <ScreenHeader title="Brokerage Connections" />

        {brokerages.length > 0 && (
          <View style={styles.card}>
            {brokerages.map((b, i) => (
              <View key={b.id}>
                <View style={styles.brokerageRow}>
                  <Ionicons name="checkmark-circle" size={20} color={colors.success} />
                  <Text style={styles.brokerageSlug}>
                    {b.brokerage_name
                      ? `${b.brokerage_name}${b.account_number_masked ? ` ${b.account_number_masked}` : ''}`
                      : b.brokerage_slug === 'simulated'
                        ? 'Simulated (Test)'
                        : b.brokerage_slug.charAt(0).toUpperCase() + b.brokerage_slug.slice(1)}
                  </Text>
                  <TouchableOpacity onPress={() => handleDisconnect(b)}>
                    <Text style={styles.disconnectText}>Disconnect</Text>
                  </TouchableOpacity>
                </View>
                {b.can_trade === false && (
                  <View style={styles.readOnlyRow}>
                    <Text style={styles.readOnlyText}>
                      Read-only: holdings show here, but orders can't be placed.
                    </Text>
                    {b.brokerage_slug === 'snaptrade' && (
                      <TouchableOpacity onPress={() => handleEnableTrading(b)} accessibilityRole="button">
                        <Text style={styles.enableText}>Enable trading</Text>
                      </TouchableOpacity>
                    )}
                  </View>
                )}
                {i < brokerages.length - 1 && <View style={styles.divider} />}
              </View>
            ))}
          </View>
        )}

        {unconnectedSlugs.length > 0 && (
          <View style={styles.connectSection}>
            <Text style={styles.sectionLabel}>Connect a Brokerage</Text>
            {unconnectedSlugs.map((slug) => {
              const title =
                slug === 'snaptrade'
                  ? brokerages.length > 0
                    ? 'Connect Another Account'
                    : 'Connect a Brokerage Account'
                  : slug === 'fidelity'
                    ? connectedSlugs.has('fidelity')
                      ? 'Link Fidelity Again'
                      : 'Connect Fidelity (Trading)'
                    : `Connect ${slug.charAt(0).toUpperCase() + slug.slice(1)}`;
              return (
                <PrimaryButton
                  key={slug}
                  title={title}
                  variant="ghost"
                  onPress={() => handleConnect(slug)}
                  style={styles.btn}
                />
              );
            })}
          </View>
        )}

        {brokerages.length === 0 && (
          <View style={styles.emptyWrap}>
            <Ionicons name="link-outline" size={40} color={colors.textMuted} />
            <Text style={styles.emptyText}>No brokerages connected yet.</Text>
          </View>
        )}
      </ScrollView>

      {toast && (
        <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
      )}
    </SafeAreaView>
  );
}

const headerStyles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.lg,
  },
  title: { ...typography.headline, color: colors.textPrimary },
});

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  scroll: { padding: spacing.md, paddingBottom: spacing.xl },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
    ...shadow.card,
  },
  brokerageRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: spacing.md,
    paddingHorizontal: spacing.md,
    gap: spacing.sm,
  },
  brokerageSlug: { flex: 1, ...typography.body, color: colors.textPrimary },
  disconnectText: { ...typography.body, color: colors.danger, fontWeight: '600' },
  readOnlyRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingBottom: spacing.md,
    marginTop: -spacing.xs,
  },
  readOnlyText: { ...typography.caption, color: colors.textMuted, flex: 1 },
  enableText: { ...typography.caption, color: colors.accent, fontWeight: '700' },
  divider: { height: 1, backgroundColor: colors.border },
  connectSection: { marginTop: spacing.lg },
  sectionLabel: {
    ...typography.headline,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    fontSize: 12,
    marginBottom: spacing.sm,
  },
  btn: { marginTop: spacing.sm },
  emptyWrap: { alignItems: 'center', paddingTop: spacing.xl, gap: spacing.sm },
  emptyText: { ...typography.body, color: colors.textMuted },
});
