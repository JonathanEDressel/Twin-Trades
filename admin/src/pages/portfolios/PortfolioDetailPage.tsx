import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router';
import { Plus, Trash2 } from 'lucide-react';
import { deletePortfolio, fetchPortfolio, togglePortfolio, updateHoldings, updatePortfolio } from '@/api/admin';
import { errorMessage } from '@/api/client';
import { useStepUp } from '@/auth/StepUpProvider';
import { PageHeader } from '@/components/layout/AppLayout';
import { ConfirmDialog, isCancelled, KeyValue, QueryState, StatGrid, StatTile, useFlash } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Alert } from '@/components/ui/feedback';
import { Field, Input, Textarea } from '@/components/ui/input';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import type { AdminPortfolio, HoldingInput } from '@/models/Admin';
import { dateOnly, dateTime, httpsOnly, humanize, money, pct } from '@/lib/format';

export function PortfolioDetailPage() {
  const id = Number(useParams().id);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const withStepUp = useStepUp();
  const [flash, setFlash] = useFlash();
  const [deleting, setDeleting] = React.useState(false);
  const q = useQuery({ queryKey: ['admin', 'portfolio', id], queryFn: () => fetchPortfolio(id), enabled: Number.isFinite(id) });

  const refresh = (p?: AdminPortfolio) => {
    if (p) qc.setQueryData(['admin', 'portfolio', id], p);
    return qc.invalidateQueries({ queryKey: ['admin'] });
  };
  const toggle = useMutation({
    mutationFn: () => togglePortfolio(id),
    onSuccess: (p) => {
      setFlash(`Now ${p.is_active ? 'public' : 'private'}.`);
      void refresh(p);
    },
    onError: (e) => setFlash(errorMessage(e)),
  });

  const p = q.data;
  return (
    <>
      <p className="mb-2 text-sm">
        <Link to="/portfolios" className="text-muted-foreground hover:underline">
          ← Portfolios
        </Link>
      </p>
      <QueryState query={q} rows={6}>
        {p ? (
          <>
            <PageHeader
              title={p.name}
              description={
                <span className="flex items-center gap-2">
                  {p.is_active ? <Badge variant="success">Public</Badge> : <Badge variant="secondary">Private</Badge>}
                  <span>{humanize(p.source ?? 'curated')}</span>
                </span>
              }
              actions={
                <>
                  <Button variant="outline" disabled={toggle.isPending} onClick={() => toggle.mutate()}>
                    Make {p.is_active ? 'private' : 'public'}
                  </Button>
                  <Button variant="destructive" onClick={() => setDeleting(true)}>
                    Delete
                  </Button>
                </>
              }
            />
            {flash}
            <StatGrid>
              <StatTile label="Followers" value={p.user_count} />
              <StatTile label="Invested" value={money(p.total_invested)} />
              <StatTile label="Holdings" value={p.holdings.length} />
              <StatTile label="1 year (hypothetical)" value={pct(p.return_1y)} hint="Past performance does not guarantee future results." />
            </StatGrid>
            {p.tracker ? (
              <Alert className="mt-6" title={`Tracker: ${p.tracker.label}`}>
                Holdings come from drafts reviewed on the Trackers page. {p.tracker.data_limits}
              </Alert>
            ) : null}
            <div className="mt-6 grid gap-6 lg:grid-cols-2">
              <DetailsCard key={`d${q.dataUpdatedAt}`} portfolio={p} onSaved={(np) => { setFlash('Details saved.'); void refresh(np); }} />
              <HoldingsCard
                key={`h${q.dataUpdatedAt}`}
                portfolio={p}
                onSaved={(np) => {
                  setFlash('Holdings saved. Followers get a rebalance to review and approve.');
                  void refresh(np);
                }}
              />
            </div>
            <Card className="mt-6">
              <CardHeader>
                <CardTitle>Holding history</CardTitle>
              </CardHeader>
              <CardContent>
                {p.holding_history.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No changes yet.</p>
                ) : (
                  <Table>
                    <THead>
                      <TR>
                        <TH>When</TH>
                        <TH>Ticker</TH>
                        <TH>Change</TH>
                        <TH className="text-right">From</TH>
                        <TH className="text-right">To</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {p.holding_history.map((h) => (
                        <TR key={h.id}>
                          <TD>{dateTime(h.changed_at)}</TD>
                          <TD className="font-mono">{h.ticker}</TD>
                          <TD>{humanize(h.change_type)}</TD>
                          <TD className="text-right tabular-nums">{pct(h.old_target_pct)}</TD>
                          <TD className="text-right tabular-nums">{h.change_type === 'removed' ? '—' : pct(h.target_pct)}</TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                )}
              </CardContent>
            </Card>
            <ConfirmDialog
              open={deleting}
              title={`Delete ${p.name}?`}
              body={<p>Only a portfolio nobody has ever followed can be deleted. Otherwise make it private.</p>}
              confirmLabel="Delete portfolio"
              destructive
              onClose={() => setDeleting(false)}
              onConfirm={async () => {
                await withStepUp(`Delete the portfolio ${p.name}`, (t) => deletePortfolio(p.id, { stepUpToken: t }));
                await qc.invalidateQueries({ queryKey: ['admin'] });
                navigate('/portfolios');
              }}
            />
          </>
        ) : null}
      </QueryState>
    </>
  );
}

function DetailsCard({ portfolio, onSaved }: { portfolio: AdminPortfolio; onSaved: (p: AdminPortfolio) => void }) {
  const [name, setName] = React.useState(portfolio.name);
  const [description, setDescription] = React.useState(portfolio.description ?? '');
  const [icon, setIcon] = React.useState(portfolio.icon_url ?? '');
  const [error, setError] = React.useState<string | null>(null);
  const iconInvalid = icon.trim() !== '' && !httpsOnly(icon);
  const dirty = name !== portfolio.name || description !== (portfolio.description ?? '') || icon !== (portfolio.icon_url ?? '');

  const save = useMutation({
    mutationFn: () =>
      updatePortfolio(portfolio.id, { name: name.trim(), description: description.trim(), icon_url: icon.trim() || undefined }),
    onSuccess: (p) => {
      setError(null);
      onSaved(p);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (dirty && !iconInvalid) save.mutate();
          }}
        >
          {error ? <Alert variant="destructive">{error}</Alert> : null}
          <Field label="Name" htmlFor="d-name">
            <Input id="d-name" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Description" htmlFor="d-desc">
            <Textarea id="d-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Field label="Image URL" htmlFor="d-icon" error={iconInvalid ? 'Use an https:// address.' : null}>
            <Input id="d-icon" inputMode="url" value={icon} onChange={(e) => setIcon(e.target.value)} />
          </Field>
          <KeyValue items={[['Created', dateOnly(portfolio.created_at)], ['ID', portfolio.id]]} />
          <div className="flex justify-end">
            <Button type="submit" disabled={!dirty || iconInvalid || !name.trim() || save.isPending}>
              {save.isPending ? 'Saving…' : 'Save details'}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

/** Percent string → hundredths, or null if it isn't a valid 0.01–100 value. */
function toHundredths(value: string): number | null {
  const v = value.trim();
  if (!/^\d{1,3}(\.\d{1,2})?$/.test(v)) return null;
  const n = Math.round(Number(v) * 100);
  return n > 0 && n <= 10_000 ? n : null;
}

function HoldingsCard({ portfolio, onSaved }: { portfolio: AdminPortfolio; onSaved: (p: AdminPortfolio) => void }) {
  const withStepUp = useStepUp();
  const initial = React.useMemo<HoldingInput[]>(
    () => portfolio.holdings.map((h) => ({ ticker: h.ticker, target_pct: Number(h.target_pct).toFixed(2) })),
    [portfolio.holdings],
  );
  const [rows, setRows] = React.useState<HoldingInput[]>(initial);
  const [error, setError] = React.useState<string | null>(null);

  const tickers = rows.map((r) => r.ticker.trim().toUpperCase());
  const parsed = rows.map((r) => toHundredths(r.target_pct));
  const total = parsed.reduce<number>((a, b) => a + (b ?? 0), 0);
  const tickerOk = (t: string) => /^[A-Z][A-Z0-9.-]{0,9}$/.test(t);
  const duplicates = new Set(tickers.filter((t, i) => t && tickers.indexOf(t) !== i));
  const valid =
    rows.length > 0 && rows.every((_, i) => tickerOk(tickers[i]) && parsed[i] !== null) && duplicates.size === 0 && total === 10_000;
  const dirty = JSON.stringify(rows) !== JSON.stringify(initial);

  const save = useMutation({
    mutationFn: () =>
      withStepUp(`Replace the holdings of ${portfolio.name}. Followers get a rebalance to approve.`, (t) =>
        updateHoldings(
          portfolio.id,
          rows.map((_, i) => ({ ticker: tickers[i], target_pct: (parsed[i]! / 100).toFixed(2) })),
          { stepUpToken: t },
        ),
      ),
    onSuccess: (p) => {
      setError(null);
      onSaved(p);
    },
    onError: (e) => {
      if (!isCancelled(e)) setError(errorMessage(e));
    },
  });

  const set = (i: number, patch: Partial<HoldingInput>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Holdings</CardTitle>
        <CardDescription>Targets must add up to exactly 100%. Saving asks for an authenticator code and starts a rebalance.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        <Table>
          <THead>
            <TR>
              <TH>Ticker</TH>
              <TH className="w-32">Target %</TH>
              <TH className="w-10" />
            </TR>
          </THead>
          <TBody>
            {rows.map((r, i) => (
              <TR key={i}>
                <TD>
                  <Input
                    aria-label={`Ticker ${i + 1}`}
                    className="font-mono uppercase"
                    maxLength={10}
                    value={r.ticker}
                    aria-invalid={!!r.ticker && (!tickerOk(tickers[i]) || duplicates.has(tickers[i]))}
                    onChange={(e) => set(i, { ticker: e.target.value })}
                  />
                </TD>
                <TD>
                  <Input
                    aria-label={`Target percent ${i + 1}`}
                    inputMode="decimal"
                    className="text-right"
                    value={r.target_pct}
                    aria-invalid={!!r.target_pct && parsed[i] === null}
                    onChange={(e) => set(i, { target_pct: e.target.value })}
                  />
                </TD>
                <TD>
                  <Button variant="ghost" size="icon" aria-label={`Remove ${r.ticker || 'row'}`} onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
        <div className="flex items-center justify-between text-sm">
          <Button variant="outline" size="sm" onClick={() => setRows((rs) => [...rs, { ticker: '', target_pct: '' }])}>
            <Plus className="h-4 w-4" />
            Add ticker
          </Button>
          <span className={total === 10_000 ? 'text-success' : 'text-destructive'}>Total {(total / 100).toFixed(2)}%</span>
        </div>
        {duplicates.size ? <p className="text-xs text-destructive">Each ticker can appear once.</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" disabled={!dirty || save.isPending} onClick={() => setRows(initial)}>
            Undo
          </Button>
          <Button disabled={!dirty || !valid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : 'Save holdings'}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
