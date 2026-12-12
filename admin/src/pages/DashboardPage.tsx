import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { ChevronRight } from 'lucide-react';
import { fetchRevenue, fetchSubscriptions, fetchSystem } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { QueryState, StatGrid, StatTile } from '@/components/common';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { humanize, money, storeLabel } from '@/lib/format';

export function DashboardPage() {
  const revenue = useQuery({ queryKey: ['admin', 'revenue'], queryFn: fetchRevenue });
  const system = useQuery({ queryKey: ['admin', 'system'], queryFn: fetchSystem, refetchInterval: 60_000 });
  const subs = useQuery({ queryKey: ['admin', 'subscriptions', 1, ''], queryFn: () => fetchSubscriptions(1) });
  const counts = system.data?.counts;

  const sections: { to: string; label: string; hint?: string; alert?: boolean }[] = [
    { to: '/trackers', label: 'Trackers', hint: counts ? `${counts.open_drafts} draft(s) to review` : undefined, alert: !!counts?.open_drafts },
    {
      to: '/trades',
      label: 'Trades',
      hint: counts ? `${counts.trades_last_24h} in 24h, ${counts.failed_trades_last_24h} failed` : undefined,
      alert: !!counts?.failed_trades_last_24h,
    },
    { to: '/rebalances', label: 'Rebalances', hint: counts ? `${counts.pending_rebalances} open` : undefined },
    { to: '/users', label: 'Users', hint: counts ? `${counts.active_users} active of ${counts.users}` : undefined },
    { to: '/portfolios', label: 'Portfolios', hint: counts ? `${counts.public_portfolios} public of ${counts.portfolios}` : undefined },
    { to: '/brokerages', label: 'Brokerages', hint: counts ? `${counts.active_connections} linked accounts` : undefined },
    { to: '/subscriptions', label: 'Subscriptions' },
    {
      to: '/system',
      label: 'System health',
      hint: system.data ? (system.data.database_ok ? 'Database OK' : 'Database check failed') : undefined,
      alert: system.data ? !system.data.database_ok : false,
    },
  ];

  return (
    <>
      <PageHeader title="Dashboard" description="Revenue and what needs attention." />
      <QueryState query={revenue} rows={2}>
        {revenue.data ? (
          <StatGrid>
            <StatTile label="Monthly recurring" value={money(revenue.data.monthly_revenue)} />
            <StatTile label="Total revenue" value={money(revenue.data.total_revenue)} />
            <StatTile label="Active subscriptions" value={revenue.data.active_subscriptions} />
            <StatTile
              label="By plan"
              value={Object.values(revenue.data.plan_breakdown).reduce((a, b) => a + b, 0)}
              hint={
                Object.entries(revenue.data.plan_breakdown)
                  .map(([plan, n]) => `${humanize(plan)} ${n}`)
                  .join(' · ') || 'None'
              }
            />
          </StatGrid>
        ) : null}
      </QueryState>
      {subs.data?.by_store && Object.keys(subs.data.by_store).length ? (
        <p className="mt-3 text-sm text-muted-foreground">
          Paying now by store:{' '}
          {Object.entries(subs.data.by_store)
            .map(([store, n]) => `${storeLabel(store)} ${n}`)
            .join(' · ')}
        </p>
      ) : null}
      <Card className="mt-6">
        <CardHeader>
          <CardTitle>Sections</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-1 md:grid-cols-2">
          {sections.map((s) => (
            <Link key={s.to} to={s.to} className="flex items-center justify-between rounded-md px-3 py-2.5 hover:bg-muted">
              <span className="font-medium">{s.label}</span>
              <span className={s.alert ? 'flex items-center gap-1 text-sm text-destructive' : 'flex items-center gap-1 text-sm text-muted-foreground'}>
                {s.hint}
                <ChevronRight className="h-4 w-4" />
              </span>
            </Link>
          ))}
        </CardContent>
      </Card>
    </>
  );
}
