import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  ApiClientError,
  createIdempotencyKey,
  type NotificationPayload,
  type UserPayload,
} from "../../shared/api/client";
import { notificationKeys, notificationsQueryOptions } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatRuDate } from "../../shared/lib/format";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";

interface NotificationsPanelProps {
  user: UserPayload;
}

const NOTIFICATIONS_FILTER = { limit: 20, offset: 0 } as const;

export function NotificationsPanel({ user }: NotificationsPanelProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [isOpen, setIsOpen] = useState(false);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const toggleButtonRef = useRef<HTMLButtonElement | null>(null);
  const attemptKeysRef = useRef<Map<string, string>>(new Map());

  const scope = { userId: user.id, scopeRevision: user.version };
  const query = useQuery(notificationsQueryOptions(client, scope, NOTIFICATIONS_FILTER));

  const items = query.data?.items ?? [];
  const unreadCount = items.filter((item) => item.read_at === null).length;

  const markReadMutation = useMutation({
    mutationFn: async (notification: NotificationPayload) => {
      let idempotencyKey = attemptKeysRef.current.get(notification.id);
      if (!idempotencyKey) {
        idempotencyKey = createIdempotencyKey();
        attemptKeysRef.current.set(notification.id, idempotencyKey);
      }
      return client.markNotificationRead({
        id: notification.id,
        etag: notification.version,
        idempotencyKey,
      });
    },
    onSuccess: (_data, notification) => {
      attemptKeysRef.current.delete(notification.id);
      setMutationError(null);
      void queryClient.invalidateQueries({
        queryKey: notificationKeys.list(scope, NOTIFICATIONS_FILTER),
      });
    },
    onError: (error) => {
      if (error instanceof ApiClientError) {
        setMutationError(error.message);
        if (error.kind === "precondition") {
          void queryClient.invalidateQueries({
            queryKey: notificationKeys.list(scope, NOTIFICATIONS_FILTER),
          });
        }
        return;
      }
      setMutationError("Не удалось отметить уведомление прочитанным.");
    },
  });

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsOpen(false);
        toggleButtonRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [isOpen]);

  const handleToggle = useCallback(() => {
    setIsOpen((current) => !current);
  }, []);

  return (
    <div className="notification-anchor">
      <button
        ref={toggleButtonRef}
        type="button"
        className="topbar-button"
        aria-expanded={isOpen}
        aria-controls="notifications-popover"
        onClick={handleToggle}
      >
        <span>Уведомления</span>
        <span className="notification-count-pill" aria-label={`Непрочитанных: ${unreadCount}`}>
          {unreadCount}
        </span>
      </button>

      {isOpen ? (
        <section
          id="notifications-popover"
          className="notification-popover"
          aria-label="Уведомления эксплуатации"
        >
          <div className="notification-popover-header">
            <h2 className="card-title">Уведомления</h2>
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setIsOpen(false);
                toggleButtonRef.current?.focus();
              }}
            >
              Закрыть
            </button>
          </div>

          {mutationError ? (
            <div className="alert-box alert-danger" role="alert">
              {mutationError}
            </div>
          ) : null}

          {query.isPending ? (
            <LoadingState
              title="Загрузка уведомлений"
              description="Проверяем события в вашей области доступа…"
            />
          ) : null}

          {query.isError ? (
            <ErrorState
              error={query.error}
              title="Уведомления временно недоступны"
              onRetry={() => {
                void query.refetch();
              }}
            />
          ) : null}

          {!query.isPending && !query.isError && items.length === 0 ? (
            <p className="page-subtitle">Новых уведомлений по обслуживанию нет.</p>
          ) : null}

          {!query.isPending && !query.isError && items.length > 0 ? (
            <ul className="notification-list">
              {items.map((item) => {
                const isUnread = item.read_at === null;
                return (
                  <li
                    key={item.id}
                    className={
                      isUnread
                        ? "notification-item notification-item-unread"
                        : "notification-item"
                    }
                  >
                    <div className="notification-popover-header">
                      <StatusBadge tone={item.kind === "overdue" ? "danger" : "warning"}>
                        {item.kind === "overdue" ? "Просрочено" : "Наступает срок"}
                      </StatusBadge>
                      <span>{formatRuDate(item.occurrence_date)}</span>
                    </div>
                    <div>
                      {isUnread ? (
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={markReadMutation.isPending}
                          onClick={() => {
                            markReadMutation.mutate(item);
                          }}
                        >
                          Отметить прочитанным
                        </button>
                      ) : (
                        <StatusBadge tone="success">Прочитано</StatusBadge>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
