import React, { useState } from 'react';
import {
  Image,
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
import { router, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  adminFetchPortfolio,
  adminUpdatePortfolio,
  adminUpdateHoldings,
  adminTogglePortfolio,
  adminDeletePortfolio,
} from '@/services/admin';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Toast } from '@/components/ui/Toast';
import { IconButton, Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Card } from '@/components/ui/Card';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { TextField } from '@/components/ui/TextField';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Reveal } from '@/components/ui/Reveal';
import { EmptyState, Skeleton, SkeletonCard } from '@/components/ui/Skeleton';
import { AdminSheet, TAP, confirmAction, errorMessage } from '@/components/admin/AdminKit';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';
import { formatCurrency, formatPercent, formatDate, formatRelativeDate } from '@/helpers/formatters';
import { TickerLogo } from '@/components/ui/TickerLogo';

const RETURN_KEYS = [
  { key: 'return_1w' as const, label: '1W' },
  { key: 'return_1m' as const, label: '1M' },
  { key: 'return_3m' as const, label: '3M' },
  { key: 'return_6m' as const, label: '6M' },
  { key: 'return_1y' as const, label: '1Y' },
  { key: 'return_3y' as const, label: '3Y' },
];

const CHANGE_TONES: Record<string, 'success' | 'danger' | 'warning'> = {
  added: 'success',
  removed: 'danger',
  changed: 'warning',
};

function ReturnCell({ label, value }: { label: string; value: string | null }) {
  const num = value != null ? parseFloat(value) : null;
  return (
    <View style={styles.returnCell}>
      <Text style={styles.returnLabel}>{label}</Text>
      {num != null ? (
        <Text style={[styles.returnValue, { color: num >= 0 ? colors.success : colors.danger }]}>
          {formatPercent(value!)}
        </Text>
      ) : (
        <Text style={styles.returnNone}>—</Text>
      )}
    </View>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
    </View>
  );
}

