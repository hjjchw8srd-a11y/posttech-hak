import { createContext, useContext } from "react";

import type { SessionPayload, UserPayload } from "../../shared/api/client";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

export interface AuthContextValue {
  status: AuthStatus;
  user: UserPayload | null;
  etag: string | null;
  sessionExpiresAt: string | null;
  noticeMessage: string | null;
  isDemoMode: boolean;
  login: (userId: string) => Promise<SessionPayload>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  handleSessionExpired: (message?: string) => void;
  clearNotice: () => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("AuthContext не инициализирован.");
  }
  return value;
}
