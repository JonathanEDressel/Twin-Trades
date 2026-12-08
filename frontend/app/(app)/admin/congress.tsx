import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Modal,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Ionicons } from '@expo/vector-icons';
import {
  createTracker,
  discardDraft,
  fetchCongressMembers,
  fetchCongressStatus,
  fetchDraft,
  fetchDrafts,
  fetchTrackerGroups,
  publishDraft,
  requestCongressFetch,
} from '@/services/congress';
import { createFundTracker, fetchFundPresets, fetchSec13fStatus, requestSec13fFetch } from '@/services/sec13f';
import { CongressMember, DraftDetail, DraftSummary } from '@/models/Congress';
import { MemberAvatar } from '@/components/congress/MemberAvatar';
import { Toast } from '@/components/ui/Toast';
import { ApiError } from '@/services/api/errors';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatDate, formatRelativeDate } from '@/helpers/formatters';

type ToastState = { message: string; variant: 'error' | 'success' } | null;

function errorText(e: unknown, fallback: string): string {
  if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return '';
  return e instanceof ApiError && e.detail ? e.detail : fallback;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

const CHAMBER: Record<string, string> = { house: 'House', senate: 'Senate' };

export default function AdminCongressScreen() {
  const qc = useQueryClient();
  const [toast, setToast] = useState<ToastState>(null);
  const [mode, setMode] = useState<'member' | 'group' | 'fund'>('member');
  const [cik, setCik] = useState('');
  const [search, setSearch] = useState('');
  const [maxPositions, setMaxPositions] = useState('');
  const [openDraft, setOpenDraft] = useState<number | null>(null);
  const debounced = useDebounced(search.trim(), 300);

  const status = useQuery({ queryKey: ['congress-status'], queryFn: fetchCongressStatus });
  const fundStatus = useQuery({ queryKey: ['sec13f-status'], queryFn: fetchSec13fStatus });
  const presets = useQuery({ queryKey: ['sec13f-presets'], queryFn: fetchFundPresets, enabled: mode === 'fund' });
  const drafts = useQuery({ queryKey: ['congress-drafts'], queryFn: () => fetchDrafts('draft') });
  const groups = useQuery({ queryKey: ['congress-groups'], queryFn: fetchTrackerGroups, enabled: mode === 'group' });
  const members = useQuery({
    queryKey: ['congress-members', debounced],
    queryFn: () => fetchCongressMembers(debounced || undefined),
    enabled: mode === 'member',
  });

  const fetchMutation = useMutation({
    mutationFn: requestCongressFetch,
    onSuccess: () => setToast({ message: 'Fetch started. New drafts appear when it finishes.', variant: 'success' }),
    onError: (e) => setToast({ message: errorText(e, 'Could not start the fetch'), variant: 'error' }),
  });

  const createMutation = useMutation({
    mutationFn: (p: { source_type: 'member' | 'group'; source_key: string }) => {
      const n = parseInt(maxPositions, 10);
      return createTracker({ ...p, max_positions: Number.isFinite(n) ? n : undefined });
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['congress-drafts'] });
      qc.invalidateQueries({ queryKey: ['congress-status'] });
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setToast({ message: 'Tracker created (private). Review its draft to publish.', variant: 'success' });
      if (res.draft_id) setOpenDraft(res.draft_id);
    },
    onError: (e) => {
      const msg = errorText(e, 'Could not create the tracker');
      if (msg) setToast({ message: msg, variant: 'error' });
    },
  });

  const fundFetchMutation = useMutation({
    mutationFn: requestSec13fFetch,
    onSuccess: () => setToast({ message: 'Fetching 13F filings. New drafts appear when it finishes.', variant: 'success' }),
    onError: (e) => setToast({ message: errorText(e, 'Could not start the fetch'), variant: 'error' }),
  });

  const createFundMutation = useMutation({
    mutationFn: (fundCik: number) => {
      const n = parseInt(maxPositions, 10);
      return createFundTracker({ cik: fundCik, max_positions: Number.isFinite(n) ? n : undefined });
    },
    onSuccess: (res) => {
      setCik('');
      qc.invalidateQueries({ queryKey: ['sec13f-status'] });
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setToast({ message: res.message, variant: 'success' });
    },
    onError: (e) => {
      const msg = errorText(e, 'Could not create the tracker');
      if (msg) setToast({ message: msg, variant: 'error' });
    },
  });

  const confirmFund = (fundCik: number, label: string) => {
    Alert.alert('Create fund tracker', `Create a private portfolio that tracks ${label}'s 13F holdings?`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Create', onPress: () => createFundMutation.mutate(fundCik) },
    ]);
  };

  const confirmCreate = (sourceType: 'member' | 'group', key: string, label: string) => {
    Alert.alert('Create tracker', `Create a private portfolio that tracks ${label}?`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Create', onPress: () => createMutation.mutate({ source_type: sourceType, source_key: key }) },
    ]);
  };

  const refreshing = status.isRefetching || drafts.isRefetching || fundStatus.isRefetching;
  const onRefresh = () => {
    status.refetch();
    fundStatus.refetch();
    drafts.refetch();
  };

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView
        contentContainerStyle={styles.scroll}
        keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.accent} />}
      >
        <View style={styles.headerRow}>
          <TouchableOpacity onPress={() => router.back()} accessibilityLabel="Back" hitSlop={12}>
            <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
          </TouchableOpacity>
          <Text style={styles.title}>Trackers</Text>
        </View>

        {/* Status */}
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>Disclosure data</Text>
          {status.data ? (
            <>
              <Text style={styles.line}>
                Scheduled fetch: {status.data.fetch_enabled ? 'on' : 'off'} · Senate: {status.data.senate_enabled ? 'on' : 'off'}
              </Text>
              <Text style={styles.line}>
                Last fetch: {status.data.last_fetch_at ? formatRelativeDate(status.data.last_fetch_at) : 'never'}
              </Text>
              {status.data.last_error ? <Text style={[styles.line, { color: colors.danger }]}>{status.data.last_error}</Text> : null}
            </>
          ) : (
            <ActivityIndicator color={colors.accent} />
          )}
          <TouchableOpacity
            style={[styles.button, fetchMutation.isPending && styles.disabled]}
            disabled={fetchMutation.isPending}
            onPress={() => fetchMutation.mutate()}
          >
            <Text style={styles.buttonText}>Fetch now</Text>
          </TouchableOpacity>
        </View>

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>13F filings</Text>
          {fundStatus.data ? (
            <>
              {!fundStatus.data.configured ? (
                <Text style={[styles.line, { color: colors.danger }]}>
                  SEC_USER_AGENT isn't set on the server; fund trackers can't fetch filings.
                </Text>
              ) : null}
              <Text style={styles.line}>
                Scheduled fetch: {fundStatus.data.fetch_enabled ? 'on' : 'off'} · Funds tracked: {fundStatus.data.tracked}
                {fundStatus.data.figi_key ? '' : ' · OpenFIGI key: none (slow)'}
              </Text>
              <Text style={styles.line}>
                Last fetch: {fundStatus.data.last_fetch_at ? formatRelativeDate(fundStatus.data.last_fetch_at) : 'never'}
              </Text>
              {fundStatus.data.last_error ? (
                <Text style={[styles.line, { color: colors.danger }]}>{fundStatus.data.last_error}</Text>
              ) : null}
            </>
          ) : (
            <ActivityIndicator color={colors.accent} />
          )}
          <TouchableOpacity
            style={[styles.button, (fundFetchMutation.isPending || !fundStatus.data?.configured) && styles.disabled]}
            disabled={fundFetchMutation.isPending || !fundStatus.data?.configured}
            onPress={() => fundFetchMutation.mutate()}
          >
            <Text style={styles.buttonText}>Fetch 13F now</Text>
          </TouchableOpacity>
        </View>

        {/* Drafts */}
        <Text style={styles.sectionTitle}>Drafts to review</Text>
        {drafts.data && drafts.data.length === 0 ? (
          <Text style={styles.empty}>No drafts waiting. New drafts appear when a tracker's disclosures change.</Text>
        ) : null}
        {(drafts.data ?? []).map((d) => (
          <DraftRow key={d.id} draft={d} onPress={() => setOpenDraft(d.id)} />
        ))}

        {/* Create */}
        <Text style={[styles.sectionTitle, { marginTop: spacing.lg }]}>New tracker</Text>
        <View style={styles.segment}>
          {(['member', 'group', 'fund'] as const).map((m) => (
            <TouchableOpacity
              key={m}
              style={[styles.segmentItem, mode === m && styles.segmentActive]}
              onPress={() => setMode(m)}
              accessibilityRole="tab"
              accessibilityState={{ selected: mode === m }}
            >
              <Text style={[styles.segmentText, mode === m && styles.segmentTextActive]}>
                {m === 'member' ? 'Member' : m === 'group' ? 'Group' : 'Fund (13F)'}
              </Text>
            </TouchableOpacity>
          ))}
        </View>
        <View style={styles.inlineRow}>
          <Text style={styles.line}>Max positions ({mode === 'fund' ? '5–40' : '5–30'})</Text>
          <TextInput
            style={styles.smallInput}
            value={maxPositions}
            onChangeText={(t) => setMaxPositions(t.replace(/\D/g, '').slice(0, 2))}
            placeholder={mode === 'fund' ? '20' : '15'}
            placeholderTextColor={colors.textMuted}
            keyboardType="number-pad"
          />
        </View>

        {mode === 'member' ? (
          <>
            <TextInput
              style={styles.input}
              value={search}
              onChangeText={setSearch}
              placeholder="Search by name"
              placeholderTextColor={colors.textMuted}
              autoCorrect={false}
              maxLength={60}
            />
            {members.isLoading ? <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.md }} /> : null}
            {(members.data ?? []).map((m) => (
              <MemberRow
                key={m.id}
                member={m}
                disabled={createMutation.isPending}
                onPress={() => confirmCreate('member', String(m.id), m.name)}
              />
            ))}
            {members.data && members.data.length === 0 ? (
              <Text style={styles.empty}>No members with disclosed trades match. Run a fetch first.</Text>
            ) : null}
          </>
        ) : mode === 'fund' ? (
          <>
            <View style={styles.inlineRow}>
              <TextInput
                style={[styles.input, { flex: 1, marginBottom: 0 }]}
                value={cik}
                onChangeText={(t) => setCik(t.replace(/\D/g, '').slice(0, 10))}
                placeholder="SEC CIK, e.g. 1067983"
                placeholderTextColor={colors.textMuted}
                keyboardType="number-pad"
              />
              <TouchableOpacity
                style={[styles.addButton, (!cik || createFundMutation.isPending) && styles.disabled]}
                disabled={!cik || createFundMutation.isPending}
                onPress={() => confirmFund(Number(cik), `CIK ${cik}`)}
                accessibilityLabel="Add fund by CIK"
              >
                <Ionicons name="add" size={22} color="#fff" />
              </TouchableOpacity>
            </View>
            <Text style={styles.empty}>Or pick a well-known fund. The name shown comes from SEC EDGAR.</Text>
            {(presets.data ?? []).map((f) => (
              <TouchableOpacity
                key={f.cik}
                style={styles.row}
                disabled={createFundMutation.isPending}
                onPress={() => confirmFund(f.cik, f.label)}
              >
                <Ionicons name="trending-up" size={22} color={colors.accent} />
                <View style={{ flex: 1 }}>
                  <Text style={styles.rowTitle}>{f.label}</Text>
                  <Text style={styles.rowMeta}>CIK {f.cik}</Text>
                </View>
                <Ionicons name="add-circle-outline" size={22} color={colors.accent} />
              </TouchableOpacity>
            ))}
          </>
        ) : (
          (groups.data ?? []).map((g) => (
            <TouchableOpacity
              key={g.key}
              style={styles.row}
              disabled={createMutation.isPending}
              onPress={() => confirmCreate('group', g.key, g.label)}
            >
              <Ionicons name="people" size={22} color={colors.accent} />
              <Text style={[styles.rowTitle, { flex: 1 }]}>{g.label}</Text>
              <Ionicons name="add-circle-outline" size={22} color={colors.accent} />
            </TouchableOpacity>
          ))
        )}
      </ScrollView>

      <DraftModal
        draftId={openDraft}
        onClose={() => setOpenDraft(null)}
        onDone={(message) => {
          setOpenDraft(null);
          qc.invalidateQueries({ queryKey: ['congress-drafts'] });
          qc.invalidateQueries({ queryKey: ['congress-status'] });
          qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
          setToast({ message, variant: 'success' });
        }}
        onError={(message) => setToast({ message, variant: 'error' })}
      />

      <Toast message={toast?.message ?? ''} variant={toast?.variant} visible={!!toast} onHide={() => setToast(null)} />
    </SafeAreaView>
  );
}

