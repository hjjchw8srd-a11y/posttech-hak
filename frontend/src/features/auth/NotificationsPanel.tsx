import { Link } from "react-router";
import { telemetryLink, type Incident, type TelemetryNotices } from "../engineering/engineeringApi";
import { requestAction, requestList, type ServiceRequest } from "../serviceRequests/workflowApi";
import { scopedQueryKey } from "../../shared/api/queries";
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
  const workflow = user.role_code === "engineer" || user.role_code === "network_owner";
  const workNotices = useQuery({ queryKey: scopedQueryKey(scope, "workflow-notifications"),
    queryFn: ({ signal }) => requestList(client, { unread_only: true, limit: 20 }, signal),
    enabled: workflow, refetchInterval: 30000 });
  const telemetryNotices = useQuery({ queryKey: scopedQueryKey(scope, "telemetry-notifications"),
    queryFn: ({ signal }) => client.request<TelemetryNotices>({ method: "GET", path: "/telemetry/notifications", signal }),
    enabled: workflow, refetchInterval: 10000 });
  const readIncident = useMutation({
    mutationFn: (id: string) => client.request<Incident>({ method: "POST", path: `/telemetry/incidents/${id}/read` }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: scopedQueryKey(scope, "telemetry-notifications") }),
  });
  const readKeys = useRef(new Map<string, string>());
  const readWork = useMutation({ mutationFn: (item: ServiceRequest) => {
    const signature = `${item.id}:${item.version}`;
    if (!readKeys.current.has(signature)) readKeys.current.set(signature, createIdempotencyKey());
    return requestAction(client, item, { action: "read" }, readKeys.current.get(signature)!);
  }, onSuccess: () => {
    void queryClient.invalidateQueries({ queryKey: scopedQueryKey(scope, "workflow-notifications") });
    void queryClient.invalidateQueries({ queryKey: scopedQueryKey(scope, "service-requests").slice(0, 3) });
  } });
  const unreadCount = items.filter((item) => item.read_at === null).length
    + (workNotices.data?.total ?? 0) + (telemetryNotices.data?.total ?? 0);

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

          {workflow && workNotices.isError && <ErrorState error={workNotices.error} onRetry={() => void workNotices.refetch()} />}
          {readWork.isError && <ErrorState error={readWork.error} onRetry={() => void workNotices.refetch()} />}
          {workflow && workNotices.data?.items.map(item => {
            const event = [...(item.data.events ?? [])].reverse().find(value => value.recipients?.includes(user.id) && !value.read_by?.includes(user.id));
            return <div key={item.id} className="notification-item notification-item-unread">
              <Link className="text-action" onClick={() => setIsOpen(false)} to={`${item.data.task_id ? user.role_code === "network_owner" ? "/maintenance/work" : "/work-orders" : "/requests"}/${item.id}`}>{item.title}</Link>
              <p>{event?.text}</p>
              <button className="secondary-button" disabled={readWork.isPending} onClick={() => readWork.mutate(item)}>Прочитано</button>
            </div>;
          })}
          {readIncident.isError && <ErrorState error={readIncident.error} />}
          {telemetryNotices.data?.items.map(incident => (
            <div className="notification-item notification-item-unread" key={incident.id}>
              <StatusBadge tone={incident.severity === "critical" ? "danger" : "warning"}>Оборудование</StatusBadge>
              <Link className="text-action" to={telemetryLink(incident)} onClick={() => setIsOpen(false)}>{incident.title}</Link>
              <p>{incident.equipment}{incident.simulated && " · Демо"}</p>
              <button type="button" className="secondary-button" disabled={readIncident.isPending}
                onClick={() => readIncident.mutate(incident.id)}>Ознакомился</button>
            </div>
          ))}
          {!query.isPending && !query.isError && items.length === 0 && !workNotices.data?.total && !telemetryNotices.data?.total ? (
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
