import React, { useRef, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { router } from 'expo-router';
import { register } from '@/services/auth';
import { fetchMe } from '@/services/user';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { Toast } from '@/components/ui/Toast';
import { AuthScaffold, Step, authStyles } from '@/components/auth/AuthScaffold';
import { PasswordRules } from '@/components/auth/PasswordRules';
import { validateEmail, validatePassword, validateUsername } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

type Errors = { email?: string; username?: string; password?: string };

export default function RegisterScreen() {
  const setUser = useAuthStore((s) => s.setUser);

  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const usernameRef = useRef<TextInput>(null);
  const nameRef = useRef<TextInput>(null);
  const passwordRef = useRef<TextInput>(null);

  function clear(key: keyof Errors) {
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
  }

  async function handleRegister() {
    const next: Errors = {};
    if (!validateEmail(email)) next.email = 'Enter a valid email address.';
    if (!validateUsername(username)) next.username = '3–30 characters: letters, numbers and underscores.';
    const pw = validatePassword(password);
    if (!pw.isValid) next.password = 'Your password needs everything below.';
    setErrors(next);
    if (next.email || next.username || next.password) return;

    setLoading(true);
    try {
      await register({
        email,
        username,
        password,
        display_name: displayName || undefined,
      });
      const user = await fetchMe();
      setUser(user);
      router.replace(useAuthStore.getState().takeReturnTo() as never);
    } catch (err) {
      const message = err instanceof ApiError ? err.userMessage : 'Registration failed.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthScaffold
      mark
      title="Create your account"
      subtitle="Follow portfolios and approve every trade yourself."
      overlay={toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    >
      <Step index={0}>
        <TextField
          label="Email"
          value={email}
          onChangeText={(v) => {
            setEmail(v);
            clear('email');
          }}
          error={errors.email}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="email-address"
          textContentType="emailAddress"
          autoComplete="email"
          returnKeyType="next"
          onSubmitEditing={() => usernameRef.current?.focus()}
        />
      </Step>
      <Step index={1}>
        <TextField
          ref={usernameRef}
          label="Username"
          value={username}
          onChangeText={(v) => {
            setUsername(v);
            clear('username');
          }}
          error={errors.username}
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="nickname"
          returnKeyType="next"
          onSubmitEditing={() => nameRef.current?.focus()}
        />
      </Step>
      <Step index={2}>
        <TextField
          ref={nameRef}
          label="Display name (optional)"
          value={displayName}
          onChangeText={setDisplayName}
          textContentType="name"
          returnKeyType="next"
          onSubmitEditing={() => passwordRef.current?.focus()}
        />
      </Step>
      <Step index={3}>
        <TextField
          ref={passwordRef}
          label="Password"
          value={password}
          onChangeText={(v) => {
            setPassword(v);
            clear('password');
          }}
          error={errors.password}
          secure
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="newPassword"
          autoComplete="password-new"
          returnKeyType="go"
          onSubmitEditing={handleRegister}
        />
        <PasswordRules value={password} showErrors={!!errors.password} />
      </Step>

      <Step index={4}>
        <View style={authStyles.actions}>
          <PrimaryButton title="Create account" loading={loading} onPress={handleRegister} />
        </View>
        <View style={authStyles.footer}>
          <Pressable
            onPress={() => (router.canGoBack() ? router.back() : router.replace('/(auth)/login'))}
            hitSlop={8}
            accessibilityRole="link"
          >
            <Text style={authStyles.muted}>
              Already have an account? <Text style={authStyles.link}>Sign in</Text>
            </Text>
          </Pressable>
        </View>
      </Step>
    </AuthScaffold>
  );
}
