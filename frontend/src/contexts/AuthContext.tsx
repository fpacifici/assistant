import { createContext, useContext, useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getMe, logout as apiLogout } from '../api/auth';
import { ApiError, setSessionExpiredHandler } from '../api/client';
import { setSentryUser } from '../lib/sentry';
import { useSessionHeartbeat } from '../hooks/useSessionHeartbeat';
import type { User } from '../types';

interface AuthContextValue {
  user: User;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const { data: user, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ['auth', 'me'],
    queryFn: getMe,
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    setSentryUser(user ?? null);
  }, [user]);

  // Any request that finds the refresh token gone ends the session.
  useEffect(() => {
    setSessionExpiredHandler(() => {
      window.location.href = '/login';
    });
    return () => setSessionExpiredHandler(null);
  }, []);

  useSessionHeartbeat(!!user && !isLoggingOut);

  if (isLoading) return <div className="loading">Loading...</div>;

  if (!user) {
    // Only a 401 means signed out (`getMe` already tried renewing the
    // session); anything else is the server being unreachable.
    if (error instanceof ApiError && error.status === 401) {
      window.location.href = '/login';
      return null;
    }
    return (
      <div className="loading">
        <p>Can't reach the server.</p>
        <button type="button" onClick={() => refetch()} disabled={isFetching}>
          Retry
        </button>
      </div>
    );
  }

  const logout = async () => {
    setIsLoggingOut(true);
    try {
      await apiLogout();
    } finally {
      setSentryUser(null);
      queryClient.clear();
      window.location.href = '/login';
    }
  };

  if (isLoggingOut) return <div className="loading">Logging out...</div>;

  return (
    <AuthContext.Provider value={{ user, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
