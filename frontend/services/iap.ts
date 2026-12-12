import { Platform } from 'react-native';
import Constants from 'expo-constants';
import type { ExpoPurchaseError, Purchase } from 'expo-iap';
import {
  fetchPlans,
  fetchStoreAccountToken,
  verifyApplePurchase,
  verifyGooglePurchase,
} from '@/services/subscription';
import { queryClient } from '@/services/queryClient';
import { ApiError } from '@/services/api/errors';
import { Subscription } from '@/models/Subscription';

// In-app purchases through expo-iap: StoreKit 2 on iOS, Play Billing 9 on Android.
// Every purchase is checked by the server with Apple or Google before it counts, and
// finished (acknowledged) only after the server has it. Needs a development build:
// Expo Go and the web build have no store, so everything here is a no-op there.

type IAPModule = typeof import('expo-iap');

const isExpoGo = Constants.appOwnership === 'expo';

function getIAP(): IAPModule | null {
  if (isExpoGo || (Platform.OS !== 'ios' && Platform.OS !== 'android')) return null;
  try {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    return require('expo-iap');
  } catch {
    return null;
  }
}

/** Where purchases are made on this device, or null when there is no store here. */
export function storeHere(): 'apple' | 'google' | null {
  if (!getIAP()) return null;
  return Platform.OS === 'ios' ? 'apple' : 'google';
}

/** A product as the screens show it: the store's localised name and price. */
export interface StoreProduct {
  productId: string;
  title: string;
  /** Localised display price, e.g. "$8.99". */
  price: string;
  type: 'subs' | 'in-app';
  /** Android subscriptions: the base plan's offer token, needed to buy it. */
  offerToken?: string | null;
}

/** The payment was accepted but hasn't completed (e.g. cash or a bank transfer). */
export class PaymentPendingError extends Error {
  constructor() {
    super("Your payment is pending. You'll get access as soon as it goes through.");
    this.name = 'PaymentPendingError';
  }
}

/** What to tell the user when a purchase didn't complete. */
export function purchaseErrorMessage(e: unknown): string {
  if (e instanceof PaymentPendingError) return e.message;
  if (e instanceof ApiError && e.serverCode === 'PAYMENT_PENDING') return new PaymentPendingError().message;
  return 'Purchase failed. Please try again.';
}

let connection: Promise<void> | null = null;

async function connect(IAP: IAPModule): Promise<void> {
  if (!connection) {
    connection = IAP.initConnection().then(
      () => undefined,
      (e: unknown) => {
        connection = null;
        throw e;
      },
    );
  }
  await connection;
}

// ── Products ─────────────────────────────────────────────────────────────────

const productCache = new Map<string, StoreProduct>();

function androidOfferToken(product: any): string | null {
  const offers: any[] = product.subscriptionOffers ?? [];
  // The base plan itself (no promotional offer) first, then anything with a token.
  const base = offers.find((o) => o.offerTokenAndroid && o.basePlanIdAndroid && o.id === o.basePlanIdAndroid);
  const any = base ?? offers.find((o) => o.offerTokenAndroid);
  if (any) return any.offerTokenAndroid;
  const legacy: any[] = product.subscriptionOfferDetailsAndroid ?? [];
  return legacy.find((o) => !o.offerId)?.offerToken ?? legacy[0]?.offerToken ?? null;
}

function toStoreProduct(product: any): StoreProduct {
  return {
    productId: product.id,
    title: product.displayName || product.title,
    price: product.displayPrice,
    type: product.type === 'subs' ? 'subs' : 'in-app',
    offerToken: Platform.OS === 'android' && product.type === 'subs' ? androidOfferToken(product) : null,
  };
}

/** The store products for the plans the server sells, in the server's order
 * (monthly, annual, lifetime). Prices are the store's, localised. */
export async function fetchProducts(): Promise<StoreProduct[]> {
  const IAP = getIAP();
  if (!IAP) return [];
  const plans = await fetchPlans();
  await connect(IAP);
  const subIds = plans.filter((p) => p.plan !== 'lifetime').map((p) => p.product_id);
  const oneTimeIds = plans.filter((p) => p.plan === 'lifetime').map((p) => p.product_id);
  const [subs, oneTime] = await Promise.all([
    subIds.length ? IAP.fetchProducts({ skus: subIds, type: 'subs' }) : Promise.resolve([]),
    oneTimeIds.length ? IAP.fetchProducts({ skus: oneTimeIds, type: 'in-app' }) : Promise.resolve([]),
  ]);
  const order = new Map(plans.map((p, i) => [p.product_id, i]));
  const products = [...((subs ?? []) as any[]), ...((oneTime ?? []) as any[])]
    .map(toStoreProduct)
    .sort((a, b) => (order.get(a.productId) ?? 99) - (order.get(b.productId) ?? 99));
  for (const product of products) productCache.set(product.productId, product);
  return products;
}

