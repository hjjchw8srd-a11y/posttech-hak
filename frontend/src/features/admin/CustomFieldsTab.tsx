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
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  createCustomField,
  fetchCustomFields,
  updateCustomField,
  type CustomFieldCreateSchema,
  type CustomFieldSchema,
} from "./adminApi";

interface CustomFieldsTabProps {
  scope: QueryScopeContext;
}

type EntityFilter = "all" | CustomFieldSchema["entity_type"];

interface FieldDraft {
  entity_type: CustomFieldSchema["entity_type"];
  key: string;
  label: string;
  value_type: CustomFieldSchema["value_type"];
  required: boolean;
  active: boolean;
}

const ENTITY_LABELS: Readonly<Record<CustomFieldSchema["entity_type"], string>> = {
  branch: "Отделение",
  equipment: "Оборудование",
  task: "Регламентная работа",
};

const VALUE_TYPE_LABELS: Readonly<Record<CustomFieldSchema["value_type"], string>> = {
  text: "Текст",
  number: "Число",
  date: "Дата",
  boolean: "Да / Нет",
};

const EMPTY_FIELD_DRAFT: FieldDraft = {
  entity_type: "branch",
  key: "",
  label: "",
  value_type: "text",
  required: false,
  active: true,
};

export function CustomFieldsTab({ scope }: CustomFieldsTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [entityFilter, setEntityFilter] = useState<EntityFilter>("all");
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingField, setEditingField] = useState<CustomFieldSchema | null>(null);
  const [draft, setDraft] = useState<FieldDraft>(EMPTY_FIELD_DRAFT);
  const [formError, setFormError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState(false);
  const attemptRef = useRef(createMutationAttempt());

  const queryKey = useMemo(
    () => scopedQueryKey(scope, "admin-custom-fields", { entity_type: entityFilter }),
    [entityFilter, scope],
  );

  const fieldsQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) =>
      fetchCustomFields(client, entityFilter === "all" ? undefined : entityFilter, signal),
  });

  const invalidateAllCustomFieldCaches = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey });
    await queryClient.invalidateQueries({
      queryKey: [scope.userId, scope.scopeRevision, "custom-fields"],
    });
  }, [queryClient, queryKey, scope.scopeRevision, scope.userId]);

  const createMutation = useMutation({
    mutationFn: (payload: CustomFieldCreateSchema) =>
      createCustomField(client, payload, attemptRef.current.key),
    onSuccess: async () => {
      attemptRef.current.reset();
      setFormError(null);
      setIsFormOpen(false);
      setDraft(EMPTY_FIELD_DRAFT);
      await invalidateAllCustomFieldCaches();
    },
    onError: (error) => {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось создать пользовательское поле.",
      );
    },
  });

  const updateMutation = useMutation({
    mutationFn: (params: { field: CustomFieldSchema; payload: FieldDraft }) =>
      updateCustomField(
        client,
        params.field.id,
        normalizeEtag(params.field.version),
        params.payload,
      ),
    onSuccess: async () => {
      setFormError(null);
      setStaleConflict(false);
      setEditingField(null);
      setIsFormOpen(false);
      setDraft(EMPTY_FIELD_DRAFT);
      await invalidateAllCustomFieldCaches();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setStaleConflict(true);
        setFormError(
          "Определение поля изменено другим пользователем (412). Черновик сохранён: обновите список.",
        );
        return;
      }
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось обновить пользовательское поле.",
      );
    },
  });

  const handleSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!/^[a-z][a-z0-9_]{1,48}$/.test(draft.key.trim())) {
        setFormError("Ключ должен начинаться со строчной латинской буквы (a-z, 0-9, _).");
        return;
      }
      if (!draft.label.trim()) {
        setFormError("Укажите название поля для интерфейса.");
        return;
      }
      setFormError(null);
      const normalizedDraft: FieldDraft = {
        ...draft,
        key: draft.key.trim(),
        label: draft.label.trim(),
      };
      if (editingField) {
        updateMutation.mutate({ field: editingField, payload: normalizedDraft });
      } else {
        createMutation.mutate(normalizedDraft);
      }
    },
    [createMutation, draft, editingField, updateMutation],
  );

  const items = fieldsQuery.data?.items ?? [];

  return (
    <div>
      <section className="surface-card">
        <div className="feature-header">
          <div className="field-group" style={{ minWidth: 240 }}>
            <label htmlFor="cf-entity-filter" className="field-label">
              Тип объекта
            </label>
            <SelectField
              id="cf-entity-filter"
              className="field-select"
              value={entityFilter}
              onChange={(event) => {
                setEntityFilter(event.target.value as EntityFilter);
              }}
            >
              <option value="all">Все сущности</option>
              <option value="branch">Отделение</option>
              <option value="equipment">Оборудование</option>
              <option value="task">Регламентная работа</option>
            </SelectField>
          </div>
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setEditingField(null);
              setDraft(EMPTY_FIELD_DRAFT);
              setFormError(null);
              setStaleConflict(false);
              setIsFormOpen((open) => !open);
            }}
          >
            {isFormOpen && !editingField ? "Скрыть форму" : "Добавить поле"}
          </button>
        </div>

        {isFormOpen ? (
          <form onSubmit={handleSubmit} noValidate style={{ marginTop: 16 }}>
            <div className="form-grid">
              <div className="field-group">
                <label htmlFor="cf-entity-type" className="field-label">
                  Сущность *
                </label>
                <SelectField
                  id="cf-entity-type"
                  className="field-select"
                  value={draft.entity_type}
                  onChange={(event) => {
                    const val = event.target.value as CustomFieldSchema["entity_type"];
                    setDraft((prev) => ({ ...prev, entity_type: val }));
                  }}
                >
                  <option value="branch">Отделение</option>
                  <option value="equipment">Оборудование</option>
                  <option value="task">Регламентная работа</option>
                </SelectField>
              </div>
              <div className="field-group">
                <label htmlFor="cf-key" className="field-label">
                  Системный ключ *
                </label>
                <input
                  id="cf-key"
                  className="field-input"
                  placeholder="backup_generator"
                  value={draft.key}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, key: val }));
                  }}
                />
              </div>
              <div className="field-group">
                <label htmlFor="cf-label" className="field-label">
                  Заголовок поля *
                </label>
                <input
                  id="cf-label"
                  className="field-input"
                  value={draft.label}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, label: val }));
                  }}
                />
              </div>
              <div className="field-group">
                <label htmlFor="cf-type" className="field-label">
                  Тип значения *
                </label>
                <SelectField
                  id="cf-type"
                  className="field-select"
                  value={draft.value_type}
                  onChange={(event) => {
                    const val = event.target.value as CustomFieldSchema["value_type"];
                    setDraft((prev) => ({ ...prev, value_type: val }));
                  }}
                >
                  <option value="text">Текст</option>
                  <option value="number">Число</option>
                  <option value="date">Дата</option>
                  <option value="boolean">Да / Нет</option>
                </SelectField>
              </div>
              <div className="field-group">
                <span className="field-label">Параметры</span>
                <label className="field-checkbox-row">
                  <input
                    type="checkbox"
                    className="field-checkbox"
                    checked={draft.required}
                    onChange={(event) => {
                      const checked = event.target.checked;
                      setDraft((prev) => ({ ...prev, required: checked }));
                    }}
                  />
                  <span>Обязательное поле</span>
                </label>
              </div>
              <div className="field-group">
                <span className="field-label">Видимость</span>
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
                  <span>Активно</span>
                </label>
              </div>
            </div>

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
                        const refreshed = await fieldsQuery.refetch();
                        const latest = refreshed.data?.items.find((f) => f.id === editingField?.id);
                        if (latest) {
                          setEditingField(latest);
                        }
                      }}
                    >
                      Обновить данные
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
                {editingField ? "Сохранить поле" : "Создать поле"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsFormOpen(false);
                  setEditingField(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {fieldsQuery.isPending ? (
        <LoadingState title="Загрузка конструктора полей" description="Получаем определения…" />
      ) : fieldsQuery.isError ? (
        <ErrorState
          error={fieldsQuery.error}
          title="Не удалось загрузить определения полей"
          onRetry={() => {
            void fieldsQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Пользовательские поля не настроены"
          description="Создайте новое поле, чтобы оно появилось в карточках отделений и оборудования."
        />
      ) : (
        <section className="surface-card">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Заголовок</th>
                  <th>Сущность</th>
                  <th>Тип</th>
                  <th>Ключ</th>
                  <th>Обязательность</th>
                  <th>Статус</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {items.map((field) => (
                  <tr key={field.id}>
                    <td className="wrap-text">{field.label}</td>
                    <td>{ENTITY_LABELS[field.entity_type]}</td>
                    <td>{VALUE_TYPE_LABELS[field.value_type]}</td>
                    <td>
                      <code>{field.key}</code>
                    </td>
                    <td>{field.required ? "Обязательное" : "Необязательное"}</td>
                    <td>
                      <StatusBadge tone={field.active ? "success" : "neutral"}>
                        {field.active ? "Активно" : "Скрыто"}
                      </StatusBadge>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => {
                          setEditingField(field);
                          setDraft({
                            entity_type: field.entity_type,
                            key: field.key,
                            label: field.label,
                            value_type: field.value_type,
                            required: field.required,
                            active: field.active,
                          });
                          setFormError(null);
                          setStaleConflict(false);
                          setIsFormOpen(true);
                        }}
                      >
                        Изменить
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
