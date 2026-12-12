import { useQuery } from '@tanstack/react-query';
import { fetchBrokerages } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { QueryState } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateTime, humanize } from '@/lib/format';
import { UserRef } from './trades/TradesPage';

export function BrokeragesPage() {
  const q = useQuery({ queryKey: ['admin', 'brokerages'], queryFn: fetchBrokerages });
  return (
    <>
      <PageHeader title="Brokerages" description="Account numbers are shown as their stored last 4 only. No tokens or account names." />
      <QueryState query={q} rows={6}>
        {q.data ? (
          <div className="grid gap-6">
            <Card>
              <CardHeader>
                <CardTitle>By brokerage</CardTitle>
              </CardHeader>
              <CardContent>
                <Table>
                  <THead>
                    <TR>
                      <TH>Brokerage</TH>
                      <TH className="text-right">Linked</TH>
                      <TH className="text-right">Disconnected</TH>
                      <TH className="text-right">Users</TH>
                      <TH className="text-right">Can trade</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {q.data.by_brokerage.map((b) => (
                      <TR key={b.brokerage_slug}>
                        <TD className="font-medium">{humanize(b.brokerage_slug)}</TD>
                        <TD className="text-right tabular-nums">{b.active}</TD>
                        <TD className="text-right tabular-nums">{b.disconnected}</TD>
                        <TD className="text-right tabular-nums">{b.users}</TD>
                        <TD className="text-right tabular-nums">{b.trade_enabled}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Recent links and disconnects</CardTitle>
              </CardHeader>
              <CardContent>
                <Table>
                  <THead>
                    <TR>
                      <TH>Brokerage</TH>
                      <TH>Account</TH>
                      <TH>User</TH>
                      <TH>State</TH>
                      <TH>Trading</TH>
                      <TH>Linked</TH>
                      <TH>Disconnected</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {q.data.recent.map((c) => (
                      <TR key={c.id}>
                        <TD>{c.brokerage_name ?? humanize(c.brokerage_slug)}</TD>
                        <TD className="font-mono">{c.account_number_masked ?? '—'}</TD>
                        <TD>
                          <UserRef user={c.user} />
                        </TD>
                        <TD>{c.is_active ? <Badge variant="success">Linked</Badge> : <Badge variant="secondary">Disconnected</Badge>}</TD>
                        <TD>{c.can_trade === null ? 'Unknown' : c.can_trade ? 'Yes' : 'Read-only'}</TD>
                        <TD>{dateTime(c.created_at)}</TD>
                        <TD>{dateTime(c.revoked_at)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </CardContent>
            </Card>
          </div>
        ) : null}
      </QueryState>
    </>
  );
}