// ── Purchases ────────────────────────────────────────────────────────────────

type Waiter = { resolve: (s: Subscription | null) => void; reject: (e: unknown) => void };
const waiters = new Map<string, Waiter>();
const sending = new Set<string>();
let listeners: { remove: () => void }[] = [];

/** Send one purchase to the server (which checks it with Apple or Google), then
 * finish it. A lifetime purchase is finished as non-consumable: never consumed. */
async function sendToServer(IAP: IAPModule, purchase: Purchase): Promise<Subscription> {
  let subscription: Subscription;
  if (Platform.OS === 'android') {
    if (!purchase.purchaseToken) throw new Error('The purchase could not be read. Please try again.');
    subscription = await verifyGooglePurchase({
      purchase_token: purchase.purchaseToken,
      product_id: purchase.productId,
    });
  } else {
    const transactionId = (purchase as { transactionId?: string | null }).transactionId ?? purchase.id;
    subscription = await verifyApplePurchase({ transaction_id: transactionId, product_id: purchase.productId });
  }
  try {
    await IAP.finishTransaction({ purchase, isConsumable: false });
  } catch {
    // Already acknowledged by the server (Android), or replayed at next launch (iOS).
  }
  return subscription;
}

async function onPurchase(IAP: IAPModule, purchase: Purchase): Promise<void> {
  const waiter = waiters.get(purchase.productId);
  if (purchase.purchaseState === 'pending') {
    if (waiter) {
      waiters.delete(purchase.productId);
      waiter.reject(new PaymentPendingError());
    }
    return;
  }
  const key = purchase.purchaseToken ?? purchase.id;
  if (sending.has(key)) return;
  sending.add(key);
  try {
    const subscription = await sendToServer(IAP, purchase);
    waiter?.resolve(subscription);
    queryClient.invalidateQueries({ queryKey: ['subscription-status'] });
    queryClient.invalidateQueries({ queryKey: ['entitlement'] });
  } catch (e) {
    waiter?.reject(e);
  } finally {
    sending.delete(key);
    if (waiter) waiters.delete(purchase.productId);
  }
}

function onPurchaseError(error: ExpoPurchaseError): void {
  const targets = error.productId && waiters.has(error.productId)
    ? [error.productId]
    : [...waiters.keys()];
  for (const id of targets) {
    const waiter = waiters.get(id);
    waiters.delete(id);
    if (error.code === 'user-cancelled') waiter?.resolve(null);
    else waiter?.reject(new Error(error.message || 'The purchase did not go through.'));
  }
}

/** Connect to the store and handle every purchase it reports: ones bought now, ones
 * the app was closed before recording, and pending payments that have completed.
 * Call when signed in (every launch and every sign-in). Play Billing requires this:
 * a purchase nobody acknowledges within 3 days is refunded. */
export async function startStore(): Promise<void> {
  const IAP = getIAP();
  if (!IAP) return;
  await connect(IAP);
  if (!listeners.length) {
    listeners = [
      IAP.purchaseUpdatedListener((purchase) => {
        void onPurchase(IAP, purchase);
      }),
      IAP.purchaseErrorListener(onPurchaseError),
    ];
  }
  if (Platform.OS === 'android') {
    // iOS replays unfinished transactions to the listener by itself; Android doesn't.
    const purchases = (await IAP.getAvailablePurchases()) as Purchase[];
    for (const purchase of purchases) {
      const acknowledged = (purchase as { isAcknowledgedAndroid?: boolean | null }).isAcknowledgedAndroid;
      if (purchase.purchaseState === 'purchased' && !acknowledged) await onPurchase(IAP, purchase);
    }
  }
}

/** On Google Play, monthly and annual are separate subscriptions: switching must
 * replace the current one (with its purchase token), or both would bill. Upgrades
 * apply at once with the unused time credited; downgrades wait for the next renewal,
 * as on the App Store (which handles this itself within the subscription group). */
