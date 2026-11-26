import { Link } from "react-router";

import { ApiClientError } from "../api/client";
import { StatusBadge } from "./StatusBadge";

interface LoadingStateProps {
  title?: string;
  description?: string;
}

export function LoadingState({
  title = "Загрузка данных",
  description = "Подождите, выполняется обращение к локальному серверу…",
}: LoadingStateProps) {
  return (
    <section className="surface-card" role="status" aria-live="polite">
      <h2 className="card-title">{title}</h2>
      <div className="skeleton-stack" aria-hidden="true">
        <div className="skeleton-line" />
        <div className="skeleton-line" />
        <div className="skeleton-line" />
      </div>
      <p className="page-subtitle">{description}</p>
    </section>
  );
}

interface EmptyStateProps {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
  actionTo?: string;
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
  actionTo,
}: EmptyStateProps) {
  return (
    <section className="surface-card">
      <StatusBadge tone="neutral">Нет данных</StatusBadge>
      <h2 className="card-title">{title}</h2>
      <p className="page-subtitle">{description}</p>
      {actionLabel && actionTo ? (
        <div className="state-actions">
          <Link to={actionTo} className="action-button">
            {actionLabel}
          </Link>
        </div>
      ) : null}
      {actionLabel && onAction ? (
        <div className="state-actions">
          <button type="button" className="action-button" onClick={onAction}>
            {actionLabel}
          </button>
        </div>
      ) : null}
    </section>
  );
}

interface ForbiddenStateProps {
  title?: string;
  message?: string;
  backTo?: string;
  backLabel?: string;
}

export function ForbiddenState({
  title = "Доступ ограничен",
  message = "Недостаточно прав для просмотра этого раздела или выполнения операции.",
  backTo = "/",
  backLabel = "Вернуться на главную",
}: ForbiddenStateProps) {
  return (
    <section className="surface-card" role="alert">
      <StatusBadge tone="warning">Доступ запрещён · 403</StatusBadge>
      <h2 className="card-title">{title}</h2>
      <p className="page-subtitle">{message}</p>
      <div className="state-actions">
        <Link to={backTo} className="secondary-button">
          {backLabel}
        </Link>
      </div>
    </section>
  );
}

interface NotFoundStateProps {
  title?: string;
  message?: string;
  backTo?: string;
  backLabel?: string;
}

export function NotFoundState({
  title = "Запись или страница не найдена",
  message = "Запрошенный объект отсутствует либо не входит в вашу область доступа.",
  backTo = "/",
  backLabel = "Вернуться на главную",
}: NotFoundStateProps) {
  return (
    <section className="surface-card" role="alert">
      <StatusBadge tone="neutral">Не найдено · 404</StatusBadge>
      <h2 className="card-title">{title}</h2>
      <p className="page-subtitle">{message}</p>
      <div className="state-actions">
        <Link to={backTo} className="secondary-button">
          {backLabel}
        </Link>
      </div>
    </section>
  );
}

interface ErrorStateProps {
  error: unknown;
  title?: string;
  onRetry?: () => void;
  retryLabel?: string;
  backTo?: string;
}

export function ErrorState({
  error,
  title = "Не удалось загрузить данные",
  onRetry,
  retryLabel = "Повторить попытку",
  backTo,
}: ErrorStateProps) {
  if (error instanceof ApiClientError) {
    if (error.kind === "forbidden") {
      return <ForbiddenState message={error.message} backTo={backTo} />;
    }
    if (error.kind === "not_found") {
      return <NotFoundState message={error.message} backTo={backTo} />;
    }
    const isPrecondition = error.kind === "precondition";
    const badgeLabel = isPrecondition
      ? `Требуется обновление · ${error.status}`
      : `Ошибка · ${error.status || "Сеть"}`;

    return (
      <section className="surface-card" role="alert">
        <StatusBadge tone={isPrecondition ? "warning" : "danger"}>{badgeLabel}</StatusBadge>
        <h2 className="card-title">
          {isPrecondition ? "Данные были изменены" : title}
        </h2>
        <p className="page-subtitle">{error.message}</p>
        {error.retryAfterSeconds ? (
          <p className="meta-note">
            Повторить попытку можно примерно через {error.retryAfterSeconds} с.
          </p>
        ) : null}
        {error.requestId ? (
          <p className="meta-note">Идентификатор запроса: {error.requestId}</p>
        ) : null}
        <div className="state-actions">
          {onRetry ? (
            <button type="button" className="action-button" onClick={onRetry}>
              {isPrecondition ? "Обновить данные" : retryLabel}
            </button>
          ) : null}
          {backTo ? (
            <Link to={backTo} className="secondary-button">
              Вернуться назад
            </Link>
          ) : null}
        </div>
      </section>
    );
  }

  const fallbackMessage =
    error instanceof Error
      ? error.message
      : "Произошла непредвиденная ошибка при обращении к API.";

  return (
    <section className="surface-card" role="alert">
      <StatusBadge tone="danger">Ошибка</StatusBadge>
      <h2 className="card-title">{title}</h2>
      <p className="page-subtitle">{fallbackMessage}</p>
      {onRetry ? (
        <div className="state-actions">
          <button type="button" className="action-button" onClick={onRetry}>
            {retryLabel}
          </button>
        </div>
      ) : null}
    </section>
  );
}
