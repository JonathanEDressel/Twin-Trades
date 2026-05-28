import React, { useEffect, useRef, useState } from 'react';
import {
  Animated,
  Easing,
  Image,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { login } from '@/services/auth';
import { fetchMe } from '@/services/user';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { colors, spacing, typography, radius } from '@/helpers/designTokens';
import { validateEmail } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

export default function LoginScreen() {
  const setUser = useAuthStore((s) => s.setUser);
  const setForceChangePassword = useAuthStore((s) => s.setForceChangePassword);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(
    null
  );

  // Splash animation — runs every time this screen mounts
  const [showSplash, setShowSplash] = useState(true);
  const splashOpacity = useRef(new Animated.Value(1)).current;
  const translateY = useRef(new Animated.Value(-700)).current;
  const spinValue = useRef(new Animated.Value(0)).current;
  const scale = useRef(new Animated.Value(1)).current;

  const rotation = spinValue.interpolate({
    inputRange: [0, 3],
    outputRange: ['0deg', '1080deg'],
  });

  useEffect(() => {
    Animated.sequence([
      Animated.parallel([
        Animated.timing(translateY, {
          toValue: 0,
          duration: 1600,
          easing: Easing.out(Easing.cubic),
          useNativeDriver: true,
        }),
        Animated.timing(spinValue, {
          toValue: 3,
          duration: 1600,
          easing: Easing.linear,
          useNativeDriver: true,
        }),
      ]),
      Animated.timing(scale, { toValue: 0.8, duration: 200, easing: Easing.out(Easing.quad), useNativeDriver: true }),
      Animated.timing(scale, { toValue: 1.15, duration: 300, easing: Easing.out(Easing.quad), useNativeDriver: true }),
      Animated.timing(scale, { toValue: 1.0, duration: 220, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
      Animated.delay(600),
      Animated.timing(splashOpacity, { toValue: 0, duration: 800, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
    ]).start(() => setShowSplash(false));
  }, []);

  async function handleLogin() {
    if (!validateEmail(email)) {
      setToast({ message: 'Please enter a valid email address.', variant: 'error' });
      return;
    }
    if (!password) {
      setToast({ message: 'Password is required.', variant: 'error' });
      return;
    }

    setLoading(true);
    try {
      await login({ email, password });
      const user = await fetchMe();
      setUser(user);
      router.replace('/(app)/(tabs)/');
    } catch (err) {
      if (err instanceof ApiError && err.code === 'FORBIDDEN') {
        setForceChangePassword(true);
        router.replace('/change-password');
      } else {
        const message = err instanceof ApiError ? err.userMessage : 'Login failed.';
        setToast({ message, variant: 'error' });
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <View style={styles.root}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
      <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
        <Image
          source={require('@/assets/twin-trades-logo.png')}
          style={styles.logo}
          resizeMode="contain"
        />
        <Text style={styles.title}>Welcome back</Text>
        <Text style={styles.subtitle}>Sign in to TwinTrades</Text>

        <TextInput
          style={styles.input}
          placeholder="Email"
          placeholderTextColor={colors.authTextMuted}
          autoCapitalize="none"
          keyboardType="email-address"
          value={email}
          onChangeText={setEmail}
        />
        <TextInput
          style={styles.input}
          placeholder="Password"
          placeholderTextColor={colors.authTextMuted}
          secureTextEntry
          autoCapitalize="none"
          autoCorrect={false}
          value={password}
          onChangeText={setPassword}
          onSubmitEditing={handleLogin}
        />

        <TouchableOpacity
          onPress={() => router.push('/(auth)/forgot-password')}
          style={styles.forgotLink}
        >
          <Text style={styles.link}>Forgot password?</Text>
        </TouchableOpacity>

        <PrimaryButton title="Sign In" loading={loading} onPress={handleLogin} style={styles.btn} />

        <TouchableOpacity onPress={() => router.push('/(auth)/register')} style={styles.registerLink}>
          <Text style={styles.mutedText}>
            Don't have an account? <Text style={styles.link}>Register</Text>
          </Text>
        </TouchableOpacity>
      </ScrollView>

        {toast && (
          <Toast
            message={toast.message}
            variant={toast.variant}
            visible
            onHide={() => setToast(null)}
          />
        )}
      </KeyboardAvoidingView>

      {showSplash && (
        <Animated.View style={[StyleSheet.absoluteFill, styles.splash, { opacity: splashOpacity }]}>
          <Animated.Image
            source={require('@/assets/twin-trades-logo.png')}
            resizeMode="contain"
            style={[
              styles.splashLogo,
              { transform: [{ translateY }, { rotate: rotation }, { scale }] },
            ]}
          />
        </Animated.View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  flex: { flex: 1, backgroundColor: colors.primary },
  container: {
    flexGrow: 1,
    padding: spacing.lg,
    justifyContent: 'center',
  },
  logo: { width: 120, height: 120, alignSelf: 'center', marginBottom: spacing.lg, borderRadius: 45 },
  title: { ...typography.title, color: colors.authTextPrimary, marginBottom: spacing.xs },
  subtitle: { ...typography.body, color: colors.authTextMuted, marginBottom: spacing.xl },
  input: {
    backgroundColor: colors.authSurface,
    color: colors.authTextPrimary,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.authBorder,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
    marginBottom: spacing.sm,
    fontSize: 16,
  },
  forgotLink: { alignSelf: 'flex-end', marginBottom: spacing.md },
  link: { color: colors.accent },
  btn: { marginTop: spacing.sm },
  registerLink: { marginTop: spacing.lg, alignItems: 'center' },
  mutedText: { ...typography.body, color: colors.authTextMuted },
  splash: {
    backgroundColor: '#FFFFFF',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 10,
  },
  splashLogo: {
    width: 160,
    height: 160,
    borderRadius: 50,
  },
});
