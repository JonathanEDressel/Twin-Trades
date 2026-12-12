import * as React from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router';
import {
  cancelSubscription,
  deleteUser,
  eraseUser,
  exportUser,
  fetchBillingHistory,
  fetchUser,
  removeUserFromPortfolio,
  updateUser,
} from '@/api/admin';
import { errorMessage } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { useStepUp } from '@/auth/StepUpProvider';
import { PageHeader } from '@/components/layout/AppLayout';
import { ConfirmDialog, isCancelled, KeyValue, Pagination, QueryState, StatusBadge, useFlash } from '@/components/common';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Alert, EmptyState } from '@/components/ui/feedback';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import type { AdminUserDetail } from '@/models/Admin';
import { dateOnly, dateTime, humanize, money, storeLabel } from '@/lib/format';
import { RoleBadge } from './UsersPage';
import { EditUserCard } from './EditUserCard';

type Confirm = null | 'delete' | 'erase' | 'cancel' | 'resetMfa' | { removePortfolio: number; name: string };

export function UserDetailPage() {
  const id = Number(useParams().id);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const withStepUp = useStepUp();
  const { user: me, isSiteAdmin } = useAuth();
  const [flash, setFlash] = useFlash();
  const [confirm, setConfirm] = React.useState<Confirm>(null);
  const [billingPage, setBillingPage] = React.useState(1);

  const q = useQuery({ queryKey: ['admin', 'user', id], queryFn: () => fetchUser(id), enabled: Number.isFinite(id) });
  const billing = useQuery({
    queryKey: ['admin', 'user', id, 'billing', billingPage],
    queryFn: () => fetchBillingHistory(id, billingPage),
    enabled: Number.isFinite(id),
  });

  const refresh = () => qc.invalidateQueries({ queryKey: ['admin'] });
  const u = q.data;
  const isSelf = u?.id === me?.id;

  const doExport = async () => {
    if (!u) return;
    try {
      const data = await withStepUp(`Export everything stored about ${u.username}`, (t) => exportUser(id, { stepUpToken: t }));
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const a = document.createElement('a');
      a.href = url;
      a.download = `user-${id}-export.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setFlash('Export downloaded. It is recorded in the change log.');
    } catch (e) {
      if (!isCancelled(e)) setFlash(errorMessage(e));
    }
  };

  const run = async (what: Exclude<Confirm, null>) => {
    if (!u) return;
    if (what === 'delete') {
      await withStepUp(`Delete the account ${u.username}`, (t) => deleteUser(id, { stepUpToken: t }));
      await refresh();
      navigate('/users');
      return;
    }
    if (what === 'erase') {
      await withStepUp(`Erase the personal data of deleted account #${u.id}`, (t) => eraseUser(id, { stepUpToken: t }));
      setFlash('Personal data erased.');
    } else if (what === 'cancel') {
      const r = await withStepUp(`Cancel ${u.username}'s subscription`, (t) => cancelSubscription(id, { stepUpToken: t }));
      setFlash(r.message);
    } else if (what === 'resetMfa') {
      await withStepUp(`Reset ${u.username}'s two-factor authentication`, (t) =>
        updateUser(id, { reset_mfa: true }, { stepUpToken: t }),
      );
      setFlash('Two-factor reset. They set it up again before using admin tools.');
    } else {
      await withStepUp(`Remove ${u.username} from ${what.name}`, (t) =>
        removeUserFromPortfolio(what.removePortfolio, id, { stepUpToken: t }),
      );
      setFlash(`Removed from ${what.name}.`);
    }
    await refresh();
  };

  return (
    <>
      <p className="mb-2 text-sm">
        <Link to="/users" className="text-muted-foreground hover:underline">
          ← Users
        </Link>
      </p>
      <QueryState query={q} rows={6}>
        {u ? (
          <>
            <PageHeader
              title={u.username}
              description={u.display_name ?? undefined}
              actions={
                isSiteAdmin ? (
                  <>
                    <Button variant="outline" onClick={() => void doExport()}>
                      Export data
                    </Button>
                    {u.deleted_at ? (
                      <Button variant="destructive" onClick={() => setConfirm('erase')}>
                        Erase personal data
                      </Button>
                    ) : !isSelf ? (
                      <Button variant="destructive" onClick={() => setConfirm('delete')}>
                        Delete account
                      </Button>
                    ) : null}
                  </>
                ) : null
              }
            />
            {flash}
            {u.deleted_at ? (
              <Alert variant="warning" className="mb-4" title={`Deleted ${dateTime(u.deleted_at)}`}>
                This account is deleted. Site admins can export or erase its personal data.
              </Alert>
            ) : null}
            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Account</CardTitle>
                </CardHeader>
                <CardContent>
                  <KeyValue
                    items={[
                      ['User ID', u.id],
                      ['Email', u.email],
                      ['Phone', u.phone_number ?? '—'],
                      ['Role', <RoleBadge key="r" role={u.role} />],
                      ['Status', u.is_active ? 'Active' : 'Inactive'],
                      ['Two-factor', u.mfa_enabled ? 'On' : u.role === 'user' ? 'Not needed' : 'Not set up'],
                      ['Must change password', u.must_change_password ? 'Yes' : 'No'],
                      ['Live trading', u.live_trading_enabled === false ? 'Off' : 'On'],
                      ['Simulated trading', u.sim_trading_enabled ? 'On' : 'Off'],
                      ['Joined', dateTime(u.created_at)],
                    ]}
                  />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Subscription</CardTitle>
                </CardHeader>
                <CardContent className="grid gap-4">
                  <KeyValue
                    items={[
                      ['Exempt', u.subscription_exempt ? 'Yes (treated as lifetime)' : 'No'],
                      ['Status', <StatusBadge key="s" status={u.subscription_status} />],
                      ['Plan', humanize(u.subscription_plan)],
                      ['Store', storeLabel(u.subscription_store)],
                      ['Invested (open copies)', money(u.invested_amount)],
                    ]}
                  />
                  {u.subscription_status && ['active', 'grace_period'].includes(u.subscription_status) && !u.deleted_at ? (
                    <div>
                      <Button variant="outline" onClick={() => setConfirm('cancel')}>
                        Cancel subscription
                      </Button>
                    </div>
                  ) : null}
                </CardContent>
              </Card>
              {!u.deleted_at ? (
                <EditUserCard
                  key={q.dataUpdatedAt}
                  user={u}
                  isSelf={isSelf}
                  isSiteAdmin={isSiteAdmin}
                  onSaved={(msg) => {
                    setFlash(msg);
                    void refresh();
                  }}
                  onResetMfa={() => setConfirm('resetMfa')}
                />
              ) : null}
              <Card>
                <CardHeader>
                  <CardTitle>Portfolios followed</CardTitle>
                  <CardDescription>Removing stops following and cancels open orders. Shares stay in the account.</CardDescription>
                </CardHeader>
                <CardContent>
                  {u.portfolios.length === 0 ? (
                    <p className="text-sm text-muted-foreground">None.</p>
                  ) : (
                    <Table>
                      <TBody>
                        {u.portfolios.map((p) => (
                          <TR key={p.portfolio_id}>
                            <TD>
                              <Link to={`/portfolios/${p.portfolio_id}`} className="text-primary hover:underline">
                                {p.name}
                              </Link>
                              <p className="text-xs text-muted-foreground">
                                {p.copies} {p.copies === 1 ? 'copy' : 'copies'} · since {dateOnly(p.joined_at)}
                              </p>
                            </TD>
                            <TD className="text-right">
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setConfirm({ removePortfolio: p.portfolio_id, name: p.name })}
                              >
                                Remove
                              </Button>
                            </TD>
                          </TR>
                        ))}
                      </TBody>
                    </Table>
                  )}
                </CardContent>
              </Card>
            </div>
            <Card className="mt-6">
              <CardHeader>
                <CardTitle>Billing history</CardTitle>
                <CardDescription>Store transaction and order ids stay on the server.</CardDescription>
              </CardHeader>
              <CardContent>
                <QueryState query={billing} rows={2}>
                  {billing.data && billing.data.events.length === 0 ? (
                    <EmptyState title="No billing events" />
                  ) : (
                    <Table>
                      <THead>
                        <TR>
                          <TH>When</TH>
                          <TH>Event</TH>
                          <TH>Store</TH>
                          <TH className="text-right">Amount</TH>
                        </TR>
                      </THead>
                      <TBody>
                        {billing.data?.events.map((e) => (
                          <TR key={e.id}>
                            <TD>{dateTime(e.occurred_at)}</TD>
                            <TD>{humanize(e.event_type)}</TD>
                            <TD>{storeLabel(e.store)}</TD>
                            <TD className="text-right tabular-nums">
                              {money(e.amount)}
                              {e.currency !== 'USD' ? ` ${e.currency}` : ''}
                            </TD>
                          </TR>
                        ))}
                      </TBody>
                    </Table>
                  )}
                </QueryState>
                {billing.data ? (
                  <Pagination page={billingPage} pageSize={billing.data.page_size} total={billing.data.total} onPage={setBillingPage} />
                ) : null}
              </CardContent>
            </Card>
            <UserConfirms user={u} confirm={confirm} onClose={() => setConfirm(null)} run={run} />
          </>
        ) : null}
      </QueryState>
    </>
  );
}

