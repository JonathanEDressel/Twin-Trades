import React, { useState, useEffect, useRef } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Switch,
  Text,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  adminFetchUsers as listUsers,
  adminUpdateUser as updateUser,
  adminDeleteUser as deleteUser,
  adminEraseUser as eraseUser,
  adminExportUser as exportUser,
} from '@/services/admin';
import { saveJson } from '@/helpers/saveJson';
import { AdminUser, AdminUserUpdate } from '@/models/Admin';
import { useAuthStore } from '@/stores/authStore';
import { Toast } from '@/components/ui/Toast';
import { Screen } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { TextField } from '@/components/ui/TextField';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { AdminSheet, FilterChips, SearchField, TAP, confirmAction, errorMessage } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

const PAGE_SIZE = 20;

const ROLE_LABELS: Record<string, string> = {
  user: 'User',
  admin: 'Admin',
  ultimate_admin: 'Site Admin',
};

const ROLE_TONES: Record<string, 'neutral' | 'accent' | 'danger'> = {
  user: 'neutral',
  admin: 'accent',
  ultimate_admin: 'danger',
};

const SUB_TONES: Record<string, 'success' | 'warning' | 'neutral' | 'danger'> = {
  active: 'success',
  grace_period: 'warning',
  expired: 'neutral',
  cancelled: 'danger',
};

const PLAN_LABELS: Record<string, string> = {
  monthly: 'Monthly',
  annual: 'Annual',
  lifetime: 'Lifetime',
};

const SORTS: { col: string; label: string }[] = [
  { col: 'created_at', label: 'Joined' },
  { col: 'username', label: 'User' },
  { col: 'role', label: 'Role' },
  { col: 'subscription_plan', label: 'Plan' },
  { col: 'subscription_status', label: 'Status' },
  { col: 'is_active', label: 'Active' },
];

function SwitchRow({
  label,
  value,
  onValueChange,
  tint,
}: {
  label: string;
  value: boolean;
  onValueChange: (v: boolean) => void;
  tint: string;
}) {
  return (
    <Pressable
      style={styles.switchRow}
      onPress={() => onValueChange(!value)}
      accessibilityRole="switch"
      accessibilityState={{ checked: value }}
      accessibilityLabel={label}
    >
      <Text style={styles.switchLabel}>{label}</Text>
      <Switch
        value={value}
        onValueChange={onValueChange}
        trackColor={{ false: colors.borderStrong, true: tint }}
        thumbColor={colors.textPrimary}
        ios_backgroundColor={colors.borderStrong}
      />
    </Pressable>
  );
}

