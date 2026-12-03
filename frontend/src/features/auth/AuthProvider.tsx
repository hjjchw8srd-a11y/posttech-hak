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
import { rememberRecentAccount } from "./recentAccounts";

type AuthMachineState =
  | {
      status: "loading" | "password-change" | "unauthenticated";
      user: null;
      etag: null;
      sessionExpiresAt: null;
    }
  | {
      status: "authenticated";
      user: UserPayload;
      etag: string | null;
      sessionExpiresAt: string | null;
    };

interface AuthProviderProps {
  children: ReactNode;
}

const SESSION_EXPIRED_DEFAULT_MESSAGE =
  "Сессия завершена или истекла. Войдите снова.";

const passwordChangeState: AuthMachineState = {
  status: "password-change", user: null, etag: null, sessionExpiresAt: null,
};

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
      const hadSession = ["authenticated", "password-change"].includes(authStatusRef.current);
      authEpochRef.current += 1;
      client.advanceAuthEpoch();
      abortInflightChecks();
      clearLocalSession(
        hadSession || message ? (message ?? SESSION_EXPIRED_DEFAULT_MESSAGE) : null,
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
      if (error instanceof ApiClientError && error.code === "PASSWORD_CHANGE_REQUIRED") {
        queryClient.clear();
        setAuthState(passwordChangeState);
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
  }, [clearLocalSession, client, queryClient]);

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
        if (error instanceof ApiClientError && error.code === "PASSWORD_CHANGE_REQUIRED") {
          setAuthState(passwordChangeState);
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

  const establishSession = useCallback(
    async (request: () => Promise<SessionPayload>): Promise<SessionPayload> => {
      abortInflightChecks();
      authEpochRef.current += 1;
      const loginEpoch = authEpochRef.current;
      client.advanceAuthEpoch();

      const session = await request();
      if (authEpochRef.current !== loginEpoch) {
        return session;
      }
      if (!session.must_change_password) rememberRecentAccount(session.user);
      queryClient.clear();
      setNoticeMessage(null);
      setAuthState(session.must_change_password ? passwordChangeState : {
        status: "authenticated",
        user: session.user,
        etag: normalizeEtag(session.user.version),
        sessionExpiresAt: session.expires_at,
      });
      return session;
    },
    [abortInflightChecks, client, queryClient],
  );

  const login = useCallback(
    (login: string, password: string) => establishSession(() => client.login(login, password)),
    [client, establishSession],
  );
  const loginAsRole = useCallback(
    (role: UserPayload["role_code"]) => establishSession(() => client.loginAsRole(role)),
    [client, establishSession],
  );
  const changePassword = useCallback(
    (current: string, next: string) => establishSession(() => client.changePassword(current, next)),
    [client, establishSession],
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
      loginAsRole,
      changePassword,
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
      changePassword,
      clearNotice,
      handleSessionExpired,
      isDemoMode,
      login,
      loginAsRole,
      logout,
      noticeMessage,
      refreshUser,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
