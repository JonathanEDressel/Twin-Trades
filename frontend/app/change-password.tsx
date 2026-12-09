import React, { useRef, useState } from 'react';
import { TextInput, View } from 'react-native';
import { router } from 'expo-router';
import { changePassword } from '@/services/auth';
import { fetchMe } from '@/services/user';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { Toast } from '@/components/ui/Toast';
import { AuthScaffold, Step, authStyles } from '@/components/auth/AuthScaffold';
import { PasswordRules } from '@/components/auth/PasswordRules';
import { validatePassword } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

type Errors = { current?: string; next?: string };

/** Required after an admin set the password (restricted token), or opened from Account. */
export default function ChangePasswordScreen() {
  const { setUser, setForceChangePassword, isForceChangePassword: forced } = useAuthStore();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const newRef = useRef<TextInput>(null);

  async function handleChange() {
    const next: Errors = {};
    if (!currentPassword) next.current = 'Enter your current password.';
    if (!validatePassword(newPassword).isValid) next.next = 'Your new password needs everything below.';
    setErrors(next);
    if (next.current || next.next) return;

    setLoading(true);
    try {
      await changePassword({ current_password: currentPassword, new_password: newPassword });
      const user = await fetchMe();
      setUser(user);
      setForceChangePassword(false);
      if (forced || !router.canGoBack()) {
        router.replace(useAuthStore.getState().takeReturnTo() as never);
      } else {
        router.back();
      }
    } catch (err) {
      const message = err instanceof ApiError ? err.userMessage : 'Failed to change password.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthScaffold
      back={!forced}
      mark
      title={forced ? 'Set a new password' : 'Change password'}
      subtitle={forced ? 'Your account needs a new password before you continue.' : 'You will stay signed in on this device.'}
      overlay={toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    >
      <Step index={0}>
        <TextField
          label="Current password"
          value={currentPassword}
          onChangeText={(v) => {
            setCurrentPassword(v);
            if (errors.current) setErrors((e) => ({ ...e, current: undefined }));
          }}
          error={errors.current}
          secure
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="password"
          autoComplete="password"
          returnKeyType="next"
          onSubmitEditing={() => newRef.current?.focus()}
        />
      </Step>
      <Step index={1}>
        <TextField
          ref={newRef}
          label="New password"
          value={newPassword}
          onChangeText={(v) => {
            setNewPassword(v);
            if (errors.next) setErrors((e) => ({ ...e, next: undefined }));
          }}
          error={errors.next}
          secure
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="newPassword"
          autoComplete="password-new"
          returnKeyType="go"
          onSubmitEditing={handleChange}
        />
        <PasswordRules value={newPassword} showErrors={!!errors.next} />
      </Step>
      <Step index={2}>
        <View style={authStyles.actions}>
          <PrimaryButton title={forced ? 'Save and continue' : 'Save'} loading={loading} onPress={handleChange} />
        </View>
      </Step>
    </AuthScaffold>
  );
}