function UserConfirms({ user, confirm, onClose, run }: {
  user: AdminUserDetail;
  confirm: Confirm;
  onClose: () => void;
  run: (what: Exclude<Confirm, null>) => Promise<void>;
}) {
  let spec: { title: string; body: string; label: string } | null = null;
  if (confirm === 'delete') {
    spec = {
      title: 'Delete this account?',
      body: `${user.username} is signed out everywhere and can't sign in again. Renewing Google Play subscriptions are cancelled first. Orders, approvals and purchases are kept.`,
      label: 'Delete account',
    };
  } else if (confirm === 'erase') {
    spec = {
      title: 'Erase personal data?',
      body: 'Replaces the email and username and clears name, phone, push token, password, keys, brokerage secrets, sign-in IPs and sessions. Orders, approvals, purchases and the audit chain are kept. This cannot be undone.',
      label: 'Erase',
    };
  } else if (confirm === 'cancel') {
    spec = {
      title: 'Cancel this subscription?',
      body:
        user.subscription_store === 'apple'
          ? 'It is cancelled here; Apple keeps billing until the user cancels in their Apple subscription settings.'
          : user.subscription_store === 'google'
            ? 'It is cancelled here and at Google Play. Access lasts until the end of the paid period.'
            : 'Access lasts until the end of the paid period.',
      label: 'Cancel subscription',
    };
  } else if (confirm === 'resetMfa') {
    spec = {
      title: 'Reset two-factor authentication?',
      body: `Removes ${user.username}'s authenticator app and recovery codes and signs them out everywhere. They set it up again at their next admin sign-in.`,
      label: 'Reset two-factor',
    };
  } else if (confirm) {
    spec = {
      title: `Remove from ${confirm.name}?`,
      body: `${user.username} stops following ${confirm.name} in every account and its open orders are cancelled. Nothing is sold.`,
      label: 'Remove',
    };
  }
  return (
    <ConfirmDialog
      open={spec !== null}
      title={spec?.title ?? ''}
      body={<p>{spec?.body}</p>}
      confirmLabel={spec?.label ?? ''}
      destructive
      onClose={onClose}
      onConfirm={() => (confirm ? run(confirm) : Promise.resolve())}
    />
  );
}
