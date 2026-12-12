import * as React from 'react';
import { verifyMfa } from '@/api/auth';
import { errorMessage } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { Button } from '@/components/ui/button';
import { Alert } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/input';
import { AuthCard } from './AuthCard';

export function MfaVerifyPage() {
  const { acceptTokens, signOut, mfa } = useAuth();
  const [useRecovery, setUseRecovery] = React.useState(false);
  const [value, setValue] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = useRecovery ? { recovery_code: value.trim().toUpperCase() } : { code: value };
      await acceptTokens(await verifyMfa(body));
    } catch (err) {
      setError(errorMessage(err));
      setValue('');
    } finally {
      setBusy(false);
    }
  };

  const valid = useRecovery ? value.replace(/[\s-]/g, '').length >= 16 : /^\d{6}$/.test(value);

  return (
    <AuthCard title="Two-factor authentication" description={useRecovery ? 'Enter one of your recovery codes.' : 'Enter the 6-digit code from your authenticator app.'}>
      <form className="grid gap-4" onSubmit={submit}>
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        {mfa && mfa.recovery_codes_left <= 3 ? (
          <Alert variant="warning">
            {mfa.recovery_codes_left} recovery code{mfa.recovery_codes_left === 1 ? '' : 's'} left. A site admin can reset your two-factor setup to issue new ones.
          </Alert>
        ) : null}
        {useRecovery ? (
          <Field label="Recovery code" htmlFor="recovery">
            <Input id="recovery" autoComplete="off" spellCheck={false} required value={value} onChange={(e) => setValue(e.target.value)} />
          </Field>
        ) : (
          <Field label="Authenticator code" htmlFor="totp">
            <Input
              id="totp"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              autoFocus
              required
              value={value}
              onChange={(e) => setValue(e.target.value.replace(/\D/g, ''))}
            />
          </Field>
        )}
        <Button type="submit" disabled={busy || !valid}>
          {busy ? 'Checking…' : 'Verify'}
        </Button>
        <div className="flex justify-between text-sm">
          <Button
            variant="link"
            className="h-auto p-0"
            onClick={() => {
              setUseRecovery(!useRecovery);
              setValue('');
              setError(null);
            }}
          >
            {useRecovery ? 'Use the authenticator app' : 'Use a recovery code'}
          </Button>
          <Button variant="link" className="h-auto p-0" onClick={() => void signOut()}>
            Sign out
          </Button>
        </div>
      </form>
    </AuthCard>
  );
}
