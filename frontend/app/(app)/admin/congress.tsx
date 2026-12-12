import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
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
import { IconButton, Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, Skeleton, SkeletonCard } from '@/components/ui/Skeleton';
import { ApiError } from '@/services/api/errors';
import { TAP, confirmAction } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatDate, formatRelativeDate } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

type ToastState = { message: string; variant: 'error' | 'success' } | null;
type Mode = 'member' | 'group' | 'fund';

function errorText(e: unknown, fallback: string): string {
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

/** "Label ........ value" inside a status card. */
function KV({ label, value, tone }: { label: string; value: string; tone?: 'on' | 'off' | 'danger' }) {
  const color =
    tone === 'on' ? colors.success : tone === 'off' ? colors.textMuted : tone === 'danger' ? colors.danger : colors.textPrimary;
  return (
    <View style={styles.kv}>
      <Text style={styles.kvLabel}>{label}</Text>
      <Text style={[styles.kvValue, { color }]} numberOfLines={1}>
        {value}
      </Text>
    </View>
  );
}

export default function AdminCongressScreen() {
  const qc = useQueryClient();
  const [toast, setToast] = useState<ToastState>(null);
  const [mode, setMode] = useState<Mode>('member');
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

  const confirmFund = async (fundCik: number, label: string) => {
    const ok = await confirmAction({
      title: 'Create fund tracker',
      message: `Create a private portfolio that tracks ${label}'s 13F holdings?`,
      confirmText: 'Create',
    });
    if (ok) createFundMutation.mutate(fundCik);
  };

  const confirmCreate = async (sourceType: 'member' | 'group', key: string, label: string) => {
    const ok = await confirmAction({
      title: 'Create tracker',
      message: `Create a private portfolio that tracks ${label}?`,
      confirmText: 'Create',
    });
    if (ok) createMutation.mutate({ source_type: sourceType, source_key: key });
  };

  const refreshing = status.isRefetching || drafts.isRefetching || fundStatus.isRefetching;
  const onRefresh = () => {
    status.refetch();
    fundStatus.refetch();
    drafts.refetch();
  };

  return (
    <Screen
      title="Trackers"
      subtitle="Congress and 13F data, drafts to review, new trackers."
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.textMuted} />}
    >
      {/* Data sources */}
      <View style={styles.sources}>
        <Card compact style={styles.source}>
          <View style={styles.sourceHead}>
            <Ionicons name="document-text-outline" size={18} color={colors.accent} />
            <Text style={styles.sourceTitle}>Disclosure data</Text>
          </View>
          {status.data ? (
            <>
              <KV label="Scheduled fetch" value={status.data.fetch_enabled ? 'on' : 'off'} tone={status.data.fetch_enabled ? 'on' : 'off'} />
              <KV label="Senate" value={status.data.senate_enabled ? 'on' : 'off'} tone={status.data.senate_enabled ? 'on' : 'off'} />
              <KV
                label="Last fetch"
                value={status.data.last_fetch_at ? formatRelativeDate(status.data.last_fetch_at) : 'never'}
              />
              {status.data.last_error ? <Text style={styles.errorLine}>{status.data.last_error}</Text> : null}
            </>
          ) : (
            <View style={{ gap: 8 }}>
              <Skeleton width="80%" height={12} />
              <Skeleton width="60%" height={12} />
            </View>
          )}
          <PrimaryButton
            title="Fetch now"
            variant="secondary"
            icon={<Ionicons name="refresh" size={16} color={colors.textPrimary} />}
            loading={fetchMutation.isPending}
            disabled={fetchMutation.isPending}
            onPress={() => fetchMutation.mutate()}
            style={styles.sourceButton}
          />
        </Card>

        <Card compact style={styles.source}>
          <View style={styles.sourceHead}>
            <Ionicons name="trending-up-outline" size={18} color={colors.accentTeal} />
            <Text style={styles.sourceTitle}>13F filings</Text>
          </View>
          {fundStatus.data ? (
            <>
              {!fundStatus.data.configured ? (
                <Text style={styles.errorLine}>
                  SEC_USER_AGENT isn't set on the server; fund trackers can't fetch filings.
                </Text>
              ) : null}
              <KV
                label="Scheduled fetch"
                value={fundStatus.data.fetch_enabled ? 'on' : 'off'}
                tone={fundStatus.data.fetch_enabled ? 'on' : 'off'}
              />
              <KV label="Funds tracked" value={String(fundStatus.data.tracked)} />
              {fundStatus.data.figi_key ? null : <KV label="OpenFIGI key" value="none (slow)" tone="off" />}
              <KV
                label="Last fetch"
                value={fundStatus.data.last_fetch_at ? formatRelativeDate(fundStatus.data.last_fetch_at) : 'never'}
              />
              {fundStatus.data.last_error ? <Text style={styles.errorLine}>{fundStatus.data.last_error}</Text> : null}
            </>
          ) : (
            <View style={{ gap: 8 }}>
              <Skeleton width="80%" height={12} />
              <Skeleton width="60%" height={12} />
            </View>
          )}
          <PrimaryButton
            title="Fetch 13F now"
            variant="secondary"
            icon={<Ionicons name="refresh" size={16} color={colors.textPrimary} />}
            loading={fundFetchMutation.isPending}
            disabled={fundFetchMutation.isPending || !fundStatus.data?.configured}
            onPress={() => fundFetchMutation.mutate()}
            style={styles.sourceButton}
          />
        </Card>
      </View>

      {/* Drafts */}
      <SectionLabel right={drafts.data && drafts.data.length > 0 ? <Badge label={String(drafts.data.length)} tone="accent" /> : undefined}>
        Drafts to review
      </SectionLabel>
      {drafts.isLoading ? <SkeletonCard /> : null}
      {drafts.data && drafts.data.length === 0 ? (
        <Card compact>
          <Text style={styles.muted}>No drafts waiting. New drafts appear when a tracker's disclosures change.</Text>
        </Card>
      ) : null}
      {(drafts.data ?? []).map((d) => (
        <DraftRow key={d.id} draft={d} onPress={() => setOpenDraft(d.id)} />
      ))}

      {/* Create */}
      <SectionLabel>New tracker</SectionLabel>
      <SegmentedControl<Mode>
        options={[
          { value: 'member', label: 'Member' },
          { value: 'group', label: 'Group' },
          { value: 'fund', label: 'Fund (13F)' },
        ]}
        value={mode}
        onChange={setMode}
      />
      <View style={styles.maxRow}>
        <View style={{ flex: 1 }}>
          <Text style={styles.maxLabel}>Max positions</Text>
          <Text style={styles.maxHint}>{mode === 'fund' ? '5–40' : '5–30'}, blank for the default</Text>
        </View>
        <TextInput
          style={styles.smallInput}
          value={maxPositions}
          onChangeText={(t) => setMaxPositions(t.replace(/\D/g, '').slice(0, 2))}
          placeholder={mode === 'fund' ? '20' : '15'}
          placeholderTextColor={colors.textFaint}
          selectionColor={colors.accent}
          keyboardAppearance="dark"
          keyboardType="number-pad"
          accessibilityLabel="Max positions"
        />
      </View>

      {mode === 'member' ? (
        <>
          <View style={styles.search}>
            <Ionicons name="search" size={17} color={colors.textMuted} />
            <TextInput
              style={styles.searchInput}
              value={search}
              onChangeText={setSearch}
              placeholder="Search by name"
              placeholderTextColor={colors.textFaint}
              selectionColor={colors.accent}
              keyboardAppearance="dark"
              autoCorrect={false}
              maxLength={60}
              accessibilityLabel="Search members"
            />
          </View>
          {members.isLoading ? (
            <View>
              <SkeletonCard lines={2} />
              <SkeletonCard lines={2} />
            </View>
          ) : null}
          {(members.data ?? []).map((m) => (
            <MemberRow
              key={m.id}
              member={m}
              disabled={createMutation.isPending}
              onPress={() => confirmCreate('member', String(m.id), m.name)}
            />
          ))}
          {members.data && members.data.length === 0 ? (
            <EmptyState icon="person-outline" title="No members match" message="No members with disclosed trades match. Run a fetch first." />
          ) : null}
        </>
      ) : mode === 'fund' ? (
        <>
          <View style={styles.cikRow}>
            <TextInput
              style={styles.cikInput}
              value={cik}
              onChangeText={(t) => setCik(t.replace(/\D/g, '').slice(0, 10))}
              placeholder="SEC CIK, e.g. 1067983"
              placeholderTextColor={colors.textFaint}
              selectionColor={colors.accent}
              keyboardAppearance="dark"
              keyboardType="number-pad"
              accessibilityLabel="SEC CIK"
            />
            <IconButton
              name="add"
              label="Add fund by CIK"
              onPress={() => {
                if (cik && !createFundMutation.isPending) confirmFund(Number(cik), `CIK ${cik}`);
              }}
            />
          </View>
          <Text style={styles.muted}>Or pick a well-known fund. The name shown comes from SEC EDGAR.</Text>
          <View style={{ height: spacing.sm }} />
          {presets.isLoading ? <SkeletonCard /> : null}
          {(presets.data ?? []).map((f) => (
            <PickRow
              key={f.cik}
              icon="trending-up"
              title={f.label}
              meta={`CIK ${f.cik}`}
              disabled={createFundMutation.isPending}
              onPress={() => confirmFund(f.cik, f.label)}
            />
          ))}
        </>
      ) : (
        <>
          {groups.isLoading ? <SkeletonCard /> : null}
          {(groups.data ?? []).map((g) => (
            <PickRow
              key={g.key}
              icon="people"
              title={g.label}
              disabled={createMutation.isPending}
              onPress={() => confirmCreate('group', g.key, g.label)}
            />
          ))}
        </>
      )}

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
    </Screen>
  );
}

