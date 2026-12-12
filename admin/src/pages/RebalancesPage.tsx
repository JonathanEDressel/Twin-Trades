import type * as React from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { fetchRebalances } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { FilterChips, Pagination, QueryState, StatusBadge } from '@/components/common';
import { Card, CardContent } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import type { AdminRebalanceRow } from '@/models/AdminOps';
import { dateTime, pct, relative } from '@/lib/format';
import { useUrlState } from '@/pages/users/UsersPage';

type View = 'open' | 'closed' | 'all';

function ResponseBar({ row }: { row: AdminRebalanceRow }) {
  const total = Math.max(1, row.followers);
  const parts = [
    { n: row.approved, cls: 'bg-success', label: 'approved' },
    { n: row.skipped, cls: 'bg-muted-foreground/50', label: 'skipped' },
    { n: row.waiting, cls: 'bg-border', label: 'no answer' },
  ];
  return (
    <div className="grid gap-1">
      <svg
        role="img"
        aria-label={`${row.approved} approved, ${row.skipped} skipped, ${row.waiting} no answer`}
        viewBox="0 0 100 4"
        preserveAspectRatio="none"
        className="h-2 w-full overflow-hidden rounded"
      >
        {
          parts.reduce<{ x: number; nodes: React.ReactNode[] }>(
            (acc, p) => {
              const w = (p.n / total) * 100;
              acc.nodes.push(<rect key={p.label} x={acc.x} y={0} width={w} height={4} className={p.cls.replace('bg-', 'fill-')} />);
              acc.x += w;
              return acc;
            },
            { x: 0, nodes: [] },
          ).nodes
        }
      </svg>
      <p className="text-xs text-muted-foreground">
        {row.approved} approved · {row.skipped} skipped · {row.waiting} no answer · {row.traded} traded · {row.followers} followers
      </p>
    </div>
  );
}

export function RebalancesPage() {
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const view = (params.get('show') as View) || 'open';
  const open = view === 'all' ? undefined : view === 'open';
  const q = useQuery({
    queryKey: ['admin', 'rebalances', page, view],
    queryFn: () => fetchRebalances(page, open),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader title="Rebalances" description="Each portfolio update and how its followers answered." />
      <div className="mb-4">
        <FilterChips
          label="Which updates"
          value={view}
          onChange={(v) => update({ show: v === 'open' ? null : v, page: null })}
          options={[
            { value: 'open', label: 'Open' },
            { value: 'closed', label: 'Closed' },
            { value: 'all', label: 'All' },
          ]}
        />
      </div>
      <QueryState query={q} rows={5}>
        {q.data && q.data.events.length === 0 ? (
          <EmptyState title="No rebalances here" />
        ) : (
          <div className="grid gap-3">
            {q.data?.events.map((r) => (
              <Card key={r.id}>
                <CardContent className="grid gap-3 pt-5 md:grid-cols-[1fr_1fr]">
                  <div className="grid gap-1">
                    <div className="flex items-center gap-2">
                      <Link to={`/portfolios/${r.portfolio_id}`} className="font-medium text-primary hover:underline">
                        {r.portfolio_name ?? `Portfolio #${r.portfolio_id}`}
                      </Link>
                      <StatusBadge status={r.status} />
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Sent {dateTime(r.created_at)} by {r.triggered_by ?? 'the system'} · window ends {relative(r.expires_at)}
                    </p>
                    <ResponseBar row={r} />
                  </div>
                  <div className="flex flex-wrap content-start gap-1.5 text-xs">
                    {r.changes.map((c) => (
                      <span key={c.ticker} className="rounded border px-2 py-1 font-mono">
                        {c.ticker} {c.previous_target_pct === null ? 'new' : pct(c.previous_target_pct)} → {pct(c.target_pct)}
                      </span>
                    ))}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </QueryState>
      {q.data ? (
        <Pagination page={page} pageSize={q.data.page_size} total={q.data.total} onPage={(p) => update({ page: String(p) })} />
      ) : null}
    </>
  );
}
