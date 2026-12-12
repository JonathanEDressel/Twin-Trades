import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { App } from '@/App';
import { tokenStore } from '@/auth/tokenStore';
import { API, calls, server, state } from './server';

async function signIn(password = 'Right-pass1!') {
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText('Email'), 'alice@example.com');
  await user.type(screen.getByLabelText('Password'), password);
  await user.click(screen.getByRole('button', { name: 'Sign in' }));
  return user;
}

describe('sign-in', () => {
  it('asks for the authenticator code, then opens the dashboard', async () => {
    const user = await signIn();
    await user.type(await screen.findByLabelText('Authenticator code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument();
    expect(calls('/auth/mfa/verify')[0].body).toEqual({ code: '123456' });
  });

  it('keeps tokens in memory only: no Web Storage, no cookies', async () => {
    const user = await signIn();
    await user.type(await screen.findByLabelText('Authenticator code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    await screen.findByRole('heading', { name: 'Dashboard' });
    expect(tokenStore.get()).not.toBeNull();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(document.cookie).toBe('');
  });

  it('shows a wrong password as a plain error', async () => {
    await signIn('wrong');
    expect(await screen.findByText('Invalid email or password')).toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });

  it('accepts a recovery code instead', async () => {
    const user = await signIn();
    await user.click(await screen.findByRole('button', { name: 'Use a recovery code' }));
    await user.type(screen.getByLabelText('Recovery code'), 'aaaa-bbbb-cccc-dddd');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    await screen.findByRole('heading', { name: 'Dashboard' });
    expect(calls('/auth/mfa/verify')[0].body).toEqual({ recovery_code: 'AAAA-BBBB-CCCC-DDDD' });
  });

  it('sends a forced password change first', async () => {
    state.scope = 'change_password_only';
    const user = await signIn();
    expect(await screen.findByRole('heading', { name: 'Choose a new password' })).toBeInTheDocument();
    expect(calls('/users/me')).toHaveLength(0); // nothing else is asked with a restricted token
    await user.type(screen.getByLabelText('Current password'), 'Right-pass1!');
    await user.type(screen.getByLabelText('New password'), 'Newer-pass2@');
    await user.type(screen.getByLabelText('Confirm new password'), 'Newer-pass2@');
    await user.click(screen.getByRole('button', { name: 'Save password' }));
    expect(await screen.findByLabelText('Authenticator code')).toBeInTheDocument();
  });

  it('sets up 2FA when it is missing, showing the recovery codes once', async () => {
    state.mfa = { required: true, enrolled: false, verified: false, recovery_codes_left: 0 };
    const user = await signIn();
    expect(await screen.findByRole('img', { name: /QR code/ })).toBeInTheDocument();
    expect(screen.getByText(/JBSW Y3DP/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('6-digit code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Turn on' }));
    expect(await screen.findByText('AAAA-BBBB-CCCC-DDDD')).toBeInTheDocument();
    const go = screen.getByRole('button', { name: 'Continue to the dashboard' });
    expect(go).toBeDisabled();
    await user.click(screen.getByRole('switch'));
    await user.click(go);
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument();
    expect(screen.queryByText('AAAA-BBBB-CCCC-DDDD')).not.toBeInTheDocument();
  });

  it('refuses a non-admin account and revokes its session', async () => {
    state.me = { id: 3, username: 'bob', email: 'bob@example.com', role: 'user' };
    await signIn();
    expect(await screen.findByText("This account doesn't have access to the admin dashboard.")).toBeInTheDocument();
    expect(calls('/auth/logout')).toHaveLength(1);
    expect(calls('/auth/mfa/status')).toHaveLength(0);
    expect(tokenStore.get()).toBeNull();
  });

  it('signing out revokes the session on the server', async () => {
    state.mfa.verified = true;
    const user = await signIn();
    await screen.findByRole('heading', { name: 'Dashboard' });
    const refresh = tokenStore.get()!.refresh;
    await user.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
    expect(calls('/auth/logout')[0].body).toEqual({ refresh_token: refresh });
    expect(calls('/auth/logout')[0].headers.authorization).toMatch(/^Bearer /);
    expect(tokenStore.get()).toBeNull();
  });

  it('ends the session when the refresh token is refused', async () => {
    state.mfa.verified = true;
    await signIn();
    await screen.findByRole('heading', { name: 'Dashboard' });
    server.use(
      http.get(`${API}/admin/users`, () => HttpResponse.json({ error: 'Not authenticated' }, { status: 401 })),
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ error: 'Invalid refresh token' }, { status: 401 })),
    );
    await userEvent.setup().click(screen.getByRole('link', { name: 'Users' }));
    await waitFor(() => expect(tokenStore.get()).toBeNull());
    expect(await screen.findByText('Your session ended. Please sign in again.')).toBeInTheDocument();
  });

  it('goes back to the 2FA check when the server says the 2FA session ran out', async () => {
    state.mfa.verified = true;
    await signIn();
    await screen.findByRole('heading', { name: 'Dashboard' });
    state.mfa = { ...state.mfa, verified: false };
    server.use(http.get(`${API}/admin/users`, () => HttpResponse.json({ error: 'Verify', code: 'MFA_REQUIRED' }, { status: 403 })));
    await userEvent.setup().click(screen.getByRole('link', { name: 'Users' }));
    expect(await screen.findByLabelText('Authenticator code')).toBeInTheDocument();
  });

  it('shows server failures generically, with the request id', async () => {
    state.mfa.verified = true;
    server.use(
      http.get(`${API}/admin/revenue`, () =>
        HttpResponse.json(
          { error: 'An unexpected error occurred', request_id: 'req-42' },
          { status: 500, headers: { 'X-Request-ID': 'req-42' } },
        ),
      ),
    );
    await signIn();
    expect(await screen.findByText('Something went wrong. Please try again (reference req-42).', {}, { timeout: 4000 })).toBeInTheDocument();
  });
});
