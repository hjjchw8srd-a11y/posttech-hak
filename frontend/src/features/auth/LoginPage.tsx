import { ArrowRight, Network, UserRound, UsersRound, Wrench } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Navigate } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { getRoleLabel } from "../../shared/lib/roles";
import { PostBrand } from "../../shared/ui/PostBrand";
import { LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { LoginParticles } from "./LoginParticles";
import { PasswordForm } from "./PasswordForm";
import { useAuth } from "./authContext";
import { RECENT_ACCOUNTS_KEY, clearRecentAccounts, readRecentAccounts } from "./recentAccounts";
import "./login.css";

const roleChoices = [
  { role: "employee", Icon: UserRound },
  { role: "engineer", Icon: Wrench },
  { role: "network_owner", Icon: Network },
] as const;

export function LoginPage() {
  const { status, login, loginAsRole, noticeMessage, isDemoMode } = useAuth();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [accountLogin, setAccountLogin] = useState(false);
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

  async function submit(signIn: () => Promise<unknown>) {
    setError(null);
    setBusy(true);
    try {
      await signIn();
      setPassword("");
    } catch (problem) {
      setError(problem instanceof ApiClientError
        ? problem.message : "Не удалось выполнить вход. Повторите попытку.");
    } finally {
      setBusy(false);
    }
  }

  if (status === "authenticated") {
    return <Navigate to="/" replace />;
  }

  const changingPassword = status === "password-change";
  const signingIn = status !== "loading" && !changingPassword;
  const choosingRole = signingIn && isDemoMode && !accountLogin;
  const feedback = <>
    {noticeMessage ? <p className="login-notice" role="status">{noticeMessage}</p> : null}
    {error ? <p className="alert-box alert-danger" role="alert">{error}</p> : null}
  </>;

  function changeLoginMethod(useAccount: boolean) {
    setError(null);
    setPassword("");
    setAccountLogin(useAccount);
  }

  return (
    <div className="login-page">
      <LoginParticles />
      <header className="login-header">
        <PostBrand />
      </header>
      <main id="main-content" className="login-layout" tabIndex={-1}>
        <div className="login-panel">
          <div className="login-intro">
            {choosingRole ? <span className="login-role-emblem"><UsersRound size={28} aria-hidden="true" /></span> : null}
            <h1 className="login-heading">
              {changingPassword ? "Смените временный пароль" : "Вход в систему"}
            </h1>
            {signingIn ? (
              <p className="login-hint">{choosingRole ? "Выберите роль" : "За доступом обратитесь к владельцу сети."}</p>
            ) : changingPassword ? (
              <p className="login-hint">Новый пароль должен содержать не менее 15 символов.</p>
            ) : null}
          </div>
          {status === "loading" ? (
            <LoadingState title="Проверка сессии" description="Проверяем вход в систему…" />
          ) : changingPassword ? (
            <PasswordForm temporary />
          ) : choosingRole ? (
            <div className="login-form" aria-busy={busy}>
              <div className="login-roles" role="group" aria-label="Выбор роли">
                {roleChoices.map(({ role, Icon }) => (
                  <button className="login-role" key={role} type="button" disabled={busy}
                    onClick={() => void submit(() => loginAsRole(role))}>
                    <span className="login-role-icon"><Icon size={20} aria-hidden="true" /></span>
                    <span>{getRoleLabel(role)}</span>
                    <ArrowRight className="login-role-arrow" size={17} aria-hidden="true" />
                  </button>
                ))}
              </div>
              {busy ? <p className="login-notice" role="status">Выполняется вход…</p> : null}
              {feedback}
              <button className="text-action login-method" type="button" disabled={busy}
                onClick={() => changeLoginMethod(true)}>Войти по логину</button>
            </div>
          ) : (
            <form className="login-form" aria-busy={busy} onSubmit={(event) => {
              event.preventDefault();
              void submit(() => login(name, password));
            }}>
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
              {feedback}
              <button type="submit" className="action-button" disabled={busy || !name.trim() || !password}>
                {busy ? "Выполняется вход…" : "Войти в систему"}
              </button>
              {isDemoMode ? <button className="text-action login-method" type="button" disabled={busy}
                onClick={() => changeLoginMethod(false)}>Выбрать роль</button> : null}
            </form>
          )}
        </div>
        {signingIn && !choosingRole && recentAccounts.length > 0 ? (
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
