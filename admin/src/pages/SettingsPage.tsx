import * as React from 'react';
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import type { AdminSettings, AdminSystem } from '@/models/AdminOps';
import { fetchSettings, fetchSystem, updateSettings } from '@/api/admin';
import { errorMessage } from '@/api/client';
import { PageHeader } from '@/components/layout/AppLayout';
import { KeyValue, QueryState, useFlash } from '@/components/common';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, Input } from '@/components/ui/input';
import { money } from '@/lib/format';

export function SettingsPage() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ['admin', 'settings'], queryFn: fetchSettings });
  const system = useQuery({ queryKey: ['admin', 'system'], queryFn: fetchSystem });
  const [flash, setFlash] = useFlash();

  return (
    <>
      <PageHeader title="Settings" />
      {flash}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Minimum investment</CardTitle>
            <CardDescription>The least a user can put in to start following a portfolio ($10 – $100,000).</CardDescription>
          </CardHeader>
          <CardContent>
            <QueryState query={settings} rows={1}>
              {settings.data ? (
                <MinInvestmentForm
                  key={settings.data.min_investment}
                  current={settings.data.min_investment}
                  onSaved={(data) => {
                    qc.setQueryData(['admin', 'settings'], data);
                    setFlash(`Minimum to start a portfolio is now ${money(data.min_investment)}.`);
                  }}
                />
              ) : null}
            </QueryState>
          </CardContent>
        </Card>
        <SwitchesCard query={system} />
      </div>
    </>
  );
}

function MinInvestmentForm({ current, onSaved }: { current: string; onSaved: (data: AdminSettings) => void }) {
  const [value, setValue] = React.useState(current);
  const [error, setError] = React.useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => updateSettings(value.trim()),
    onSuccess: (data) => {
      setError(null);
      onSaved(data);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const valid = /^\d{1,6}(\.\d{1,2})?$/.test(value.trim()) && Number(value) >= 10 && Number(value) <= 100_000;

  return (
              <form
                className="flex items-end gap-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (valid) save.mutate();
                }}
              >
                <div className="flex-1">
                  <Field label="Amount (USD)" htmlFor="min" error={error ?? (value && !valid ? 'Enter $10 to $100,000, up to 2 decimals.' : null)}>
                    <Input id="min" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
                  </Field>
                </div>
                <Button type="submit" disabled={!valid || save.isPending || value === current}>
                  {save.isPending ? 'Saving…' : 'Save'}
                </Button>
              </form>
  );
}

function SwitchesCard({ query: system }: { query: UseQueryResult<AdminSystem> }) {
  return (
        <Card>
          <CardHeader>
            <CardTitle>Server switches</CardTitle>
            <CardDescription>Set in the server's environment; read-only here.</CardDescription>
          </CardHeader>
          <CardContent>
            <QueryState query={system} rows={3}>
              {system.data ? (
                <KeyValue
                  items={[
                    ['Price provider', system.data.price_provider],
                    ...system.data.switches.map(
                      (s) =>
                        [s.label, s.enabled ? <Badge variant="success">On</Badge> : <Badge variant="secondary">Off</Badge>] as [
                          string,
                          React.ReactNode,
                        ],
                    ),
                  ]}
                />
              ) : null}
            </QueryState>
          </CardContent>
        </Card>
  );
}
