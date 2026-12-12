import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import { fetchBatch } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { KeyValue, QueryState, StatusBadge } from '@/components/common';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateTime, humanize, money } from '@/lib/format';
import { UserRef } from './TradesPage';

export function TradeDetailPage() {
  const id = Number(useParams().id);
  const q = useQuery({ queryKey: ['admin', 'trades', 'batch', id], queryFn: () => fetchBatch(id), enabled: Number.isFinite(id) });
  const b = q.data;
  return (
    <>
      <p className="mb-2 text-sm">
        <Link to="/trades" className="text-muted-foreground hover:underline">
          ← Trades
        </Link>
      </p>
      <QueryState query={q} rows={6}>
        {b ? (
          <>
            <PageHeader title={`Batch #${b.id}`} description={`${humanize(b.kind)} · ${b.portfolio_name ?? 'No portfolio'}`} />
            <Card className="mb-6">
              <CardContent className="pt-5">
                <KeyValue
                  items={[
                    ['Status', <StatusBadge key="s" status={b.status} />],
                    ['User', <UserRef key="u" user={b.user} />],
                    ['Brokerage', humanize(b.brokerage_slug)],
                    ['Amount', money(b.amount)],
                    ['Created', dateTime(b.created_at)],
                    ['Confirmed', dateTime(b.confirmed_at)],
                    ['Completed', dateTime(b.completed_at)],
                    ['Preview expired', dateTime(b.expires_at)],
                  ]}
                />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Orders</CardTitle>
              </CardHeader>
              <CardContent>
                <Table>
                  <THead>
                    <TR>
                      <TH>#</TH>
                      <TH>Ticker</TH>
                      <TH>Side</TH>
                      <TH className="text-right">Units / dollars</TH>
                      <TH className="text-right">Estimate</TH>
                      <TH>Order</TH>
                      <TH>Trade</TH>
                      <TH className="text-right">Filled</TH>
                      <TH>Reason</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {b.orders.map((o) => (
                      <TR key={o.id}>
                        <TD className="tabular-nums">{o.seq}</TD>
                        <TD className="font-mono">{o.ticker}</TD>
                        <TD>{humanize(o.action)}</TD>
                        <TD className="text-right tabular-nums">{o.units ?? (o.notional ? money(o.notional) : '—')}</TD>
                        <TD className="text-right tabular-nums">{money(o.est_amount)}</TD>
                        <TD>
                          <StatusBadge status={o.status} />
                        </TD>
                        <TD>
                          <StatusBadge status={o.trade_status} />
                        </TD>
                        <TD className="text-right tabular-nums">
                          {o.filled_units ? `${o.filled_units} @ ${money(o.filled_price)}` : '—'}
                        </TD>
                        <TD className="text-xs text-destructive">{o.block_reason ?? o.trade_error ?? ''}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </CardContent>
            </Card>
          </>
        ) : null}
      </QueryState>
    </>
  );
}
