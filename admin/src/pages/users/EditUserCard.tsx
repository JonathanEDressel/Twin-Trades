import * as React from 'react';
import { useMutation } from '@tanstack/react-query';
import type { UserRole } from '@shared/models/User';
import { updateUser } from '@/api/admin';
import { errorMessage } from '@/api/client';
import { useStepUp } from '@/auth/StepUpProvider';
import { isCancelled } from '@/components/common';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Alert } from '@/components/ui/feedback';
import { Field, Input, Select, Switch } from '@/components/ui/input';
import type { AdminUserDetail, AdminUserUpdate } from '@/models/Admin';

/**
 * The UI mirrors the server's rules so admins aren't offered what will be
 * refused; the server is still the only thing that decides:
 * - an admin can't change a site admin account at all;
 * - an admin can't change another admin's email, password or active status;
 * - only a site admin changes roles (the picker is hidden for admins);
 * - nobody changes their own password, role or active status here;
 * - live trading and 2FA resets are for site admins.
 */
export function EditUserCard({ user, isSelf, isSiteAdmin, onSaved, onResetMfa }: {
  user: AdminUserDetail;
  isSelf: boolean;
  isSiteAdmin: boolean;
  onSaved: (message: string) => void;
  onResetMfa: () => void;
}) {
  const withStepUp = useStepUp();
  const readOnly = user.role === 'ultimate_admin' && !isSiteAdmin;
  const lockSensitive = readOnly || (!isSiteAdmin && user.role === 'admin' && !isSelf);

  // Reset by the parent's key when the user is reloaded.
  const initial = React.useMemo(
    () => ({
      username: user.username,
      email: user.email,
      display_name: user.display_name ?? '',
      password: '',
      role: user.role,
      is_active: user.is_active,
      subscription_exempt: user.subscription_exempt,
      sim_trading_enabled: user.sim_trading_enabled,
      live_trading_enabled: user.live_trading_enabled !== false,
    }),
    [user],
  );
  const [form, setForm] = React.useState(initial);
  const [error, setError] = React.useState<string | null>(null);

  const changes: AdminUserUpdate = {};
  if (form.username.trim() !== initial.username) changes.username = form.username.trim();
  if (form.email.trim() !== initial.email) changes.email = form.email.trim();
  if (form.display_name !== initial.display_name) changes.display_name = form.display_name;
  if (form.password) changes.password = form.password;
  if (form.role !== initial.role) changes.role = form.role;
  if (form.is_active !== initial.is_active) changes.is_active = form.is_active;
  if (form.subscription_exempt !== initial.subscription_exempt) changes.subscription_exempt = form.subscription_exempt;
  if (form.sim_trading_enabled !== initial.sim_trading_enabled) changes.sim_trading_enabled = form.sim_trading_enabled;
  if (form.live_trading_enabled !== initial.live_trading_enabled) changes.live_trading_enabled = form.live_trading_enabled;
  const dirty = Object.keys(changes).length > 0;

  const save = useMutation({
    mutationFn: () => withStepUp(`Save changes to ${user.username}`, (t) => updateUser(user.id, changes, { stepUpToken: t })),
    onSuccess: () => {
      setError(null);
      onSaved('Saved.' + (changes.password ? ' They must choose a new password at their next sign-in.' : ''));
    },
    onError: (e) => {
      if (!isCancelled(e)) setError(errorMessage(e));
    },
  });

  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm((f) => ({ ...f, [key]: value }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Edit</CardTitle>
        <CardDescription>Saving asks for an authenticator code.</CardDescription>
      </CardHeader>
      <CardContent>
        {readOnly ? (
          <Alert className="mb-4">Only a site admin can change a site admin account.</Alert>
        ) : lockSensitive ? (
          <Alert className="mb-4">Only a site admin can change another admin's email, password or active status.</Alert>
        ) : null}
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (dirty && !readOnly) save.mutate();
          }}
        >
          {error ? <Alert variant="destructive">{error}</Alert> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Username" htmlFor="username">
              <Input id="username" disabled={readOnly} value={form.username} onChange={(e) => set('username', e.target.value)} />
            </Field>
            <Field label="Display name" htmlFor="display_name">
              <Input
                id="display_name"
                disabled={readOnly}
                value={form.display_name}
                onChange={(e) => set('display_name', e.target.value)}
              />
            </Field>
            <Field label="Email" htmlFor="email">
              <Input id="email" type="email" disabled={lockSensitive} value={form.email} onChange={(e) => set('email', e.target.value)} />
            </Field>
            {!isSelf && isSiteAdmin ? (
              <Field label="Role" htmlFor="role" hint="Making someone an admin asks them for a new password, then 2FA setup.">
                <Select id="role" value={form.role} onChange={(e) => set('role', e.target.value as UserRole)}>
                  <option value="user">User</option>
                  <option value="admin">Admin</option>
                  <option value="ultimate_admin">Site admin</option>
                </Select>
              </Field>
            ) : null}
            {!isSelf ? (
              <Field label="Set a new password" htmlFor="password" hint="Optional. They must change it at their next sign-in.">
                <Input
                  id="password"
                  type="password"
                  autoComplete="new-password"
                  disabled={lockSensitive}
                  value={form.password}
                  onChange={(e) => set('password', e.target.value)}
                />
              </Field>
            ) : null}
          </div>
          <div className="grid gap-3">
            {!isSelf ? (
              <Switch
                label="Active"
                description="Inactive accounts can't sign in."
                disabled={lockSensitive}
                checked={form.is_active}
                onChange={(e) => set('is_active', e.target.checked)}
              />
            ) : null}
            <Switch
              label="Subscription exempt"
              description="Treated as a lifetime plan."
              disabled={readOnly}
              checked={form.subscription_exempt}
              onChange={(e) => set('subscription_exempt', e.target.checked)}
            />
            <Switch
              label="Simulated trading"
              description="Can link and trade the simulated broker."
              disabled={readOnly}
              checked={form.sim_trading_enabled}
              onChange={(e) => set('sim_trading_enabled', e.target.checked)}
            />
            {isSiteAdmin ? (
              <Switch
                label="Live trading"
                description="Real-money brokers. Site admins only."
                checked={form.live_trading_enabled}
                onChange={(e) => set('live_trading_enabled', e.target.checked)}
              />
            ) : null}
          </div>
          <div className="flex flex-wrap justify-between gap-2">
            {isSiteAdmin && !isSelf && user.mfa_enabled ? (
              <Button variant="outline" onClick={onResetMfa}>
                Reset two-factor
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button variant="ghost" disabled={!dirty || save.isPending} onClick={() => setForm(initial)}>
                Undo
              </Button>
              <Button type="submit" disabled={!dirty || save.isPending || readOnly}>
                {save.isPending ? 'Saving…' : 'Save changes'}
              </Button>
            </div>
          </div>
        </form>
        <p className="mt-4 text-xs text-muted-foreground">Changing email, password, role or active status signs the user out everywhere.</p>
      </CardContent>
    </Card>
  );
}
