import * as React from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router';
import { fetchUsers } from '@/api/admin';
import { useAuth } from '@/auth/AuthProvider';
import { PageHeader } from '@/components/layout/AppLayout';
import { FilterChips, Pagination, QueryState, StatusBadge, useDebounced } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { Input, Select } from '@/components/ui/input';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateOnly, humanize, money, ROLE_LABELS, storeLabel } from '@/lib/format';

const PAGE_SIZE = 25;
const SORTS = [
  { value: 'created_at:desc', label: 'Newest first' },
  { value: 'created_at:asc', label: 'Oldest first' },
  { value: 'username:asc', label: 'Username A–Z' },
  { value: 'role:desc', label: 'Role' },
  { value: 'is_active:asc', label: 'Inactive first' },
  { value: 'subscription_status:asc', label: 'Subscription status' },
  { value: 'subscription_plan:asc', label: 'Plan' },
];

export function RoleBadge({ role }: { role: string }) {
  return (
    <Badge variant={role === 'ultimate_admin' ? 'destructive' : role === 'admin' ? 'default' : 'secondary'}>
      {ROLE_LABELS[role] ?? humanize(role)}
    </Badge>
  );
}

/** Read and write a page's filters in the URL, so they survive reloads of the view and links. */
export function useUrlState() {
  const [params, setParams] = useSearchParams();
  const update = React.useCallback(
    (next: Record<string, string | null>) => {
      setParams((prev) => {
        const p = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(next)) {
          if (v === null || v === '') p.delete(k);
          else p.set(k, v);
        }
        return p;
      });
    },
    [setParams],
  );
  return [params, update] as const;
}

export function UsersPage() {
  const { isSiteAdmin } = useAuth();
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const view = isSiteAdmin && params.get('view') === 'deleted' ? 'deleted' : 'accounts';
  const sort = params.get('sort') ?? 'created_at:desc';
  const [search, setSearch] = React.useState(params.get('q') ?? '');
  const debounced = useDebounced(search.trim());

  React.useEffect(() => {
    if ((params.get('q') ?? '') !== debounced) update({ q: debounced, page: null });
  }, [debounced, params, update]);

  const [sortBy, sortOrder] = sort.split(':') as [string, 'asc' | 'desc'];
  const q = useQuery({
    queryKey: ['admin', 'users', { page, debounced, sort, view }],
    queryFn: () => fetchUsers({ page, pageSize: PAGE_SIZE, search: debounced, sortBy, sortOrder, deleted: view === 'deleted' }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader title="Users" description="Emails are masked in this list; open an account to see its full details." />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Input
          type="search"
          placeholder="Search username or email"
          aria-label="Search users"
          className="max-w-xs"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Select aria-label="Sort" className="w-48" value={sort} onChange={(e) => update({ sort: e.target.value, page: null })}>
          {SORTS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </Select>
        {isSiteAdmin ? (
          <FilterChips
            label="Which accounts"
            value={view}
            onChange={(v) => update({ view: v === 'deleted' ? 'deleted' : null, page: null })}
            options={[
              { value: 'accounts', label: 'Accounts' },
              { value: 'deleted', label: 'Deleted' },
            ]}
          />
        ) : null}
      </div>
      <Card>
        <QueryState query={q} rows={8}>
          {q.data && q.data.users.length === 0 ? (
            <EmptyState title="No users match" />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>User</TH>
                  <TH>Email</TH>
                  <TH>Role</TH>
                  <TH>Status</TH>
                  <TH>2FA</TH>
                  <TH>Subscription</TH>
                  <TH className="text-right">Portfolios</TH>
                  <TH className="text-right">Invested</TH>
                  <TH>{view === 'deleted' ? 'Deleted' : 'Joined'}</TH>
                </TR>
              </THead>
              <TBody>
                {q.data?.users.map((u) => (
                  <TR key={u.id}>
                    <TD>
                      <Link to={`/users/${u.id}`} className="font-medium text-primary hover:underline">
                        {u.username}
                      </Link>
                      {u.display_name ? <p className="text-xs text-muted-foreground">{u.display_name}</p> : null}
                    </TD>
                    <TD className="font-mono text-xs">{u.email}</TD>
                    <TD>
                      <RoleBadge role={u.role} />
                    </TD>
                    <TD>{u.is_active ? <Badge variant="success">Active</Badge> : <Badge variant="secondary">Inactive</Badge>}</TD>
                    <TD>
                      {u.role === 'user' ? (
                        <span className="text-muted-foreground">—</span>
                      ) : u.mfa_enabled ? (
                        'On'
                      ) : (
                        <Badge variant="warning">Not set up</Badge>
                      )}
                    </TD>
                    <TD>
                      {u.subscription_exempt ? (
                        <Badge variant="outline">Exempt</Badge>
                      ) : u.subscription_status ? (
                        <span className="flex flex-wrap items-center gap-1.5">
                          <StatusBadge status={u.subscription_status} />
                          <span className="text-xs text-muted-foreground">
                            {humanize(u.subscription_plan)} · {storeLabel(u.subscription_store)}
                          </span>
                        </span>
                      ) : (
                        <span className="text-muted-foreground">None</span>
                      )}
                    </TD>
                    <TD className="text-right tabular-nums">{u.portfolio_count}</TD>
                    <TD className="text-right tabular-nums">{money(u.invested_amount)}</TD>
                    <TD>{dateOnly(view === 'deleted' ? u.deleted_at : u.created_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </QueryState>
      </Card>
      {q.data ? <Pagination page={page} pageSize={PAGE_SIZE} total={q.data.total} onPage={(p) => update({ page: String(p) })} /> : null}
    </>
  );
}
