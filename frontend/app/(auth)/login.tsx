/**
 * Sign in.
 *
 * The intro: the mark builds itself in the middle of the screen (arcs draw, the twin
 * T's meet, the candles rise), then glides up into place while the form rises in
 * beneath it. It plays in full once per launch; after a sign-out the screen just
 * settles in. A tap skips it, and Reduce Motion shows everything at once.
 */
import React, { useEffect, useRef, useState } from 'react';
import {
  Animated,
  Dimensions,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { login } from '@/services/auth';
import { fetchMe } from '@/services/user';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { Toast } from '@/components/ui/Toast';
import { AnimatedLogoMark } from '@/components/brand/LogoMark';
import { colors, layout, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';
import { validateEmail } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

const MARK = 184; // drawn at full size, then scaled down, so it stays sharp
const MARK_SCALE = 0.56;
const HERO = Math.round(MARK * MARK_SCALE);
let introPlayed = false; // the long intro runs once per launch

export default function LoginScreen() {
  const setUser = useAuthStore((s) => s.setUser);
  const setForceChangePassword = useAuthStore((s) => s.setForceChangePassword);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const passwordRef = useRef<TextInput>(null);

  const reduced = prefersReducedMotion();
  const full = !introPlayed && !reduced;
  const [play, setPlay] = useState(false);
  const [instant, setInstant] = useState(!full);
  const [intro, setIntro] = useState(full); // true while the mark is centre stage

  const heroRef = useRef<View>(null);
  const lift = useRef(new Animated.Value(0)).current; // translateY of the mark
  const shrink = useRef(new Animated.Value(full ? 1 : MARK_SCALE)).current;
  const items = useRef([0, 1, 2, 3, 4].map(() => new Animated.Value(reduced ? 1 : 0))).current;

  // Put the mark in the middle of the screen before the intro starts.
  function measure() {
    if (!full) {
      setPlay(true);
      return;
    }
    heroRef.current?.measureInWindow((_x, y, _w, h) => {
      const centre = Dimensions.get('window').height / 2;
      lift.setValue(centre - (y + h / 2) - spacing.lg);
      setPlay(true);
    });
  }

  function reveal() {
    introPlayed = true;
    if (reduced) {
      setIntro(false);
      return;
    }
    Animated.sequence([
      Animated.delay(full && !instant ? 140 : 0),
      Animated.parallel([
        Animated.timing(lift, { toValue: 0, duration: 680, easing: easing.inOut, useNativeDriver: NATIVE_DRIVER }),
        Animated.timing(shrink, { toValue: MARK_SCALE, duration: 680, easing: easing.inOut, useNativeDriver: NATIVE_DRIVER }),
        Animated.stagger(
          70,
          items.map((v) =>
            Animated.timing(v, { toValue: 1, duration: 460, delay: full ? 300 : 0, easing: easing.out, useNativeDriver: NATIVE_DRIVER }),
          ),
        ),
      ]),
    ]).start(() => setIntro(false));
  }

  function skip() {
    if (!intro) return;
    setInstant(true);
  }

  useEffect(() => {
    // Safety net: never leave someone looking at the intro.
    const t = setTimeout(() => intro && setInstant(true), 4000);
    return () => clearTimeout(t);
  }, []);

  async function handleLogin() {
    const next: typeof errors = {};
    if (!validateEmail(email.trim())) next.email = 'Enter a valid email address.';
    if (!password) next.password = 'Enter your password.';
    setErrors(next);
    if (next.email || next.password) return;

    setLoading(true);
    try {
      await login({ email: email.trim(), password });
      const user = await fetchMe();
      setUser(user);
      router.replace(useAuthStore.getState().takeReturnTo() as never);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'FORBIDDEN') {
        setForceChangePassword(true);
        router.replace('/change-password');
      } else {
        setToast({ message: err instanceof ApiError ? err.userMessage : 'Sign-in failed.', variant: 'error' });
      }
    } finally {
      setLoading(false);
    }
  }

  const rise = (i: number) => ({
    opacity: items[i],
    transform: [{ translateY: items[i].interpolate({ inputRange: [0, 1], outputRange: [18, 0] }) }],
  });

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView
          contentContainerStyle={styles.container}
          keyboardShouldPersistTaps="handled"
          scrollEnabled={!intro}
          showsVerticalScrollIndicator={false}
        >
          <View ref={heroRef} style={styles.hero} onLayout={measure}>
            <Animated.View style={[styles.mark, { transform: [{ translateY: lift }, { scale: shrink }] }]}>
              <AnimatedLogoMark size={MARK} play={play} instant={instant} onDone={reveal} />
            </Animated.View>
          </View>

          <Animated.View style={[styles.brand, rise(0)]}>
            <Text style={styles.wordmark} accessibilityRole="header">
              TWIN <Text style={styles.wordmarkAccent}>TRADES</Text>
            </Text>
            <Text style={styles.tagline}>Follow portfolios. Approve every trade.</Text>
          </Animated.View>

          <Animated.View style={rise(1)}>
            <TextField
              label="Email"
              placeholder="you@example.com"
              value={email}
              onChangeText={(v) => {
                setEmail(v);
                if (errors.email) setErrors((e) => ({ ...e, email: undefined }));
              }}
              error={errors.email}
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="email-address"
              textContentType="username"
              autoComplete="email"
              returnKeyType="next"
              onSubmitEditing={() => passwordRef.current?.focus()}
            />
          </Animated.View>
          <Animated.View style={rise(2)}>
            <TextField
              ref={passwordRef}
              label="Password"
              placeholder="Your password"
              value={password}
              onChangeText={(v) => {
                setPassword(v);
                if (errors.password) setErrors((e) => ({ ...e, password: undefined }));
              }}
              error={errors.password}
              secure
              autoCapitalize="none"
              autoCorrect={false}
              textContentType="password"
              autoComplete="password"
              returnKeyType="go"
              onSubmitEditing={handleLogin}
            />
            <Pressable
              onPress={() => router.push('/(auth)/forgot-password')}
              hitSlop={8}
              style={styles.forgot}
              accessibilityRole="link"
            >
              <Text style={styles.link}>Forgot password?</Text>
            </Pressable>
          </Animated.View>

          <Animated.View style={[styles.actions, rise(3)]}>
            <PrimaryButton title="Sign in" loading={loading} onPress={handleLogin} />
          </Animated.View>

          <Animated.View style={[styles.footer, rise(4)]}>
            <Text style={styles.muted}>New to Twin Trades?</Text>
            <PrimaryButton title="Create an account" variant="secondary" onPress={() => router.push('/(auth)/register')} />
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>

      {intro && <Pressable style={StyleSheet.absoluteFill} onPress={skip} accessibilityLabel="Skip intro" />}

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  fill: { flex: 1 },
  container: {
    flexGrow: 1,
    justifyContent: 'center',
    paddingHorizontal: layout.screenPadding + 4,
    paddingVertical: spacing.lg,
  },
  hero: { height: HERO, alignItems: 'center', justifyContent: 'center', marginBottom: spacing.md, zIndex: 2 },
  mark: { width: MARK, height: MARK, position: 'absolute', top: (HERO - MARK) / 2 },
  brand: { alignItems: 'center', marginBottom: spacing.xl },
  wordmark: { fontSize: 22, fontWeight: '300', letterSpacing: 7, color: colors.textPrimary },
  wordmarkAccent: { color: colors.accentTeal, fontWeight: '400' },
  tagline: { ...typography.callout, color: colors.textMuted, marginTop: spacing.sm },
  forgot: { alignSelf: 'flex-end', marginTop: -spacing.xs, paddingVertical: spacing.xs },
  link: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  actions: { marginTop: spacing.lg },
  footer: { marginTop: spacing.xl, gap: spacing.sm + 4, alignItems: 'stretch' },
  muted: { ...typography.caption, color: colors.textMuted, textAlign: 'center' },
});
