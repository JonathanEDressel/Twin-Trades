import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';
import { Plus, RefreshCw } from 'lucide-react';
import {
  discardDraft,
  fetchCongressStatus,
  fetchDraft,
  fetchDrafts,
  fetchSec13fStatus,
  publishDraft,
  requestCongressFetch,
  requestSec13fFetch,
} from '@/api/trackers';
import { errorMessage } from '@/api/client';
import { useStepUp } from '@/auth/StepUpProvider';
import { PageHeader } from '@/components/layout/AppLayout';
import { ConfirmDialog, FilterChips, KeyValue, QueryState, StatusBadge, useFlash } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Alert, EmptyState } from '@/components/ui/feedback';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import type { DraftSummary } from '@/models/Congress';
import { dateOnly, dateTime, humanize, pct, relative } from '@/lib/format';
import { CreateTrackerDialog } from './CreateTrackerDialog';

type DraftStatus = DraftSummary['status'];

export function TrackersPage() {
  const qc = useQueryClient();
  const [flash, setFlash] = useFlash();
  const [status, setStatus] = React.useState<DraftStatus>('draft');
  const [openDraft, setOpenDraft] = React.useState<number | null>(null);
  const [creating, setCreating] = React.useState(false);

  const congress = useQuery({ queryKey: ['admin', 'congress', 'status'], queryFn: fetchCongressStatus });
  const sec13f = useQuery({ queryKey: ['admin', 'sec13f', 'status'], queryFn: fetchSec13fStatus });
  const drafts = useQuery({ queryKey: ['admin', 'drafts', status], queryFn: () => fetchDrafts(status) });

  const fetchNow = useMutation({
    mutationFn: (which: 'congress' | 'sec13f') => (which === 'congress' ? requestCongressFetch() : requestSec13fFetch()),
    onSuccess: (r) => {
      setFlash(r.message);
      setTimeout(() => void qc.invalidateQueries({ queryKey: ['admin'] }), 5000);
    },
    onError: (e) => setFlash(errorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="Trackers"
        description="Portfolios that follow public disclosures (Congress STOCK Act filings and 13F hedge-fund filings). Nothing trades until followers approve."
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" />
            New tracker
          </Button>
        }
      />
      {flash}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Congress</CardTitle>
            <CardDescription>House{congress.data?.senate_enabled ? ' and Senate' : ''} disclosures.</CardDescription>
          </CardHeader>
          <CardContent>
            <QueryState query={congress} rows={2}>
              {congress.data ? (
                <div className="grid gap-3">
                  <KeyValue
                    items={[
                      ['Scheduled fetch', congress.data.fetch_enabled ? 'On' : 'Off'],
                      ['Last fetch', relative(congress.data.last_fetch_at)],
                      ['Open drafts', congress.data.open_drafts],
                    ]}
                  />
                  {congress.data.last_error ? <Alert variant="destructive">{congress.data.last_error}</Alert> : null}
                  <div>
                    <Button variant="outline" disabled={fetchNow.isPending} onClick={() => fetchNow.mutate('congress')}>
                      <RefreshCw className="h-4 w-4" />
                      Fetch now
                    </Button>
                  </div>
                </div>
              ) : null}
            </QueryState>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Hedge funds (13F)</CardTitle>
            <CardDescription>Quarterly filings, up to 45 days late, long positions only.</CardDescription>
          </CardHeader>
          <CardContent>
            <QueryState query={sec13f} rows={2}>
              {sec13f.data ? (
                <div className="grid gap-3">
                  <KeyValue
                    items={[
                      ['Scheduled fetch', sec13f.data.fetch_enabled ? 'On' : 'Off'],
                      ['SEC contact set', sec13f.data.configured ? 'Yes' : 'No (fetching is off)'],
                      ['OpenFIGI key', sec13f.data.figi_key ? 'Yes' : 'No (slower mapping)'],
                      ['Last fetch', relative(sec13f.data.last_fetch_at)],
                      ['Funds tracked', sec13f.data.tracked],
                    ]}
                  />
                  {sec13f.data.last_error ? <Alert variant="destructive">{sec13f.data.last_error}</Alert> : null}
                  <div>
                    <Button
                      variant="outline"
                      disabled={fetchNow.isPending || !sec13f.data.configured}
                      onClick={() => fetchNow.mutate('sec13f')}
                    >
                      <RefreshCw className="h-4 w-4" />
                      Fetch now
                    </Button>
                  </div>
                </div>
              ) : null}
            </QueryState>
          </CardContent>
        </Card>
      </div>
      <Card className="mt-6">
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Allocation drafts</CardTitle>
          <FilterChips
            label="Draft status"
            value={status}
            onChange={setStatus}
            options={[
              { value: 'draft', label: 'To review' },
              { value: 'published', label: 'Published' },
              { value: 'discarded', label: 'Discarded' },
            ]}
          />
        </CardHeader>
        <CardContent>
          <QueryState query={drafts} rows={4}>
            {drafts.data && drafts.data.length === 0 ? (
              <EmptyState title={status === 'draft' ? 'Nothing to review' : 'None'} />
            ) : (
              <Table>
                <THead>
                  <TR>
                    <TH>Portfolio</TH>
                    <TH>Status</TH>
                    <TH className="text-right">Positions</TH>
                    <TH className="text-right">Changes</TH>
                    <TH className="text-right">Warnings</TH>
                    <TH>Created</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {drafts.data?.map((d) => (
                    <TR key={d.id}>
                      <TD>
                        <Link to={`/portfolios/${d.portfolio_id}`} className="text-primary hover:underline">
                          {d.portfolio_name}
                        </Link>{' '}
                        {d.portfolio_is_active ? <Badge variant="success">Public</Badge> : <Badge variant="secondary">Private</Badge>}
                      </TD>
                      <TD>
                        <StatusBadge status={d.status} />
                      </TD>
                      <TD className="text-right tabular-nums">{d.positions}</TD>
                      <TD className="text-right tabular-nums">{d.changes}</TD>
                      <TD className="text-right tabular-nums">{d.warnings ? <span className="text-destructive">{d.warnings}</span> : 0}</TD>
                      <TD>{dateTime(d.created_at)}</TD>
                      <TD className="text-right">
                        <Button variant="outline" size="sm" onClick={() => setOpenDraft(d.id)}>
                          {d.status === 'draft' ? 'Review' : 'View'}
                        </Button>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </QueryState>
        </CardContent>
      </Card>
      <DraftDialog id={openDraft} onClose={() => setOpenDraft(null)} onDone={(m) => setFlash(m)} />
      <CreateTrackerDialog open={creating} onClose={() => setCreating(false)} onCreated={(m) => setFlash(m)} />
    </>
  );
}

function DraftDialog({ id, onClose, onDone }: { id: number | null; onClose: () => void; onDone: (message: string) => void }) {
  const qc = useQueryClient();
  const withStepUp = useStepUp();
  const [confirm, setConfirm] = React.useState<null | 'publish' | 'discard'>(null);
  const q = useQuery({ queryKey: ['admin', 'draft', id], queryFn: () => fetchDraft(id!), enabled: id !== null });
  const d = q.data;

  const finish = async (message: string) => {
    onDone(message);
    onClose();
    await qc.invalidateQueries({ queryKey: ['admin'] });
  };

  return (
    <>
      <Dialog
        open={id !== null && confirm === null}
        onClose={onClose}
        title={d ? d.portfolio_name : 'Draft'}
        description={d ? `Proposed ${dateTime(d.created_at)} · ${d.followers} follower(s) would be asked to rebalance` : undefined}
        className="w-[min(56rem,calc(100vw-2rem))]"
        footer={
          d?.status === 'draft' ? (
            <>
              <Button variant="outline" onClick={() => setConfirm('discard')}>
                Discard
              </Button>
              <Button onClick={() => setConfirm('publish')}>Publish</Button>
            </>
          ) : undefined
        }
      >
        <QueryState query={q} rows={6}>
          {d ? (
            <div className="grid gap-5">
              {d.warning_list.length ? (
                <Alert variant="warning" title="Check before publishing">
                  <ul className="list-disc pl-4">
                    {d.warning_list.map((w) => (
                      <li key={w.code}>{w.text}</li>
                    ))}
                  </ul>
                </Alert>
              ) : null}
              <div>
                <h3 className="mb-2 text-sm font-semibold">Changes</h3>
                <Table>
                  <THead>
                    <TR>
                      <TH>Ticker</TH>
                      <TH>Change</TH>
                      <TH className="text-right">Now</TH>
                      <TH className="text-right">Proposed</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {d.diff.map((row) => (
                      <TR key={row.ticker}>
                        <TD className="font-mono">{row.ticker}</TD>
                        <TD>
                          <Badge
                            variant={row.change === 'added' ? 'success' : row.change === 'removed' ? 'destructive' : row.change === 'changed' ? 'warning' : 'secondary'}
                          >
                            {humanize(row.change)}
                          </Badge>
                        </TD>
                        <TD className="text-right tabular-nums">{pct(row.current_pct)}</TD>
                        <TD className="text-right tabular-nums">{pct(row.new_pct)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </div>
              <div>
                <h3 className="mb-2 text-sm font-semibold">Method</h3>
                <KeyValue
                  items={(
                    [
                      ['Basis', d.method.label],
                      ['Fund CIK', d.method.cik],
                      ['Quarter', d.method.period ? dateOnly(d.method.period) : undefined],
                      ['Positions reported', d.method.positions_reported],
                      ['Value covered', d.method.coverage_pct !== undefined ? pct(d.method.coverage_pct, 1) : undefined],
                      ['Members used', d.method.members_used],
                      ['Trades used', d.method.trade_count],
                      ['Last disclosed', d.method.last_disclosed ? dateOnly(d.method.last_disclosed) : undefined],
                      ['Average lag (days)', d.method.avg_lag_days ?? undefined],
                      ['Window (months)', d.method.window_months],
                      ['Max positions', d.method.max_positions],
                    ] as [string, React.ReactNode][]
                  ).filter(([, v]) => v !== undefined && v !== null)}
                />
              </div>
              {d.reviewed_at ? <p className="text-xs text-muted-foreground">Reviewed {dateTime(d.reviewed_at)}</p> : null}
            </div>
          ) : null}
        </QueryState>
      </Dialog>
      <ConfirmDialog
        open={confirm === 'publish'}
        title="Publish this allocation?"
        body={
          <p>
            The portfolio's holdings are replaced and its {d?.followers ?? 0} follower(s) get a rebalance to review. Nothing trades
            until each of them approves. This asks for an authenticator code.
          </p>
        }
        confirmLabel="Publish"
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          const r = await withStepUp(`Publish the draft for ${d?.portfolio_name}`, (t) => publishDraft(id!, { stepUpToken: t }));
          setConfirm(null);
          await finish(r.message);
        }}
      />
      <ConfirmDialog
        open={confirm === 'discard'}
        title="Discard this draft?"
        body={<p>This exact allocation won't be proposed again.</p>}
        confirmLabel="Discard"
        destructive
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          const r = await discardDraft(id!);
          setConfirm(null);
          await finish(r.message);
        }}
      />
    </>
  );
}
