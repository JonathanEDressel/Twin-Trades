import React, { useState } from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { adminFetchSettings, adminFetchSystem, adminUpdateSettings } from '@/services/admin';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Card } from '@/components/ui/Card';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { TextField } from '@/components/ui/TextField';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Skeleton, SkeletonCard } from '@/components/ui/Skeleton';
import { Toast } from '@/components/ui/Toast';
import { AdminSheet, KeyValue, errorMessage } from '@/components/admin/AdminKit';
import { colors, spacing, typography } from '@/helpers/designTokens';
import { formatCurrency } from '@/helpers/formatters';

const MIN = 10;
const MAX = 100_000;

function validate(raw: string): string | null {
  const t = raw.trim().replace(/[$,]/g, '');
  if (!t) return 'Enter an amount.';
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return 'Use dollars and cents, e.g. 100 or 250.50.';
  const n = Number(t);
  if (n < MIN || n > MAX) return `Between ${formatCurrency(MIN)} and ${formatCurrency(MAX)}.`;
  return null;
}

export default function AdminSettingsScreen() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ['admin-settings'], queryFn: adminFetchSettings });
  const system = useQuery({ queryKey: ['admin-system'], queryFn: adminFetchSystem });
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [touched, setTouched] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const save = useMutation({
    mutationFn: (value: string) => adminUpdateSettings(value),
    onSuccess: (data) => {
      qc.setQueryData(['admin-settings'], data);
      setEditing(false);
      setToast({ message: `Minimum set to ${formatCurrency(data.min_investment)}`, variant: 'success' });
    },
    onError: (e) => {
      const message = errorMessage(e, 'Could not save the setting.');
      if (message) setToast({ message, variant: 'error' });
    },
  });

  const error = touched ? validate(draft) : null;

  function openEdit() {
    setDraft(settings.data ? String(Number(settings.data.min_investment)) : '');
    setTouched(false);
    setEditing(true);
  }

  function submit() {
    setTouched(true);
    if (validate(draft)) return;
    save.mutate(Number(draft.trim().replace(/[$,]/g, '')).toFixed(2));
  }

  const refreshing = settings.isRefetching || system.isRefetching;

  return (
    <Screen
      title="Settings"
      subtitle="App-wide values and feature switches."
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={() => {
            settings.refetch();
            system.refetch();
          }}
          tintColor={colors.textMuted}
        />
      }
    >
      <SectionLabel>Investing</SectionLabel>
      <ListGroup>
        <ListRow
          title="Minimum to start"
          subtitle="Smallest amount a user can put into a new copy"
          icon="cash-outline"
          value={settings.data ? formatCurrency(settings.data.min_investment) : settings.isError ? 'Unavailable' : '…'}
          onPress={settings.data ? openEdit : undefined}
        />
      </ListGroup>

      <SectionLabel>Feature switches</SectionLabel>
      {system.data ? (
        <ListGroup>
          {system.data.switches.map((s) => (
            <ListRow
              key={s.key}
              title={s.label}
              subtitle={s.key}
              trailing={<Badge label={s.enabled ? 'On' : 'Off'} tone={s.enabled ? 'success' : 'neutral'} />}
            />
          ))}
        </ListGroup>
      ) : (
        <SkeletonCard lines={4} />
      )}
      <Text style={styles.note}>Switches are server environment settings. Change them in the server config and restart; they are read-only here.</Text>

      <SectionLabel>Server</SectionLabel>
      <Card>
        {system.data ? (
          <>
            <KeyValue label="Environment" value={system.data.env} />
            <KeyValue
              label="Price provider"
              value={system.data.price_provider}
              tone={system.data.price_provider === 'none' ? 'warning' : 'default'}
            />
          </>
        ) : (
          <Skeleton width="60%" height={18} />
        )}
      </Card>

      <AdminSheet
        visible={editing}
        title="Minimum to start"
        subtitle={`Applies to new copies only. ${formatCurrency(MIN)}–${formatCurrency(MAX)}.`}
        onClose={() => setEditing(false)}
        footer={<PrimaryButton title="Save" onPress={submit} loading={save.isPending} disabled={save.isPending} />}
      >
        <View>
          <TextField
            label="Amount (USD)"
            value={draft}
            onChangeText={(v) => {
              setDraft(v);
              if (!touched) setTouched(true);
            }}
            keyboardType="decimal-pad"
            placeholder="100"
            error={error ?? undefined}
            autoFocus
          />
        </View>
      </AdminSheet>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 18 },
});
