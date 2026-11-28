import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";

import {
  ApiClientError,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";
import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { getRoleLabel, ROLE_LABELS, type RoleCode } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { fetchAllBranches, fetchRegions } from "../branches/branchesApi";
import {
  createUser,
  fetchUsers,
  updateUser,
  type UserCreateSchema,
  type UserPatchSchema,
  type UserSchema,
} from "./adminApi";

interface UsersTabProps {
  scope: QueryScopeContext;
}

interface UserDraft {
  display_name: string;
  role_code: RoleCode;
  region_ids: string[];
  branch_ids: string[];
  active: boolean;
}

const EMPTY_USER_DRAFT: UserDraft = {
  display_name: "",
  role_code: "employee",
  region_ids: [],
  branch_ids: [],
  active: true,
};

function isRegionalRole(role: RoleCode): boolean {
  return role === "maintenance" || role === "regional_manager";
}

function isGlobalRole(role: RoleCode): boolean {
  return role === "manager" || role === "admin";
}

function toggleId(list: readonly string[], id: string): string[] {
  return list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
}

export function UsersTab({ scope }: UsersTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<UserSchema | null>(null);
  const [draft, setDraft] = useState<UserDraft>(EMPTY_USER_DRAFT);
  const [formError, setFormError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState(false);
  const attemptRef = useRef(createMutationAttempt());

  const queryKey = useMemo(() => scopedQueryKey(scope, "admin-users"), [scope]);

  const usersQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchUsers(client, signal),
  });

  const regionsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "regions", { all: true }),
    queryFn: ({ signal }) => fetchRegions(client, undefined, signal),
  });

  const branchesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal),
  });

  const regionsById = useMemo(
    () => new Map((regionsQuery.data?.items ?? []).map((item) => [item.id, item])),
    [regionsQuery.data?.items],
  );
  const branchesById = useMemo(
    () => new Map((branchesQuery.data?.items ?? []).map((item) => [item.id, item])),
    [branchesQuery.data?.items],
  );

  const createMutation = useMutation({
    mutationFn: (payload: UserCreateSchema) =>
      createUser(client, payload, attemptRef.current.key),
    onSuccess: async () => {
      attemptRef.current.reset();
      setFormError(null);
      setIsFormOpen(false);
      setDraft(EMPTY_USER_DRAFT);
      await queryClient.invalidateQueries({ queryKey });
    },
    onError: (error) => {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось создать учётную запись.",
      );
    },
  });

  const updateMutation = useMutation({
    mutationFn: (params: { user: UserSchema; payload: UserPatchSchema }) =>
      updateUser(
        client,
        params.user.id,
        normalizeEtag(params.user.version),
        params.payload,
      ),
    onSuccess: async () => {
      setFormError(null);
      setStaleConflict(false);
      setEditingUser(null);
      setIsFormOpen(false);
      setDraft(EMPTY_USER_DRAFT);
      await queryClient.invalidateQueries({ queryKey });
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setStaleConflict(true);
        setFormError(
          "Профиль пользователя был изменён другим администратором (412). Черновик сохранён: обновите список.",
        );
        return;
      }
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось обновить учётную запись.",
      );
    },
  });

  const handleSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!draft.display_name.trim()) {
        setFormError("Укажите отображаемое имя пользователя.");
        return;
      }
      if (draft.role_code === "employee" && draft.branch_ids.length === 0) {
        setFormError("Для роли сотрудника выберите хотя бы одно отделение.");
        return;
      }
      if (isRegionalRole(draft.role_code) && draft.region_ids.length === 0) {
        setFormError("Выберите хотя бы один регион для области доступа.");
        return;
      }
      setFormError(null);
      const normalizedPayload: UserCreateSchema = {
        display_name: draft.display_name.trim(),
        role_code: draft.role_code,
        branch_ids: draft.role_code === "employee" ? draft.branch_ids : [],
        region_ids: isRegionalRole(draft.role_code) ? draft.region_ids : [],
        active: draft.active,
      };
      if (editingUser) {
        updateMutation.mutate({ user: editingUser, payload: normalizedPayload });
      } else {
        createMutation.mutate(normalizedPayload);
      }
    },
    [createMutation, draft, editingUser, updateMutation],
  );

  const users = usersQuery.data?.items ?? [];
  const regions = regionsQuery.data?.items ?? [];
  const branches = branchesQuery.data?.items ?? [];

  return (
    <div>
      <section className="surface-card">
        <div className="feature-header">
          <div>
            <h2 className="card-title">Учётные записи и области доступа</h2>
            <p className="page-subtitle">
              Изменение роли, области доступа или блокировка пользователя аннулирует его текущие сессии.
            </p>
          </div>
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setEditingUser(null);
              setDraft(EMPTY_USER_DRAFT);
              setFormError(null);
              setStaleConflict(false);
              setIsFormOpen((open) => !open);
            }}
          >
            {isFormOpen && !editingUser ? "Скрыть форму" : "Добавить пользователя"}
          </button>
        </div>

        {isFormOpen ? (
          <form onSubmit={handleSubmit} noValidate>
            <div className="form-grid">
              <div className="field-group">
                <label htmlFor="user-name" className="field-label">
                  Имя пользователя *
                </label>
                <input
                  id="user-name"
                  className="field-input"
                  value={draft.display_name}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, display_name: val }));
                  }}
                />
              </div>
              <div className="field-group">
                <label htmlFor="user-role" className="field-label">
                  Роль *
                </label>
                <select
                  id="user-role"
                  className="field-select"
                  value={draft.role_code}
                  onChange={(event) => {
                    const nextRole = event.target.value as RoleCode;
                    setDraft((prev) => ({
                      ...prev,
                      role_code: nextRole,
                      region_ids: isRegionalRole(nextRole) ? prev.region_ids : [],
                      branch_ids: nextRole === "employee" ? prev.branch_ids : [],
                    }));
                  }}
                >
                  {(Object.entries(ROLE_LABELS) as Array<[RoleCode, string]>).map(
                    ([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ),
                  )}
                </select>
              </div>
              <div className="field-group">
                <span className="field-label">Состояние</span>
                <label className="field-checkbox-row">
                  <input
                    type="checkbox"
                    className="field-checkbox"
                    checked={draft.active}
                    onChange={(event) => {
                      const checked = event.target.checked;
                      setDraft((prev) => ({ ...prev, active: checked }));
                    }}
                  />
                  <span>Учётная запись активна</span>
                </label>
              </div>
            </div>

            {isGlobalRole(draft.role_code) ? (
              <p className="page-subtitle">Область доступа: вся сеть отделений.</p>
            ) : isRegionalRole(draft.role_code) ? (
              <div className="field-group" style={{ marginBottom: 16 }}>
                <span className="field-label">Регионы в области доступа *</span>
                <div className="compact-checkbox-list">
                  {regions.map((region) => (
                    <label key={region.id} className="field-checkbox-row">
                      <input
                        type="checkbox"
                        className="field-checkbox"
                        checked={draft.region_ids.includes(region.id)}
                        onChange={() => {
                          setDraft((prev) => ({
                            ...prev,
                            region_ids: toggleId(prev.region_ids, region.id),
                          }));
                        }}
                      />
                      <span>{region.name}</span>
                    </label>
                  ))}
                </div>
              </div>
            ) : (
              <div className="field-group" style={{ marginBottom: 16 }}>
                <span className="field-label">Отделения в области доступа *</span>
                <div className="compact-checkbox-list">
                  {branches.map((branch) => (
                    <label key={branch.id} className="field-checkbox-row">
                      <input
                        type="checkbox"
                        className="field-checkbox"
                        checked={draft.branch_ids.includes(branch.id)}
                        onChange={() => {
                          setDraft((prev) => ({
                            ...prev,
                            branch_ids: toggleId(prev.branch_ids, branch.id),
                          }));
                        }}
                      />
                      <span className="wrap-text">
                        {branch.postal_code} · {branch.address}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            {formError ? (
              <div className="alert-box alert-danger" role="alert">
                <span>{formError}</span>
                {staleConflict ? (
                  <div className="state-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={async () => {
                        setStaleConflict(false);
                        setFormError(null);
                        const refreshed = await usersQuery.refetch();
                        const latest = refreshed.data?.items.find((u) => u.id === editingUser?.id);
                        if (latest) {
                          setEditingUser(latest);
                        }
                      }}
                    >
                      Обновить список
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="button-row">
              <button
                type="submit"
                className="action-button"
                disabled={createMutation.isPending || updateMutation.isPending}
              >
                {editingUser ? "Сохранить изменения" : "Создать пользователя"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsFormOpen(false);
                  setEditingUser(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {usersQuery.isPending ? (
        <LoadingState title="Загрузка пользователей" description="Получаем учётные записи…" />
      ) : usersQuery.isError ? (
        <ErrorState
          error={usersQuery.error}
          title="Не удалось загрузить пользователей"
          onRetry={() => {
            void usersQuery.refetch();
          }}
        />
      ) : users.length === 0 ? (
        <EmptyState title="Пользователи не найдены" description="Создайте первого пользователя." />
      ) : (
        <section className="surface-card">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Пользователь</th>
                  <th>Роль</th>
                  <th>Область доступа</th>
                  <th>Статус</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {users.map((item) => {
                  let scopeText = "Вся доступная сеть";
                  if (item.role_code === "employee") {
                    const labels = item.branch_ids.map((id) => {
                      const b = branchesById.get(id);
                      return b ? b.postal_code : "Отделение";
                    });
                    scopeText = labels.length > 0 ? labels.join(", ") : "Не задана";
                  } else if (isRegionalRole(item.role_code)) {
                    const labels = item.region_ids.map(
                      (id) => regionsById.get(id)?.name ?? "Регион",
                    );
                    scopeText = labels.length > 0 ? labels.join(", ") : "Не задана";
                  }
                  return (
                    <tr key={item.id}>
                      <td className="wrap-text">{item.display_name}</td>
                      <td>{getRoleLabel(item.role_code)}</td>
                      <td className="wrap-text">{scopeText}</td>
                      <td>
                        <StatusBadge tone={item.active ? "success" : "danger"}>
                          {item.active ? "Активен" : "Отключён"}
                        </StatusBadge>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => {
                            setEditingUser(item);
                            setDraft({
                              display_name: item.display_name,
                              role_code: item.role_code,
                              region_ids: [...item.region_ids],
                              branch_ids: [...item.branch_ids],
                              active: item.active,
                            });
                            setFormError(null);
                            setStaleConflict(false);
                            setIsFormOpen(true);
                          }}
                        >
                          Настроить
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
    </div>
  );
}
