import { useQuery } from '@tanstack/react-query';
import { fetchSystem } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { KeyValue, QueryState, StatGrid, StatTile } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateTime, relative } from '@/lib/format';

export function SystemPage() {
  const q = useQuery({ queryKey: ['admin', 'system'], queryFn: fetchSystem, refetchInterval: 60_000 });
  const s = q.data;
  return (
    <>
      <PageHeader title="System health" description="Refreshes every minute." />
      <QueryState query={q}>
        {s ? (
          <div className="grid gap-6">
            <StatGrid>
              <StatTile label="Database" value={s.database_ok ? 'OK' : 'Failing'} tone={s.database_ok ? 'success' : 'destructive'} />
              <StatTile label="Trades (24h)" value={s.counts.trades_last_24h} />
              <StatTile
                label="Failed trades (24h)"
                value={s.counts.failed_trades_last_24h}
                tone={s.counts.failed_trades_last_24h ? 'destructive' : 'default'}
              />
              <StatTile label="Open rebalances" value={s.counts.pending_rebalances} />
              <StatTile label="Users" value={s.counts.users} hint={`${s.counts.active_users} active`} />
              <StatTile label="Active subscriptions" value={s.counts.active_subscriptions} />
              <StatTile label="Portfolios" value={s.counts.portfolios} hint={`${s.counts.public_portfolios} public`} />
              <StatTile label="Linked accounts" value={s.counts.active_connections} />
            </StatGrid>
            <Card>
              <CardHeader>
                <CardTitle>Scheduled jobs</CardTitle>
              </CardHeader>
              <CardContent>
                <Table>
                  <THead>
                    <TR>
                      <TH>Job</TH>
                      <TH>Enabled</TH>
                      <TH>Next run</TH>
                      <TH>Last run</TH>
                      <TH>Last error</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {s.jobs.map((j) => (
                      <TR key={j.id}>
                        <TD className="font-medium">{j.label}</TD>
                        <TD>{j.enabled ? <Badge variant="success">On</Badge> : <Badge variant="secondary">Off</Badge>}</TD>
                        <TD>{dateTime(j.next_run_at)}</TD>
                        <TD>{relative(j.last_run_at)}</TD>
                        <TD className="max-w-xs text-destructive">{j.last_error ?? <span className="text-muted-foreground">—</span>}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Data freshness</CardTitle>
              </CardHeader>
              <CardContent>
                <KeyValue
                  items={[
                    ['Environment', s.env],
                    ['Server time', dateTime(s.server_time)],
                    ['Price provider', s.price_provider],
                    ['Prices fetched', `${relative(s.prices_last_fetched_at)} (${s.price_symbols} symbols)`],
                    ['Performance computed', `${relative(s.performance_last_computed_at)} (${s.performance_portfolios} portfolios)`],
                  ]}
                />
              </CardContent>
            </Card>
          </div>
        ) : null}
      </QueryState>
    </>
  );
}
