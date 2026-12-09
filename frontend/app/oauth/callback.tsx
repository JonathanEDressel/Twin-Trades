import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, Easing, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { completeRedirect } from '@/services/brokerageConnect';
import { getPendingJoin, setPendingJoin } from '@/services/joinContext';
import { LogoMark } from '@/components/brand/LogoMark';
import { Reveal } from '@/components/ui/Reveal';
import { colors, spacing, typography } from '@/helpers/designTokens';
import { prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

/**
 * Landing route for twintrades://oauth/callback when the redirect arrives as a
 * deep link. A link that doesn't answer a connection this device started is
 * ignored: nothing is sent to the server.
 */
export default function OAuthCallbackScreen() {
  const params = useLocalSearchParams<{ code?: string; state?: string }>();
  const [error, setError] = useState<string | null>(null);
  const pulse = useRef(new Animated.Value(1)).current;

  useEffect(() => {
    if (prefersReducedMotion()) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 0.55, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: NATIVE_DRIVER }),
        Animated.timing(pulse, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: NATIVE_DRIVER }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, []);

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
          <Reveal style={styles.center}>
            <View style={styles.errorIcon}>
              <Ionicons name="close" size={28} color={colors.danger} />
            </View>
            <Text style={styles.title}>Couldn't connect</Text>
            <Text style={styles.message}>{error}</Text>
            <Text style={styles.hint}>Taking you back…</Text>
          </Reveal>
        ) : (
          <>
            <Animated.View style={{ opacity: pulse }}>
              <LogoMark size={72} />
            </Animated.View>
            <Text style={styles.title}>Connecting your brokerage</Text>
            <ActivityIndicator color={colors.textMuted} style={{ marginTop: spacing.md }} />
          </>
        )}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: spacing.lg },
  title: { ...typography.headline, color: colors.textPrimary, marginTop: spacing.lg, textAlign: 'center' },
  message: { ...typography.callout, color: colors.textSecondary, marginTop: spacing.sm, textAlign: 'center', lineHeight: 21 },
  hint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.md },
  errorIcon: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: colors.dangerSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