function MemberRow({ member, onPress, disabled }: { member: CongressMember; onPress: () => void; disabled: boolean }) {
  const meta = [member.party, CHAMBER[member.chamber], member.state].filter(Boolean).join(' · ');
  return (
    <TouchableOpacity style={styles.row} onPress={onPress} disabled={disabled}>
      <MemberAvatar name={member.name} party={member.party} photoUrl={member.photo_url} size={36} />
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>{member.name}</Text>
        <Text style={styles.rowMeta}>
          {meta} · {member.trade_count} trades
          {member.last_disclosed ? ` · filed ${formatDate(member.last_disclosed)}` : ''}
        </Text>
      </View>
      <Ionicons name="add-circle-outline" size={22} color={colors.accent} />
    </TouchableOpacity>
  );
}

function DraftRow({ draft, onPress }: { draft: DraftSummary; onPress: () => void }) {
  return (
    <TouchableOpacity style={styles.row} onPress={onPress}>
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>{draft.portfolio_name}</Text>
        <Text style={styles.rowMeta}>
          {draft.positions} positions · {draft.changes} changes · {formatRelativeDate(draft.created_at)}
          {draft.portfolio_is_active ? '' : ' · private'}
        </Text>
      </View>
      {draft.warnings > 0 ? (
        <View style={styles.warnBadge}>
          <Ionicons name="warning" size={12} color={colors.warning} />
          <Text style={styles.warnBadgeText}>{draft.warnings}</Text>
        </View>
      ) : null}
      <Ionicons name="chevron-forward" size={18} color={colors.textMuted} />
    </TouchableOpacity>
  );
}

