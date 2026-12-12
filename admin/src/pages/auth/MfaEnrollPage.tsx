import * as React from 'react';
import QRCode from 'qrcode';
import { confirmTotp, startTotpSetup } from '@/api/auth';
import { errorMessage } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { Button } from '@/components/ui/button';
import { Alert, Spinner } from '@/components/ui/feedback';
import { Field, Input, Switch } from '@/components/ui/input';
import type { MfaSetup } from '@/models/Auth';
import { AuthCard } from './AuthCard';

/** Drawn locally as SVG shapes: the secret never goes to a QR service. */
export function QrCode({ value, size = 192 }: { value: string; size?: number }) {
  const path = React.useMemo(() => {
    const qr = QRCode.create(value, { errorCorrectionLevel: 'M' });
    const n = qr.modules.size;
    let d = '';
    for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.modules.get(r, c)) d += `M${c + 4},${r + 4}h1v1h-1z`;
    return { d, n: n + 8 };
  }, [value]);
  return (
    <svg role="img" aria-label="QR code for your authenticator app" width={size} height={size} viewBox={`0 0 ${path.n} ${path.n}`} shapeRendering="crispEdges">
      <rect width={path.n} height={path.n} fill="#fff" />
      <path d={path.d} fill="#000" />
    </svg>
  );
}

export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [saved, setSaved] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const text = `Twin Trades admin recovery codes\nEach code works once.\n\n${codes.join('\n')}\n`;

  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'twin-trades-recovery-codes.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div className="grid gap-4">
      <Alert variant="warning" title="Save these recovery codes now">
        They are shown once. Each one signs you in a single time if you lose your authenticator. They can't confirm sensitive
        actions.
      </Alert>
      <ol className="grid grid-cols-2 gap-2 rounded-md bg-muted p-4 font-mono text-sm" aria-label="Recovery codes">
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ol>
      <div className="flex gap-2">
        <Button variant="outline" onClick={download}>
          Download .txt
        </Button>
        <Button
          variant="outline"
          onClick={() =>
            void navigator.clipboard?.writeText(text).then(
              () => setCopied(true),
              () => setCopied(false),
            )
          }
        >
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <Switch label="I've saved my recovery codes somewhere safe" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
      <Button disabled={!saved} onClick={onDone}>
        Continue to the dashboard
      </Button>
    </div>
  );
}

export function MfaEnrollPage() {
  const { acceptTokens, resolve, signOut } = useAuth();
  const [setup, setSetup] = React.useState<MfaSetup | null>(null);
  const [loadError, setLoadError] = React.useState<string | null>(null);
  const [code, setCode] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [codes, setCodes] = React.useState<string[] | null>(null);

  React.useEffect(() => {
    let live = true;
    startTotpSetup().then(
      (s) => live && setSetup(s),
      (e) => live && setLoadError(errorMessage(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await confirmTotp(code);
      // New, 2FA-verified session; show the codes before moving on.
      await acceptTokens(result, { holdStage: true });
      setSetup(null); // drop the secret from memory
      setCodes(result.recovery_codes);
    } catch (err) {
      setError(errorMessage(err));
      setCode('');
    } finally {
      setBusy(false);
    }
  };

  if (codes) {
    return (
      <AuthCard title="Two-factor authentication is on" wide>
        <RecoveryCodes codes={codes} onDone={() => void resolve()} />
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Set up two-factor authentication"
      description="Admin accounts need an authenticator app (1Password, Google Authenticator, Authy…). Scan the code, then enter the 6 digits it shows."
      wide
    >
      {loadError ? (
        <div className="grid gap-4">
          <Alert variant="destructive">{loadError}</Alert>
          <Button variant="outline" onClick={() => void signOut()}>
            Sign out
          </Button>
        </div>
      ) : !setup ? (
        <Spinner />
      ) : (
        <form className="grid gap-5" onSubmit={submit}>
          <div className="flex flex-wrap items-center gap-6">
            <div className="rounded-md border p-2">
              <QrCode value={setup.otpauth_uri} />
            </div>
            <div className="grid min-w-0 flex-1 gap-1 text-sm">
              <p className="text-muted-foreground">Can't scan? Enter this key:</p>
              <code className="break-all rounded bg-muted p-2 font-mono text-xs">{setup.secret.replace(/(.{4})/g, '$1 ').trim()}</code>
            </div>
          </div>
          {error ? <Alert variant="destructive">{error}</Alert> : null}
          <Field label="6-digit code" htmlFor="totp">
            <Input
              id="totp"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            />
          </Field>
          <div className="flex justify-between gap-2">
            <Button variant="ghost" onClick={() => void signOut()}>
              Sign out
            </Button>
            <Button type="submit" disabled={busy || code.length !== 6}>
              {busy ? 'Checking…' : 'Turn on'}
            </Button>
          </div>
        </form>
      )}
    </AuthCard>
  );
}
