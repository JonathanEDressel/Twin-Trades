import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useQuery } from '@tanstack/react-query';
import { logout } from '@/services/auth';
import { disconnectIAP } from '@/services/iap';
import { fetchEntitlement } from '@/services/subscription';
import { BASE_URL } from '@/services/api/client';
import { useAuthStore } from '@/stores/authStore';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { Reveal } from '@/components/ui/Reveal';
import { colors, spacing, typography } from '@/helpers/designTokens';

export default function AccountTab() {
  const { user, clearAuth } = useAuthStore();
  const [loading, setLoading] = useState(false);
  const { data: entitlement } = useQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement });

  const isAdmin = user?.role === 'admin' || user?.role === 'ultimate_admin';
  const displayName = user?.display_name ?? user?.username ?? '';
  const planLabel = entitlement?.exempt
    ? 'Complimentary'
    : entitlement?.active
      ? entitlement.tier_name ?? 'Active'
      : 'No plan';

  async function handleLogout() {
    setLoading(true);
    try {
      await logout();
    } catch {
      // Tokens are already cleared on this device; the server session expires on its own.
    } finally {
      await disconnectIAP();
      clearAuth();
      setLoading(false);
      router.replace('/(auth)/login');
    }
  }

  return (
    <>
      <Screen tab title="Account">
        <Reveal delay={40}>
          <View style={styles.profile}>
            <View style={styles.avatar}>
              <Text style={styles.initial}>{displayName.charAt(0).toUpperCase() || '?'}</Text>
            </View>
            <View style={styles.profileText}>
              <Text style={styles.name} numberOfLines={1}>
                {displayName}
              </Text>
              <Text style={styles.email} numberOfLines={1}>
                {user?.email ?? ''}
              </Text>
            </View>
            {entitlement ? (
              <Badge
                label={planLabel}
                tone={entitlement.active || entitlement.exempt ? (entitlement.over_limit > 0 ? 'warning' : 'success') : 'neutral'}
              />
            ) : null}
          </View>
        </Reveal>

        <Reveal delay={90}>
          <SectionLabel>Portfolio & plan</SectionLabel>
          <ListGroup>
            <ListRow
              icon="card-outline"
              title="Subscription"
              value={planLabel}
              onPress={() => router.push('/(app)/settings/subscription')}
            />
          </ListGroup>
        </Reveal>

        <Reveal delay={140}>
          <SectionLabel>Brokerages & trading</SectionLabel>
          <ListGroup>
            <ListRow
              icon="link-outline"
              title="Brokerage accounts"
              onPress={() => router.push('/(app)/settings/brokerages')}
            />
            <ListRow
              icon="speedometer-outline"
              title="Trading"
              subtitle={user?.sim_trading_enabled ? 'Live and simulated trading' : 'Live trading'}
              onPress={() => router.push('/(app)/settings/trading')}
            />
          </ListGroup>
        </Reveal>

        <Reveal delay={190}>
          <SectionLabel>Security</SectionLabel>
          <ListGroup>
            <ListRow icon="person-outline" title="Profile" onPress={() => router.push('/(app)/settings/profile')} />
            <ListRow icon="key-outline" title="Change password" onPress={() => router.push('/change-password')} />
          </ListGroup>
        </Reveal>

        {isAdmin && (
          <Reveal delay={240}>
            <SectionLabel>Admin</SectionLabel>
            <ListGroup>
              <ListRow
                icon="shield-checkmark-outline"
                iconColor={colors.accent}
                title="Admin dashboard"
                onPress={() => router.push('/(app)/admin')}
              />
            </ListGroup>
          </Reveal>
        )}

        <Reveal delay={265}>
          <SectionLabel>About</SectionLabel>
          <ListGroup>
            <ListRow
              icon="document-text-outline"
              title="Privacy policy"
              onPress={() => WebBrowser.openBrowserAsync(`${BASE_URL}/legal/privacy`).catch(() => undefined)}
            />
          </ListGroup>
        </Reveal>

        <Reveal delay={290} style={{ marginTop: spacing.lg }}>
          <ListGroup>
            <ListRow icon="log-out-outline" title="Sign out" destructive chevron={false} onPress={handleLogout} />
            <ListRow
              icon="trash-outline"
              title="Delete account"
              destructive
              onPress={() => router.push('/(app)/settings/account')}
            />
          </ListGroup>
        </Reveal>
      </Screen>
      {loading && <LoadingOverlay />}
    </>
  );
}

const styles = StyleSheet.create({
  profile: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginBottom: spacing.sm },
  avatar: {
    width: 56,
    height: 56,
    borderRadius: 28,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  initial: { fontSize: 22, fontWeight: '700', color: colors.accent },
  profileText: { flex: 1 },
  name: { ...typography.headline, color: colors.textPrimary },
  email: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
});
