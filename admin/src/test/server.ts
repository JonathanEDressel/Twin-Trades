/** A fake API for the dashboard tests (MSW). Each test adjusts `state` or adds handlers. */
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';

export const API = 'http://localhost:8000';

/** An unsigned JWT-shaped token: the dashboard only reads claims, the server verifies. */
export function fakeJwt(claims: Record<string, unknown>): string {
  const b64 = (o: unknown) => btoa(JSON.stringify(o)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
  return `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64({ typ: 'access', ...claims })}.sig`;
}

export interface FakeUser {
  id: number;
  username: string;
  email: string;
  role: 'user' | 'admin' | 'ultimate_admin';
}

export const admin: FakeUser = { id: 1, username: 'alice', email: 'alice@example.com', role: 'admin' };
export const siteAdmin: FakeUser = { id: 2, username: 'sam', email: 'sam@example.com', role: 'ultimate_admin' };

export const state = {
  me: admin as FakeUser,
  scope: undefined as string | undefined,
  mfa: { required: true, enrolled: true, verified: false, recovery_codes_left: 10 },
  calls: [] as { method: string; path: string; headers: Record<string, string>; body: unknown }[],
  tokenCounter: 0,
};

export function resetState() {
  state.me = admin;
  state.scope = undefined;
  state.mfa = { required: true, enrolled: true, verified: false, recovery_codes_left: 10 };
  state.calls = [];
  state.tokenCounter = 0;
}

export function tokens(scope = state.scope) {
  state.tokenCounter += 1;
  return {
    access_token: fakeJwt({ sub: String(state.me.id), role: state.me.role, scope, n: state.tokenCounter }),
    refresh_token: `refresh-${state.tokenCounter}`,
    token_type: 'bearer',
  };
}

export const calls = (path: string) => state.calls.filter((c) => c.path === path);

const userDetail = (u: FakeUser) => ({
  ...u,
  display_name: null,
  avatar_url: null,
  is_active: true,
  subscription_exempt: false,
  sim_trading_enabled: false,
  live_trading_enabled: true,
  mfa_enabled: u.role !== 'user',
  created_at: '2026-01-02T03:04:05',
  deleted_at: null,
  subscription_status: 'active',
  subscription_plan: 'monthly',
  subscription_store: 'google',
  portfolio_count: 0,
  invested_amount: '0.00',
  phone_number: '+15551234567',
  must_change_password: false,
  portfolios: [],
});

export const people: Record<number, FakeUser> = {
  1: admin,
  2: siteAdmin,
  3: { id: 3, username: 'bob', email: 'bob@example.com', role: 'user' },
  4: { id: 4, username: 'olga', email: 'olga@example.com', role: 'ultimate_admin' },
};

export const server = setupServer(
  http.post(`${API}/auth/login`, async ({ request }) => {
    const body = (await request.json()) as { password: string };
    if (body.password !== 'Right-pass1!') return HttpResponse.json({ error: 'Invalid email or password' }, { status: 401 });
    return HttpResponse.json(tokens());
  }),
  http.post(`${API}/auth/refresh`, () => HttpResponse.json(tokens())),
  http.post(`${API}/auth/logout`, () => HttpResponse.json({ message: 'Logged out successfully' })),
  http.post(`${API}/auth/change-password`, () => {
    state.scope = undefined;
    return HttpResponse.json(tokens(undefined));
  }),
  http.get(`${API}/users/me`, () => HttpResponse.json({ ...userDetail(state.me), rebalance_confirmation: 'push' })),
  http.get(`${API}/auth/mfa/status`, () => HttpResponse.json(state.mfa)),
  http.post(`${API}/auth/mfa/totp/setup`, () =>
    HttpResponse.json({ secret: 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/Twin%20Trades:alice?secret=JBSWY3DPEHPK3PXP&issuer=Twin%20Trades' }),
  ),
  http.post(`${API}/auth/mfa/totp/confirm`, () => {
    state.mfa = { ...state.mfa, enrolled: true, verified: true };
    return HttpResponse.json({ ...tokens(), recovery_codes: ['AAAA-BBBB-CCCC-DDDD', 'EEEE-FFFF-GGGG-HHHH'] });
  }),
  http.post(`${API}/auth/mfa/verify`, async ({ request }) => {
    const body = (await request.json()) as { code?: string };
    if (body.code && body.code !== '123456') return HttpResponse.json({ error: 'Invalid or expired code' }, { status: 400 });
    state.mfa = { ...state.mfa, verified: true };
    return HttpResponse.json(tokens());
  }),
  http.post(`${API}/auth/step-up`, async ({ request }) => {
    const body = (await request.json()) as { code: string };
    if (body.code !== '654321') return HttpResponse.json({ error: 'Invalid or expired code' }, { status: 400 });
    state.tokenCounter += 1;
    return HttpResponse.json({ step_up_token: `step-up-${state.tokenCounter}`, expires_in: 300 });
  }),
  http.get(`${API}/admin/revenue`, () =>
    HttpResponse.json({ total_revenue: '1000.00', monthly_revenue: '89.90', active_subscriptions: 10, plan_breakdown: { monthly: 10 } }),
  ),
  http.get(`${API}/admin/system`, () =>
    HttpResponse.json({
      env: 'test',
      server_time: '2026-12-12T10:00:00',
      database_ok: true,
      price_provider: 'none',
      switches: [],
      jobs: [],
      counts: {
        users: 3,
        active_users: 3,
        active_subscriptions: 1,
        portfolios: 0,
        public_portfolios: 0,
        open_drafts: 0,
        pending_rebalances: 0,
        trades_last_24h: 0,
        failed_trades_last_24h: 0,
        active_connections: 0,
      },
      performance_portfolios: 0,
      performance_last_computed_at: null,
      price_symbols: 0,
      prices_last_fetched_at: null,
    }),
  ),
  http.get(`${API}/admin/subscriptions`, () =>
    HttpResponse.json({
      by_status: { active: 1 },
      by_plan: { monthly: 1 },
      by_store: { google: 1 },
      exempt_users: 0,
      renewing_soon: 0,
      subscriptions: [],
      total: 0,
      page: 1,
      page_size: 25,
      notices: [],
    }),
  ),
  http.get(`${API}/admin/users`, () =>
    HttpResponse.json({
      users: Object.values(people).map((u) => ({ ...userDetail(u), email: `${u.email[0]}***@e***.com` })),
      total: 4,
      page: 1,
      page_size: 25,
    }),
  ),
  http.get(`${API}/admin/users/:id`, ({ params }) => {
    const u = people[Number(params.id)];
    return u ? HttpResponse.json(userDetail(u)) : HttpResponse.json({ error: 'User not found' }, { status: 404 });
  }),
  http.get(`${API}/admin/users/:id/billing-history`, () => HttpResponse.json({ events: [], total: 0, page: 1, page_size: 20 })),
  http.patch(`${API}/admin/users/:id`, ({ params }) => HttpResponse.json(userDetail(people[Number(params.id)]))),
);

/** Record every request (method, path, headers, JSON body). */
server.events.on('request:start', async ({ request }) => {
  const url = new URL(request.url);
  const body: unknown = await request
    .clone()
    .json()
    .catch(() => null);
  state.calls.push({ method: request.method, path: url.pathname, headers: Object.fromEntries(request.headers.entries()), body });
});
