import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { fetchSubscriptions } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { FilterChips, Pagination, QueryState, StatGrid, StatTile, StatusBadge } from '@/components/common';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateOnly, dateTime, humanize, money, storeLabel } from '@/lib/format';
import { UserRef } from './trades/TradesPage';
import { useUrlState } from './users/UsersPage';

const STATUSES = ['all', 'active', 'grace_period', 'cancelled', 'expired'] as const;

const breakdown = (rec: Record<string, number> | undefined, label: (k: string) => string) =>
  Object.entries(rec ?? {})
    .map(([k, n]) => `${label(k)} ${n}`)
    .join(' · ') || 'None';

export function SubscriptionsPage() {
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const status = (params.get('status') as (typeof STATUSES)[number]) || 'all';
  const q = useQuery({
    queryKey: ['admin', 'subscriptions', page, status],
    queryFn: () => fetchSubscriptions(page, status === 'all' ? undefined : status),
    placeholderData: keepPreviousData,
  });
  const d = q.data;
  const paying = Object.values(d?.by_plan ?? {}).reduce((a, b) => a + b, 0);

  return (
    <>
      <PageHeader
        title="Subscriptions"
        description="Purchases from every store the backend reports. Store transaction ids stay on the server."
      />
      <QueryState query={q} rows={6}>
        {d ? (
          <>
            <StatGrid>
              <StatTile label="Paying now" value={paying} hint={breakdown(d.by_plan, humanize)} />
              <StatTile label="By store" value={Object.keys(d.by_store ?? {}).length || '—'} hint={breakdown(d.by_store, storeLabel)} />
              <StatTile label="Renewing in 7 days" value={d.renewing_soon} />
              <StatTile label="Exempt users" value={d.exempt_users} />
            </StatGrid>
            <div className="my-4">
              <FilterChips
                label="Status"
                value={status}
                onChange={(v) => update({ status: v === 'all' ? null : v, page: null })}
                options={STATUSES.map((s) => ({
                  value: s,
                  label: s === 'all' ? `All (${Object.values(d.by_status).reduce((a, b) => a + b, 0)})` : `${humanize(s)} (${d.by_status[s] ?? 0})`,
                }))}
              />
            </div>
            <Card>
              {d.subscriptions.length === 0 ? (
                <EmptyState title="No purchases here" />
              ) : (
                <Table>
                  <THead>
                    <TR>
                      <TH>User</TH>
                      <TH>Store</TH>
                      <TH>Plan</TH>
                      <TH>Status</TH>
                      <TH className="text-right">Paid</TH>
                      <TH>Expires</TH>
                      <TH>Pending change</TH>
                      <TH>Updated</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {d.subscriptions.map((s) => (
                      <TR key={s.id}>
                        <TD>
                          <UserRef user={s.user} />
                        </TD>
                        <TD>{storeLabel(s.store)}</TD>
                        <TD>
                          {humanize(s.plan)}
                          {s.product_id ? <p className="font-mono text-xs text-muted-foreground">{s.product_id}</p> : null}
                        </TD>
                        <TD>
                          <StatusBadge status={s.status} />
                        </TD>
                        <TD className="text-right tabular-nums">{money(s.amount_paid)}</TD>
                        <TD>{s.expires_at ? dateOnly(s.expires_at) : 'Never'}</TD>
                        <TD className="font-mono text-xs">{s.renews_to_product_id ?? '—'}</TD>
                        <TD>{dateTime(s.updated_at)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
            </Card>
            <Pagination page={page} pageSize={d.page_size} total={d.total} onPage={(p) => update({ page: String(p) })} />
            <Card className="mt-6">
              <CardHeader>
                <CardTitle>Recent store notices</CardTitle>
              </CardHeader>
              <CardContent>
                {d.notices.length === 0 ? (
                  <p className="text-sm text-muted-foreground">None yet.</p>
                ) : (
                  <Table>
                    <THead>
                      <TR>
                        <TH>Received</TH>
                        <TH>Store</TH>
                        <TH>Type</TH>
                        <TH>Outcome</TH>
                        <TH>User</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {d.notices.map((n, i) => (
                        <TR key={`${n.received_at}-${i}`}>
                          <TD>{dateTime(n.received_at)}</TD>
                          <TD>{storeLabel(n.store)}</TD>
                          <TD>
                            {humanize(n.notification_type)}
                            {n.subtype ? <span className="text-muted-foreground"> · {humanize(n.subtype)}</span> : null}
                          </TD>
                          <TD>{humanize(n.outcome)}</TD>
                          <TD>
                            <UserRef user={n.user} />
                          </TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </>
        ) : null}
      </QueryState>
    </>
  );
}
