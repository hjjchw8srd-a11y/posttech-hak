import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useAuth } from "../auth/authContext";
import { invalidateAnalyticsQueries } from "../../shared/api/queries";
import {
  ApiClientError,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";
import {
  notificationKeys,
  notificationsQueryOptions,
  scopedQueryKey,
} from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatRuDate, formatRuDateTime } from "../../shared/lib/format";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { Pagination } from "../../shared/ui/Pagination";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";
import { WorkflowStatus } from "../serviceRequests/WorkflowStatus";
import { WORK_LABELS } from "../serviceRequests/workflowApi";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { fetchAllBranches, fetchCustomFieldDefinitions } from "../branches/branchesApi";
import {
  validateAndCollectCustomValues,
  type CustomFieldDraftMap,
  type CustomFieldDraftValue,
} from "../branches/customFieldsHelpers";
import {
  DynamicCustomFieldInputs,
  DynamicCustomFieldsSection,
} from "../branches/DynamicCustomFieldsSection";
import "../branches/feature-layout.css";
import {
  canCompleteTask,
  canWriteTaskCustomValues,
  canWriteTasks,
  completeTask,
  createTask,
  fetchAssignableUsers,
  fetchContractors,
  fetchMaintenanceTypes,
  fetchTaskCustomValues,
  fetchTaskLogs,
  fetchTasks,
  getDayExclusiveEndIso,
  getDayStartIso,
  getMonthIsoRange,
  MAINTENANCE_CALENDAR_TIMEZONE,
  saveTaskCustomValues,
  shiftMonth,
  TASK_STATUS_LABELS,
  updateTask,
  type CompleteTaskSchema,
  type CustomValueSchema,
  type TaskCreateSchema,
  type TaskPatchSchema,
  type TaskSchema,
} from "./maintenanceApi";

const NOTIFICATIONS_QUERY = { limit: 20, offset: 0 } as const;

