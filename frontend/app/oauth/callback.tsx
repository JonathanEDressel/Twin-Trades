import React, { useEffect, useState } from 'react';
import { ActivityIndicator, SafeAreaView, StyleSheet, Text, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { handleOAuthCallback, syncSnapTradeAccounts } from '@/services/brokerage';
import { getPendingJoin, setPendingJoin, getPendingSlug, setPendingSlug } from '@/services/joinContext';
import { Toast } from '@/components/ui/Toast';
import { colors, spacing, typography } from '@/helpers/designTokens';

export default function OAuthCallbackScreen() {
  const params = useLocalSearchParams<{ code: string; state: string; slug: string }>();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    processCallback();
  }, []);

  async function processCallback() {
    const { code, state } = params;
    // Webull (and other brokerages) only return `code` and `state` in the redirect.
    // Fall back to the slug stored before the OAuth redirect was opened.
    const slug = params.slug ?? getPendingSlug() ?? '';
    setPendingSlug(null);

    // SnapTrade's hosted portal returns with no code/state — instead we pull the
    // newly connected account(s) from SnapTrade and persist them.
    const isSnapTrade = slug === 'snaptrade';

    if (!isSnapTrade && (!code || !state || !slug)) {
      setError('Invalid callback parameters.');
      return;
    }
    try {
      if (isSnapTrade) {
        await syncSnapTradeAccounts();
      } else {
        await handleOAuthCallback({ code, state, brokerage_slug: slug });
      }

      // If the user was mid-way through a portfolio join flow, return them there.
      const pendingPortfolioId = getPendingJoin();
      if (pendingPortfolioId != null) {
        setPendingJoin(null);
        router.replace(`/join/${pendingPortfolioId}`);
      } else {
        router.replace('/(app)/(tabs)/settings');
      }
    } catch {
      setError('Failed to connect brokerage. Please try again.');
      setTimeout(() => {
        const pendingPortfolioId = getPendingJoin();
        if (pendingPortfolioId != null) {
          setPendingJoin(null);
          router.replace(`/join/${pendingPortfolioId}`);
        } else {
          router.replace('/(app)/(tabs)/settings');
        }
      }, 2500);
    }
  }

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.center}>
        {!error ? (
          <>
            <ActivityIndicator size="large" color={colors.accent} />
            <Text style={styles.message}>Connecting your brokerage…</Text>
          </>
        ) : null}
      </View>
      {error && (
        <Toast message={error} variant="error" visible onHide={() => {}} />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: spacing.lg },
  message: { ...typography.body, color: colors.textMuted, marginTop: spacing.md },
});