export default function AdminPortfolioDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const portfolioId = parseInt(id, 10);
  const qc = useQueryClient();
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  // Edit metadata modal
  const [showEditMeta, setShowEditMeta] = useState(false);
  const [draftName, setDraftName] = useState('');
  const [draftDescription, setDraftDescription] = useState('');
  const [draftIconUrl, setDraftIconUrl] = useState('');

  // Edit holdings modal
  const [showEditHoldings, setShowEditHoldings] = useState(false);
  const [draftHoldings, setDraftHoldings] = useState<{ ticker: string; target_pct: string }[]>([]);

  const { data: portfolio, isLoading, isRefetching, refetch } = useQuery({
    queryKey: ['admin-portfolio', portfolioId],
    queryFn: () => adminFetchPortfolio(portfolioId),
  });
  const saved = new Set((portfolio?.holdings ?? []).map((h) => h.ticker));

  const updateMeta = useMutation({
    mutationFn: () =>
      adminUpdatePortfolio(portfolioId, {
        name: draftName.trim() || undefined,
        description: draftDescription.trim(),
        icon_url: draftIconUrl.trim(),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-portfolio', portfolioId] });
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setShowEditMeta(false);
      setToast({ message: 'Portfolio updated', variant: 'success' });
    },
    onError: () => setToast({ message: 'Failed to update portfolio', variant: 'error' }),
  });

  const toggleMutation = useMutation({
    mutationFn: () => adminTogglePortfolio(portfolioId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-portfolio', portfolioId] });
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Failed to toggle portfolio');
      if (msg) setToast({ message: msg, variant: 'error' });
    },
  });

  const updateHoldingsMutation = useMutation({
    mutationFn: () => adminUpdateHoldings(portfolioId, { holdings: draftHoldings }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-portfolio', portfolioId] });
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      setShowEditHoldings(false);
      setToast({ message: 'Holdings updated', variant: 'success' });
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Failed to update holdings');
      if (msg) setToast({ message: msg, variant: 'error' });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => adminDeletePortfolio(portfolioId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-portfolios'] });
      router.back();
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Failed to delete portfolio');
      if (msg) setToast({ message: msg, variant: 'error' });
    },
  });

  function openEditMeta() {
    if (!portfolio) return;
    setDraftName(portfolio.name);
    setDraftDescription(portfolio.description ?? '');
    setDraftIconUrl(portfolio.icon_url ?? '');
    setShowEditMeta(true);
  }

  function openEditHoldings() {
    if (!portfolio) return;
    setDraftHoldings(
      portfolio.holdings.length > 0
        ? portfolio.holdings.map((h) => ({ ticker: h.ticker, target_pct: String(h.target_pct) }))
        : [{ ticker: '', target_pct: '' }],
    );
    setShowEditHoldings(true);
  }

  function holdingTotal() {
    return draftHoldings.reduce((sum, h) => {
      const v = parseFloat(h.target_pct);
      return sum + (isNaN(v) ? 0 : v);
    }, 0);
  }

  function saveHoldings() {
    const valid = draftHoldings.every((h) => h.ticker.trim().length > 0 && parseFloat(h.target_pct) > 0);
    if (!valid) {
      setToast({ message: 'Every holding needs a ticker and a positive allocation', variant: 'error' });
      return;
    }
    const total = holdingTotal();
    if (Math.abs(total - 100) > 0.01) {
      setToast({
        message: `Allocations must sum to 100% (currently ${total.toFixed(2)}%)`,
        variant: 'error',
      });
      return;
    }
    updateHoldingsMutation.mutate();
  }

  async function confirmDelete() {
    if (!portfolio) return;
    const ok = await confirmAction({
      title: 'Delete portfolio',
      message: `Permanently delete "${portfolio.name}"? This removes all ${portfolio.user_count} follower(s) and cannot be undone.`,
      confirmText: 'Delete',
      destructive: true,
    });
    if (ok) deleteMutation.mutate();
  }

  const isBusy =
    updateMeta.isPending || toggleMutation.isPending || updateHoldingsMutation.isPending || deleteMutation.isPending;

  if (!portfolio && !isLoading) {
    return (
      <Screen title="Portfolio">
        <EmptyState icon="briefcase-outline" title="Portfolio not found" message="It may have been deleted." />
      </Screen>
    );
  }

  const totalPct = holdingTotal();
  const totalOk = Math.abs(totalPct - 100) < 0.01;

  return (
    <Screen
      title={portfolio?.name ?? ' '}
      subtitle={portfolio ? `Portfolio #${portfolio.id}` : undefined}
      right={portfolio ? <IconButton name="create-outline" label="Edit details" onPress={openEditMeta} /> : undefined}
      refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={refetch} tintColor={colors.textMuted} />}
    >
      {!portfolio ? (
        <View>
          <Skeleton height={64} rounded={radius.lg} style={{ marginBottom: spacing.md }} />
          <SkeletonCard lines={3} />
          <SkeletonCard lines={3} />
        </View>
      ) : (
        <>
          {/* Identity + visibility */}
          <Reveal>
            <Card>
              <View style={styles.identity}>
                {portfolio.icon_url ? (
                  <Image source={{ uri: portfolio.icon_url }} style={styles.portfolioImage} resizeMode="cover" />
                ) : (
                  <View style={styles.imageFallback}>
                    <Text style={styles.imageLetter}>{portfolio.name.charAt(0).toUpperCase()}</Text>
                  </View>
                )}
                <View style={{ flex: 1 }}>
                  {portfolio.description ? (
                    <Text style={styles.descriptionText}>{portfolio.description}</Text>
                  ) : (
                    <Text style={styles.noDataText}>No description set.</Text>
                  )}
                </View>
              </View>
              <View style={styles.visibility}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.visibilityTitle}>Visible in Marketplace</Text>
                  <Badge
                    label={portfolio.is_active ? 'Active' : 'Inactive'}
                    tone={portfolio.is_active ? 'success' : 'neutral'}
                    style={{ marginTop: 6 }}
                  />
                </View>
                <Switch
                  value={portfolio.is_active}
                  onValueChange={() => {
                    haptic.select();
                    toggleMutation.mutate();
                  }}
                  disabled={toggleMutation.isPending}
                  trackColor={{ false: colors.borderStrong, true: colors.success }}
                  thumbColor={colors.textPrimary}
                  ios_backgroundColor={colors.borderStrong}
                  accessibilityLabel="Visible in Marketplace"
                />
              </View>
            </Card>
          </Reveal>

          {/* Overview */}
          <SectionLabel>Overview</SectionLabel>
          <Reveal delay={50} style={styles.statsRow}>
            <Stat label="Following" value={String(portfolio.user_count)} />
            <Stat label="Invested" value={formatCurrency(portfolio.total_invested)} />
            <Stat label="Created" value={formatDate(portfolio.created_at)} />
          </Reveal>

          {/* Returns */}
          <SectionLabel>Returns</SectionLabel>
          <Reveal delay={100} style={styles.returnsGrid}>
            {RETURN_KEYS.map(({ key, label }) => (
              <ReturnCell key={key} label={label} value={(portfolio as any)[key]} />
            ))}
          </Reveal>

          {/* Holdings */}
          <SectionLabel
            right={
              <Pressable onPress={openEditHoldings} style={styles.sectionActionHit} accessibilityRole="button">
                <Text style={styles.sectionAction}>Edit holdings</Text>
              </Pressable>
            }
          >
            Holdings ({portfolio.holdings.length})
          </SectionLabel>
          <Reveal delay={150}>
            <Card>
              {portfolio.holdings.length === 0 ? (
                <Text style={styles.noDataText}>No holdings set. Tap Edit holdings to add tickers.</Text>
              ) : (
                portfolio.holdings.map((h, i) => (
                  <View key={h.id} style={[styles.holdingRow, i > 0 && { marginTop: spacing.sm + 4 }]}>
                    <TickerLogo symbol={h.ticker} size={26} />
                    <Text style={styles.holdingTicker}>{h.ticker}</Text>
                    <View style={styles.holdingBar}>
                      <View
                        style={[
                          styles.holdingBarFill,
                          { width: `${Math.min(parseFloat(String(h.target_pct)), 100)}%` as any },
                        ]}
                      />
                    </View>
                    <Text style={styles.holdingPct}>{h.target_pct}%</Text>
                  </View>
                ))
              )}
            </Card>
          </Reveal>

          {/* Holding history */}
          {portfolio.holding_history.length > 0 && (
            <>
              <SectionLabel>Holding history</SectionLabel>
              <ListGroup>
                {portfolio.holding_history.map((h) => (
                  <View key={h.id} style={styles.historyRow}>
                    <Badge label={h.change_type} tone={CHANGE_TONES[h.change_type] ?? 'neutral'} />
                    <TickerLogo symbol={h.ticker} size={24} />
                    <Text style={styles.historyTicker}>{h.ticker}</Text>
                    <View style={styles.historyRight}>
                      {h.change_type === 'changed' && h.old_target_pct != null ? (
                        <Text style={styles.historyPct}>
                          {h.old_target_pct}% → {h.target_pct}%
                        </Text>
                      ) : (
                        <Text style={styles.historyPct}>{h.target_pct}%</Text>
                      )}
                      <Text style={styles.historyDate}>{formatRelativeDate(h.changed_at)}</Text>
                    </View>
                  </View>
                ))}
              </ListGroup>
            </>
          )}

          {/* Danger zone */}
          <SectionLabel>Danger zone</SectionLabel>
          <ListGroup>
            <ListRow
              title="Delete portfolio"
              subtitle="Removes all users from it and cannot be undone."
              icon="trash-outline"
              destructive
              onPress={confirmDelete}
            />
          </ListGroup>
        </>
      )}

      <AdminSheet
        visible={showEditMeta}
        title="Edit portfolio"
        onClose={() => setShowEditMeta(false)}
        footer={
          <PrimaryButton
            title="Save"
            loading={updateMeta.isPending}
            disabled={!draftName.trim() || updateMeta.isPending}
            onPress={() => {
              if (draftName.trim()) updateMeta.mutate();
            }}
          />
        }
      >
        <TextField label="Name" value={draftName} onChangeText={setDraftName} placeholder="Portfolio name" maxLength={200} />
        <TextField
          label="Description"
          value={draftDescription}
          onChangeText={setDraftDescription}
          placeholder="Optional description"
          multiline
          numberOfLines={3}
          style={styles.multiline}
        />
        <TextField
          label="Image URL"
          value={draftIconUrl}
          onChangeText={setDraftIconUrl}
          placeholder="https://…"
          autoCapitalize="none"
          keyboardType="url"
          hint="Must be https."
        />
        {draftIconUrl.trim().startsWith('https://') ? (
          <Image source={{ uri: draftIconUrl.trim() }} style={styles.iconPreview} resizeMode="cover" />
        ) : null}
      </AdminSheet>

      {/* Edit holdings sheet */}
      <Modal visible={showEditHoldings} animationType="slide" transparent onRequestClose={() => setShowEditHoldings(false)}>
        <KeyboardAvoidingView style={styles.modalRoot} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <Pressable style={styles.backdrop} onPress={() => setShowEditHoldings(false)} accessibilityLabel="Close" />
          <View style={[styles.sheet, styles.holdingsSheet]}>
            <View style={styles.grabber} />
            <View style={styles.holdingsTitleRow}>
              <Text style={styles.sheetTitleInline}>Edit holdings</Text>
              <Badge label={`${totalPct.toFixed(2)}% / 100%`} tone={totalOk ? 'success' : 'danger'} />
            </View>
            <Text style={styles.holdingsHint}>All allocations must sum to exactly 100%.</Text>

            <View style={styles.holdingColRow}>
              <Text style={[styles.holdingColLabel, { flex: 2 }]}>Ticker</Text>
              <Text style={[styles.holdingColLabel, { flex: 1.5, textAlign: 'right' }]}>Allocation</Text>
              <View style={{ width: TAP }} />
            </View>

            <ScrollView style={styles.holdingsScroll} showsVerticalScrollIndicator={false} keyboardShouldPersistTaps="handled">
              {draftHoldings.map((h, idx) => (
                <View key={idx} style={styles.holdingEditRow}>
                  {/* Only saved tickers: a half-typed one would make the server look up "A", "AA"… */}
                  {saved.has(h.ticker.trim()) ? (
                    <TickerLogo symbol={h.ticker} size={28} />
                  ) : (
                    <View style={styles.logoSlot} />
                  )}
                  <TextInput
                    style={styles.tickerInput}
                    value={h.ticker}
                    onChangeText={(v) =>
                      setDraftHoldings((prev) => prev.map((x, i) => (i === idx ? { ...x, ticker: v.toUpperCase() } : x)))
                    }
                    placeholder="AAPL"
                    placeholderTextColor={colors.textFaint}
                    selectionColor={colors.accent}
                    keyboardAppearance="dark"
                    autoCapitalize="characters"
                    maxLength={10}
                    accessibilityLabel={`Ticker ${idx + 1}`}
                  />
                  <View style={styles.pctContainer}>
                    <TextInput
                      style={styles.pctInput}
                      value={h.target_pct}
                      onChangeText={(v) =>
                        setDraftHoldings((prev) => prev.map((x, i) => (i === idx ? { ...x, target_pct: v } : x)))
                      }
                      placeholder="25.00"
                      placeholderTextColor={colors.textFaint}
                      selectionColor={colors.accent}
                      keyboardAppearance="dark"
                      keyboardType="decimal-pad"
                      maxLength={6}
                      accessibilityLabel={`Allocation ${idx + 1}`}
                    />
                    <Text style={styles.pctSymbol}>%</Text>
                  </View>
                  <Pressable
                    onPress={() => setDraftHoldings((prev) => prev.filter((_, i) => i !== idx))}
                    accessibilityRole="button"
                    accessibilityLabel={`Remove ${h.ticker || 'holding'}`}
                    style={styles.removeBtn}
                  >
                    <Ionicons name="close" size={16} color={colors.danger} />
                  </Pressable>
                </View>
              ))}

              <Pressable
                style={styles.addHoldingBtn}
                onPress={() => setDraftHoldings((prev) => [...prev, { ticker: '', target_pct: '' }])}
                accessibilityRole="button"
              >
                <Ionicons name="add" size={16} color={colors.accent} />
                <Text style={styles.addHoldingText}>Add holding</Text>
              </Pressable>
            </ScrollView>

            <View style={[styles.modalActions, { marginTop: spacing.md }]}>
              <PrimaryButton
                title="Cancel"
                variant="secondary"
                style={{ flex: 1 }}
                onPress={() => setShowEditHoldings(false)}
              />
              <PrimaryButton
                title="Save holdings"
                style={{ flex: 1 }}
                loading={updateHoldingsMutation.isPending}
                disabled={updateHoldingsMutation.isPending}
                onPress={saveHoldings}
              />
            </View>
          </View>
        </KeyboardAvoidingView>
        {toast && showEditHoldings && (
          <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
        )}
      </Modal>

      {isBusy && <LoadingOverlay />}
      {toast && !showEditHoldings && (
        <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  identity: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  portfolioImage: { width: 56, height: 56, borderRadius: 28, backgroundColor: colors.surfaceRaised },
  imageFallback: {
    width: 56,
    height: 56,
    borderRadius: 28,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  imageLetter: { ...typography.title, color: colors.textSecondary },
  descriptionText: { ...typography.callout, color: colors.textSecondary, lineHeight: 21 },
  noDataText: { ...typography.callout, color: colors.textMuted, fontStyle: 'italic' },
  visibility: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: spacing.md,
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
  },
  visibilityTitle: { ...typography.body, color: colors.textPrimary },

  statsRow: { flexDirection: 'row', gap: spacing.sm },
  stat: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm + 4,
  },
  statLabel: { ...typography.overline, color: colors.textMuted },
  statValue: { ...typography.callout, ...typography.number, fontWeight: '600', color: colors.textPrimary, marginTop: 6 },

  returnsGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  returnCell: {
    width: '31.5%',
    flexGrow: 1,
    alignItems: 'center',
    paddingVertical: spacing.sm + 2,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
  },
  returnLabel: { ...typography.overline, color: colors.textMuted, marginBottom: 4 },
  returnValue: { fontSize: 14, fontWeight: '700', ...typography.number },
  returnNone: { fontSize: 14, color: colors.textFaint },

  sectionAction: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  sectionActionHit: { minHeight: TAP, minWidth: TAP, justifyContent: 'center', alignItems: 'flex-end', marginVertical: -spacing.sm - 4 },
  holdingRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4 },
  holdingTicker: { ...typography.callout, fontWeight: '700', color: colors.textPrimary, width: 64 },
  holdingBar: { flex: 1, height: 6, backgroundColor: colors.surfaceRaised, borderRadius: 3, overflow: 'hidden' },
  holdingBarFill: { height: '100%', backgroundColor: colors.accent, borderRadius: 3 },
  holdingPct: { ...typography.caption, ...typography.number, color: colors.textSecondary, width: 56, textAlign: 'right' },

  historyRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
  },
  historyTicker: { ...typography.callout, fontWeight: '600', color: colors.textPrimary, flex: 1 },
  historyRight: { alignItems: 'flex-end' },
  historyPct: { ...typography.caption, ...typography.number, color: colors.textPrimary },
  historyDate: { ...typography.caption, color: colors.textMuted, marginTop: 2 },

  // Sheets
  modalRoot: { flex: 1, justifyContent: 'flex-end' },
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: colors.overlay },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xl,
    maxHeight: '90%',
  },
  holdingsSheet: { maxHeight: '88%' },
  grabber: {
    alignSelf: 'center',
    width: 36,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.md,
  },
  sheetTitleInline: { ...typography.headline, color: colors.textPrimary },
  multiline: { minHeight: 80, textAlignVertical: 'top' },
  iconPreview: {
    width: 64,
    height: 64,
    borderRadius: 32,
    alignSelf: 'center',
    marginBottom: spacing.sm,
    backgroundColor: colors.surfaceRaised,
  },
  modalActions: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.sm },

  holdingsTitleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  holdingsHint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs, marginBottom: spacing.md },
  holdingColRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.xs },
  holdingColLabel: { ...typography.overline, color: colors.textMuted },
  holdingsScroll: { flexGrow: 0 },
  holdingEditRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.sm },
  logoSlot: { width: 28, height: 28, borderRadius: 8, backgroundColor: colors.surfaceRaised },
  tickerInput: {
    flex: 2,
    ...typography.body,
    fontWeight: '600',
    color: colors.textPrimary,
    backgroundColor: colors.background,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm + 4,
    minHeight: TAP,
    minWidth: 0,
  },
  pctContainer: {
    flex: 1.5,
    minHeight: TAP,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.background,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm + 4,
  },
  pctInput: { flex: 1, minWidth: 0, ...typography.body, ...typography.number, color: colors.textPrimary, paddingVertical: 10, textAlign: 'right' },
  pctSymbol: { ...typography.body, color: colors.textMuted, marginLeft: 4 },
  removeBtn: {
    width: TAP,
    height: TAP,
    borderRadius: TAP / 2,
    backgroundColor: colors.dangerSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  addHoldingBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.borderStrong,
    borderRadius: radius.sm,
    minHeight: TAP + 4,
    marginTop: spacing.xs,
  },
  addHoldingText: { ...typography.callout, color: colors.accent, fontWeight: '600' },
});
