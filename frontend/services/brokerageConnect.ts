/**
 * Linking a brokerage account.
 *
 * The provider's page opens in an in-app auth session (ASWebAuthenticationSession
 * on iOS), which hands the redirect straight back to the call that opened it, so
 * the code never travels through the general deep-link router. On platforms where
 * the redirect does arrive as a deep link instead, `oauth/callback.tsx` passes it
 * to `completeRedirect`.
 *
 * Either way, a redirect is honoured only when it answers a connection this
 * device started in the last 10 minutes, with the same `state`. Which brokerage
 * it belongs to comes from what was started here, never from the URL. Each
 * pending connection is used once.
 */
import * as WebBrowser from 'expo-web-browser';
import {
  handleOAuthCallback,
  initiateOAuth,
  openSnapTradePortal,
  openEnableTradingPortal,
  syncSnapTradeAccounts,
} from '@/services/brokerage';

const REDIRECT_URL = 'twintrades://oauth/callback';
const PENDING_TTL_MS = 10 * 60 * 1000;

interface PendingConnection {
  slug: string;
  /** Null for SnapTrade's portal, which has no OAuth state of its own. */
  state: string | null;
  startedAt: number;
}

let pending: PendingConnection | null = null;

/** Hand out the pending connection once, if it is still fresh. */
function takePending(): PendingConnection | null {
  const p = pending;
  pending = null;
  if (!p || Date.now() - p.startedAt > PENDING_TTL_MS) return null;
  return p;
}

export type ConnectOutcome = 'connected' | 'cancelled';
export type RedirectOutcome = 'connected' | 'ignored';

export class ConnectError extends Error {}

function requireHttps(url: string): void {
  if (!url.startsWith('https://')) throw new ConnectError('The brokerage sign-in link was not secure.');
}

function paramsOf(url: string): Record<string, string> {
  const query = url.includes('?') ? url.slice(url.indexOf('?') + 1).split('#')[0] : '';
  const out: Record<string, string> = {};
  for (const pair of query.split('&')) {
    if (!pair) continue;
    const [k, v = ''] = pair.split('=');
    try {
      out[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, ' '));
    } catch {
      // Malformed escape: skip the pair.
    }
  }
  return out;
}

async function finish(p: PendingConnection, params: Record<string, string>): Promise<void> {
  if (p.slug === 'snaptrade') {
    await syncSnapTradeAccounts();
    return;
  }
  const { code, state } = params;
  if (!code || !state || state !== p.state) {
    throw new ConnectError("That sign-in didn't match the one started here. Please try again.");
  }
  await handleOAuthCallback({ code, state, brokerage_slug: p.slug });
}

/** Re-authorise a read-only SnapTrade account with trading access (for Robinhood, an
 * Agentic Trading login), then re-read the accounts to pick up the new capability. */
export async function enableTrading(connectionId: number): Promise<void> {
  const { portal_url } = await openEnableTradingPortal(connectionId);
  requireHttps(portal_url);
  pending = { slug: 'snaptrade', state: null, startedAt: Date.now() };
  await WebBrowser.openAuthSessionAsync(portal_url, REDIRECT_URL);
  const p = takePending();
  if (p) await finish(p, {});
}

/** Start linking `slug`, and finish it if the provider redirects back. */
export async function connectBrokerage(slug: string): Promise<ConnectOutcome> {
  if (slug === 'snaptrade') {
    const { portal_url } = await openSnapTradePortal();
    requireHttps(portal_url);
    pending = { slug, state: null, startedAt: Date.now() };
    await WebBrowser.openAuthSessionAsync(portal_url, REDIRECT_URL);
    // People often link an account and then close the portal without the final
    // redirect, so look for new accounts whenever the portal closes. Syncing only
    // reads this user's own SnapTrade accounts.
    const p = takePending();
    if (p) await finish(p, {});
    return 'connected';
  }

  const { auth_url, state } = await initiateOAuth(slug);

  // The simulated broker (development) answers with the redirect itself.
  if (auth_url.startsWith(REDIRECT_URL)) {
    await finish({ slug, state, startedAt: Date.now() }, paramsOf(auth_url));
    return 'connected';
  }

  requireHttps(auth_url);
  pending = { slug, state, startedAt: Date.now() };
  const result = await WebBrowser.openAuthSessionAsync(auth_url, REDIRECT_URL);
  if (result.type === 'success') {
    const p = takePending();
    if (!p) return 'connected'; // already finished by the deep-link route
    await finish(p, paramsOf(result.url));
    return 'connected';
  }
  // On Android the redirect can arrive through the router instead; leave the
  // pending connection for oauth/callback.tsx and let it expire otherwise.
  return 'cancelled';
}

/** For a redirect that arrived as a deep link (oauth/callback.tsx). */
export async function completeRedirect(params: Record<string, string | undefined>): Promise<RedirectOutcome> {
  const p = takePending();
  if (!p) return 'ignored';
  const clean: Record<string, string> = {};
  for (const [k, v] of Object.entries(params)) if (typeof v === 'string') clean[k] = v;
  await finish(p, clean);
  return 'connected';
}
