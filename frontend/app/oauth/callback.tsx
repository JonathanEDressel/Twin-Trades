import React, { useEffect, useState } from 'react';
import { ActivityIndicator, SafeAreaView, StyleSheet, Text, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { completeRedirect } from '@/services/brokerageConnect';
import { getPendingJoin, setPendingJoin } from '@/services/joinContext';
import { colors, spacing, typography } from '@/helpers/designTokens';

/**
 * Landing route for twintrades://oauth/callback when the redirect arrives as a
 * deep link. A link that doesn't answer a connection this device started is
 * ignored: nothing is sent to the server.
 */
export default function OAuthCallbackScreen() {
  const params = useLocalSearchParams<{ code?: string; state?: string }>();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        await completeRedirect({ code: params.code, state: params.state });
        if (!cancelled) goBack();
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error && e.message ? e.message : 'Could not connect the brokerage.');
        setTimeout(goBack, 2500);
      }
    })();
    return () => {
      cancelled = true;
    };
    // Run once for the link that opened this screen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function goBack() {
    const portfolioId = getPendingJoin();
    setPendingJoin(null);
    if (portfolioId != null) router.replace(`/join/${portfolioId}`);
    else router.replace('/(app)/settings/brokerages');
  }

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.center}>
        {error ? (
          <Text style={styles.error}>{error}</Text>
        ) : (
          <>
            <ActivityIndicator size="large" color={colors.accent} />
            <Text style={styles.message}>Connecting your brokerage…</Text>
          </>
        )}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: spacing.lg },
  message: { ...typography.body, color: colors.textMuted, marginTop: spacing.md },
  error: { ...typography.body, color: colors.danger, textAlign: 'center' },
});
