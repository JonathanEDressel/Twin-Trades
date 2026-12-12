import * as React from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { fetchLogs } from '@/api/admin';
import { PageHeader } from '@/components/layout/AppLayout';
import { Pagination, QueryState } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import { dateTime } from '@/lib/format';
import { useUrlState } from './users/UsersPage';

const PAGE_SIZE = 50;

export function LogsPage() {
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const [open, setOpen] = React.useState<number | null>(null);
  const q = useQuery({ queryKey: ['admin', 'logs', page], queryFn: () => fetchLogs(page, PAGE_SIZE), placeholderData: keepPreviousData });
  return (
    <>
      <PageHeader
        title="Error logs"
        description="Server errors: exception type, request id and redacted stack frames. Exception messages are never stored."
      />
      <Card>
        <QueryState query={q} rows={10}>
          {q.data && q.data.logs.length === 0 ? (
            <EmptyState title="No errors logged" />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>When</TH>
                  <TH>Request</TH>
                  <TH>Status</TH>
                  <TH>Error</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {q.data?.logs.map((l) => (
                  <React.Fragment key={l.id}>
                    <TR>
                      <TD className="whitespace-nowrap">{dateTime(l.created_at)}</TD>
                      <TD className="font-mono text-xs">
                        {l.method ?? ''} {l.path ?? ''}
                      </TD>
                      <TD>{l.status_code ? <Badge variant="destructive">{l.status_code}</Badge> : '—'}</TD>
                      <TD className="font-mono text-xs">{l.message}</TD>
                      <TD className="text-right">
                        {l.traceback ? (
                          <Button variant="ghost" size="sm" aria-expanded={open === l.id} onClick={() => setOpen(open === l.id ? null : l.id)}>
                            {open === l.id ? 'Hide frames' : 'Stack frames'}
                          </Button>
                        ) : null}
                      </TD>
                    </TR>
                    {open === l.id && l.traceback ? (
                      <TR>
                        <TD colSpan={5}>
                          <pre className="max-h-96 overflow-auto rounded bg-muted p-3 text-xs">{l.traceback}</pre>
                        </TD>
                      </TR>
                    ) : null}
                  </React.Fragment>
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
