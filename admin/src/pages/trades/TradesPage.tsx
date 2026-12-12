import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { fetchBatches, fetchTradeSummary } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { FilterChips, Pagination, QueryState, StatGrid, StatTile, StatusBadge } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { Select } from '@/components/ui/input';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import type { CountRow } from '@/models/AdminOps';
import { dateTime, humanize, money } from '@/lib/format';
import { useUrlState } from '@/pages/users/UsersPage';

const PAGE_SIZE = 25;
const STATUSES = ['', 'previewed', 'confirmed', 'executing', 'completed', 'partial', 'failed', 'expired', 'cancelled'];
const KINDS = ['', 'initial_buy', 'rebalance', 'full_sell', 'add_funds', 'withdraw'];

const sum = (rows: CountRow[] | undefined, keys?: string[]) =>
  (rows ?? []).filter((r) => !keys || keys.includes(r.key)).reduce((a, r) => a + r.count, 0);

export function UserRef({ user }: { user: { id: number; username: string | null } | null }) {
  if (!user) return <span className="text-muted-foreground">—</span>;
  return (
    <Link to={`/users/${user.id}`} className="text-primary hover:underline">
      {user.username ?? `#${user.id}`}
    </Link>
  );
}

export function TradesPage() {
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const status = params.get('status') ?? '';
  const kind = params.get('kind') ?? '';
  const problems = params.get('problems') === '1';
  const userId = Number(params.get('user')) || undefined;

  const summary = useQuery({ queryKey: ['admin', 'trades', 'summary'], queryFn: () => fetchTradeSummary(7) });
  const q = useQuery({
    queryKey: ['admin', 'trades', 'batches', { page, status, kind, problems, userId }],
    queryFn: () => fetchBatches(page, { status: status || undefined, kind: kind || undefined, problems, userId }, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const s = summary.data;

  return (
    <>
      <PageHeader title="Trades" description="Order batches across all users. Users are shown by username and id only." />
      <QueryState query={summary} rows={1}>
        <StatGrid>
          <StatTile label="Batches (7 days)" value={sum(s?.batches_by_status)} />
          <StatTile label="Completed" value={sum(s?.batches_by_status, ['completed'])} tone="success" />
          <StatTile
            label="Failed or partial"
            value={sum(s?.batches_by_status, ['failed', 'partial'])}
            tone={sum(s?.batches_by_status, ['failed', 'partial']) ? 'destructive' : 'default'}
          />
          <StatTile
            label="Problem orders"
            value={sum(s?.problems_by_reason)}
            hint={(s?.problems_by_reason ?? [])
              .slice(0, 3)
              .map((r) => `${humanize(r.key)} ${r.count}`)
              .join(' · ')}
          />
        </StatGrid>
      </QueryState>
      <div className="my-4 flex flex-wrap items-center gap-3">
        <Select aria-label="Status" className="w-44" value={status} onChange={(e) => update({ status: e.target.value, page: null })}>
          {STATUSES.map((v) => (
            <option key={v} value={v}>
              {v ? humanize(v) : 'Any status'}
            </option>
          ))}
        </Select>
        <Select aria-label="Kind" className="w-44" value={kind} onChange={(e) => update({ kind: e.target.value, page: null })}>
          {KINDS.map((v) => (
            <option key={v} value={v}>
              {v ? humanize(v) : 'Any kind'}
            </option>
          ))}
        </Select>
        <FilterChips
          label="Problems"
          value={problems ? 'problems' : 'all'}
          onChange={(v) => update({ problems: v === 'problems' ? '1' : null, page: null })}
          options={[
            { value: 'all', label: 'All' },
            { value: 'problems', label: 'Problems only' },
          ]}
        />
        {userId ? (
          <Badge variant="outline">
            User #{userId}{' '}
            <button type="button" className="ml-1 cursor-pointer" aria-label="Clear user filter" onClick={() => update({ user: null, page: null })}>
              ×
            </button>
          </Badge>
        ) : null}
      </div>
      <Card>
        <QueryState query={q} rows={8}>
          {q.data && q.data.batches.length === 0 ? (
            <EmptyState title="No batches match" />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>Batch</TH>
                  <TH>Kind</TH>
                  <TH>Status</TH>
                  <TH>User</TH>
                  <TH>Portfolio</TH>
                  <TH>Brokerage</TH>
                  <TH className="text-right">Amount</TH>
                  <TH className="text-right">Orders</TH>
                  <TH>Created</TH>
                </TR>
              </THead>
              <TBody>
                {q.data?.batches.map((b) => (
                  <TR key={b.id}>
                    <TD>
                      <Link to={`/trades/${b.id}`} className="font-medium text-primary hover:underline">
                        #{b.id}
                      </Link>
                    </TD>
                    <TD>{humanize(b.kind)}</TD>
                    <TD>
                      <StatusBadge status={b.status} />
                    </TD>
                    <TD>
                      <UserRef user={b.user} />
                    </TD>
                    <TD>{b.portfolio_name ?? '—'}</TD>
                    <TD>{humanize(b.brokerage_slug)}</TD>
                    <TD className="text-right tabular-nums">{money(b.amount)}</TD>
                    <TD className="text-right tabular-nums">
                      {b.order_count}
                      {b.problem_count ? <span className="ml-1 text-destructive">({b.problem_count} problem)</span> : null}
                    </TD>
                    <TD>{dateTime(b.created_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </QueryState>
      </Card>
      {q.data ? <Pagination page={page} pageSize={PAGE_SIZE} total={q.data.total} onPage={(p) => update({ page: String(p) })} /> : null}
      {s && s.trades_by_status.length ? (
        <Card className="mt-6">
          <CardHeader>
            <CardTitle>Trades by status (7 days)</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3 text-sm">
            {s.trades_by_status.map((r) => (
              <span key={r.key} className="flex items-center gap-1.5">
                <StatusBadge status={r.key} /> {r.count}
              </span>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </>
  );
}
