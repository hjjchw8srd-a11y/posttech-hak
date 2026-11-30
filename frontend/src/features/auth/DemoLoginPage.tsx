import { useQuery } from "@tanstack/react-query";
import { useCallback, useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { demoUsersQueryOptions } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { sanitizeRedirectTarget } from "../../shared/lib/format";
import { getRoleLabel } from "../../shared/lib/roles";
import { DemoBanner } from "../../shared/ui/DemoBanner";
import { PostBrand } from "../../shared/ui/PostBrand";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "./authContext";

interface LoginLocationState {
  from?: string;
}

export function DemoLoginPage() {
  const client = useApiClient();
  const navigate = useNavigate();
  const location = useLocation();
  const { status, user, isDemoMode, noticeMessage, login, clearNotice } = useAuth();

  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const demoUsersQuery = useQuery({
    ...demoUsersQueryOptions(client),
    enabled: status === "unauthenticated",
  });

  const items = demoUsersQuery.data?.items ?? [];
  const firstDemoUser = items[0];
  const effectiveSelectedId =
    selectedUserId && items.some((item) => item.id === selectedUserId)
      ? selectedUserId
      : (firstDemoUser?.id ?? "");

  const redirectTarget = sanitizeRedirectTarget(
    (location.state as LoginLocationState | null)?.from,
  );

  const engineerSelected = items.find((item) => item.id === effectiveSelectedId)?.role_code === "engineer";

  const handleSubmit = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (status !== "unauthenticated") {
        return;
      }
      if (!effectiveSelectedId) {
        setSubmitError("Выберите учётную запись для демонстрационного входа.");
        return;
      }
      setSubmitError(null);
      setIsSubmitting(true);
      try {
        await login(effectiveSelectedId);
        navigate(engineerSelected ? "/branches" : redirectTarget, { replace: true });
      } catch (error) {
        if (error instanceof ApiClientError) {
          setSubmitError(error.message);
        } else {
          setSubmitError("Не удалось выполнить вход. Повторите попытку.");
        }
      } finally {
        setIsSubmitting(false);
      }
    },
    [effectiveSelectedId, engineerSelected, login, navigate, redirectTarget, status],
  );

  if (status === "authenticated") {
    return <Navigate to={user?.role_code === "engineer" ? "/branches" : redirectTarget} replace />;
  }

  return (
    <div className="login-shell">
      <header className="app-topbar">
        <div className="topbar-brand-group">
          <PostBrand />
        </div>
      </header>
      <DemoBanner isDemo={isDemoMode} />
      <main id="main-content" className="login-main" tabIndex={-1}>
        <div className="login-eyebrow">Единое рабочее пространство</div>
        <h1 className="page-title">Вход в систему</h1>
        <p className="page-subtitle">
          Выберите демонстрационную роль для проверки области доступа и сценариев эксплуатации.
        </p>

        {status === "loading" ? (
          <LoadingState
            title="Проверка текущей сессии"
            description="Проверяем активную демонстрационную учётную запись…"
          />
        ) : null}

        {status === "unauthenticated" && noticeMessage ? (
          <div className="alert-box alert-warning" role="status">
            <span>{noticeMessage}</span>
            <div className="state-actions">
              <button type="button" className="secondary-button" onClick={clearNotice}>
                Скрыть уведомление
              </button>
            </div>
          </div>
        ) : null}

        {status === "unauthenticated" && demoUsersQuery.isPending ? (
          <LoadingState
            title="Загрузка демонстрационных ролей"
            description="Получаем список доступных учётных записей от локального сервера…"
          />
        ) : null}

        {status === "unauthenticated" && demoUsersQuery.isError ? (
          <ErrorState
            error={demoUsersQuery.error}
            title="Список учётных записей недоступен"
            onRetry={() => {
              void demoUsersQuery.refetch();
            }}
          />
        ) : null}

        {status === "unauthenticated" &&
        !demoUsersQuery.isPending &&
        !demoUsersQuery.isError &&
        items.length === 0 ? (
          <EmptyState
            title="Нет активных демо-пользователей"
            description="Проверьте генерацию демонстрационного снимка или обратитесь к администратору."
            actionLabel="Обновить список"
            onAction={() => {
              void demoUsersQuery.refetch();
            }}
          />
        ) : null}

        {status === "unauthenticated" &&
        !demoUsersQuery.isPending &&
        !demoUsersQuery.isError &&
        items.length > 0 ? (
          <form className="surface-card" onSubmit={handleSubmit} noValidate>
            <fieldset className="demo-user-fieldset">
              <legend className="demo-user-legend">Доступные учётные записи</legend>
              <div className="demo-user-list">
                {items.map((account) => {
                  const isChecked = account.id === effectiveSelectedId;
                  return (
                    <label
                      key={account.id}
                      className={
                        isChecked
                          ? "demo-user-option demo-user-option-selected"
                          : "demo-user-option"
                      }
                    >
                      <input
                        className="demo-user-radio"
                        type="radio"
                        name="demoUser"
                        value={account.id}
                        checked={isChecked}
                        onChange={() => {
                          setSelectedUserId(account.id);
                          setSubmitError(null);
                        }}
                      />
                      <span className="demo-user-content">
                        <span className="demo-user-name">{account.display_name}</span>
                        <span className="demo-user-meta">
                          <StatusBadge tone="info">
                            {getRoleLabel(account.role_code)}
                          </StatusBadge>
                          <span>{account.scope_label}</span>
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            {submitError ? (
              <div className="alert-box alert-danger" role="alert">
                {submitError}
              </div>
            ) : null}

            <button
              type="submit"
              className="action-button"
              disabled={isSubmitting || !effectiveSelectedId}
            >
              {isSubmitting ? "Выполняется вход…" : "Войти в систему"}
            </button>
          </form>
        ) : null}
      </main>
    </div>
  );
}
