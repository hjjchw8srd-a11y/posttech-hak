import { useEffect, useRef, useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { sanitizeRedirectTarget } from "../../shared/lib/format";
import { getRoleLabel } from "../../shared/lib/roles";
import { DemoBanner } from "../../shared/ui/DemoBanner";
import { PostBrand } from "../../shared/ui/PostBrand";
import { LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { LoginParticles } from "./LoginParticles";
import { PasswordForm } from "./PasswordForm";
import { useAuth } from "./authContext";
import { RECENT_ACCOUNTS_KEY, clearRecentAccounts, readRecentAccounts } from "./recentAccounts";
import "./login.css";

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

  const changingPassword = status === "password-change";
  const signingIn = status !== "loading" && !changingPassword;

  return (
    <div className="login-page">
      <LoginParticles />
      <header className="login-header">
        <PostBrand />
        <DemoBanner isDemo={isDemoMode} />
      </header>
      <main id="main-content" className="login-layout" tabIndex={-1}>
        <div className="login-content">
          <h1 className="login-heading">
            {changingPassword ? "Смените временный пароль" : "Вход в систему"}
          </h1>
          {signingIn ? (
            <p className="login-hint">За доступом обратитесь к владельцу сети.</p>
          ) : changingPassword ? (
            <p className="login-hint">Новый пароль должен содержать не менее 15 символов.</p>
          ) : null}
          <div className="login-panel">
            {status === "loading" ? (
              <LoadingState title="Проверка сессии" description="Проверяем вход в систему…" />
            ) : changingPassword ? (
              <PasswordForm temporary />
            ) : (
              <form className="login-form" aria-busy={busy} onSubmit={(event) => void submit(event)}>
                <label className="field-group">
                  <span>Логин</span>
                  <input className="field-input" name="username" autoComplete="username"
                    autoCapitalize="none" spellCheck={false} required maxLength={128}
                    value={name} onChange={(event) => setName(event.target.value)} />
                </label>
                <label className="field-group">
                  <span>Пароль</span>
                  <input ref={passwordInput} className="field-input" name="password" type="password"
                    autoComplete="current-password" required maxLength={128}
                    value={password} onChange={(event) => setPassword(event.target.value)} />
                </label>
                {noticeMessage ? <p className="login-notice" role="status">{noticeMessage}</p> : null}
                {error ? <p className="alert-box alert-danger" role="alert">{error}</p> : null}
                <button type="submit" className="action-button" disabled={busy || !name.trim() || !password}>
                  {busy ? "Выполняется вход…" : "Войти в систему"}
                </button>
              </form>
            )}
          </div>
        </div>
        {signingIn && recentAccounts.length > 0 ? (
          <section className="login-recent" aria-labelledby="recent-accounts-title">
            <div className="recent-accounts-heading">
              <h2 id="recent-accounts-title">Недавние входы</h2>
              <button type="button" className="secondary-button recent-accounts-clear"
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
      </main>
    </div>
  );
}
