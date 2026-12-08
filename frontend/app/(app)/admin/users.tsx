import React, { useState, useEffect, useRef } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  adminFetchUsers as listUsers,
  adminUpdateUser as updateUser,
  adminDeleteUser as deleteUser,
} from '@/services/admin';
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
import { ApiError } from '@/services/api/errors';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';

const PAGE_SIZE = 20;

/** The server's reason, or the fallback. Returns null when the user cancelled the password prompt. */
function errorMessage(e: unknown, fallback: string): string | null {
  if (e instanceof ApiError) {
    if (e.code === 'STEP_UP_CANCELLED') return null;
    return e.userMessage || fallback;
  }
  return fallback;
}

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

function SortChips({
  sortBy,
  sortOrder,
  onSort,
}: {
  sortBy: string;
  sortOrder: 'asc' | 'desc';
  onSort: (col: string) => void;
}) {
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
      {SORTS.map((s) => {
        const active = sortBy === s.col;
        return (
          <Pressable
            key={s.col}
            onPress={() => {
              haptic.select();
              onSort(s.col);
            }}
            style={[styles.chip, active && styles.chipActive]}
            accessibilityRole="button"
            accessibilityState={{ selected: active }}
            accessibilityLabel={`Sort by ${s.label}`}
          >
            <Text style={[styles.chipText, active && styles.chipTextActive]}>{s.label}</Text>
            {active && (
              <Ionicons name={sortOrder === 'asc' ? 'arrow-up' : 'arrow-down'} size={12} color={colors.textPrimary} />
            )}
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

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
    <View style={styles.switchRow}>
      <Text style={styles.switchLabel}>{label}</Text>
      <Switch
        value={value}
        onValueChange={onValueChange}
        trackColor={{ false: colors.borderStrong, true: tint }}
        thumbColor={colors.textPrimary}
        ios_backgroundColor={colors.borderStrong}
      />
    </View>
  );
}

export default function AdminUsersScreen() {
  const { user: currentUser } = useAuthStore();
  const isSiteAdmin = currentUser?.role === 'ultimate_admin';
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [editing, setEditing] = useState<AdminUser | null>(null);

  // edit drafts
  const [draftRole, setDraftRole] = useState('user');
  const [draftActive, setDraftActive] = useState(true);
  const [draftExempt, setDraftExempt] = useState(false);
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
      queryKey: ['admin-users', search, sortBy, sortOrder],
      queryFn: ({ pageParam = 1 }) => listUsers(pageParam as number, PAGE_SIZE, search || undefined, sortBy, sortOrder),
      initialPageParam: 1,
      getNextPageParam: (last, all) => (last.users.length === PAGE_SIZE ? all.length + 1 : undefined),
    });

  const users = data?.pages.flatMap((p) => p.users) ?? [];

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

  function openEdit(user: AdminUser) {
    setDraftRole(user.role);
    setDraftActive(user.is_active);
    setDraftExempt(user.subscription_exempt);
    setDraftUsername(user.username);
    setDraftEmail(user.email);
    setDraftDisplayName(user.display_name ?? '');
    setDraftPassword('');
    setEditing(user);
  }

  function handleSave() {
    if (!editing) return;
    const payload: AdminUserUpdate = {};
    if (draftRole !== editing.role) payload.role = draftRole;
    if (draftActive !== editing.is_active) payload.is_active = draftActive;
    if (draftExempt !== editing.subscription_exempt) payload.subscription_exempt = draftExempt;
    if (draftUsername.trim() !== editing.username) payload.username = draftUsername.trim();
    if (draftEmail.trim().toLowerCase() !== editing.email.toLowerCase()) payload.email = draftEmail.trim();
    const trimmedDisplayName = draftDisplayName.trim();
    if (trimmedDisplayName !== (editing.display_name ?? '')) payload.display_name = trimmedDisplayName || undefined;
    if (draftPassword.length > 0) payload.password = draftPassword;
    if (Object.keys(payload).length === 0) {
      setEditing(null);
      return;
    }
    updateMutation.mutate({ id: editing.id, payload });
  }

  function confirmDelete() {
    if (!editing) return;
    Alert.alert('Delete User', `Permanently delete @${editing.username}? This cannot be undone.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Delete', style: 'destructive', onPress: () => deleteMutation.mutate(editing.id) },
    ]);
  }

  const roleOptions = isSiteAdmin ? ['user', 'admin', 'ultimate_admin'] : ['user', 'admin'];

  return (
    <Screen title="Users" scroll={false}>
      <View style={styles.search}>
        <Ionicons name="search" size={17} color={colors.textMuted} />
        <TextInput
          style={styles.searchInput}
          placeholder="Search by username or email…"
          placeholderTextColor={colors.textFaint}
          selectionColor={colors.accent}
          keyboardAppearance="dark"
          value={searchInput}
          onChangeText={setSearchInput}
          autoCapitalize="none"
          autoCorrect={false}
          clearButtonMode="while-editing"
          accessibilityLabel="Search users"
        />
      </View>
      <SortChips sortBy={sortBy} sortOrder={sortOrder} onSort={handleSort} />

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
          const canEdit = isSiteAdmin || item.role !== 'ultimate_admin';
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
            <PressableScale onPress={() => openEdit(item)} scaleTo={0.985} accessibilityRole="button" accessibilityLabel={`Edit @${item.username}`}>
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

      {/* Edit sheet */}
      <Modal visible={!!editing} animationType="slide" transparent onRequestClose={() => setEditing(null)}>
        <KeyboardAvoidingView style={styles.modalRoot} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <Pressable style={styles.overlay} onPress={() => setEditing(null)} accessibilityLabel="Close" />
          <View style={styles.sheet}>
            <View style={styles.grabber} />
            {editing && (
              <ScrollView bounces={false} showsVerticalScrollIndicator={false} keyboardShouldPersistTaps="handled">
                <Text style={styles.sheetTitle}>Edit @{editing.username}</Text>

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
                <TextField
                  label="New password"
                  value={draftPassword}
                  onChangeText={setDraftPassword}
                  secure
                  placeholder="Leave blank to keep unchanged"
                  autoCapitalize="none"
                  autoCorrect={false}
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

                <View style={styles.switches}>
                  <SwitchRow label="Active" value={draftActive} onValueChange={setDraftActive} tint={colors.success} />
                  <View style={styles.hairline} />
                  <SwitchRow
                    label="Subscription exempt"
                    value={draftExempt}
                    onValueChange={setDraftExempt}
                    tint={colors.accent}
                  />
                </View>

                <PrimaryButton
                  title={updateMutation.isPending ? 'Saving…' : 'Save changes'}
                  onPress={handleSave}
                  disabled={updateMutation.isPending}
                  style={{ marginTop: spacing.lg }}
                />

                {isSiteAdmin && editing.id !== currentUser?.id && (
                  <PrimaryButton
                    title="Delete user"
                    variant="danger"
                    onPress={confirmDelete}
                    disabled={deleteMutation.isPending}
                    style={{ marginTop: spacing.sm }}
                  />
                )}
              </ScrollView>
            )}
          </View>
        </KeyboardAvoidingView>
      </Modal>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { paddingBottom: spacing.xl },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
  },
  searchInput: { flex: 1, ...typography.callout, color: colors.textPrimary, paddingVertical: 11 },
  chips: { gap: spacing.xs + 2, paddingVertical: spacing.sm + 4 },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
  },
  chipActive: { backgroundColor: colors.surfaceRaised, borderColor: colors.borderStrong },
  chipText: { ...typography.caption, fontWeight: '600', color: colors.textMuted },
  chipTextActive: { color: colors.textPrimary },

  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm + 6,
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

  // Sheet
  modalRoot: { flex: 1, justifyContent: 'flex-end' },
  overlay: { ...StyleSheet.absoluteFillObject, backgroundColor: colors.overlay },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xl,
    maxHeight: '88%',
  },
  grabber: {
    alignSelf: 'center',
    width: 36,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.md,
  },
  sheetTitle: { ...typography.headline, color: colors.textPrimary, marginBottom: spacing.md },
  fieldLabel: { ...typography.caption, color: colors.textMuted, marginBottom: 6, fontWeight: '500' },
  switches: {
    marginTop: spacing.md,
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
  },
  switchRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: spacing.sm + 2 },
  switchLabel: { ...typography.body, color: colors.textPrimary },
  hairline: { height: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong },
});
