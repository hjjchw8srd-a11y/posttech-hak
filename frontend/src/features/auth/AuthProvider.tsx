import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import {
  ApiClientError,
  normalizeEtag,
  type SessionPayload,
  type UserPayload,
} from "../../shared/api/client";
import { healthQueryOptions } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { AuthContext, type AuthContextValue } from "./authContext";

type AuthMachineState =
  | {
      status: "loading";
      user: null;
      etag: null;
      sessionExpiresAt: null;
    }
  | {
      status: "authenticated";
      user: UserPayload;
      etag: string | null;
      sessionExpiresAt: string | null;
    }
  | {
      status: "unauthenticated";
      user: null;
      etag: null;
      sessionExpiresAt: null;
    };

interface AuthProviderProps {
  children: ReactNode;
}

const SESSION_EXPIRED_DEFAULT_MESSAGE =
  "Сессия завершена или истекла. Выберите учётную запись для входа.";

export function AuthProvider({ children }: AuthProviderProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [authState, setAuthState] = useState<AuthMachineState>({
    status: "loading",
    user: null,
    etag: null,
    sessionExpiresAt: null,
  });
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);
  const authStatusRef = useRef(authState.status);
  authStatusRef.current = authState.status;

  const authEpochRef = useRef(0);
  const activeBootstrapAbortRef = useRef<AbortController | null>(null);
  const activeRefreshAbortRef = useRef<AbortController | null>(null);

  const healthQuery = useQuery({
    ...healthQueryOptions(client),
    staleTime: 60_000,
  });

  const abortInflightChecks = useCallback(() => {
    activeBootstrapAbortRef.current?.abort();
    activeBootstrapAbortRef.current = null;
    activeRefreshAbortRef.current?.abort();
    activeRefreshAbortRef.current = null;
  }, []);

  const clearLocalSession = useCallback(
    (nextNotice: string | null) => {
      queryClient.clear();
      setNoticeMessage(nextNotice);
      setAuthState({
        status: "unauthenticated",
        user: null,
        etag: null,
        sessionExpiresAt: null,
      });
    },
    [queryClient],
  );

  const handleSessionExpired = useCallback(
    (message?: string) => {
      const wasAuthenticated = authStatusRef.current === "authenticated";
      authEpochRef.current += 1;
      client.advanceAuthEpoch();
      abortInflightChecks();
      clearLocalSession(
        wasAuthenticated || message ? (message ?? SESSION_EXPIRED_DEFAULT_MESSAGE) : null,
      );
    },
    [abortInflightChecks, clearLocalSession, client],
  );

  useEffect(() => {
    client.setUnauthorizedHandler(() => {
      handleSessionExpired();
    });
    return () => {
      client.setUnauthorizedHandler(undefined);
    };
  }, [client, handleSessionExpired]);

  const refreshUser = useCallback(async () => {
    activeRefreshAbortRef.current?.abort();
    const controller = new AbortController();
    activeRefreshAbortRef.current = controller;
    const epochAtStart = authEpochRef.current;

    try {
      const result = await client.getCurrentUser({
        signal: controller.signal,
        skipUnauthorizedHandler: true,
      });
      if (controller.signal.aborted || authEpochRef.current !== epochAtStart) {
        return;
      }
      setAuthState({
        status: "authenticated",
        user: result.user,
        etag: result.etag ?? normalizeEtag(result.user.version),
        sessionExpiresAt: null,
      });
    } catch (error) {
      if (controller.signal.aborted || authEpochRef.current !== epochAtStart) {
        return;
      }
      if (error instanceof ApiClientError && error.kind === "aborted") {
        return;
      }
      if (error instanceof ApiClientError && error.kind === "unauthorized") {
        authEpochRef.current += 1;
        client.advanceAuthEpoch();
        clearLocalSession(null);
        return;
      }
      clearLocalSession(
        error instanceof ApiClientError ? error.message : null,
      );
    } finally {
      if (activeRefreshAbortRef.current === controller) {
        activeRefreshAbortRef.current = null;
      }
    }
  }, [clearLocalSession, client]);

  useEffect(() => {
    const controller = new AbortController();
    activeBootstrapAbortRef.current = controller;
    const epochAtStart = authEpochRef.current;

    async function bootstrapSession() {
      try {
        const result = await client.getCurrentUser({
          signal: controller.signal,
          skipUnauthorizedHandler: true,
        });
        if (controller.signal.aborted || authEpochRef.current !== epochAtStart) {
          return;
        }
        setAuthState({
          status: "authenticated",
          user: result.user,
          etag: result.etag ?? normalizeEtag(result.user.version),
          sessionExpiresAt: null,
        });
      } catch (error) {
        if (controller.signal.aborted || authEpochRef.current !== epochAtStart) {
          return;
        }
        if (error instanceof ApiClientError && error.kind === "aborted") {
          return;
        }
        setAuthState({
          status: "unauthenticated",
          user: null,
          etag: null,
          sessionExpiresAt: null,
        });
        if (error instanceof ApiClientError && error.kind !== "unauthorized") {
          setNoticeMessage(error.message);
        }
      } finally {
        if (activeBootstrapAbortRef.current === controller) {
          activeBootstrapAbortRef.current = null;
        }
      }
    }

    void bootstrapSession();

    return () => {
      controller.abort();
      if (activeBootstrapAbortRef.current === controller) {
        activeBootstrapAbortRef.current = null;
      }
    };
  }, [client]);

  const login = useCallback(
    async (userId: string): Promise<SessionPayload> => {
      abortInflightChecks();
      authEpochRef.current += 1;
      const loginEpoch = authEpochRef.current;
      client.advanceAuthEpoch();

      const session = await client.loginDemoSession(userId);
      if (authEpochRef.current !== loginEpoch) {
        return session;
      }
      queryClient.clear();
      setNoticeMessage(null);
      setAuthState({
        status: "authenticated",
        user: session.user,
        etag: normalizeEtag(session.user.version),
        sessionExpiresAt: session.expires_at,
      });
      return session;
    },
    [abortInflightChecks, client, queryClient],
  );

  const logout = useCallback(async () => {
    abortInflightChecks();
    authEpochRef.current += 1;
    const logoutEpoch = authEpochRef.current;

    try {
      await client.logout();
    } catch (error) {
      if (!(error instanceof ApiClientError && error.kind === "unauthorized")) {
        throw error;
      }
    }

    if (authEpochRef.current !== logoutEpoch) {
      return;
    }
    authEpochRef.current += 1;
    client.advanceAuthEpoch();
    clearLocalSession(null);
  }, [abortInflightChecks, clearLocalSession, client]);

  const clearNotice = useCallback(() => {
    setNoticeMessage(null);
  }, []);

  const isDemoMode = healthQuery.data?.is_demo ?? true;

  const value = useMemo<AuthContextValue>(
    () => ({
      status: authState.status,
      user: authState.user,
      etag: authState.etag,
      sessionExpiresAt: authState.sessionExpiresAt,
      noticeMessage,
      isDemoMode,
      login,
      logout,
      refreshUser,
      handleSessionExpired,
      clearNotice,
    }),
    [
      authState.etag,
      authState.sessionExpiresAt,
      authState.status,
      authState.user,
      clearNotice,
      handleSessionExpired,
      isDemoMode,
      login,
      logout,
      noticeMessage,
      refreshUser,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
