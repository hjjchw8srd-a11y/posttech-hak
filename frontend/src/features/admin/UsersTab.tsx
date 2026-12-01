import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";

import {
  ApiClientError,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";
import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { getRoleLabel } from "../../shared/lib/roles";
import { ConfirmDeleteDialog } from "../../shared/ui/ConfirmDeleteDialog";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { fetchAllBranches } from "../branches/branchesApi";
import {
  archiveUser,
  createUser,
  fetchUsers,
  updateUser,
  type UserCreateSchema,
  type UserListSchema,
  type UserPatchSchema,
  type UserSchema,
} from "./adminApi";

interface UsersTabProps {
  scope: QueryScopeContext;
}

interface UserDraft {
  display_name: string;
  branchIds: string[];
  role: "employee" | "engineer";
  active: boolean;
}

const EMPTY_USER_DRAFT: UserDraft = {
  display_name: "",
  branchIds: [],
  role: "employee",
  active: true,
};

export function UsersTab({ scope }: UsersTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<UserSchema | null>(null);
  const [resettingPassword, setResettingPassword] = useState(false);
  const [draft, setDraft] = useState<UserDraft>(EMPTY_USER_DRAFT);
  const [formError, setFormError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState(false);
  const [userToDelete, setUserToDelete] = useState<UserSchema | null>(null);
  const [deleteNotice, setDeleteNotice] = useState<string | null>(null);
  const attemptRef = useRef(createMutationAttempt());

  const queryKey = useMemo(() => scopedQueryKey(scope, "admin-users"), [scope]);

  const usersQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchUsers(client, signal),
  });

  const branchesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal),
  });

  const branchesById = useMemo(
    () => new Map((branchesQuery.data?.items ?? []).map((item) => [item.id, item])),
    [branchesQuery.data?.items],
  );

  const createMutation = useMutation({
    gcTime: 0,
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

  const resetPasswordMutation = useMutation({
    gcTime: 0,
    mutationFn: ({ user, login, password }: { user: UserSchema; login: string; password: string }) =>
      client.request<UserSchema>({
        method: "PUT", path: `/users/${user.id}/credentials`, ifMatch: normalizeEtag(user.version),
        body: { login, temporary_password: password },
      }),
    onSuccess: async () => {
      setIsFormOpen(false);
      setEditingUser(null);
      setResettingPassword(false);
      setDraft(EMPTY_USER_DRAFT);
      await queryClient.invalidateQueries({ queryKey });
    },
    onError: (error) => {
      setStaleConflict(error instanceof ApiClientError && error.kind === "precondition");
      setFormError(error instanceof ApiClientError ? error.message : "Не удалось выдать пароль.");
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
          "Профиль пользователя был изменён в другой сессии (412). Черновик сохранён: обновите список.",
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

  const deleteMutation = useMutation({
    mutationFn: (user: UserSchema) => archiveUser(client, user.id, user.version),
    onSuccess: async (_, user) => {
      setUserToDelete(null);
      setDeleteNotice(`Учётная запись «${user.display_name}» удалена.`);
      if (editingUser?.id === user.id) {
        setEditingUser(null);
        setResettingPassword(false);
        setIsFormOpen(false);
        setDraft(EMPTY_USER_DRAFT);
        setFormError(null);
        setStaleConflict(false);
      }
      queryClient.setQueryData<UserListSchema>(queryKey, (list) => {
        if (!list) return list;
        const items = list.items.filter((item) => item.id !== user.id);
        return { ...list, items, total: list.total - (list.items.length - items.length) };
      });
      await Promise.all(
        ["admin-users", "assignable-users", "branch-responsibility", "request-assignees"].map(
          (entity) => queryClient.invalidateQueries({ queryKey: scopedQueryKey(scope, entity).slice(0, 3) }),
        ),
      );
    },
    onError: (error) => {
      if (deleteTargetChanged(error)) void usersQuery.refetch();
    },
  });

  const handleSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const needsPassword = !editingUser || resettingPassword;
      const values = new FormData(event.currentTarget);
      const login = String(values.get("login") ?? "").trim();
      const password = String(values.get("temporary_password") ?? "");
      if (needsPassword && !/^[a-z0-9][a-z0-9._-]{2,63}$/i.test(login)) {
        setFormError("Укажите логин из 3–64 латинских букв, цифр, точек, подчёркиваний или дефисов.");
        return;
      }
      if (needsPassword && (password.length < 15 || !password.trim())) {
        setFormError("Временный пароль должен содержать от 15 символов.");
        return;
      }
      setFormError(null);
      if (editingUser && resettingPassword) {
        void resetPasswordMutation.mutateAsync({ user: editingUser, login, password })
          .catch(() => undefined).finally(resetPasswordMutation.reset);
        return;
      }
      if (!draft.display_name.trim()) {
        setFormError("Укажите отображаемое имя пользователя.");
        return;
      }
      if (draft.branchIds.length === 0) {
        setFormError("Выберите отделение для назначения.");
        return;
      }
      const profile = {
        display_name: draft.display_name.trim(),
        role_code: draft.role,
        branch_ids: draft.branchIds,
        region_ids: [],
        active: draft.active,
      };
      if (editingUser) {
        updateMutation.mutate({ user: editingUser, payload: profile });
      } else {
        void createMutation.mutateAsync({ ...profile, login, temporary_password: password })
          .catch(() => undefined).finally(createMutation.reset);
      }
    },
    [createMutation, draft, editingUser, resetPasswordMutation, resettingPassword, updateMutation],
  );

  const users = usersQuery.data?.items.filter((item) => item.role_code !== "network_owner") ?? [];
  const branches = branchesQuery.data?.items ?? [];
  const deleteConflict = deleteTargetChanged(deleteMutation.error);

  return (
    <div>
      {deleteNotice ? <p className="alert-box alert-success" role="status">{deleteNotice}</p> : null}
      {userToDelete ? (
        <ConfirmDeleteDialog
          title={`Удалить учётную запись «${userToDelete.display_name}»?`}
          description="Пользователь потеряет доступ, а его текущие сессии завершатся. История действий сохранится."
          confirmLabel="Подтвердить удаление"
          pending={deleteMutation.isPending}
          disableConfirm={deleteConflict}
          onCancel={() => setUserToDelete(null)}
          onConfirm={() => deleteMutation.mutate(userToDelete)}
        >
          {deleteMutation.error ? (
            <p className="alert-box alert-danger" role="alert">
              {deleteConflict
                ? "Учётная запись изменилась или уже удалена. Закройте окно и проверьте список."
                : deleteMutation.error.message}
            </p>
          ) : null}
        </ConfirmDeleteDialog>
      ) : null}
      <section className="surface-card">
        <div className="feature-header">
          <div>
            <h2 className="card-title">Сотрудники сети</h2>
            <p className="page-subtitle">
              Смена отделения или блокировка сотрудника аннулирует его текущие сессии.
            </p>
          </div>
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setEditingUser(null);
              setResettingPassword(false);
              setDraft(EMPTY_USER_DRAFT);
              setFormError(null);
              setStaleConflict(false);
              setIsFormOpen((open) => !open);
            }}
          >
            {isFormOpen && !editingUser ? "Скрыть форму" : "Добавить сотрудника"}
          </button>
        </div>

        {isFormOpen ? (
          <form key={editingUser?.id ?? "new"} onSubmit={handleSubmit}
            onChange={() => { if (!editingUser) attemptRef.current.reset(); }} noValidate>
            {!editingUser || resettingPassword ? (
              <div className="form-grid">
                <label className="field-group">
                  Логин *
                  <input className="field-input" name="login" autoCapitalize="none"
                    spellCheck={false} autoComplete="off" maxLength={64}
                    defaultValue={editingUser?.login ?? ""} readOnly={Boolean(editingUser?.login)} />
                </label>
                <label className="field-group">
                  Временный пароль *
                  <input className="field-input" type="password" name="temporary_password"
                    autoComplete="new-password" maxLength={128} />
                </label>
              </div>
            ) : null}
            {resettingPassword ? (
              <p>Передайте пароль человеку. При входе он должен задать личный пароль.</p>
            ) : <div className="form-grid">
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
                <label htmlFor="user-role" className="field-label">Роль</label>
                <SelectField id="user-role" className="field-select" value={draft.role}
                  onChange={(event) => {
                    const role = event.target.value === "engineer" ? "engineer" : "employee";
                    setDraft((prev) => ({
                      ...prev, role, branchIds: role === "employee" ? prev.branchIds.slice(0, 1) : prev.branchIds,
                    }));
                  }}>
                  <option value="employee">Сотрудник отделения</option>
                  <option value="engineer">Инженер</option>
                </SelectField>
              </div>
              <div className="field-group">
                <label htmlFor="user-branch" className="field-label">
                  {draft.role === "engineer" ? "Назначенные отделения *" : "Отделение *"}
                </label>
                <SelectField
                  id="user-branch"
                  className="field-select"
                  multiple={draft.role === "engineer"}
                  value={draft.role === "engineer" ? draft.branchIds : draft.branchIds[0] ?? ""}
                  onChange={(event) => {
                    const branchIds = Array.from(event.target.selectedOptions, (option) => option.value).filter(Boolean);
                    setDraft((prev) => ({ ...prev, branchIds }));
                  }}
                >
                  {draft.role === "employee" ? <option value="">Выберите отделение</option> : null}
                  {branches.map((branch) => (
                    <option key={branch.id} value={branch.id}>
                      {branch.postal_code} · {branch.address}
                    </option>
                  ))}
                </SelectField>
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
            </div>}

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
                disabled={createMutation.isPending || updateMutation.isPending || resetPasswordMutation.isPending}
              >
                {resettingPassword ? "Выдать пароль" : editingUser ? "Сохранить изменения" : "Создать пользователя"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsFormOpen(false);
                  setEditingUser(null);
                  setResettingPassword(false);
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
                  const scopeText = item.branch_ids.map((id) => branchesById.get(id)?.postal_code ?? id).join(", ");
                  return (
                    <tr key={item.id}>
                      <td className="wrap-text">
                        {item.display_name}
                        {item.login ? <div className="meta-note">{item.login}</div> : null}
                      </td>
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
                            setResettingPassword(false);
                            setDraft({
                              display_name: item.display_name,
                              branchIds: item.branch_ids,
                              role: item.role_code === "engineer" ? "engineer" : "employee",
                              active: item.active,
                            });
                            setFormError(null);
                            setStaleConflict(false);
                            setIsFormOpen(true);
                          }}
                        >
                          Настроить
                        </button>
                        <button type="button" className="secondary-button"
                          aria-label={`Выдать пароль: ${item.display_name}`}
                          onClick={() => {
                            setEditingUser(item);
                            setResettingPassword(true);
                            setFormError(null);
                            setStaleConflict(false);
                            setIsFormOpen(true);
                          }}>Выдать пароль</button>
                        <button
                          type="button"
                          className="danger-button"
                          aria-label={`Удалить ${item.display_name}`}
                          onClick={() => {
                            deleteMutation.reset();
                            setDeleteNotice(null);
                            setUserToDelete(item);
                          }}
                        >
                          Удалить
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

function deleteTargetChanged(error: unknown): boolean {
  return error instanceof ApiClientError &&
    (error.kind === "precondition" || error.kind === "not_found" || error.code === "ALREADY_ARCHIVED");
}