const CHANGE_COLOR: Record<string, string> = {
  added: colors.success,
  removed: colors.danger,
  changed: colors.warning,
  same: colors.textMuted,
};

function pct(v: string | null): string {
  return v == null ? '—' : `${Number(v).toFixed(2)}%`;
}

function DraftModal({
  draftId,
  onClose,
  onDone,
  onError,
}: {
  draftId: number | null;
  onClose: () => void;
  onDone: (message: string) => void;
  onError: (message: string) => void;
}) {
  const { data, isLoading } = useQuery({
    queryKey: ['congress-draft', draftId],
    queryFn: () => fetchDraft(draftId as number),
    enabled: draftId != null,
  });

  const publish = useMutation({
    mutationFn: (id: number) => publishDraft(id),
    onSuccess: (r) => onDone(r.message || 'Published'),
    onError: (e) => {
      const msg = errorText(e, 'Could not publish');
      if (msg) onError(msg);
    },
  });
  const discard = useMutation({
    mutationFn: (id: number) => discardDraft(id),
    onSuccess: () => onDone('Draft discarded'),
    onError: (e) => onError(errorText(e, 'Could not discard')),
  });

  const busy = publish.isPending || discard.isPending;

  const confirmPublish = (d: DraftDetail) => {
    const followers =
      d.followers > 0
        ? `${d.followers} follower${d.followers === 1 ? '' : 's'} will be asked to review the change. Nothing trades without their approval.`
        : 'No one follows this portfolio yet.';
    Alert.alert('Publish allocation', `${followers}${d.portfolio_is_active ? '' : '\n\nThe portfolio stays private until you make it public.'}`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Publish', onPress: () => publish.mutate(d.id) },
    ]);
  };

  return (
    <Modal visible={draftId != null} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <SafeAreaView style={styles.safe}>
        <View style={styles.modalHeader}>
          <Text style={styles.modalTitle} numberOfLines={1}>{data?.portfolio_name ?? 'Draft'}</Text>
          <TouchableOpacity onPress={onClose} accessibilityLabel="Close" hitSlop={12}>
            <Ionicons name="close" size={24} color={colors.textPrimary} />
          </TouchableOpacity>
        </View>
        {isLoading || !data ? (
          <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />
        ) : (
          <ScrollView contentContainerStyle={styles.scroll}>
            <View style={styles.card}>
              <Text style={styles.sectionTitle}>Method</Text>
              {data.method.trade_count != null ? (
                <Text style={styles.line}>
                  {data.method.trade_count} trades
                  {data.method.members_used ? ` from ${data.method.members_used} members` : ''}
                  {data.method.window_months ? ` over ${data.method.window_months} months` : ''}
                </Text>
              ) : null}
              {data.method.anchor ? <Text style={styles.line}>Anchored at {formatDate(data.method.anchor)}</Text> : null}
              {data.method.period ? (
                <Text style={styles.line}>
                  13F for the quarter ending {formatDate(data.method.period)}
                  {data.method.positions_reported != null ? ` · ${data.method.positions_reported} positions reported` : ''}
                </Text>
              ) : null}
              {data.method.coverage_pct != null ? (
                <Text style={styles.line}>Kept positions cover {data.method.coverage_pct}% of reported value</Text>
              ) : null}
              {data.method.avg_lag_days != null ? (
                <Text style={styles.line}>Average disclosure lag: {data.method.avg_lag_days} days</Text>
              ) : null}
              {data.method.last_disclosed ? (
                <Text style={styles.line}>Last filing: {formatDate(data.method.last_disclosed)}</Text>
              ) : null}
              <Text style={styles.line}>Followers: {data.followers}</Text>
            </View>

            {data.warning_list.length > 0 ? (
              <View style={[styles.card, styles.warnCard]}>
                <Text style={styles.sectionTitle}>Warnings</Text>
                {data.warning_list.map((w) => (
                  <Text key={w.code + w.text} style={styles.line}>• {w.text}</Text>
                ))}
              </View>
            ) : null}

            <View style={styles.card}>
              <Text style={styles.sectionTitle}>Changes</Text>
              <View style={styles.diffHead}>
                <Text style={[styles.diffCell, styles.diffTicker, styles.rowMeta]}>Ticker</Text>
                <Text style={[styles.diffCell, styles.rowMeta]}>Now</Text>
                <Text style={[styles.diffCell, styles.rowMeta]}>New</Text>
              </View>
              {data.diff.map((r) => (
                <View key={r.ticker} style={styles.diffRow}>
                  <View style={[styles.diffCell, styles.diffTicker, { flexDirection: 'row', alignItems: 'center', gap: 6 }]}>
                    <View style={[styles.dot, { backgroundColor: CHANGE_COLOR[r.change] }]} />
                    <Text style={styles.rowTitle}>{r.ticker}</Text>
                  </View>
                  <Text style={[styles.diffCell, styles.line]}>{pct(r.current_pct)}</Text>
                  <Text style={[styles.diffCell, styles.line, { fontWeight: '600' }]}>{pct(r.new_pct)}</Text>
                </View>
              ))}
            </View>

            {data.status === 'draft' ? (
              <>
                <TouchableOpacity
                  style={[styles.button, busy && styles.disabled]}
                  disabled={busy}
                  onPress={() => confirmPublish(data)}
                >
                  <Text style={styles.buttonText}>Publish</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.ghostButton, busy && styles.disabled]}
                  disabled={busy}
                  onPress={() => discard.mutate(data.id)}
                >
                  <Text style={styles.ghostButtonText}>Discard</Text>
                </TouchableOpacity>
              </>
            ) : (
              <Text style={styles.empty}>This draft was {data.status}.</Text>
            )}
          </ScrollView>
        )}
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  scroll: { padding: spacing.md, paddingBottom: spacing.xl },
  headerRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  title: { ...typography.title, color: colors.textPrimary },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  warnCard: { borderColor: colors.warning },
  sectionTitle: { ...typography.headline, color: colors.textPrimary, marginBottom: spacing.sm },
  line: { ...typography.caption, color: colors.textPrimary, marginTop: 2, lineHeight: 19 },
  empty: { ...typography.caption, color: colors.textMuted, marginVertical: spacing.sm },
  button: {
    backgroundColor: colors.accent,
    borderRadius: radius.md,
    paddingVertical: 12,
    alignItems: 'center',
    marginTop: spacing.md,
  },
  buttonText: { ...typography.body, color: '#fff', fontWeight: '600' },
  addButton: {
    backgroundColor: colors.accent,
    borderRadius: radius.md,
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
    marginLeft: spacing.sm,
  },
  ghostButton: { paddingVertical: 12, alignItems: 'center', marginTop: spacing.sm },
  ghostButtonText: { ...typography.body, color: colors.danger, fontWeight: '600' },
  disabled: { opacity: 0.5 },
  segment: {
    flexDirection: 'row',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 3,
    marginBottom: spacing.sm,
  },
  segmentItem: { flex: 1, paddingVertical: 8, alignItems: 'center', borderRadius: radius.sm },
  segmentActive: { backgroundColor: colors.accent },
  segmentText: { ...typography.caption, color: colors.textPrimary, fontWeight: '600' },
  segmentTextActive: { color: '#fff' },
  inlineRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.sm },
  smallInput: {
    width: 64,
    backgroundColor: colors.surface,
    borderRadius: radius.sm,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: 6,
    paddingHorizontal: spacing.sm,
    textAlign: 'center',
    color: colors.textPrimary,
  },
  input: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: 10,
    paddingHorizontal: spacing.md,
    color: colors.textPrimary,
    ...typography.body,
    marginBottom: spacing.sm,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm + 4,
    marginBottom: spacing.sm,
  },
  rowTitle: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  rowMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  warnBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    backgroundColor: '#FEF3C7',
    borderRadius: 10,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  warnBadgeText: { fontSize: 11, color: '#92400E', fontWeight: '600' },
  modalHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    padding: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  modalTitle: { ...typography.headline, color: colors.textPrimary, flex: 1, marginRight: spacing.md },
  diffHead: { flexDirection: 'row', paddingBottom: 4, borderBottomWidth: 1, borderBottomColor: colors.border },
  diffRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 6 },
  diffCell: { flex: 1, textAlign: 'right' },
  diffTicker: { flex: 1.4, textAlign: 'left' },
  dot: { width: 8, height: 8, borderRadius: 4 },
});
