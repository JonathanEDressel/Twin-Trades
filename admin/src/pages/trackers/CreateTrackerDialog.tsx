import * as React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { createFundTracker, createTracker, fetchCongressMembers, fetchFundPresets, fetchTrackerGroups } from '@/api/trackers';
import { errorMessage } from '@/api/client';
import { FilterChips, QueryState, useDebounced } from '@/components/common';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Alert } from '@/components/ui/feedback';
import { Field, Input, Select, Textarea } from '@/components/ui/input';
import { dateOnly, humanize } from '@/lib/format';

type Kind = 'member' | 'group' | 'fund';

/** Creates a private tracker portfolio. Its first draft is reviewed on the Trackers page. */
export function CreateTrackerDialog({ open, onClose, onCreated }: {
  open: boolean;
  onClose: () => void;
  onCreated: (message: string) => void;
}) {
  const qc = useQueryClient();
  const [kind, setKind] = React.useState<Kind>('member');
  const [search, setSearch] = React.useState('');
  const debounced = useDebounced(search.trim());
  const [sourceKey, setSourceKey] = React.useState('');
  const [cik, setCik] = React.useState('');
  const [name, setName] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [maxPositions, setMaxPositions] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);

  const members = useQuery({
    queryKey: ['admin', 'congress', 'members', debounced],
    queryFn: () => fetchCongressMembers(debounced),
    enabled: open && kind === 'member',
  });
  const groups = useQuery({ queryKey: ['admin', 'congress', 'groups'], queryFn: fetchTrackerGroups, enabled: open && kind === 'group' });
  const presets = useQuery({ queryKey: ['admin', 'sec13f', 'presets'], queryFn: fetchFundPresets, enabled: open && kind === 'fund' });

  const reset = () => {
    setSourceKey('');
    setCik('');
    setName('');
    setDescription('');
    setMaxPositions('');
    setSearch('');
    setError(null);
  };

  const limits = kind === 'fund' ? [5, 40] : [5, 30];
  const maxN = maxPositions ? Number(maxPositions) : undefined;
  const maxInvalid = maxN !== undefined && (!Number.isInteger(maxN) || maxN < limits[0] || maxN > limits[1]);
  const cikInvalid = kind === 'fund' && cik !== '' && !/^\d{1,10}$/.test(cik);
  const ready = (kind === 'fund' ? /^\d{1,10}$/.test(cik) && Number(cik) > 0 : sourceKey !== '') && !maxInvalid;

  const create = useMutation({
    mutationFn: async () => {
      const common = {
        name: name.trim() || undefined,
        description: description.trim() || undefined,
        max_positions: maxN,
      };
      if (kind === 'fund') {
        const r = await createFundTracker({ cik: Number(cik), ...common });
        return r.message;
      }
      const r = await createTracker({ source_type: kind, source_key: sourceKey, ...common });
      return r.draft_id ? 'Tracker created. Its first draft is ready to review.' : 'Tracker created. A draft appears when there is data.';
    },
    onSuccess: (message) => {
      onCreated(message);
      reset();
      onClose();
      void qc.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New tracker"
      description="Starts as a private portfolio. Review and publish its draft, then make it public."
      className="w-[min(40rem,calc(100vw-2rem))]"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!ready || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? 'Creating…' : 'Create tracker'}
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        <FilterChips
          label="Tracker type"
          value={kind}
          onChange={(k) => {
            setKind(k);
            reset();
          }}
          options={[
            { value: 'member', label: 'Member of Congress' },
            { value: 'group', label: 'Group' },
            { value: 'fund', label: 'Hedge fund (13F)' },
          ]}
        />
        {kind === 'member' ? (
          <>
            <Field label="Search members" htmlFor="m-search">
              <Input id="m-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
            </Field>
            <QueryState query={members} rows={3}>
              <div role="listbox" aria-label="Members" className="max-h-60 overflow-y-auto rounded-md border">
                {(members.data ?? []).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    role="option"
                    aria-selected={sourceKey === String(m.id)}
                    onClick={() => setSourceKey(String(m.id))}
                    className={`flex w-full cursor-pointer items-center justify-between gap-3 border-b px-3 py-2 text-left text-sm last:border-0 hover:bg-muted ${
                      sourceKey === String(m.id) ? 'bg-primary/10' : ''
                    }`}
                  >
                    <span>
                      <span className="font-medium">{m.name}</span>{' '}
                      <span className="text-muted-foreground">
                        {[m.party, m.state, humanize(m.chamber)].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {m.trade_count} trades · last {dateOnly(m.last_disclosed)}
                    </span>
                  </button>
                ))}
                {members.data?.length === 0 ? <p className="p-3 text-sm text-muted-foreground">No members match.</p> : null}
              </div>
            </QueryState>
          </>
        ) : kind === 'group' ? (
          <QueryState query={groups} rows={1}>
            <Field label="Group" htmlFor="g-key">
              <Select id="g-key" value={sourceKey} onChange={(e) => setSourceKey(e.target.value)}>
                <option value="">Choose a group</option>
                {(groups.data ?? []).map((g) => (
                  <option key={g.key} value={g.key}>
                    {g.label}
                  </option>
                ))}
              </Select>
            </Field>
          </QueryState>
        ) : (
          <>
            <QueryState query={presets} rows={1}>
              <Field label="Well-known funds" htmlFor="f-preset">
                <Select id="f-preset" value={cik} onChange={(e) => setCik(e.target.value)}>
                  <option value="">Choose, or type a CIK below</option>
                  {(presets.data ?? []).map((p) => (
                    <option key={p.cik} value={String(p.cik)}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </QueryState>
            <Field label="SEC CIK" htmlFor="f-cik" error={cikInvalid ? 'Digits only.' : null} hint="Checked with EDGAR when you create it.">
              <Input id="f-cik" inputMode="numeric" value={cik} onChange={(e) => setCik(e.target.value.trim())} />
            </Field>
          </>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" htmlFor="t-name" hint="Optional; a name is suggested otherwise.">
            <Input id="t-name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field
            label="Max positions"
            htmlFor="t-max"
            hint={`Optional, ${limits[0]}–${limits[1]}.`}
            error={maxInvalid ? `Enter ${limits[0]} to ${limits[1]}.` : null}
          >
            <Input id="t-max" inputMode="numeric" value={maxPositions} onChange={(e) => setMaxPositions(e.target.value.trim())} />
          </Field>
        </div>
        <Field label="Description" htmlFor="t-desc">
          <Textarea id="t-desc" maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}