function PickRow({
  icon,
  title,
  meta,
  disabled,
  onPress,
  leading,
}: {
  icon?: keyof typeof Ionicons.glyphMap;
  title: string;
  meta?: string;
  disabled: boolean;
  onPress: () => void;
  leading?: React.ReactNode;
}) {
  return (
    <PressableScale
      style={styles.row}
      onPress={onPress}
      disabled={disabled}
      scaleTo={0.985}
      accessibilityRole="button"
      accessibilityLabel={`Create tracker for ${title}`}
    >
      {leading ?? (
        <View style={styles.rowIcon}>
          <Ionicons name={icon ?? 'add'} size={18} color={colors.textSecondary} />
        </View>
      )}
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>
          {title}
        </Text>
        {meta ? (
          <Text style={styles.rowMeta} numberOfLines={2}>
            {meta}
          </Text>
        ) : null}
      </View>
      <Ionicons name="add-circle-outline" size={22} color={colors.accent} />
    </PressableScale>
  );
}

function MemberRow({ member, onPress, disabled }: { member: CongressMember; onPress: () => void; disabled: boolean }) {
  const meta = [member.party, CHAMBER[member.chamber], member.state].filter(Boolean).join(' · ');
  return (
    <PickRow
      title={member.name}
      meta={`${meta} · ${member.trade_count} trades${member.last_disclosed ? ` · filed ${formatDate(member.last_disclosed)}` : ''}`}
      disabled={disabled}
      onPress={onPress}
      leading={<MemberAvatar name={member.name} party={member.party} photoUrl={member.photo_url} size={36} />}
    />
  );
}