export default function AdminUsersScreen() {
  const { user: currentUser } = useAuthStore();
  const isSiteAdmin = currentUser?.role === 'ultimate_admin';
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  // Site admins can list deleted accounts to answer privacy requests (export, erase).
  const [view, setView] = useState<'open' | 'deleted'>('open');
  const showDeleted = isSiteAdmin && view === 'deleted';
  const [closed, setClosed] = useState<AdminUser | null>(null);
  const [exporting, setExporting] = useState(false);
  const isSelf = editing !== null && editing.id === currentUser?.id;

  // edit drafts
  const [draftRole, setDraftRole] = useState('user');
  const [draftActive, setDraftActive] = useState(true);
  const [draftExempt, setDraftExempt] = useState(false);
  const [draftSim, setDraftSim] = useState(false);
  const [draftLive, setDraftLive] = useState(true);
  const [draftUsername, setDraftUsername] = useState('');
  const [draftEmail, setDraftEmail] = useState('');
  const [draftDisplayName, setDraftDisplayName] = useState('');
  const [draftPassword, setDraftPassword] = useState('');

  // search with 500 ms debounce
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // sorting
  const [sortBy, setSortBy] = useState('created_at');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');

  function handleSort(col: string) {
    if (col === sortBy) {
      setSortOrder((o) => (o === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col);
      setSortOrder('asc');
    }
  }

  useEffect(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = setTimeout(() => setSearch(searchInput.trim()), 500);
    return () => {
      if (searchTimer.current) clearTimeout(searchTimer.current);
    };
  }, [searchInput]);

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isRefetching, refetch } =
    useInfiniteQuery({
      queryKey: ['admin-users', search, sortBy, sortOrder, showDeleted],
      queryFn: ({ pageParam = 1 }) =>
        listUsers(pageParam as number, PAGE_SIZE, search || undefined, sortBy, sortOrder, showDeleted),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.users.length === PAGE_SIZE ? all.length + 1 : undefined),
    });

  const users = data?.pages.flatMap((p) => p.users) ?? [];
  const total = data?.pages[0]?.total;

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: AdminUserUpdate }) => updateUser(id, payload),
    onSuccess: () => {
      setToast({ message: 'User updated.', variant: 'success' });
      setEditing(null);
      qc.invalidateQueries({ queryKey: ['admin-users'] });
    },
    onError: (e) => {
      const message = errorMessage(e, 'Update failed.');
      if (message) setToast({ message, variant: 'error' });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteUser(id),
    onSuccess: () => {
      setToast({ message: 'User deleted.', variant: 'success' });
      setEditing(null);
      qc.invalidateQueries({ queryKey: ['admin-users'] });
    },
    onError: (e) => {
      const message = errorMessage(e, 'Delete failed.');
      if (message) setToast({ message, variant: 'error' });
    },
  });

  const eraseMutation = useMutation({
    mutationFn: (id: number) => eraseUser(id),
    onSuccess: () => {
      setToast({ message: 'Personal data erased.', variant: 'success' });
      setClosed(null);
      qc.invalidateQueries({ queryKey: ['admin-users'] });
    },
    onError: (e) => {
      const message = errorMessage(e, 'Erase failed.');
      if (message) setToast({ message, variant: 'error' });
    },
  });

  async function handleExport(target: AdminUser) {
    setExporting(true);
    try {
      await saveJson(`twintrades-user-${target.id}.json`, await exportUser(target.id));
    } catch (e) {
      const message = errorMessage(e, 'Export failed.');
      if (message) setToast({ message, variant: 'error' });
    } finally {
      setExporting(false);
    }
  }

  async function confirmErase(target: AdminUser) {
    const ok = await confirmAction({
      title: 'Erase personal data',
      message:
        `Erase @${target.username}'s email, name, phone, device tokens, brokerage sign-ins and sign-in addresses? ` +
        'Orders, approvals and purchases are kept without them. This cannot be undone.',
      confirmText: 'Erase',
      destructive: true,
    });
    if (ok) eraseMutation.mutate(target.id);
  }

  function openEdit(user: AdminUser) {
    setDraftRole(user.role);
    setDraftActive(user.is_active);
    setDraftExempt(user.subscription_exempt);
    setDraftSim(user.sim_trading_enabled);
    setDraftLive(user.live_trading_enabled ?? true);
    setDraftUsername(user.username);
    setDraftEmail(user.email);
    setDraftDisplayName(user.display_name ?? '');
    setDraftPassword('');
    setEditing(user);
  }

  function handleSave() {
    if (!editing) return;
    // Your own password, role and active status can't be changed here (the API refuses them).
    const self = editing.id === currentUser?.id;
    const payload: AdminUserUpdate = {};
    if (!self && draftRole !== editing.role) payload.role = draftRole;
    if (!self && draftActive !== editing.is_active) payload.is_active = draftActive;
    if (draftExempt !== editing.subscription_exempt) payload.subscription_exempt = draftExempt;
    if (draftSim !== editing.sim_trading_enabled) payload.sim_trading_enabled = draftSim;
    if (isSiteAdmin && draftLive !== (editing.live_trading_enabled ?? true)) payload.live_trading_enabled = draftLive;
    if (draftUsername.trim() !== editing.username) payload.username = draftUsername.trim();
    if (draftEmail.trim().toLowerCase() !== editing.email.toLowerCase()) payload.email = draftEmail.trim();
    const trimmedDisplayName = draftDisplayName.trim();
    if (trimmedDisplayName !== (editing.display_name ?? '')) payload.display_name = trimmedDisplayName;
    if (!self && draftPassword.length > 0) payload.password = draftPassword;
    if (Object.keys(payload).length === 0) {
      setEditing(null);
      return;
    }
    updateMutation.mutate({ id: editing.id, payload });
  }

  async function confirmDelete() {
    if (!editing) return;
    const target = editing;
    const ok = await confirmAction({
      title: 'Delete user',
      message: `Permanently delete @${target.username}? This cannot be undone.`,
      confirmText: 'Delete',
      destructive: true,
    });
    if (ok) deleteMutation.mutate(target.id);
  }

  const roleOptions = isSiteAdmin ? ['user', 'admin', 'ultimate_admin'] : ['user', 'admin'];

  return (
    <Screen title="Users" subtitle={total != null ? `${total} account${total === 1 ? '' : 's'}` : undefined} scroll={false}>
      <SearchField
        value={searchInput}
        onChangeText={setSearchInput}
        placeholder="Search username or email"
        label="Search users"
      />
      <FilterChips
        label="Sort users"
        options={SORTS.map((o) => ({
          value: o.col,
          label: o.label,
          icon: o.col === sortBy ? (sortOrder === 'asc' ? 'arrow-up' : 'arrow-down') : undefined,
        }))}
        value={sortBy}
        onChange={handleSort}
      />
      {isSiteAdmin ? (
        <FilterChips
          label="Which accounts"
          options={[
            { value: 'open', label: 'Accounts' },
            { value: 'deleted', label: 'Deleted' },
          ]}
          value={view}
          onChange={setView}
        />
      ) : null}

      <FlatList
        data={users}
        keyExtractor={(u) => String(u.id)}
        refreshControl={
          <RefreshControl refreshing={isRefetching && !isFetchingNextPage} onRefresh={() => refetch()} tintColor={colors.textMuted} />
        }
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        onEndReachedThreshold={0.4}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
        renderItem={({ item }: { item: AdminUser }) => {
          const canEdit = showDeleted || isSiteAdmin || item.role !== 'ultimate_admin';
          const subStatus = item.subscription_status;
          const subPlan = item.subscription_plan;
          const row = (
            <View style={styles.row}>
              <View style={styles.avatar}>
                <Text style={styles.avatarText}>{item.username.charAt(0).toUpperCase()}</Text>
                <View
                  style={[styles.activeDot, { backgroundColor: item.is_active ? colors.success : colors.danger }]}
                  accessibilityLabel={item.is_active ? 'Active' : 'Inactive'}
                />
              </View>
              <View style={styles.rowBody}>
                <Text style={styles.username} numberOfLines={1}>
                  @{item.username}
                </Text>
                <Text style={styles.email} numberOfLines={1}>
                  {item.email}
                </Text>
                <View style={styles.badges}>
                  <Badge label={ROLE_LABELS[item.role] ?? item.role} tone={ROLE_TONES[item.role] ?? 'neutral'} />
                  {subPlan ? <Badge label={PLAN_LABELS[subPlan] ?? subPlan} /> : null}
                  {subStatus ? (
                    <Badge label={subStatus.replace('_', ' ')} tone={SUB_TONES[subStatus] ?? 'neutral'} />
                  ) : (
                    <Badge label="No plan" />
                  )}
                  {item.subscription_exempt && <Badge label="Exempt" tone="accent" />}
                  {item.sim_trading_enabled && <Badge label="Sim" tone="warning" />}
                </View>
              </View>
              {canEdit ? (
                <Ionicons name="chevron-forward" size={16} color={colors.textFaint} />
              ) : (
                <Ionicons name="lock-closed-outline" size={15} color={colors.textFaint} />
              )}
            </View>
          );
          return canEdit ? (
            <PressableScale
              onPress={() => (showDeleted ? setClosed(item) : openEdit(item))}
              scaleTo={0.985}
              accessibilityRole="button"
              accessibilityLabel={showDeleted ? `Deleted account @${item.username}` : `Edit @${item.username}`}
            >
              {row}
            </PressableScale>
          ) : (
            row
          );
        }}
        ListEmptyComponent={
          isLoading ? (
            <View>
              {[0, 1, 2, 3, 4].map((i) => (
                <SkeletonCard key={i} />
              ))}
            </View>
          ) : (
            <EmptyState
              icon="people-outline"
              title="No users found"
              message={search ? `Nothing matches "${search}".` : undefined}
            />
          )
        }
        ListFooterComponent={isFetchingNextPage ? <ActivityIndicator color={colors.textMuted} style={styles.more} /> : null}
        contentContainerStyle={styles.list}
      />

      <AdminSheet
        visible={!!editing}
        title={editing ? `Edit @${editing.username}` : ''}
        subtitle={editing ? `User #${editing.id}` : undefined}
        onClose={() => setEditing(null)}
        footer={
          editing ? (
            <>
              <PrimaryButton
                title={updateMutation.isPending ? 'Saving…' : 'Save changes'}
                onPress={handleSave}
                loading={updateMutation.isPending}
                disabled={updateMutation.isPending || deleteMutation.isPending}
              />
              {isSiteAdmin ? (
                <PrimaryButton
                  title={exporting ? 'Exporting…' : 'Export data'}
                  variant="secondary"
                  onPress={() => handleExport(editing)}
                  loading={exporting}
                  disabled={exporting}
                />
              ) : null}
              {isSiteAdmin && editing.id !== currentUser?.id ? (
                <PrimaryButton
                  title="Delete user"
                  variant="ghost"
                  onPress={confirmDelete}
                  loading={deleteMutation.isPending}
                  disabled={deleteMutation.isPending || updateMutation.isPending}
                />
              ) : null}
            </>
          ) : null
        }
      >
        {editing ? (
          <>
          <TextField
            label="Username"
            value={draftUsername}
            onChangeText={setDraftUsername}
            autoCapitalize="none"
            autoCorrect={false}
          />
          <TextField
            label="Email"
            value={draftEmail}
            onChangeText={setDraftEmail}
            autoCapitalize="none"
            keyboardType="email-address"
            autoCorrect={false}
          />
          <TextField
            label="Display name"
            value={draftDisplayName}
            onChangeText={setDraftDisplayName}
            placeholder="(none)"
          />
          {isSelf ? (
            <Text style={styles.switchHelp}>
              This is your account. Change your password in Account settings; another site admin must change
              your role or active status.
            </Text>
          ) : (
            <>
              <TextField
                label="New password"
                value={draftPassword}
                onChangeText={setDraftPassword}
                secure
                placeholder="Leave blank to keep unchanged"
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="new-password"
                textContentType="newPassword"
                hint={
                  draftPassword.length > 0
                    ? "They'll be signed out everywhere and must choose a new password when they next sign in."
                    : undefined
                }
              />

              <Text style={styles.fieldLabel}>Role</Text>
              <SegmentedControl
                options={roleOptions.map((r) => ({ value: r, label: ROLE_LABELS[r] }))}
                value={draftRole}
                onChange={setDraftRole}
              />
            </>
          )}

          <View style={styles.switches}>
            {isSelf ? null : (
              <>
                <SwitchRow label="Active" value={draftActive} onValueChange={setDraftActive} tint={colors.success} />
                <View style={styles.hairline} />
              </>
            )}
            <SwitchRow
              label="Subscription exempt"
              value={draftExempt}
              onValueChange={setDraftExempt}
              tint={colors.accent}
            />
            <View style={styles.hairline} />
            <SwitchRow
              label="Simulated trading"
              value={draftSim}
              onValueChange={setDraftSim}
              tint={colors.warning}
            />
            {isSiteAdmin ? (
              <>
                <View style={styles.hairline} />
                <SwitchRow
                  label="Live trading"
                  value={draftLive}
                  onValueChange={setDraftLive}
                  tint={colors.success}
                />
              </>
            ) : null}
          </View>
          <Text style={styles.switchHelp}>
            Simulated trading lets this user link the Simulated (Test) brokerage, whose orders use no real money.
            Off by default.
            {isSiteAdmin
              ? ' Live trading lets their approved orders reach real brokerage accounts. On by default; only site admins can turn it off.'
              : ''}
          </Text>
          </>
        ) : null}
      </AdminSheet>

      <AdminSheet
        visible={!!closed}
        title={closed ? `@${closed.username}` : ''}
        subtitle={closed ? `Deleted account, user #${closed.id}` : undefined}
        onClose={() => setClosed(null)}
        footer={
          closed ? (
            <>
              <PrimaryButton
                title={exporting ? 'Exporting…' : 'Export data'}
                variant="secondary"
                onPress={() => handleExport(closed)}
                loading={exporting}
                disabled={exporting || eraseMutation.isPending}
              />
              {closed.email.endsWith('@erased.invalid') ? null : (
                <PrimaryButton
                  title="Erase personal data"
                  variant="destructive"
                  onPress={() => confirmErase(closed)}
                  loading={eraseMutation.isPending}
                  disabled={eraseMutation.isPending || exporting}
                />
              )}
            </>
          ) : null
        }
      >
        {closed ? (
          <Text style={styles.switchHelp}>
            {closed.email.endsWith('@erased.invalid')
              ? 'Personal data already erased. Orders, approvals and purchases are kept.'
              : `${closed.email}. Export gives a copy of everything stored (secrets left out). Erase removes what ` +
                'identifies the person and every stored secret, and keeps orders, approvals and purchases.'}
          </Text>
        ) : null}
      </AdminSheet>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { paddingTop: spacing.xs, paddingBottom: spacing.xl },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm + 6,
    minHeight: 72,
    marginBottom: spacing.sm,
  },
  avatar: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: { ...typography.headline, color: colors.textSecondary },
  activeDot: {
    position: 'absolute',
    right: -1,
    bottom: -1,
    width: 12,
    height: 12,
    borderRadius: 6,
    borderWidth: 2,
    borderColor: colors.surface,
  },
  rowBody: { flex: 1 },
  username: { ...typography.callout, fontWeight: '600', color: colors.textPrimary },
  email: { ...typography.caption, color: colors.textMuted, marginTop: 1 },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: spacing.sm },
  more: { marginVertical: spacing.md },

  fieldLabel: { ...typography.caption, color: colors.textMuted, marginBottom: 6, fontWeight: '500' },
  switches: {
    marginTop: spacing.md,
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
  },
  switchRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', minHeight: TAP + 8 },
  switchLabel: { ...typography.body, color: colors.textPrimary },
  hairline: { height: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong },
  switchHelp: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 18 },
});
