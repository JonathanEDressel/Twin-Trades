import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { fetchChangelog } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { Pagination, QueryState } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateTime, humanize } from '@/lib/format';
import { useUrlState } from './users/UsersPage';

const PAGE_SIZE = 50;

function entityLink(type: string, id: number | null) {
  if (id === null) return humanize(type);
  if (type === 'user') return <Link to={`/users/${id}`} className="text-primary hover:underline">User #{id}</Link>;
  if (type === 'portfolio' || type === 'user_portfolio')
    return <Link to={`/portfolios/${id}`} className="text-primary hover:underline">Portfolio #{id}</Link>;
  return `${humanize(type)} #${id}`;
}

export function ChangelogPage() {
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const q = useQuery({
    queryKey: ['admin', 'changelog', page],
    queryFn: () => fetchChangelog(page, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader title="Change log" description="Every admin action: who, what and when. Never passwords, tokens or emails." />
      <Card>
        <QueryState query={q} rows={10}>
          {q.data && q.data.entries.length === 0 ? (
            <EmptyState title="Nothing logged yet" />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>When</TH>
                  <TH>Who</TH>
                  <TH>Action</TH>
                  <TH>On</TH>
                  <TH>Detail</TH>
                </TR>
              </THead>
              <TBody>
                {q.data?.entries.map((e) => (
                  <TR key={e.id}>
                    <TD className="whitespace-nowrap">{dateTime(e.created_at)}</TD>
                    <TD>
                      {e.actor_id === null ? (
                        <Badge variant="outline">Server script</Badge>
                      ) : (
                        <Link to={`/users/${e.actor_id}`} className="text-primary hover:underline">
                          #{e.actor_id}
                        </Link>
                      )}
                    </TD>
                    <TD>
                      <Badge variant="secondary">{humanize(e.action)}</Badge>
                    </TD>
                    <TD>{entityLink(e.entity_type, e.entity_id)}</TD>
                    <TD className="max-w-md break-words font-mono text-xs">{e.detail ?? ''}</TD>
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
