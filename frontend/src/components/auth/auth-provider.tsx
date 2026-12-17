"use client";

import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { api, registerUnauthorizedHandler } from "@/lib/api";
import {
  clearStoredToken,
  getStoredToken,
  isTokenExpired,
  setStoredToken,
  TOKEN_STORAGE_KEY,
} from "@/lib/auth";
import type { TokenResponse, UserProfile } from "@/types/api";

interface AuthContextValue {
  user: UserProfile | null;
  token: string | null;
  isInitialized: boolean;
  isAuthenticated: boolean;
  setSession: (response: TokenResponse) => void;
  refreshUser: () => Promise<UserProfile | null>;
  logout: (reason?: string) => void;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const pathnameRef = React.useRef(pathname);
  pathnameRef.current = pathname;

  const [user, setUser] = React.useState<UserProfile | null>(null);
  const [token, setToken] = React.useState<string | null>(null);
  const [isInitialized, setIsInitialized] = React.useState(false);

  const clearSessionState = React.useCallback(() => {
    clearStoredToken();
    setToken(null);
    setUser(null);
  }, []);

  const logout = React.useCallback(
    (reason?: string) => {
      clearSessionState();
      const target = reason
        ? `/login?reason=${encodeURIComponent(reason)}`
        : "/login";
      router.replace(target);
    },
    [clearSessionState, router]
  );

  const setSession = React.useCallback((response: TokenResponse) => {
    setStoredToken(response.access_token);
    setToken(response.access_token);
    setUser(response.user);
    setIsInitialized(true);
  }, []);

  const refreshUser = React.useCallback(async (): Promise<UserProfile | null> => {
    const activeToken = getStoredToken();
    if (!activeToken || isTokenExpired(activeToken)) {
      clearSessionState();
      return null;
    }

    try {
      const profile = await api.auth.me(activeToken);
      setToken(activeToken);
      setUser(profile);
      return profile;
    } catch {
      clearSessionState();
      return null;
    }
  }, [clearSessionState]);

  React.useEffect(() => {
    registerUnauthorizedHandler(() => {
      setToken(null);
      setUser(null);
      const current = pathnameRef.current;
      if (current !== "/login" && current !== "/register") {
        router.replace("/login?reason=session_expired");
      }
    });
    return () => registerUnauthorizedHandler(null);
  }, [router]);

  React.useEffect(() => {
    let cancelled = false;

    async function hydrateSession() {
      const stored = getStoredToken();
      if (!stored || isTokenExpired(stored)) {
        clearStoredToken();
        if (!cancelled) {
          setToken(null);
          setUser(null);
          setIsInitialized(true);
        }
        return;
      }

      try {
        const profile = await api.auth.me(stored);
        if (!cancelled) {
          setToken(stored);
          setUser(profile);
        }
      } catch {
        clearStoredToken();
        if (!cancelled) {
          setToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) {
          setIsInitialized(true);
        }
      }
    }

    void hydrateSession();
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    const handleStorage = (event: StorageEvent) => {
      if (event.key !== TOKEN_STORAGE_KEY) return;
      if (!event.newValue) {
        setToken(null);
        setUser(null);
        const current = pathnameRef.current;
        if (current !== "/login" && current !== "/register") {
          router.replace("/login");
        }
      } else {
        void refreshUser();
      }
    };
    window.addEventListener("storage", handleStorage);
    return () => window.removeEventListener("storage", handleStorage);
  }, [refreshUser, router]);

  const value = React.useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isInitialized,
      isAuthenticated: Boolean(user && token),
      setSession,
      refreshUser,
      logout,
    }),
    [user, token, isInitialized, setSession, refreshUser, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an <AuthProvider>");
  }
  return ctx;
}
