import * as React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router';
import { ApiError } from '@shared/services/api/errors';
import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { StepUpProvider } from '@/auth/StepUpProvider';
import { AppLayout } from '@/components/layout/AppLayout';
import { Spinner } from '@/components/ui/feedback';
import { LoginPage } from '@/pages/auth/LoginPage';
import { ChangePasswordPage } from '@/pages/auth/ChangePasswordPage';
import { MfaEnrollPage } from '@/pages/auth/MfaEnrollPage';
import { MfaVerifyPage } from '@/pages/auth/MfaVerifyPage';
import { AppRoutes } from '@/routes';

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        // Don't retry what won't change on retry (auth, not found, refused).
        retry: (count, error) => !(error instanceof ApiError && (error.statusCode ?? 500) < 500) && count < 2,
      },
      mutations: { retry: false },
    },
  });
}

function AuthGate() {
  const { stage } = useAuth();
  switch (stage) {
    case 'signedOut':
      return <LoginPage />;
    case 'loading':
      return (
        <div className="grid h-full place-items-center">
          <Spinner />
        </div>
      );
    case 'changePassword':
      return <ChangePasswordPage />;
    case 'enroll':
      return <MfaEnrollPage />;
    case 'verify':
      return <MfaVerifyPage />;
    case 'ready':
      return (
        <Routes>
          <Route element={<AppLayout />}>{AppRoutes}</Route>
        </Routes>
      );
  }
}

export function App({ queryClient }: { queryClient?: QueryClient }) {
  const [client] = React.useState(() => queryClient ?? makeQueryClient());
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <AuthProvider>
          <StepUpProvider>
            <AuthGate />
          </StepUpProvider>
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
