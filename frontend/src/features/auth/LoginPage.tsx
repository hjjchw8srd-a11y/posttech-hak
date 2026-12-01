import { useEffect, useRef, useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { sanitizeRedirectTarget } from "../../shared/lib/format";
import { getRoleLabel } from "../../shared/lib/roles";
import { DemoBanner } from "../../shared/ui/DemoBanner";
import { PostBrand } from "../../shared/ui/PostBrand";
import { LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { PasswordForm } from "./PasswordForm";
import { useAuth } from "./authContext";
import { RECENT_ACCOUNTS_KEY, clearRecentAccounts, readRecentAccounts } from "./recentAccounts";

export function LoginPage() {
  const { status, user, login, isDemoMode, noticeMessage } = useAuth();
  const location = useLocation();
  const redirect = sanitizeRedirectTarget(location.state?.from);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recentAccounts, setRecentAccounts] = useState(readRecentAccounts);
  const passwordInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    function syncRecentAccounts(event: StorageEvent) {
      if (event.key === null || event.key === RECENT_ACCOUNTS_KEY) {
        setRecentAccounts(readRecentAccounts());
      }
    }
    window.addEventListener("storage", syncRecentAccounts);
    return () => window.removeEventListener("storage", syncRecentAccounts);
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(name, password);
      setPassword("");
    } catch (problem) {
      setError(problem instanceof ApiClientError
        ? problem.message : "Не удалось выполнить вход. Повторите попытку.");
    } finally {
      setBusy(false);
    }
  }

  if (status === "authenticated") {
    return <Navigate to={user?.role_code === "engineer" ? "/" : redirect} replace />;
  }

  return (
    <div className="login-shell">
      <header className="app-topbar">
        <div className="topbar-brand-group"><PostBrand /></div>
      </header>
      <DemoBanner isDemo={isDemoMode} />
      <main id="main-content" className="login-main" tabIndex={-1}>
        <h1 className="page-title">
          {status === "password-change" ? "Смените временный пароль" : "Вход в систему"}
        </h1>
        {status === "loading" ? (
          <LoadingState title="Проверка сессии" description="Проверяем вход в систему…" />
        ) : status === "password-change" ? (
          <PasswordForm temporary />
        ) : (
          <div className={recentAccounts.length > 0 ? "login-with-recent" : undefined}>
            <form className="surface-card" onSubmit={(event) => void submit(event)}>
              <label className="field-group">
                Логин
                <input className="field-input" name="username" autoComplete="username"
                  autoCapitalize="none" spellCheck={false} required maxLength={128}
                  value={name} onChange={(event) => setName(event.target.value)} />
              </label>
              <label className="field-group">
                Пароль
                <input ref={passwordInput} className="field-input" name="password" type="password"
                  autoComplete="current-password" required maxLength={128}
                  value={password} onChange={(event) => setPassword(event.target.value)} />
              </label>
              {noticeMessage ? <p role="status">{noticeMessage}</p> : null}
              {error ? <p className="alert-box alert-danger" role="alert">{error}</p> : null}
              <button type="submit" className="action-button" disabled={busy || !name.trim() || !password}>
                {busy ? "Выполняется вход…" : "Войти в систему"}
              </button>
            </form>
            {recentAccounts.length > 0 ? (
              <section className="surface-card" aria-labelledby="recent-accounts-title">
                <div className="recent-accounts-heading">
                  <h2 className="card-title" id="recent-accounts-title">Недавние входы</h2>
                  <button type="button" className="secondary-button"
                    aria-label="Очистить историю входов"
                    onClick={() => {
                      clearRecentAccounts();
                      setRecentAccounts([]);
                    }}>
                    Очистить
                  </button>
                </div>
                <ul className="recent-accounts-list">
                  {recentAccounts.map((account) => (
                    <li key={account.id}>
                      <button className="secondary-button recent-account" type="button" disabled={busy}
                        onClick={() => {
                          setName(account.login);
                          setPassword("");
                          setError(null);
                          passwordInput.current?.focus();
                        }}>
                        <span className="recent-account-identity">
                          <strong>{account.name}</strong>
                          <span className="meta-note">{account.login}</span>
                        </span>
                        <StatusBadge tone="info">{getRoleLabel(account.role)}</StatusBadge>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        )}
      </main>
    </div>
  );
}
