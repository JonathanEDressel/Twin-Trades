import * as React from 'react';
import { ShieldCheck } from 'lucide-react';
import { requestStepUp } from '@/api/auth';
import { errorMessage, serverCode } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Field, Input } from '@/components/ui/input';

export class StepUpCancelled extends Error {
  constructor() {
    super('Step-up cancelled');
    this.name = 'StepUpCancelled';
  }
}

type Run = <T>(action: string, run: (stepUpToken: string) => Promise<T>) => Promise<T>;

const StepUpContext = React.createContext<Run | null>(null);

/**
 * Sensitive actions (edits and deletes of users, deleting portfolios, replacing
 * holdings, publishing drafts, cancelling subscriptions, export and erase) need a
 * fresh authenticator code every time. The server issues a single-use, 5-minute
 * step-up token; if it answers STEP_UP_REQUIRED anyway (expired, already used),
 * ask once more and retry once.
 */
export function useStepUp(): Run {
  const run = React.useContext(StepUpContext);
  if (!run) throw new Error('useStepUp outside StepUpProvider');
  return run;
}

interface Pending {
  action: string;
  retry: boolean;
  resolve: (token: string) => void;
  reject: (error: Error) => void;
}

export function StepUpProvider({ children }: { children: React.ReactNode }) {
  const [pending, setPending] = React.useState<Pending | null>(null);
  const [code, setCode] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const prompt = React.useCallback(
    (action: string, retry: boolean) =>
      new Promise<string>((resolve, reject) => {
        setCode('');
        setError(null);
        setPending({ action, retry, resolve, reject });
      }),
    [],
  );

  const withStepUp = React.useCallback<Run>(
    async (action, run) => {
      const first = await prompt(action, false);
      try {
        return await run(first);
      } catch (e) {
        if (serverCode(e) !== 'STEP_UP_REQUIRED') throw e;
        const second = await prompt(action, true);
        return run(second);
      }
    },
    [prompt],
  );

  const cancel = () => {
    pending?.reject(new StepUpCancelled());
    setPending(null);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pending || !/^\d{6}$/.test(code)) {
      setError('Enter the 6-digit code from your authenticator app.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { step_up_token } = await requestStepUp(code);
      pending.resolve(step_up_token);
      setPending(null);
    } catch (err) {
      setError(errorMessage(err));
      setCode('');
    } finally {
      setBusy(false);
    }
  };

  return (
    <StepUpContext.Provider value={withStepUp}>
      {children}
      <Dialog
        open={pending !== null}
        onClose={cancel}
        title="Confirm it's you"
        description={
          pending?.retry
            ? 'That confirmation expired or was already used. Enter a new code to continue.'
            : 'Enter a fresh code from your authenticator app.'
        }
      >
        <form className="grid gap-4" onSubmit={submit}>
          <div className="flex items-center gap-2 rounded-md bg-muted p-3 text-sm">
            <ShieldCheck className="h-4 w-4 shrink-0 text-primary" />
            <span>{pending?.action}</span>
          </div>
          <Field label="Authenticator code" htmlFor="step-up-code" error={error}>
            <Input
              id="step-up-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              autoFocus
              value={code}
              aria-invalid={!!error}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            />
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={cancel} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || code.length !== 6}>
              {busy ? 'Checking…' : 'Confirm'}
            </Button>
          </div>
        </form>
      </Dialog>
    </StepUpContext.Provider>
  );
}
