import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { App } from '@/App';
import { tokenStore } from '@/auth/tokenStore';
import { API, calls, people, server, siteAdmin, state, tokens, type FakeUser } from './server';

/** Start signed in and 2FA-verified, on a given page. */
async function openAs(me: FakeUser, path: string) {
  state.me = me;
  state.mfa = { required: true, enrolled: true, verified: true, recovery_codes_left: 10 };
  const t = tokens();
  tokenStore.set({ access: t.access_token, refresh: t.refresh_token });
  window.history.replaceState(null, '', path);
  render(<App />);
  return userEvent.setup();
}

async function confirmCode(user: ReturnType<typeof userEvent.setup>, code = '654321') {
  const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
  await user.type(within(dialog).getByLabelText('Authenticator code'), code);
  await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
}

describe('step-up', () => {
  it('asks for a fresh code and sends its token with the edit', async () => {
    const user = await openAs(people[1], '/users/3');
    const name = await screen.findByLabelText('Display name');
    await user.type(name, 'Bobby');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(calls('/admin/users/3').filter((c) => c.method === 'PATCH')).toHaveLength(0); // nothing sent before the code
    await confirmCode(user);
    await waitFor(() => expect(calls('/admin/users/3').filter((c) => c.method === 'PATCH')).toHaveLength(1));
    const patch = calls('/admin/users/3').find((c) => c.method === 'PATCH')!;
    expect(patch.headers['x-step-up-token']).toMatch(/^step-up-/);
    expect(patch.body).toEqual({ display_name: 'Bobby' });
    expect(calls('/auth/step-up')[0].body).toEqual({ code: '654321' });
  });

  it('shows a wrong code in the prompt and sends nothing', async () => {
    const user = await openAs(people[1], '/users/3');
    await user.type(await screen.findByLabelText('Display name'), 'X');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await confirmCode(user, '000000');
    expect(await screen.findByText('Invalid or expired code')).toBeInTheDocument();
    expect(calls('/admin/users/3').filter((c) => c.method === 'PATCH')).toHaveLength(0);
  });

  it('asks again once when the server answers STEP_UP_REQUIRED', async () => {
    let attempts = 0;
    server.use(
      http.patch(`${API}/admin/users/:id`, () => {
        attempts += 1;
        return attempts === 1
          ? HttpResponse.json({ error: 'Confirm again', code: 'STEP_UP_REQUIRED' }, { status: 403 })
          : HttpResponse.json({ id: 3 });
      }),
    );
    const user = await openAs(people[1], '/users/3');
    await user.type(await screen.findByLabelText('Display name'), 'B');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await confirmCode(user);
    expect(await screen.findByText(/expired or was already used/)).toBeInTheDocument();
    await confirmCode(user);
    await waitFor(() => expect(attempts).toBe(2));
    const tokensSent = calls('/admin/users/3')
      .filter((c) => c.method === 'PATCH')
      .map((c) => c.headers['x-step-up-token']);
    expect(new Set(tokensSent).size).toBe(2); // a new single-use token each time
  });

  it('cancelling the prompt sends nothing', async () => {
    const user = await openAs(people[1], '/users/3');
    await user.type(await screen.findByLabelText('Display name'), 'B');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(calls('/auth/step-up')).toHaveLength(0);
    expect(calls('/admin/users/3').filter((c) => c.method === 'PATCH')).toHaveLength(0);
  });
});

describe('role-gated pages', () => {
  it('hides site-admin actions from an admin', async () => {
    await openAs(people[1], '/users/3');
    await screen.findByRole('heading', { name: 'bob' });
    expect(screen.queryByRole('button', { name: 'Export data' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete account' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Live trading')).not.toBeInTheDocument();
    // Only a site admin changes roles: the picker isn't shown to an admin at all.
    expect(screen.queryByLabelText('Role')).not.toBeInTheDocument();
  });

  it('shows site-admin actions to a site admin', async () => {
    await openAs(siteAdmin, '/users/3');
    await screen.findByRole('heading', { name: 'bob' });
    expect(screen.getByRole('button', { name: 'Export data' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete account' })).toBeInTheDocument();
    expect(within(screen.getByLabelText('Role')).getByRole('option', { name: 'Site admin' })).toBeInTheDocument();
  });

  it('makes a site admin account read-only for an admin', async () => {
    await openAs(people[1], '/users/4');
    await screen.findByRole('heading', { name: 'olga' });
    expect(screen.getByText('Only a site admin can change a site admin account.')).toBeInTheDocument();
    expect(screen.getByLabelText('Username')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();
  });

  it('offers deleted accounts only to site admins', async () => {
    await openAs(people[1], '/users');
    await screen.findByText('olga');
    expect(screen.queryByRole('radio', { name: 'Deleted' })).not.toBeInTheDocument();
  });

  it('lists users with masked emails', async () => {
    await openAs(people[1], '/users');
    expect(await screen.findByText('b***@e***.com')).toBeInTheDocument();
    expect(screen.queryByText('bob@example.com')).not.toBeInTheDocument();
  });

  it("hides your own password, role and active status", async () => {
    await openAs(people[1], '/users/1');
    await screen.findByRole('heading', { name: 'alice' });
    expect(screen.queryByLabelText('Role')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Set a new password')).not.toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Active/ })).not.toBeInTheDocument();
  });
});