export function MaintenancePage() {
  const client = useApiClient();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const rawPage = Number(searchParams.get("page") ?? 1);
  const page = Number.isSafeInteger(rawPage) && rawPage >= 1 ? rawPage : 1;
  const branchParam = searchParams.get("branch_id") ?? "";
  const statusParam = searchParams.get("status") ?? "";
  const viewMode = searchParams.get("view") === "calendar" ? "calendar" : "list";
  const monthParam = searchParams.get("month") ?? new Date().toISOString().slice(0, 7);
  const fromParam = searchParams.get("from") ?? "";
  const toParam = searchParams.get("to") ?? "";

  const effectiveRangeState = useMemo((): {
    range: { from: string | undefined; to: string | undefined };
    error: string | null;
  } => {
    try {
      if (fromParam || toParam) {
        return {
          range: {
            from: fromParam ? getDayStartIso(fromParam) : undefined,
            to: toParam ? getDayExclusiveEndIso(toParam) : undefined,
          },
          error: null,
        };
      }
      if (viewMode === "calendar") {
        const monthRange = getMonthIsoRange(monthParam);
        return {
          range: { from: monthRange.from, to: monthRange.to },
          error: null,
        };
      }
      return { range: { from: undefined, to: undefined }, error: null };
    } catch (error) {
      return {
        range: { from: undefined, to: undefined },
        error:
          error instanceof Error
            ? error.message
            : "Некорректный формат месяца календаря или дат периода.",
      };
    }
  }, [fromParam, monthParam, toParam, viewMode]);

  const calendarNav = useMemo(() => {
    try {
      return {
        valid: true as const,
        prevMonth: shiftMonth(monthParam, -1),
        nextMonth: shiftMonth(monthParam, 1),
      };
    } catch {
      return { valid: false as const, prevMonth: null, nextMonth: null };
    }
  }, [monthParam]);

  const isCreateOpen = searchParams.get("view") === "create";
  const [newBranchId, setNewBranchId] = useState(branchParam);
  const [newTypeId, setNewTypeId] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newAssignedUserId, setNewAssignedUserId] = useState("");
  const [newContractorId, setNewContractorId] = useState("");
  const [newDueAt, setNewDueAt] = useState(() => new Date(Date.now() + 86400000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16));
  const [newRecurrenceDays, setNewRecurrenceDays] = useState("");
  const [newCustomDraft, setNewCustomDraft] = useState<CustomFieldDraftMap>({});
  const [newCustomErrors, setNewCustomErrors] = useState<Record<string, string>>({});
  const [createError, setCreateError] = useState<string | null>(null);
  const createTaskAttemptRef = useRef(createMutationAttempt());

  const [selectedTask, setSelectedTask] = useState<TaskSchema | null>(null);
  const selectedTaskId = selectedTask?.id ?? "";
  const taskHeadingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (selectedTaskId) {
      taskHeadingRef.current?.focus({ preventScroll: true });
      taskHeadingRef.current?.scrollIntoView?.({ block: "center" });
    }
  }, [selectedTaskId]);
  const [editTitle, setEditTitle] = useState("");
  const [editStatus, setEditStatus] = useState<TaskPatchSchema["status"]>("planned");
  const [editDueAt, setEditDueAt] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [editStaleConflict, setEditStaleConflict] = useState(false);

  const [completePerformedAt, setCompletePerformedAt] = useState("2026-11-26T12:00");
  const [completeOutcome, setCompleteOutcome] = useState("Выполнено");
  const [completeNote, setCompleteNote] = useState("");
  const [completeError, setCompleteError] = useState<string | null>(null);
  const [completeStaleConflict, setCompleteStaleConflict] = useState(false);
  const completeAttemptRef = useRef(createMutationAttempt());
  const notifAttemptKeysRef = useRef<Map<string, string>>(new Map());

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

  const branchesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal),
    enabled: Boolean(user),
  });

  const typesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "maintenance-types"),
    queryFn: ({ signal }) => fetchMaintenanceTypes(client, signal),
    enabled: Boolean(user),
  });

  const contractorsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "contractors"),
    queryFn: ({ signal }) => fetchContractors(client, signal),
    enabled: Boolean(user),
  });

  const taskFieldsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "custom-fields", { entity_type: "task" }),
    queryFn: ({ signal }) => fetchCustomFieldDefinitions(client, "task", signal),
    enabled: Boolean(user),
  });

  const assignableUsersQuery = useQuery({
    queryKey: scopedQueryKey(scope, "assignable-users"),
    queryFn: ({ signal }) =>
      fetchAssignableUsers(client, user?.role_code ?? "employee", signal),
    enabled: user?.role_code === "network_owner",
  });

  const notificationsQuery = useQuery({
    ...notificationsQueryOptions(client, scope, NOTIFICATIONS_QUERY),
    enabled: Boolean(user),
  });

  const taskQueryFilters = useMemo(
    () => ({
      limit: 50,
      offset: (page - 1) * 50,
      branch_id: branchParam || undefined,
      status: (statusParam || undefined) as TaskSchema["status"] | undefined,
      from: effectiveRangeState.range.from,
      to: effectiveRangeState.range.to,
    }),
    [branchParam, effectiveRangeState.range.from, effectiveRangeState.range.to, statusParam, page],
  );

  const tasksQuery = useQuery({
    queryKey: scopedQueryKey(scope, "tasks", taskQueryFilters),
    queryFn: ({ signal }) => fetchTasks(client, taskQueryFilters, signal),
    enabled: Boolean(user) && !effectiveRangeState.error,
  });

  const taskLogsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "task-logs", { taskId: selectedTaskId }),
    queryFn: ({ signal }) => fetchTaskLogs(client, selectedTaskId, signal),
    enabled: Boolean(user) && Boolean(selectedTaskId),
  });

  const taskValuesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "task-custom-values", { taskId: selectedTaskId }),
    queryFn: ({ signal }) => fetchTaskCustomValues(client, selectedTaskId, signal),
    enabled: Boolean(user) && Boolean(selectedTaskId),
  });

  const branches = useMemo(() => branchesQuery.data?.items ?? [], [branchesQuery.data?.items]);
  const branchesById = useMemo(() => new Map(branches.map((b) => [b.id, b])), [branches]);
  const maintenanceTypes = useMemo(() => typesQuery.data?.items ?? [], [typesQuery.data?.items]);
  const typesById = useMemo(
    () => new Map(maintenanceTypes.map((t) => [t.id, t])),
    [maintenanceTypes],
  );
  const contractors = useMemo(
    () => contractorsQuery.data?.items ?? [],
    [contractorsQuery.data?.items],
  );
  const contractorsById = useMemo(
    () => new Map(contractors.map((c) => [c.id, c])),
    [contractors],
  );
  const activeTaskFields = useMemo(
    () =>
      (taskFieldsQuery.data?.items ?? []).filter(
        (item) => item.active && item.archived_at === null,
      ),
    [taskFieldsQuery.data?.items],
  );

  const updateParams = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams);
      if (!("page" in patch)) next.delete("page");
      for (const [k, v] of Object.entries(patch)) {
        if (v === null || v === "") {
          next.delete(k);
        } else {
          next.set(k, v);
        }
      }
      setSearchParams(next);
    },
    [searchParams, setSearchParams],
  );

  const setIsCreateOpen = (open: boolean) => updateParams({ view: open ? "create" : "list" });

  const invalidateTasks = useCallback(async () => {
    await invalidateAnalyticsQueries(queryClient, scope);
    await queryClient.invalidateQueries({
      queryKey: [scope.userId, scope.scopeRevision, "tasks"],
    });
  }, [queryClient, scope]);

  const createTaskMutation = useMutation({
    mutationFn: (payload: TaskCreateSchema) =>
      createTask(client, payload, createTaskAttemptRef.current.key),
    onSuccess: async (_task, payload) => {
      createTaskAttemptRef.current.reset();
      setCreateError(null);
      setNewCustomErrors({});
      updateParams({ view: "list", branch_id: payload.branch_id, status: null, from: null, to: null, page: null });
      setNewTitle("");
      setNewRecurrenceDays("");
      setNewCustomDraft({});
      await invalidateTasks();
    },
    onError: (error) => {
      setCreateError(
        error instanceof ApiClientError ? error.message : "Не удалось создать работу.",
      );
      if (error instanceof ApiClientError && error.status === 422) {
        void taskFieldsQuery.refetch();
      }
    },
  });

  const updateTaskMutation = useMutation({
    mutationFn: (params: { task: TaskSchema; payload: TaskPatchSchema }) =>
      updateTask(
        client,
        params.task.id,
        normalizeEtag(params.task.version),
        params.payload,
      ),
    onSuccess: async (updated) => {
      setEditError(null);
      setEditStaleConflict(false);
      setSelectedTask(updated);
      await invalidateTasks();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setEditStaleConflict(true);
        setEditError("Работа изменена другим пользователем (412). Обновите список.");
        return;
      }
      setEditError(
        error instanceof ApiClientError ? error.message : "Не удалось обновить работу.",
      );
    },
  });

  const completeTaskMutation = useMutation({
    mutationFn: (params: { task: TaskSchema; payload: CompleteTaskSchema }) =>
      completeTask(
        client,
        params.task.id,
        normalizeEtag(params.task.version),
        params.payload,
        completeAttemptRef.current.key,
      ),
    onSuccess: async (completed) => {
      completeAttemptRef.current.reset();
      setCompleteError(null);
      setCompleteStaleConflict(false);
      setCompleteNote("");
      setSelectedTask(completed);
      await invalidateTasks();
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "task-logs", { taskId: completed.id }),
      });
      await queryClient.invalidateQueries({
        queryKey: notificationKeys.list(scope, NOTIFICATIONS_QUERY),
      });
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setCompleteStaleConflict(true);
        setCompleteError(
          "Версия работы устарела (412). Черновик отчёта сохранён: обновите задачу.",
        );
        return;
      }
      setCompleteError(
        error instanceof ApiClientError ? error.message : "Не удалось завершить работу.",
      );
    },
  });

  const markNotifReadMutation = useMutation({
    mutationFn: async (params: { id: string; version: number }) => {
      let key = notifAttemptKeysRef.current.get(params.id);
      if (!key) {
        key = createMutationAttempt().key;
        notifAttemptKeysRef.current.set(params.id, key);
      }
      return client.markNotificationRead({
        id: params.id,
        etag: params.version,
        idempotencyKey: key,
      });
    },
    onSuccess: (_data, params) => {
      notifAttemptKeysRef.current.delete(params.id);
      void queryClient.invalidateQueries({
        queryKey: notificationKeys.list(scope, NOTIFICATIONS_QUERY),
      });
    },
  });

  const handleNewCustomChange = useCallback(
    (definitionId: string, nextValue: CustomFieldDraftValue) => {
      setNewCustomDraft((prev) => ({ ...prev, [definitionId]: nextValue }));
      setNewCustomErrors((prev) => {
        if (!(definitionId in prev)) {
          return prev;
        }
        const next = { ...prev };
        delete next[definitionId];
        return next;
      });
    },
    [],
  );

  const handleCreateSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!user || createTaskMutation.isPending) {
        return;
      }
      const targetBranch = newBranchId || branchParam || branches[0]?.id || "";
      const targetType = newTypeId || maintenanceTypes[0]?.id || "";
      const targetUser = newAssignedUserId || user.id;
      const customValidation = validateAndCollectCustomValues(activeTaskFields, newCustomDraft);
      setNewCustomErrors(customValidation.errors);

      if (
        !targetBranch ||
        !targetType ||
        !newTitle.trim() ||
        Object.keys(customValidation.errors).length > 0
      ) {
        setCreateError("Заполните отделение, вид работ, название и обязательные поля.");
        return;
      }
      const recTrimmed = newRecurrenceDays.trim();
      const recValue = recTrimmed ? Number(recTrimmed) : null;
      if (recValue !== null && (!Number.isInteger(recValue) || recValue < 1)) {
        setCreateError("Периодичность повторения — целое положительное число дней.");
        return;
      }
      if (!newDueAt || !Number.isFinite(new Date(newDueAt).getTime())) {
        setCreateError("Укажите корректный срок выполнения.");
        return;
      }
      const dueIso = new Date(newDueAt).toISOString();
      setCreateError(null);
      createTaskMutation.mutate({
        branch_id: targetBranch,
        maintenance_type_id: targetType,
        title: newTitle.trim(),
        assigned_user_id: targetUser,
        contractor_id: newContractorId || null,
        due_at: dueIso,
        status: "planned",
        recurrence_days: recValue,
        custom_values: customValidation.values,
      });
    },
    [
      activeTaskFields,
      branchParam,
      branches,
      createTaskMutation,
      maintenanceTypes,
      newAssignedUserId,
      newBranchId,
      newContractorId,
      newCustomDraft,
      newDueAt,
      newRecurrenceDays,
      newTitle,
      newTypeId,
      user,
    ],
  );

  const handleSaveTaskCustomValues = useCallback(
    async (values: CustomValueSchema[]) => {
      if (!selectedTask) {
        return;
      }
      const updated = await saveTaskCustomValues(
        client,
        selectedTask.id,
        normalizeEtag(selectedTask.version),
        values,
      );
      setSelectedTask(updated);
      await invalidateTasks();
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "task-custom-values", { taskId: selectedTask.id }),
      });
    },
    [client, invalidateTasks, queryClient, scope, selectedTask],
  );

  const tasks = useMemo(() => tasksQuery.data?.items ?? [], [tasksQuery.data?.items]);
  const unreadNotifications = (notificationsQuery.data?.items ?? []).filter(
    (n) => n.read_at === null,
  );
  const groupedByDate = useMemo(() => {
    const map = new Map<string, TaskSchema[]>();
    for (const task of tasks) {
      const existing = map.get(task.occurrence_date) ?? [];
      existing.push(task);
      map.set(task.occurrence_date, existing);
    }
    return Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [tasks]);

  if (!user) {
    return null;
  }

  const canCreateOrEditTask = canWriteTasks(user.role_code);
  const canEditTaskCustom = canWriteTaskCustomValues(user.role_code);
  const createBranch = branchesById.get(newBranchId || branchParam || branches[0]?.id || "");
  const assignableUsers = (assignableUsersQuery.data ?? []).filter(candidate => candidate.active && createBranch
    && (candidate.role_code === "network_owner" ? candidate.network_id === user.network_id
      : candidate.role_code === "engineer" ? candidate.network_id === user.network_id && candidate.branch_ids.includes(createBranch.id)
      : candidate.primary_branch_id === createBranch.id));

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Эксплуатация</h1>
          <p className="page-subtitle">
            Плановые и аварийные работы, календарь обслуживания и журнал выполнения.
          </p>
        </div>

      </div>
      {canCreateOrEditTask && <div className="maintenance-view-tabs">
        <button className={`maintenance-view-card ${!isCreateOpen ? "is-active" : ""}`} aria-label="Список работ" aria-pressed={!isCreateOpen}
          onClick={() => { setIsCreateOpen(false); setSelectedTask(null); }}><strong>Список работ</strong><span>Плановые работы и работы по заявкам</span></button>
        <button className={`maintenance-view-card ${isCreateOpen ? "is-active" : ""}`} aria-label="Создать работу" aria-pressed={isCreateOpen}
          onClick={() => { setNewBranchId(branchParam || branches[0]?.id || ""); setNewTypeId(maintenanceTypes[0]?.id || ""); setNewAssignedUserId(user.id); setCreateError(null); setSelectedTask(null); setIsCreateOpen(true); }}><strong>Создать работу</strong><span>ОПС, исполнитель и срок выполнения</span></button>
      </div>}

      {!isCreateOpen && unreadNotifications.length > 0 ? (
        <section className="surface-card" aria-label="Срочные напоминания ТО">
          <details className="maintenance-reminders" open={unreadNotifications.length <= 3}>
          <summary className="details-summary">Напоминания по срокам работ ({unreadNotifications.length})</summary>
          <div className="demo-user-list">
            {unreadNotifications.map((notif) => (
              <div key={notif.id} className="notification-item notification-item-unread">
                <div className="feature-header" style={{ marginBottom: 0 }}>
                  <StatusBadge tone={notif.kind === "overdue" ? "danger" : "warning"}>
                    {notif.kind === "overdue" ? "Просрочено" : "Наступает срок"} ·{" "}
                    {formatRuDate(notif.occurrence_date)}
                  </StatusBadge>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={markNotifReadMutation.isPending}
                    onClick={() => {
                      markNotifReadMutation.mutate({ id: notif.id, version: notif.version });
                    }}
                  >
                    Отметить прочитанным
                  </button>
                </div>
              </div>
            ))}
          </div>
          </details>
        </section>
      ) : null}

      {isCreateOpen && canCreateOrEditTask ? (
        <section className="surface-card" aria-labelledby="create-task-heading">
          <h2 id="create-task-heading" className="card-title">
            Новая регламентная работа
          </h2>
          <form onSubmit={handleCreateSubmit} noValidate>
            <div className="form-grid">
              <div className="field-group">
                <label htmlFor="task-branch" className="field-label">
                  Отделение *
                </label>
                <SearchableSelect id="task-branch" value={newBranchId || branchParam || branches[0]?.id || ""}
 options={branches.map(branch => ({ value: branch.id, label: `${branch.postal_code} · ${branch.address}` }))}
 onChange={value => { setNewBranchId(value); setNewAssignedUserId(user.id); }} />
              </div>

              <div className="field-group">
                <label htmlFor="task-type" className="field-label">
                  Вид обслуживания *
                </label>
                <SelectField
                  id="task-type"
                  className="field-select"
                  value={newTypeId || maintenanceTypes[0]?.id || ""}
                  onChange={(event) => {
                    setNewTypeId(event.target.value);
                  }}
                >
                  {maintenanceTypes
                    .filter((mt) => mt.active)
                    .map((mt) => (
                      <option key={mt.id} value={mt.id}>
                        {mt.name}
                      </option>
                    ))}
                </SelectField>
              </div>

              <div className="field-group">
                <label htmlFor="task-title" className="field-label">
                  Наименование работы *
                </label>
                <input
                  id="task-title"
                  className="field-input"
                  value={newTitle}
                  onChange={(event) => {
                    setNewTitle(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="task-assignee" className="field-label">
                  Ответственный *
                </label>
                <SelectField
                  id="task-assignee"
                  className="field-select"
                  value={newAssignedUserId || user.id}
                  onChange={(event) => {
                    setNewAssignedUserId(event.target.value);
                  }}
                >
                  <option value={user.id}>{user.display_name} (текущий пользователь)</option>
                  {assignableUsers
                    .filter((u) => u.id !== user.id && u.active)
                    .map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.display_name}
                      </option>
                    ))}
                </SelectField>
                <small className="field-hint">Для согласования стоимости назначьте инженера, закреплённого за выбранным ОПС.</small>
              </div>

              <div className="field-group">
                <label htmlFor="task-contractor" className="field-label">
                  Подрядчик
                </label>
                <SelectField
                  id="task-contractor"
                  className="field-select"
                  value={newContractorId}
                  onChange={(event) => {
                    setNewContractorId(event.target.value);
                  }}
                >
                  <option value="">Внутренними силами</option>
                  {contractors.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </SelectField>
              </div>

              <div className="field-group">
                <label htmlFor="task-due" className="field-label">
                  Срок выполнения *
                </label>
                <input
                  id="task-due"
                  type="datetime-local"
                  className="field-input"
                  value={newDueAt}
                  onChange={(event) => {
                    setNewDueAt(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="task-recurrence" className="field-label">
                  Повторять каждые (дн.)
                </label>
                <input
                  id="task-recurrence"
                  type="number"
                  min={1}
                  className="field-input"
                  value={newRecurrenceDays}
                  onChange={(event) => {
                    setNewRecurrenceDays(event.target.value);
                  }}
                />
              </div>
            </div>

            {activeTaskFields.length > 0 ? (
              <div style={{ marginBottom: 16 }}>
                <h3 className="card-title">Дополнительные параметры работы</h3>
                <DynamicCustomFieldInputs
                  definitions={activeTaskFields}
                  draft={newCustomDraft}
                  fieldErrors={newCustomErrors}
                  idPrefix="create-task-cf"
                  onChange={handleNewCustomChange}
                />
              </div>
            ) : null}

            {createError ? (
              <div className="alert-box alert-danger" role="alert">
                {createError}
              </div>
            ) : null}

            <div className="button-row">
              <button
                type="submit"
                className="action-button"
                disabled={createTaskMutation.isPending}
              >
                {createTaskMutation.isPending ? "Создание…" : "Сохранить работу"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsCreateOpen(false);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <div hidden={isCreateOpen}>
      <section className="surface-card" aria-label="Фильтры и режим отображения работ">
        <div className="tab-row">
          <button
            type="button"
            className={viewMode === "list" ? "tab-button tab-button-active" : "tab-button"}
            onClick={() => {
              updateParams({ view: "list" });
            }}
          >
            Таблица
          </button>
          <button
            type="button"
            className={viewMode === "calendar" ? "tab-button tab-button-active" : "tab-button"}
            onClick={() => {
              updateParams({ view: "calendar" });
            }}
          >
            Календарь ({monthParam}, {MAINTENANCE_CALENDAR_TIMEZONE})
          </button>
        </div>

        <div className="filter-grid">
          <div className="field-group">
            <label htmlFor="maint-filter-branch" className="field-label">
              Отделение
            </label>
            <SearchableSelect id="maint-filter-branch" value={branchParam}
 options={[{ value: "", label: "Все отделения" }, ...branches.map(branch => ({ value: branch.id, label: `${branch.postal_code} · ${branch.address}` }))]}
 onChange={value => updateParams({ branch_id: value || null })} />
          </div>

          <div className="field-group">
            <label htmlFor="maint-filter-status" className="field-label">
              Статус
            </label>
            <SelectField
              id="maint-filter-status"
              className="field-select"
              value={statusParam}
              onChange={(event) => {
                updateParams({ status: event.target.value || null });
              }}
            >
              <option value="">Все статусы</option>
              {(Object.entries(TASK_STATUS_LABELS) as Array<[TaskSchema["status"], string]>).map(
                ([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ),
              )}
            </SelectField>
          </div>

          <div className="field-group">
            <label htmlFor="maint-filter-from" className="field-label">
              Период с
            </label>
            <input
              id="maint-filter-from"
              type="date"
              className="field-input"
              value={fromParam}
              onChange={(event) => {
                updateParams({ from: event.target.value || null });
              }}
            />
          </div>

          <div className="field-group">
            <label htmlFor="maint-filter-to" className="field-label">
              Период по
            </label>
            <input
              id="maint-filter-to"
              type="date"
              className="field-input"
              value={toParam}
              onChange={(event) => {
                updateParams({ to: event.target.value || null });
              }}
            />
          </div>
        </div>

        {viewMode === "calendar" ? (
          <div>
            <div className="button-row" style={{ marginTop: 12 }}>
              <button
                type="button"
                className="secondary-button"
                disabled={!calendarNav.valid}
                onClick={() => {
                  if (calendarNav.prevMonth) {
                    updateParams({ month: calendarNav.prevMonth, from: null, to: null });
                  }
                }}
              >
                Предыдущий месяц
              </button>
              <span className="status-badge status-info">
                Месяц календаря ({MAINTENANCE_CALENDAR_TIMEZONE}): {monthParam}
              </span>
              <button
                type="button"
                className="secondary-button"
                disabled={!calendarNav.valid}
                onClick={() => {
                  if (calendarNav.nextMonth) {
                    updateParams({ month: calendarNav.nextMonth, from: null, to: null });
                  }
                }}
              >
                Следующий месяц
              </button>
            </div>
            <p className="meta-note" style={{ marginTop: 8 }}>
              Границы месяца календаря и фильтров периода применяются в часовом поясе{" "}
              {MAINTENANCE_CALENDAR_TIMEZONE} [с, по), не по локальному времени отделения.
            </p>
          </div>
        ) : null}
      </section>

      {effectiveRangeState.error ? (
        <section className="surface-card" aria-label="Ошибка фильтра периода">
          <div className="alert-box alert-danger" role="alert">
            <span>{effectiveRangeState.error}</span>
            <div className="state-actions">
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  updateParams({ month: null, from: null, to: null });
                }}
              >
                Сбросить период
              </button>
            </div>
          </div>
        </section>
      ) : tasksQuery.isPending ? (
        <LoadingState title="Загрузка работ" description="Получаем график обслуживания…" />
      ) : tasksQuery.isError ? (
        <ErrorState
          error={tasksQuery.error}
          title="Не удалось загрузить список работ"
          onRetry={() => {
            void tasksQuery.refetch();
          }}
        />
      ) : tasks.length === 0 ? (
        <EmptyState
          title="Работы не найдены"
          description="На выбранный период или фильтр регламентные работы не запланированы."
        />
      ) : viewMode === "calendar" ? (
        <section className="surface-card" aria-label="Календарь обслуживания">
          <div className="demo-user-list">
            {groupedByDate.map(([dateKey, dayTasks]) => (
              <div key={dateKey} className="notification-item">
                <strong>{formatRuDate(dateKey)}</strong>
                {dayTasks.map((task) => {
                  const branch = branchesById.get(task.branch_id);
                  return (
                    <div key={task.id} className="feature-header" style={{ marginBottom: 0 }}>
                      <span>
                        {branch ? `${branch.postal_code} · ` : ""}
                        {task.title} ({TASK_STATUS_LABELS[task.status]})
                      </span>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => {
                          if (task.workflow_request_id && user.role_code === "network_owner") { navigate(`/maintenance/work/${task.workflow_request_id}`); return; }
                          setSelectedTask(task);
                          setEditTitle(task.title);
                          setEditStatus(
                            task.status === "completed" ? "in_progress" : task.status,
                          );
                          setEditDueAt(task.due_at.slice(0, 16));
                          setEditError(null);
                          setCompleteError(null);
                        }}
                      >
                        Открыть карточку
                      </button>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </section>
      ) : (
        <section className="surface-card" aria-label="Список работ">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Работа</th>
                  <th>Отделение</th>
                  <th>Вид</th>
                  <th>Подрядчик</th>
                  <th>Срок</th>
                  <th>Статус</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map((task) => {
                  const branch = branchesById.get(task.branch_id);
                  const mt = typesById.get(task.maintenance_type_id);
                  const contractor = task.contractor_id
                    ? contractorsById.get(task.contractor_id)
                    : undefined;
                  return (
                    <tr key={task.id}>
                      <td className="wrap-text">{task.title}</td>
                      <td>{branch ? branch.postal_code : "Отделение"}</td>
                      <td>{mt ? mt.name : "ТО"}</td>
                      <td>{contractor ? contractor.name : "Собственные силы"}</td>
                      <td>{formatRuDateTime(task.due_at)}</td>
                      <td>
                        <WorkflowStatus status={task.workflow_status ?? task.status}>
                          {task.workflow_status ? WORK_LABELS[task.workflow_status as keyof typeof WORK_LABELS] : TASK_STATUS_LABELS[task.status]}
                        </WorkflowStatus>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => {
                            if (task.workflow_request_id && user.role_code === "network_owner") { navigate(`/maintenance/work/${task.workflow_request_id}`); return; }
                          setSelectedTask(task);
                            setEditTitle(task.title);
                            setEditStatus(
                              task.status === "completed" ? "in_progress" : task.status,
                            );
                            setEditDueAt(task.due_at.slice(0, 16));
                            setEditError(null);
                            setEditStaleConflict(false);
                            setCompleteError(null);
                            setCompleteStaleConflict(false);
                          }}
                        >
                          Открыть карточку
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {!tasksQuery.isPending && !tasksQuery.isError && (tasksQuery.data?.total ?? 0) > 0 ? (
        <Pagination page={page} totalPages={Math.max(1, Math.ceil((tasksQuery.data?.total ?? 0) / 50))}
          total={tasksQuery.data?.total} onPageChange={value => updateParams({ page: String(value) })} />
      ) : null}

      {selectedTask ? (
        <div>
          <section className="surface-card" aria-labelledby="selected-task-heading">
            <div className="feature-header">
              <div>
                <h2 ref={taskHeadingRef} tabIndex={-1} id="selected-task-heading" className="card-title">
                  Карточка работы: {selectedTask.title}
                </h2>
                <p className="meta-note">
                  Версия: {selectedTask.version} · Срок: {formatRuDateTime(selectedTask.due_at)}
                </p>
              </div>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setSelectedTask(null);
                }}
              >
                Закрыть карточку
              </button>
            </div>

            {canCreateOrEditTask && selectedTask.status !== "completed" ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  if (!editTitle.trim()) {
                    setEditError("Укажите наименование работы.");
                    return;
                  }
                  const dueIso =
                    editDueAt.length === 16 ? `${editDueAt}:00Z` : selectedTask.due_at;
                  updateTaskMutation.mutate({
                    task: selectedTask,
                    payload: {
                      title: editTitle.trim(),
                      status: editStatus,
                      due_at: dueIso,
                    },
                  });
                }}
                noValidate
                style={{ marginBottom: 16 }}
              >
                <div className="form-grid">
                  <div className="field-group">
                    <label htmlFor="edit-task-title" className="field-label">
                      Наименование *
                    </label>
                    <input
                      id="edit-task-title"
                      className="field-input"
                      value={editTitle}
                      onChange={(event) => {
                        setEditTitle(event.target.value);
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="edit-task-status" className="field-label">
                      Статус
                    </label>
                    <SelectField
                      id="edit-task-status"
                      className="field-select"
                      value={editStatus}
                      onChange={(event) => {
                        setEditStatus(event.target.value as TaskPatchSchema["status"]);
                      }}
                    >
                      <option value="planned">Запланирована</option>
                      <option value="in_progress">В работе</option>
                      <option value="cancelled">Отменена</option>
                    </SelectField>
                  </div>
                </div>
                {editError ? (
                  <div className="alert-box alert-danger" role="alert">
                    <span>{editError}</span>
                    {editStaleConflict ? (
                      <div className="state-actions">
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={async () => {
                            setEditStaleConflict(false);
                            setEditError(null);
                            await tasksQuery.refetch();
                          }}
                        >
                          Обновить работу
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                <button
                  type="submit"
                  className="secondary-button"
                  disabled={updateTaskMutation.isPending}
                >
                  Сохранить изменения работы
                </button>
              </form>
            ) : null}

            {canCompleteTask(user.role_code, selectedTask, user.id) ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  if (completeTaskMutation.isPending) {
                    return;
                  }
                  if (!completeOutcome.trim() || !completeNote.trim()) {
                    setCompleteError("Укажите итог и комментарий о выполненной работе.");
                    return;
                  }
                  const performedIso =
                    completePerformedAt.length === 16
                      ? `${completePerformedAt}:00Z`
                      : completePerformedAt;
                  setCompleteError(null);
                  completeTaskMutation.mutate({
                    task: selectedTask,
                    payload: {
                      performed_at: performedIso,
                      outcome: completeOutcome.trim(),
                      note: completeNote.trim(),
                    },
                  });
                }}
                noValidate
              >
                <h3 className="card-title">Отметка о выполнении и запись в журнал</h3>
                <div className="form-grid">
                  <div className="field-group">
                    <label htmlFor="complete-performed-at" className="field-label">
                      Дата выполнения *
                    </label>
                    <input
                      id="complete-performed-at"
                      type="datetime-local"
                      className="field-input"
                      value={completePerformedAt}
                      onChange={(event) => {
                        setCompletePerformedAt(event.target.value);
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="complete-outcome" className="field-label">
                      Итог *
                    </label>
                    <input
                      id="complete-outcome"
                      className="field-input"
                      value={completeOutcome}
                      onChange={(event) => {
                        setCompleteOutcome(event.target.value);
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="complete-note" className="field-label">
                      Описание выполненных работ *
                    </label>
                    <input
                      id="complete-note"
                      className="field-input"
                      value={completeNote}
                      onChange={(event) => {
                        setCompleteNote(event.target.value);
                      }}
                    />
                  </div>
                </div>
                {completeError ? (
                  <div className="alert-box alert-danger" role="alert">
                    <span>{completeError}</span>
                    {completeStaleConflict ? (
                      <div className="state-actions">
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={async () => {
                            setCompleteStaleConflict(false);
                            setCompleteError(null);
                            await tasksQuery.refetch();
                          }}
                        >
                          Обновить данные работы
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                <button
                  type="submit"
                  className="action-button"
                  disabled={completeTaskMutation.isPending}
                >
                  {completeTaskMutation.isPending ? "Сохранение…" : "Завершить работу"}
                </button>
              </form>
            ) : null}
          </section>

          <DynamicCustomFieldsSection
            title="Дополнительные параметры работы"
            definitions={activeTaskFields}
            initialValues={taskValuesQuery.data?.values ?? []}
            canEdit={canEditTaskCustom}
            isSaving={false}
            onSave={handleSaveTaskCustomValues}
            onReload={async () => {
              await invalidateTasks();
              await taskValuesQuery.refetch();
            }}
          />

          <section className="surface-card" aria-labelledby="task-logs-heading">
            <h2 id="task-logs-heading" className="card-title">
              Журнал выполнения работы
            </h2>
            {taskLogsQuery.isPending ? (
              <LoadingState title="Загрузка журнала" description="Получаем записи о выполнении…" />
            ) : taskLogsQuery.isError ? (
              <ErrorState
                error={taskLogsQuery.error}
                title="Не удалось загрузить журнал работы"
                onRetry={() => {
                  void taskLogsQuery.refetch();
                }}
              />
            ) : (taskLogsQuery.data?.items ?? []).length === 0 ? (
              <p className="page-subtitle">Записей в журнале по этой работе пока нет.</p>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Дата выполнения</th>
                      <th>Итог</th>
                      <th>Комментарий</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(taskLogsQuery.data?.items ?? []).map((log) => (
                      <tr key={log.id}>
                        <td>{formatRuDateTime(log.performed_at)}</td>
                        <td>{log.outcome}</td>
                        <td className="wrap-text">{log.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : null}
      </div>
    </div>
  );
}
