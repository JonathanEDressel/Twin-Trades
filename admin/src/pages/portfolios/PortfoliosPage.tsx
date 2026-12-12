import * as React from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router';
import { Plus } from 'lucide-react';
import { createPortfolio, deletePortfolio, fetchPortfolios, togglePortfolio } from '@/api/admin';
import { errorMessage } from '@/api/client';
import { useStepUp } from '@/auth/StepUpProvider';
import { PageHeader } from '@/components/layout/AppLayout';
import { ConfirmDialog, FilterChips, Pagination, QueryState, useFlash } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Alert, EmptyState } from '@/components/ui/feedback';
import { Field, Input, Textarea } from '@/components/ui/input';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table';
import type { AdminPortfolio } from '@/models/Admin';
import { dateOnly, httpsOnly, humanize, money, pct } from '@/lib/format';
import { useUrlState } from '@/pages/users/UsersPage';

const PAGE_SIZE = 25;
type Visibility = 'all' | 'public' | 'private';

export function PortfoliosPage() {
  const qc = useQueryClient();
  const withStepUp = useStepUp();
  const [params, update] = useUrlState();
  const page = Math.max(1, Number(params.get('page')) || 1);
  const visibility = (params.get('show') as Visibility) || 'all';
  const [creating, setCreating] = React.useState(false);
  const [deleting, setDeleting] = React.useState<AdminPortfolio | null>(null);
  const [flash, setFlash] = useFlash();

  const q = useQuery({
    queryKey: ['admin', 'portfolios', page],
    queryFn: () => fetchPortfolios(page, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const toggle = useMutation({
    mutationFn: (p: AdminPortfolio) => togglePortfolio(p.id),
    onSuccess: (p) => {
      setFlash(`${p.name} is now ${p.is_active ? 'public' : 'private'}.`);
      void qc.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (e) => setFlash(errorMessage(e)),
  });

  // The API pages all portfolios; the visibility chips filter the page shown.
  const rows = (q.data?.portfolios ?? []).filter(
    (p) => visibility === 'all' || (visibility === 'public' ? p.is_active : !p.is_active),
  );

  return (
    <>
      <PageHeader
        title="Portfolios"
        description="Public portfolios are in the marketplace. A private one stays visible to the users still following it."
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" />
            New portfolio
          </Button>
        }
      />
      {flash}
      <div className="mb-4">
        <FilterChips
          label="Visibility"
          value={visibility}
          onChange={(v) => update({ show: v === 'all' ? null : v })}
          options={[
            { value: 'all', label: 'All' },
            { value: 'public', label: 'Public' },
            { value: 'private', label: 'Private' },
          ]}
        />
      </div>
      <Card>
        <QueryState query={q} rows={8}>
          {rows.length === 0 ? (
            <EmptyState title="No portfolios here" />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>Portfolio</TH>
                  <TH>Source</TH>
                  <TH>Visibility</TH>
                  <TH className="text-right">Holdings</TH>
                  <TH className="text-right">Followers</TH>
                  <TH className="text-right">Invested</TH>
                  <TH className="text-right">1y (hypothetical)</TH>
                  <TH>Created</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {rows.map((p) => (
                  <TR key={p.id}>
                    <TD>
                      <Link to={`/portfolios/${p.id}`} className="font-medium text-primary hover:underline">
                        {p.name}
                      </Link>
                    </TD>
                    <TD>{humanize(p.source ?? 'curated')}</TD>
                    <TD>{p.is_active ? <Badge variant="success">Public</Badge> : <Badge variant="secondary">Private</Badge>}</TD>
                    <TD className="text-right tabular-nums">{p.holdings.length}</TD>
                    <TD className="text-right tabular-nums">{p.user_count}</TD>
                    <TD className="text-right tabular-nums">{money(p.total_invested)}</TD>
                    <TD className="text-right tabular-nums">{pct(p.return_1y)}</TD>
                    <TD>{dateOnly(p.created_at)}</TD>
                    <TD className="whitespace-nowrap text-right">
                      <Button variant="outline" size="sm" disabled={toggle.isPending} onClick={() => toggle.mutate(p)}>
                        Make {p.is_active ? 'private' : 'public'}
                      </Button>{' '}
                      <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setDeleting(p)}>
                        Delete
                      </Button>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </QueryState>
      </Card>
      {q.data ? <Pagination page={page} pageSize={PAGE_SIZE} total={q.data.total} onPage={(p) => update({ page: String(p) })} /> : null}
      <CreatePortfolioDialog open={creating} onClose={() => setCreating(false)} />
      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting?.name ?? ''}?`}
        body={
          <p>
            Only a portfolio nobody has ever followed can be deleted. If anyone has, make it private instead so followers keep their
            copies and history.
          </p>
        }
        confirmLabel="Delete portfolio"
        destructive
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          const p = deleting!;
          await withStepUp(`Delete the portfolio ${p.name}`, (t) => deletePortfolio(p.id, { stepUpToken: t }));
          setFlash(`${p.name} deleted.`);
          await qc.invalidateQueries({ queryKey: ['admin'] });
        }}
      />
    </>
  );
}

function CreatePortfolioDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [icon, setIcon] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const iconInvalid = icon.trim() !== '' && !httpsOnly(icon);

  const create = useMutation({
    mutationFn: () =>
      createPortfolio({ name: name.trim(), description: description.trim() || undefined, icon_url: icon.trim() || undefined }),
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['admin'] });
      onClose();
      setName('');
      setDescription('');
      setIcon('');
      navigate(`/portfolios/${p.id}`);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New portfolio"
      description="It starts private. Add holdings, then make it public."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!name.trim() || iconInvalid || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? 'Creating…' : 'Create'}
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        <Field label="Name" htmlFor="p-name">
          <Input id="p-name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Description" htmlFor="p-desc">
          <Textarea id="p-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Image URL" htmlFor="p-icon" hint="Optional, https only." error={iconInvalid ? 'Use an https:// address.' : null}>
          <Input id="p-icon" inputMode="url" value={icon} onChange={(e) => setIcon(e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}