async function googleReplacement(
  IAP: IAPModule,
  productId: string,
  current: Subscription | null | undefined,
): Promise<{ purchaseToken: string; params: { oldProductId: string; replacementMode: 'with-time-proration' | 'deferred' } } | null> {
  if (Platform.OS !== 'android' || !current || current.store !== 'google') return null;
  const renewing = current.status === 'active' || current.status === 'grace_period';
  const runningOut =
    current.status === 'cancelled' && !!current.expires_at && new Date(current.expires_at).getTime() > Date.now();
  const oldProductId = current.product_id;
  if (!(renewing || runningOut) || !oldProductId || oldProductId === productId || current.plan === 'lifetime') {
    return null;
  }
  const purchases = (await IAP.getAvailablePurchases()) as Purchase[];
  const old = purchases.find((p) => p.productId === oldProductId && p.purchaseToken);
  if (!old?.purchaseToken) {
    // A renewing plan we can't replace from here would keep billing next to the new one.
    if (renewing) throw new Error('Change your plan on the phone and Google account you subscribed with.');
    return null;
  }
  const plans = await fetchPlans();
  const price = (id: string) => Number(plans.find((p) => p.product_id === id)?.price ?? 0);
  const upgrade = price(productId) > price(oldProductId);
  return {
    purchaseToken: old.purchaseToken,
    params: { oldProductId, replacementMode: upgrade ? 'with-time-proration' : 'deferred' },
  };
}

/** Buy a plan, or switch to it from ``current``. Resolves with the recorded
 * subscription, or null when the user cancelled; rejects with PaymentPendingError
 * when the payment hasn't completed. */
export async function purchaseProduct(
  productId: string,
  current?: Subscription | null,
): Promise<Subscription | null> {
  const IAP = getIAP();
  if (!IAP) return null;
  await startStore();
  const product = productCache.get(productId) ?? (await fetchProducts()).find((p) => p.productId === productId);
  if (!product) throw new Error('This plan is not available right now.');
  const account = await fetchStoreAccountToken();
  const replacing = product.type === 'subs' ? await googleReplacement(IAP, productId, current) : null;

  return new Promise<Subscription | null>((resolve, reject) => {
    waiters.set(productId, { resolve, reject });
    const fail = (e: unknown) => {
      if (waiters.get(productId)?.reject === reject) waiters.delete(productId);
      reject(e);
    };
    const request = product.type === 'subs'
      ? IAP.requestPurchase({
          type: 'subs',
          request: {
            apple: { sku: productId, appAccountToken: account.apple_app_account_token },
            google: {
              skus: [productId],
              obfuscatedAccountId: account.google_account_id,
              subscriptionOffers: product.offerToken ? [{ sku: productId, offerToken: product.offerToken }] : null,
              purchaseToken: replacing?.purchaseToken ?? null,
              subscriptionProductReplacementParams: replacing?.params ?? null,
            },
          },
        })
      : IAP.requestPurchase({
          type: 'in-app',
          request: {
            apple: { sku: productId, appAccountToken: account.apple_app_account_token },
            google: { skus: [productId], obfuscatedAccountId: account.google_account_id },
          },
        });
    Promise.resolve(request).catch(fail);
  });
}

/** Send every purchase this store account holds to the server, so a new phone or a
 * reinstall picks the plan up again. Returns how many were recorded. */
export async function restorePurchases(): Promise<number> {
  const IAP = getIAP();
  if (!IAP) return 0;
  await startStore();
  try {
    await IAP.restorePurchases();
  } catch {
    // Still read what the store already has.
  }
  const purchases = (await IAP.getAvailablePurchases()) as Purchase[];
  let sent = 0;
  let lastError: unknown = null;
  for (const purchase of purchases) {
    if (purchase.purchaseState === 'pending') continue;
    try {
      await sendToServer(IAP, purchase);
      sent += 1;
    } catch (e) {
      lastError = e;
    }
  }
  if (sent) {
    queryClient.invalidateQueries({ queryKey: ['subscription-status'] });
    queryClient.invalidateQueries({ queryKey: ['entitlement'] });
  }
  if (!sent && lastError) throw lastError;
  return sent;
}

/** On sign-out: stop listening and close the store connection. */
export async function disconnectIAP(): Promise<void> {
  const IAP = getIAP();
  for (const listener of listeners) listener.remove();
  listeners = [];
  waiters.clear();
  productCache.clear();
  if (!IAP || !connection) return;
  connection = null;
  try {
    await IAP.endConnection();
  } catch {
    // Nothing to close.
  }
}

/** Where to manage (cancel, change, update payment for) a subscription bought in a store. */
export function manageSubscriptionUrl(store: 'apple' | 'google', productId?: string | null): string {
  if (store === 'google') {
    const sku = productId ? `sku=${encodeURIComponent(productId)}&` : '';
    return `https://play.google.com/store/account/subscriptions?${sku}package=com.twintrades.app`;
  }
  return Platform.OS === 'ios'
    ? 'itms-apps://apps.apple.com/account/subscriptions'
    : 'https://apps.apple.com/account/subscriptions';
}
