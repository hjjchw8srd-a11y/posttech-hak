import type { UserPayload } from "../../shared/api/client";

export const RECENT_ACCOUNTS_KEY = "postcode.recent-accounts";
const RECENT_ACCOUNTS_LIMIT = 5;

type Role = UserPayload["role_code"];

interface RecentAccount {
  id: string;
  login: string;
  name: string;
  role: Role;
}

function isRecentAccount(value: unknown): value is RecentAccount {
  if (!value || typeof value !== "object") return false;
  const account = value as Record<string, unknown>;
  return (
    typeof account.id === "string" &&
    typeof account.login === "string" &&
    account.login.length > 0 &&
    typeof account.name === "string" &&
    (account.role === "network_owner" || account.role === "employee" || account.role === "engineer")
  );
}

export function readRecentAccounts(): RecentAccount[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(RECENT_ACCOUNTS_KEY) ?? "[]");
    return Array.isArray(raw)
      ? raw.filter(isRecentAccount).slice(0, RECENT_ACCOUNTS_LIMIT)
        .map(({ id, login, name, role }) => ({ id, login, name, role }))
      : [];
  } catch {
    return [];
  }
}

export function rememberRecentAccount(
  user: Pick<UserPayload, "id" | "login" | "display_name" | "role_code">,
): void {
  if (!user.login) return;
  const recent = readRecentAccounts().filter((account) => account.id !== user.id && account.login !== user.login);
  const entry: RecentAccount = {
    id: user.id,
    login: user.login,
    name: user.display_name,
    role: user.role_code,
  };
  try {
    window.localStorage.setItem(
      RECENT_ACCOUNTS_KEY,
      JSON.stringify([entry, ...recent].slice(0, RECENT_ACCOUNTS_LIMIT)),
    );
  } catch {
    // Login also works with browser storage disabled.
  }
}

export function clearRecentAccounts(): void {
  try {
    window.localStorage.removeItem(RECENT_ACCOUNTS_KEY);
  } catch {
    // Browser settings can disable local storage.
  }
}
