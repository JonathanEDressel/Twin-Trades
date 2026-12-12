import React, { useState } from 'react';
import { Linking, Modal, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchSubscriptionStatus, cancelSubscription, fetchEntitlement } from '@/services/subscription';
import {
  fetchProducts,
  manageSubscriptionUrl,
  purchaseErrorMessage,
  purchaseProduct,
  restorePurchases,
  storeHere,
} from '@/services/iap';
import { Store, storeDevice, storeName } from '@/helpers/platformCopy';
import { PlanPicker } from '@/components/subscription/PlanPicker';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge, Callout, Card } from '@/components/ui/Card';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { SubscriptionStatus } from '@/models/Subscription';
import { confirmAction } from '@/helpers/confirm';

function formatDate(iso: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

function StatusBadge({ status }: { status: SubscriptionStatus }) {
  const tone = status === 'active' ? 'success' : status === 'grace_period' ? 'warning' : 'danger';
  const label = status === 'grace_period' ? 'Grace period' : status.charAt(0).toUpperCase() + status.slice(1);
  return <Badge label={label} tone={tone} />;
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

// The store's own subscription settings (cancel, switch, update payment).
function openManageSubscriptions(store: Store, productId?: string | null) {
  Linking.openURL(manageSubscriptionUrl(store, productId)).catch(() => undefined);
}

export default function SubscriptionScreen() {
  const qc = useQueryClient();
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [cancelledModal, setCancelledModal] = useState(false);
  const here = storeHere();

  const { data: subscription } = useQuery({
    queryKey: ['subscription-status'],
    queryFn: fetchSubscriptionStatus,
  });
  const { data: entitlement } = useQuery({ queryKey: ['entitlement'], queryFn: fetchEntitlement });
  const { data: storeProducts = [] } = useQuery({
    queryKey: ['iap-products'],
    queryFn: fetchProducts,
    enabled: here !== null,
  });
  const storePrices: Record<string, string> = Object.fromEntries(
    storeProducts.filter((p: any) => p.price).map((p: any) => [p.productId, p.price]),
  );

  async function handlePurchase(productId: string) {
    if (!here) {
      setToast({ message: 'Subscribe in the Twin Trades app on your phone.', variant: 'error' });
      return;
    }
    setLoading(true);
    try {
      const result = await purchaseProduct(productId, subscription);
      if (result) {
        setToast({ message: 'Subscription updated.', variant: 'success' });
        qc.invalidateQueries({ queryKey: ['subscription-status'] });
        qc.invalidateQueries({ queryKey: ['entitlement'] });
      }
    } catch (e) {
      setToast({ message: purchaseErrorMessage(e), variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleRestore() {
    setLoading(true);
    try {
      const found = await restorePurchases();
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
      qc.invalidateQueries({ queryKey: ['entitlement'] });
      setToast(
        found > 0
          ? { message: 'Purchases restored.', variant: 'success' }
          : {
              message: `No purchases were found for this ${here === 'google' ? 'Google account' : 'Apple ID'}.`,
              variant: 'error',
            },
      );
    } catch {
      setToast({ message: 'Could not restore purchases.', variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  function handleCancelPress() {
    const accessUntil = subscription?.expires_at ? formatDate(subscription.expires_at) : null;
    confirmAction({
      title: 'Cancel subscription',
      message: accessUntil
        ? `You'll keep full access until ${accessUntil}. Cancel anyway?`
        : 'Are you sure you want to cancel your subscription?',
      confirmText: 'Cancel subscription',
      cancelText: 'Keep subscription',
      destructive: true,
    }).then((ok) => {
      if (ok) confirmCancel();
    });
  }

  async function confirmCancel() {
    setLoading(true);
    try {
      await cancelSubscription();
      qc.invalidateQueries({ queryKey: ['subscription-status'] });
      qc.invalidateQueries({ queryKey: ['entitlement'] });
      setCancelledModal(true);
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
  // Where the current subscription was bought (null: exempt, or none yet).
  const boughtIn: Store | null = subscription?.store ?? null;
  // A plan is changed in the store it was bought in; buying in the other store too would bill twice.
  const otherStore = boughtIn !== null && here !== null && boughtIn !== here && !showSubscribeCards;
  const canBuy = here !== null && !isLifetime && !entitlement?.exempt && !otherStore;

  return (
    <>
      <Screen title="Subscription">
        {/* Current plan */}
        {subscription && (
          <Reveal delay={40}>
            <Card>
              <View style={styles.topRow}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.overline}>{capitalise(subscription.plan)} plan</Text>
                  <Text style={styles.planName}>{entitlement?.tier_name ?? 'Twin Trades'}</Text>
                </View>
                <StatusBadge status={subscription.status} />
              </View>

              {isLifetime ? (
                <Text style={styles.meta}>Never expires</Text>
              ) : isCancelled ? (
                <Text style={[styles.meta, { color: colors.danger }]}>Access until {formatDate(subscription.expires_at)}</Text>
              ) : subscription.expires_at ? (
                <Text style={styles.meta}>
                  {subscription.status === 'grace_period' ? 'Billing issue — renews ' : 'Renews '}
                  {formatDate(subscription.expires_at)}
                </Text>
              ) : null}

              {entitlement && entitlement.active && (
                <UsageBar used={entitlement.used} slots={entitlement.slots} />
              )}

              {entitlement?.renews_to_tier && (
                <Text style={styles.meta}>
                  Changes to {capitalise(entitlement.renews_to_tier)} at the next renewal.
                </Text>
              )}

              {isActive && !isLifetime && (
                <PrimaryButton
                  title="Cancel subscription"
                  variant="danger"
                  onPress={handleCancelPress}
                  style={{ marginTop: spacing.md, alignSelf: 'flex-start', minHeight: 40 }}
                />
              )}
            </Card>
          </Reveal>
        )}

        {entitlement && entitlement.over_limit > 0 && (
          <Reveal delay={80} style={{ marginTop: spacing.md }}>
            <Callout
              tone="warning"
              icon="alert-circle-outline"
              title="Choose which portfolios to keep"
              action={
                <PrimaryButton
                  title="Choose portfolios"
                  variant="secondary"
                  onPress={() => router.push('/(app)/settings/choose-portfolios')}
                  style={{ marginTop: spacing.sm, alignSelf: 'flex-start', minHeight: 40 }}
                />
              }
            >
              Your plan covers fewer portfolios than you follow.
            </Callout>
          </Reveal>
        )}

        {subscription?.status === 'grace_period' && (
          <Reveal delay={100} style={{ marginTop: spacing.md }}>
            <Callout
              tone="warning"
              icon="warning-outline"
              title="Payment issue"
              action={
                <PrimaryButton
                  title="Update payment method"
                  variant="secondary"
                  onPress={() => openManageSubscriptions(boughtIn ?? here ?? 'apple', subscription?.product_id)}
                  style={{ marginTop: spacing.sm, alignSelf: 'flex-start', minHeight: 40 }}
                />
              }
            >
              There was an issue with your payment. Update your billing info to keep access.
            </Callout>
          </Reveal>
        )}

        {!subscription && (
          <Reveal delay={40}>
            <Card style={styles.emptyCard}>
              <View style={styles.emptyIcon}>
                <Ionicons name="sparkles-outline" size={24} color={colors.textSecondary} />
              </View>
              <Text style={styles.planNameCentered}>No active subscription</Text>
              <Text style={[styles.meta, { textAlign: 'center' }]}>
                Subscribe to follow portfolios and get rebalance alerts.
              </Text>
            </Card>
          </Reveal>
        )}

        {otherStore && boughtIn && (
          <Reveal delay={120} style={{ marginTop: spacing.md }}>
            <Callout tone="accent" icon="information-circle-outline" title={`Bought in ${storeName(boughtIn)}`}>
              To change or cancel this plan, use Twin Trades on {storeDevice(boughtIn)}.
            </Callout>
          </Reveal>
        )}

        {/* Monthly, yearly or lifetime: subscribe, re-subscribe or switch (the store handles the proration) */}
        {canBuy && here && (
          <Reveal delay={140}>
            <SectionLabel>{showSubscribeCards ? (isCancelled ? 'Re-subscribe' : 'Choose a plan') : 'Change plan'}</SectionLabel>
            <PlanPicker
              currentProductId={showSubscribeCards ? null : subscription?.product_id}
              storePrices={storePrices}
              disabled={loading}
              onSelect={(plan) => handlePurchase(plan.product_id)}
            />
            <Text style={styles.finePrint}>
              Every option includes unlimited portfolios. Switching between monthly and yearly is handled by{' '}
              {storeName(here)}: moving up starts at once with your unused time credited, moving down starts at your
              next renewal.{' '}
              {here === 'google'
                ? 'Buying lifetime ends a Google Play subscription for you, so it is not charged again.'
                : "Lifetime is a one-time purchase: it doesn't cancel a subscription, so cancel that in your Apple ID settings."}
            </Text>
          </Reveal>
        )}

        <Reveal delay={180}>
          <SectionLabel>More</SectionLabel>
          <ListGroup>
            <ListRow
              icon="receipt-outline"
              title="Billing history"
              onPress={() => router.push('/(app)/settings/billing-history')}
            />
            {here !== null && !isLifetime && !entitlement?.exempt ? (
              <ListRow icon="refresh-outline" title="Restore purchases" onPress={handleRestore} />
            ) : null}
          </ListGroup>
        </Reveal>
      </Screen>

      {/* After cancelling: Google Play is cancelled by the server; Apple must be stopped in Apple's settings. */}
      <Modal visible={cancelledModal} transparent animationType="fade">
        <View style={styles.modalOverlay}>
          <View style={styles.modalCard}>
            <Ionicons name="checkmark-circle" size={40} color={colors.success} style={{ alignSelf: 'center', marginBottom: spacing.sm }} />
            <Text style={styles.modalTitle}>Subscription cancelled</Text>
            <Text style={styles.modalBody}>
              Your access continues until{' '}
              <Text style={{ fontWeight: '700', color: colors.textPrimary }}>
                {formatDate(subscription?.expires_at ?? null)}
              </Text>
              .
            </Text>
            {boughtIn === 'google' ? (
              <Text style={[styles.modalBody, { marginTop: spacing.sm }]}>
                Google Play won't charge you again.
              </Text>
            ) : (
              <>
                <Text style={[styles.modalBody, { marginTop: spacing.sm }]}>
                  To stop future billing, you must also cancel in your Apple subscription settings.
                </Text>
                <PrimaryButton
                  title="Open Apple subscriptions"
                  onPress={() => openManageSubscriptions('apple')}
                  style={{ marginTop: spacing.lg }}
                />
              </>
            )}
            <PrimaryButton
              title="Done"
              variant="ghost"
              onPress={() => setCancelledModal(false)}
              style={{ marginTop: spacing.sm }}
            />
          </View>
        </View>
      </Modal>

      {loading && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

/** Portfolios used against the plan's slots, as a thin bar. */
function UsageBar({ used, slots }: { used: number; slots: number | null }) {
  const unlimited = slots == null;
  const share = unlimited ? 0 : Math.min(1, used / Math.max(slots, 1));
  const over = !unlimited && used > slots;
  return (
    <View style={{ marginTop: spacing.md }}>
      <View style={styles.usageRow}>
        <Text style={styles.usageLabel}>Portfolios</Text>
        <Text style={styles.usageValue}>
          {unlimited ? `${used} · no limit` : `${used} of ${slots}`}
        </Text>
      </View>
      {!unlimited && (
        <View style={styles.track}>
          <View style={[styles.fill, { width: `${share * 100}%`, backgroundColor: over ? colors.warning : colors.accent }]} />
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  topRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm },
  overline: { ...typography.overline, color: colors.textMuted },
  planName: { ...typography.title, color: colors.textPrimary, marginTop: 4 },
  planNameCentered: { ...typography.headline, color: colors.textPrimary, textAlign: 'center' },
  meta: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm },
  usageRow: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: 6 },
  usageLabel: { ...typography.caption, color: colors.textMuted },
  usageValue: { ...typography.caption, ...typography.number, color: colors.textPrimary, fontWeight: '600' },
  track: { height: 6, borderRadius: 3, backgroundColor: colors.surfaceRaised, overflow: 'hidden' },
  fill: { height: 6, borderRadius: 3 },
  finePrint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.md, lineHeight: 18 },
  emptyCard: { alignItems: 'center', paddingVertical: spacing.lg },
  emptyIcon: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.sm + 4,
  },
  modalOverlay: { flex: 1, backgroundColor: colors.overlay, justifyContent: 'center', padding: spacing.lg },
  modalCard: {
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: spacing.lg,
  },
  modalTitle: { ...typography.headline, color: colors.textPrimary, textAlign: 'center', marginBottom: spacing.sm },
  modalBody: { ...typography.callout, color: colors.textMuted, textAlign: 'center', lineHeight: 21 },
});