function DraftRow({ draft, onPress }: { draft: DraftSummary; onPress: () => void }) {
  return (
    <PressableScale style={styles.row} onPress={onPress} scaleTo={0.985} accessibilityRole="button" accessibilityLabel={`Review ${draft.portfolio_name}`}>
      <View style={{ flex: 1 }}>
        <View style={styles.draftTitleRow}>
          <Text style={[styles.rowTitle, { flexShrink: 1 }]} numberOfLines={1}>
            {draft.portfolio_name}
          </Text>
          {draft.portfolio_is_active ? null : <Badge label="private" />}
        </View>
        <Text style={styles.rowMeta}>
          {draft.positions} positions · {draft.changes} changes · {formatRelativeDate(draft.created_at)}
        </Text>
      </View>
      {draft.warnings > 0 ? (
        <View style={styles.warnBadge}>
          <Ionicons name="warning" size={12} color={colors.warning} />
          <Text style={styles.warnBadgeText}>{draft.warnings}</Text>
        </View>
      ) : null}
      <Ionicons name="chevron-forward" size={16} color={colors.textFaint} />
    </PressableScale>
  );
}

const CHANGE_COLOR: Record<string, string> = {
  added: colors.success,
  removed: colors.danger,
  changed: colors.warning,
  same: colors.textFaint,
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
    confirmAction({
      title: 'Publish allocation',
      message: `${followers}${d.portfolio_is_active ? '' : '\n\nThe portfolio stays private until you make it public.'}`,
      confirmText: 'Publish',
    }).then((ok) => {
      if (ok) publish.mutate(d.id);
    });
  };

  return (
    <Modal visible={draftId != null} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <SafeAreaView style={styles.modalSafe}>
        <View style={styles.modalHeader}>
          <View style={{ flex: 1, marginRight: spacing.md }}>
            <Text style={styles.modalEyebrow}>Draft allocation</Text>
            <Text style={styles.modalTitle} numberOfLines={1}>
              {data?.portfolio_name ?? 'Draft'}
            </Text>
          </View>
          <IconButton name="close" label="Close" onPress={onClose} />
        </View>
        {isLoading || !data ? (
          <ActivityIndicator color={colors.textMuted} style={{ marginTop: spacing.xl }} />
        ) : (
          <>
            <ScrollView contentContainerStyle={styles.modalScroll} showsVerticalScrollIndicator={false}>
              <SectionLabel>Method</SectionLabel>
              <Card compact>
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
              </Card>

              {data.warning_list.length > 0 ? (
                <Callout tone="warning" icon="warning-outline" title="Warnings" style={{ marginTop: spacing.md }}>
                  <View style={{ gap: 4 }}>
                    {data.warning_list.map((w) => (
                      <Text key={w.code + w.text} style={styles.warnLine}>
                        • {w.text}
                      </Text>
                    ))}
                  </View>
                </Callout>
              ) : null}

              <SectionLabel>Changes</SectionLabel>
              <Card compact>
                <View style={styles.diffHead}>
                  <Text style={[styles.diffCell, styles.diffTicker, styles.diffHeadText]}>Ticker</Text>
                  <Text style={[styles.diffCell, styles.diffHeadText]}>Now</Text>
                  <Text style={[styles.diffCell, styles.diffHeadText]}>New</Text>
                </View>
                {data.diff.map((r) => (
                  <View key={r.ticker} style={styles.diffRow}>
                    <View style={[styles.diffCell, styles.diffTicker, styles.diffTickerCell]}>
                      <View style={[styles.dot, { backgroundColor: CHANGE_COLOR[r.change] }]} />
                      <TickerLogo symbol={r.ticker} size={22} />
                      <Text style={styles.rowTitle}>{r.ticker}</Text>
                    </View>
                    <Text style={[styles.diffCell, styles.diffNum, { color: colors.textMuted }]}>{pct(r.current_pct)}</Text>
                    <Text style={[styles.diffCell, styles.diffNum, { fontWeight: '600' }]}>{pct(r.new_pct)}</Text>
                  </View>
                ))}
              </Card>

              {data.status !== 'draft' ? (
                <Text style={[styles.muted, { textAlign: 'center', marginTop: spacing.lg }]}>This draft was {data.status}.</Text>
              ) : null}
            </ScrollView>

            {data.status === 'draft' ? (
              <View style={styles.modalFooter}>
                <PrimaryButton
                  title="Discard"
                  variant="danger"
                  style={{ flex: 1 }}
                  disabled={busy}
                  loading={discard.isPending}
                  onPress={() => discard.mutate(data.id)}
                />
                <PrimaryButton
                  title="Publish"
                  style={{ flex: 2 }}
                  disabled={busy}
                  loading={publish.isPending}
                  onPress={() => confirmPublish(data)}
                />
              </View>
            ) : null}
          </>
        )}
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  muted: { ...typography.caption, color: colors.textMuted, lineHeight: 19 },
  sources: { gap: spacing.sm + 4 },
  source: { gap: 2 },
  sourceHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.sm },
  sourceTitle: { ...typography.headline, color: colors.textPrimary },
  sourceButton: { marginTop: spacing.md, minHeight: 44 },
  kv: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: 3, gap: spacing.md },
  kvLabel: { ...typography.caption, color: colors.textMuted },
  kvValue: { ...typography.caption, fontWeight: '600', flexShrink: 1, textAlign: 'right' },
  errorLine: { ...typography.caption, color: colors.danger, marginVertical: 4, lineHeight: 18 },

  maxRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    marginTop: spacing.sm + 4,
    marginBottom: spacing.sm + 4,
  },
  maxLabel: { ...typography.callout, color: colors.textPrimary },
  maxHint: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  smallInput: {
    width: 64,
    minHeight: TAP,
    backgroundColor: colors.background,
    borderRadius: radius.sm,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: 8,
    paddingHorizontal: spacing.sm,
    textAlign: 'center',
    color: colors.textPrimary,
    ...typography.body,
  },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.sm + 4,
  },
  searchInput: { flex: 1, ...typography.callout, color: colors.textPrimary, paddingVertical: 11 },
  cikRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.sm },
  cikInput: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: 11,
    paddingHorizontal: spacing.md,
    color: colors.textPrimary,
    ...typography.body,
  },

  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm + 4,
    marginBottom: spacing.sm,
  },
  rowIcon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  rowTitle: { ...typography.callout, fontWeight: '600', color: colors.textPrimary },
  rowMeta: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  draftTitleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  warnBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    backgroundColor: colors.warningSoft,
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  warnBadgeText: { fontSize: 12, color: colors.warning, fontWeight: '700' },

  // Draft sheet
  modalSafe: { flex: 1, backgroundColor: colors.background },
  modalHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.lg,
    paddingBottom: spacing.sm,
  },
  modalEyebrow: { ...typography.overline, color: colors.textMuted },
  modalTitle: { ...typography.title, fontSize: 24, color: colors.textPrimary, marginTop: 2 },
  modalScroll: { paddingHorizontal: spacing.lg, paddingBottom: spacing.xl },
  modalFooter: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.lg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
    backgroundColor: colors.background,
  },
  line: { ...typography.caption, color: colors.textSecondary, marginTop: 2, lineHeight: 19 },
  warnLine: { ...typography.caption, color: colors.textSecondary, lineHeight: 19 },
  diffHead: {
    flexDirection: 'row',
    paddingBottom: 6,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.borderStrong,
    marginBottom: 2,
  },
  diffHeadText: { ...typography.overline, color: colors.textMuted },
  diffRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 7 },
  diffCell: { flex: 1, textAlign: 'right' },
  diffTicker: { flex: 1.4, textAlign: 'left' },
  diffTickerCell: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  diffNum: { ...typography.caption, ...typography.number, color: colors.textPrimary },
  dot: { width: 8, height: 8, borderRadius: 4 },
});
