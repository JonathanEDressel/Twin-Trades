import { Platform } from 'react-native';
import Constants from 'expo-constants';
import { fetchPlans, verifyApplePurchase } from '@/services/subscription';
import { Subscription } from '@/models/Subscription';

// expo-in-app-purchases requires a custom dev build — it crashes in Expo Go.
// Detect Expo Go by checking appOwnership and short-circuit all IAP calls.
const isExpoGo = Constants.appOwnership === 'expo';

function getIAP(): any | null {
  if (isExpoGo || Platform.OS !== 'ios') return null;
  try {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    return require('expo-in-app-purchases');
  } catch {
    return null;
  }
}

/** The App Store products for the tiers the server sells, in the server's order
 * (cheapest first). Store prices are localised by Apple. */
export async function fetchProducts(): Promise<any[]> {
  const IAP = getIAP();
  if (!IAP) return [];
  const ids = (await fetchPlans()).map((p) => p.product_id);
  await IAP.connectAsync();
  const { results } = await IAP.getProductsAsync(ids);
  const order = new Map(ids.map((id, i) => [id, i]));
  return (results ?? []).sort(
    (a: any, b: any) => (order.get(a.productId) ?? 99) - (order.get(b.productId) ?? 99),
  );
}

export async function purchaseProduct(productId: string): Promise<Subscription | null> {
  const IAP = getIAP();
  if (!IAP) return null;
  return new Promise((resolve, reject) => {
    IAP.setPurchaseListener(async ({ responseCode, results }: { responseCode: number; results?: any[] }) => {
      if (responseCode === IAP.IAPResponseCode.OK && results?.length) {
        const purchase = results[0];
        try {
          const subscription = await verifyApplePurchase({
            transaction_id: purchase.orderId ?? '',
            product_id: purchase.productId,
          });
          await IAP.finishTransactionAsync(purchase, true);
          resolve(subscription);
        } catch (err) {
          reject(err);
        }
      } else if (responseCode === IAP.IAPResponseCode.USER_CANCELED) {
        resolve(null);
      } else {
        reject(new Error(`Purchase failed with code ${responseCode}`));
      }
    });

    IAP.purchaseItemAsync(productId).catch(reject);
  });
}

/** Sends every purchase this Apple ID has made to the server (which checks each with
 * Apple), so a new phone or a reinstall picks the plan up again. Returns how many were sent. */
export async function restorePurchases(): Promise<number> {
  const IAP = getIAP();
  if (!IAP) return 0;
  const { results } = await IAP.getPurchaseHistoryAsync();
  let sent = 0;
  for (const purchase of results ?? []) {
    if (!purchase.orderId) continue;
    await verifyApplePurchase({ transaction_id: purchase.orderId, product_id: purchase.productId });
    sent += 1;
    if (!purchase.acknowledged) await IAP.finishTransactionAsync(purchase, true);
  }
  return sent;
}

export async function disconnectIAP(): Promise<void> {
  const IAP = getIAP();
  if (!IAP) return;
  await IAP.disconnectAsync();
}
