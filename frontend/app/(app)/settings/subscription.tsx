import React, { useState } from 'react';
import {
  Alert,
  Linking,
  Modal,
  Platform,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchSubscriptionStatus, cancelSubscription, fetchEntitlement } from '@/services/subscription';
import { fetchProducts, purchaseProduct, restorePurchases } from '@/services/iap';
import { PlanPicker } from '@/components/subscription/PlanPicker';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { colors, spacing, typography, radius, shadow } from '@/helpers/designTokens';
import { SubscriptionStatus } from '@/models/Subscription';

function ScreenHeader({ title }: { title: string }) {
  return (
    <View style={headerStyles.row}>
      <TouchableOpacity onPress={() => router.back()} hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}>
        <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
      </TouchableOpacity>
      <Text style={headerStyles.title}>{title}</Text>
      <View style={{ width: 24 }} />
    </View>
  );
}

function formatDate(iso: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

function StatusBadge({ status }: { status: SubscriptionStatus }) {
  const isGood = status === 'active';
  const isGrace = status === 'grace_period';
  const color = isGood ? colors.success : isGrace ? colors.warning : colors.danger;
  const label = status === 'grace_period' ? 'Grace Period' : status.charAt(0).toUpperCase() + status.slice(1);
  return (
    <View style={[styles.badge, { backgroundColor: color + '20', borderColor: color + '44' }]}>
      <Text style={[styles.badgeText, { color }]}>{label}</Text>
    </View>
  );
}

export default function SubscriptionScreen() {
  const qc = useQueryClient();
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [appleModal, setAppleModal] = useState(false);

  const { data: subscription } = useQuery({
    queryKey: ['subscription-status'],
    queryFn: fetchSubscriptionStatus,
  });
  const { data: entitlement } = useQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement });
  const { data: storeProducts = [] } = useQuery({
    queryKey: ['iap-products'],
    queryFn: fetchProducts,
    enabled: Platform.OS === 'ios',
  });
  const storePrices: Record<string, string> = Object.fromEntries(
    storeProducts.filter((p: any) => p.price).map((p: any) => [p.productId, p.price]),
  );

  async function handlePurchase(productId: string) {
    if (Platform.OS !== 'ios') {
      setToast({ message: 'Subscriptions are only available on iOS.', variant: 'error' });
      return;
    }
    setLoading(true);
    try {
      const result = await purchaseProduct(productId);
      if (result) {
        setToast({ message: 'Subscription updated!', variant: 'success' });
        qc.invalidateQueries({ queryKey: ['subscription-status'] });
        qc.invalidateQueries({ queryKey: ['entitlement'] });
      }
    } catch {
      setToast({ message: 'Purchase failed. Please try again.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleRestore() {
    setLoading(true);
    try {
      await restorePurchases();
      setToast({ message: 'Purchases restored.', variant: 'success' });
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
    } catch {
      setToast({ message: 'Could not restore purchases.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  function handleCancelPress() {
    const accessUntil = subscription?.expires_at ? formatDate(subscription.expires_at) : null;
    Alert.alert(
      'Cancel Subscription',
      accessUntil
        ? `You'll keep full access until ${accessUntil}. Cancel anyway?`
        : 'Are you sure you want to cancel your subscription?',
      [
        { text: 'Keep Subscription', style: 'cancel' },
        {
          text: 'Cancel Subscription',
          style: 'destructive',
          onPress: confirmCancel,
        },
      ],
    );
  }

  async function confirmCancel() {
    setLoading(true);
    try {
      await cancelSubscription();
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
      setAppleModal(true);
    } catch {
      setToast({ message: 'Could not cancel subscription. Please try again.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  const isActive = subscription?.status === 'active' || subscription?.status === 'grace_period';
  const isCancelled = subscription?.status === 'cancelled';
  const isExpired = subscription?.status === 'expired';
  const isLifetime = subscription?.plan === 'lifetime';
  const showSubscribeCards = !subscription || isCancelled || isExpired;

  return (
    <SafeAreaView style={styles.safe}>
      {loading && <LoadingOverlay />}

      {/* Apple Cancellation Guidance Modal */}
      <Modal visible={appleModal} transparent animationType="fade">
        <View style={styles.modalOverlay}>
          <View style={styles.modalCard}>
            <Ionicons name="checkmark-circle" size={40} color={colors.success} style={{ alignSelf: 'center', marginBottom: spacing.sm }} />
            <Text style={styles.modalTitle}>Subscription Cancelled</Text>
            <Text style={styles.modalBody}>
              Your access continues until{' '}
              <Text style={{ fontWeight: '700' }}>{formatDate(subscription?.expires_at ?? null)}</Text>.
            </Text>
            <Text style={[styles.modalBody, { marginTop: spacing.sm }]}>
              To stop future billing, you must also cancel in your Apple Subscription settings.
            </Text>
            <PrimaryButton
              title="Open Apple Subscriptions"
              onPress={() => Linking.openURL('itms-apps://apps.apple.com/account/subscriptions')}
              style={{ marginTop: spacing.md }}
            />
            <PrimaryButton
              title="Done"
              variant="ghost"
              onPress={() => setAppleModal(false)}
              style={{ marginTop: spacing.sm }}
            />
          </View>
        </View>
      </Modal>

      <ScrollView contentContainerStyle={styles.scroll}>
        <ScreenHeader title="Subscription" />

        {/* Current Plan Card */}
        {subscription && (
          <View style={styles.card}>
            <View style={styles.cardTopRow}>
              <View>
                <Text style={styles.planName}>
                  {subscription.plan.charAt(0).toUpperCase() + subscription.plan.slice(1)} Plan
                </Text>
                {isLifetime ? (
                  <Text style={styles.cardMeta}>Never expires</Text>
                ) : isCancelled ? (
                  <Text style={[styles.cardMeta, { color: colors.danger }]}>
                    Access until {formatDate(subscription.expires_at)}
                  </Text>
                ) : subscription.expires_at ? (
                  <Text style={styles.cardMeta}>
                    {subscription.status === 'grace_period' ? 'Billing issue — renews ' : 'Renews '}
                    {formatDate(subscription.expires_at)}
                  </Text>
                ) : null}
              </View>
              <StatusBadge status={subscription.status} />
            </View>

            {entitlement && entitlement.active && (
              <Text style={styles.usage}>
                {entitlement.tier_name} ·{' '}
                {entitlement.slots == null
                  ? `${entitlement.used} ${entitlement.used === 1 ? 'portfolio' : 'portfolios'}, no limit`
                  : `${entitlement.used} of ${entitlement.slots} ${entitlement.slots === 1 ? 'portfolio' : 'portfolios'} used`}
              </Text>
            )}

            {entitlement && entitlement.over_limit > 0 && (
              <TouchableOpacity
                style={styles.warningBanner}
                onPress={() => router.push('/(app)/settings/choose-portfolios')}
                accessibilityRole="button"
              >
                <Ionicons name="alert-circle-outline" size={16} color={colors.warning} />
                <Text style={styles.warningText}>
                  Your plan covers fewer portfolios than you follow. Tap to choose which to keep.
                </Text>
              </TouchableOpacity>
            )}

            {entitlement?.renews_to_tier && (
              <Text style={styles.cardMeta}>
                Changes to {entitlement.renews_to_tier.charAt(0).toUpperCase() + entitlement.renews_to_tier.slice(1)} at
                the next renewal.
              </Text>
            )}

            {subscription.status === 'grace_period' && (
              <View style={styles.warningBanner}>
                <Ionicons name="warning-outline" size={16} color={colors.warning} />
                <Text style={styles.warningText}>
                  There was an issue with your payment. Update your billing info to keep access.
                </Text>
              </View>
            )}

            {subscription.status === 'grace_period' && (
              <PrimaryButton
                title="Update Payment Method"
                onPress={() => Linking.openURL('itms-apps://apps.apple.com/account/subscriptions')}
                style={{ marginTop: spacing.md }}
              />
            )}

            {isActive && !isLifetime && (
              <TouchableOpacity style={styles.cancelBtn} onPress={handleCancelPress}>
                <Text style={styles.cancelBtnText}>Cancel Subscription</Text>
              </TouchableOpacity>
            )}
          </View>
        )}

        {/* No subscription message */}
        {!subscription && (
          <View style={[styles.card, { alignItems: 'center', paddingVertical: spacing.lg }]}>
            <Ionicons name="star-outline" size={32} color={colors.textMuted} style={{ marginBottom: spacing.sm }} />
            <Text style={styles.planName}>No Active Subscription</Text>
            <Text style={[styles.cardMeta, { textAlign: 'center', marginTop: 4 }]}>
              Subscribe to access portfolios and automatic rebalancing.
            </Text>
          </View>
        )}

        {/* Tiers: subscribe, re-subscribe or change plan (Apple handles the proration) */}
        {Platform.OS === 'ios' && !isLifetime && !entitlement?.exempt && (
          <View style={{ marginTop: spacing.md }}>
            <Text style={styles.sectionLabel}>
              {showSubscribeCards ? (isCancelled ? 'Re-subscribe' : 'Choose a Plan') : 'Change Plan'}
            </Text>
            <PlanPicker
              currentProductId={showSubscribeCards ? null : subscription?.product_id}
              storePrices={storePrices}
              disabled={loading}
              onSelect={(plan) => handlePurchase(plan.product_id)}
            />
            <Text style={styles.finePrint}>
              Upgrades start right away. A smaller plan starts at your next renewal; if you follow more portfolios
              than it covers, you choose which to keep. Nothing is sold for you.
            </Text>
            <PrimaryButton
              title="Restore Purchases"
              variant="ghost"
              onPress={handleRestore}
              style={{ marginTop: spacing.sm }}
            />
          </View>
        )}

        {/* Billing History */}
        <TouchableOpacity
          style={[styles.billingHistoryRow, { marginTop: spacing.md }]}
          onPress={() => router.push('/(app)/settings/billing-history')}
        >
          <Ionicons name="receipt-outline" size={20} color={colors.accent} style={{ marginRight: spacing.sm }} />
          <Text style={styles.billingHistoryText}>Billing History</Text>
          <Ionicons name="chevron-forward" size={16} color={colors.textMuted} style={{ marginLeft: 'auto' }} />
        </TouchableOpacity>
      </ScrollView>

      {toast && (
        <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />
      )}
    </SafeAreaView>
  );
}

const headerStyles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.lg,
  },
  title: { ...typography.headline, color: colors.textPrimary },
});

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  scroll: { padding: spacing.md, paddingBottom: spacing.xl },

  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    ...shadow.card,
  },
  cardTopRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between' },
  planName: { ...typography.headline, color: colors.textPrimary },
  cardMeta: { ...typography.caption, color: colors.textMuted, marginTop: 4 },
  usage: { ...typography.body, color: colors.textPrimary, marginTop: spacing.sm },
  finePrint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs, lineHeight: 18 },

  badge: {
    paddingVertical: 4,
    paddingHorizontal: spacing.sm,
    borderRadius: radius.sm,
    borderWidth: 1,
    marginLeft: spacing.sm,
  },
  badgeText: { ...typography.caption, fontWeight: '600' },

  warningBanner: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    backgroundColor: colors.warning + '15',
    borderRadius: radius.sm,
    padding: spacing.sm,
    marginTop: spacing.md,
    gap: spacing.xs,
  },
  warningText: { ...typography.caption, color: colors.warning, flex: 1 },

  cancelBtn: {
    marginTop: spacing.md,
    paddingVertical: spacing.sm,
    alignItems: 'center',
  },
  cancelBtnText: { ...typography.body, color: colors.danger, fontWeight: '600' },

  sectionLabel: {
    ...typography.caption,
    color: colors.textMuted,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    fontSize: 12,
    marginBottom: spacing.sm,
  },

  planCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
    ...shadow.card,
  },
  planCardHighlight: {
    borderColor: colors.accent,
  },
  planCardLeft: { flex: 1 },
  planCardLabel: { ...typography.headline, color: colors.textPrimary },
  planCardSub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  planCardRight: { alignItems: 'flex-end' },
  planCardPrice: { ...typography.headline, color: colors.textPrimary },
  planCardCta: { ...typography.caption, color: colors.accent, marginTop: 2, fontWeight: '600' },

  billingHistoryRow: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    ...shadow.card,
  },
  billingHistoryText: { ...typography.body, color: colors.textPrimary },

  // Apple Guidance Modal
  modalOverlay: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.6)',
    justifyContent: 'center',
    padding: spacing.lg,
  },
  modalCard: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    padding: spacing.lg,
    ...shadow.card,
  },
  modalTitle: { ...typography.headline, color: colors.textPrimary, textAlign: 'center', marginBottom: spacing.sm },
  modalBody: { ...typography.body, color: colors.textMuted, textAlign: 'center' },
});

