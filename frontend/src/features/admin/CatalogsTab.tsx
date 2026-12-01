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
  createCatalogItem,
  fetchCatalog,
  updateCatalogItem,
  type AnyCatalogItem,
  type CatalogKind,
  type ContractorSchema,
  type MaintenanceTypeSchema,
  type ResourceTypeSchema,
} from "./adminApi";

interface CatalogsTabProps {
  scope: QueryScopeContext;
}

interface CatalogDraft {
  code: string;
  name: string;
  active: boolean;
  unit: ResourceTypeSchema["unit"];
  unit_label: string;
  analytic_kind: ResourceTypeSchema["analytic_kind"];
  default_interval_days: string;
  contact_label: string;
}

const CATALOG_OPTIONS: ReadonlyArray<{ kind: CatalogKind; label: string }> = [
  { kind: "branch-types", label: "Типы отделений" },
  { kind: "equipment-types", label: "Типы оборудования" },
  { kind: "resource-types", label: "Типы ресурсов" },
  { kind: "maintenance-types", label: "Виды обслуживания" },
  { kind: "contractors", label: "Подрядчики" },
];

const EMPTY_DRAFT: CatalogDraft = {
  code: "",
  name: "",
  active: true,
  unit: "kwh",
  unit_label: "кВт·ч",
  analytic_kind: "electricity",
  default_interval_days: "90",
  contact_label: "",
};

function itemToDraft(kind: CatalogKind, item: AnyCatalogItem): CatalogDraft {
  if (kind === "resource-types") {
    const rt = item as ResourceTypeSchema;
    return {
      ...EMPTY_DRAFT,
      code: rt.code,
      name: rt.name,
      active: rt.active,
      unit: rt.unit,
      unit_label: rt.unit_label,
      analytic_kind: rt.analytic_kind,
    };
  }
  if (kind === "maintenance-types") {
    const mt = item as MaintenanceTypeSchema;
    return {
      ...EMPTY_DRAFT,
      code: mt.code,
      name: mt.name,
      active: mt.active,
      default_interval_days:
        mt.default_interval_days === null ? "" : String(mt.default_interval_days),
    };
  }
  if (kind === "contractors") {
    const c = item as ContractorSchema;
    return {
      ...EMPTY_DRAFT,
      name: c.name,
      contact_label: c.contact_label ?? "",
    };
  }
  const simple = item as Exclude<
    AnyCatalogItem,
    ResourceTypeSchema | MaintenanceTypeSchema | ContractorSchema
  >;
  return {
    ...EMPTY_DRAFT,
    code: simple.code,
    name: simple.name,
    active: simple.active,
  };
}

function buildCatalogPayload(
  kind: CatalogKind,
  draft: CatalogDraft,
  isCreate: boolean,
): Record<string, unknown> {
  if (kind === "contractors") {
    return {
      name: draft.name.trim(),
      contact_label: draft.contact_label.trim() || null,
    };
  }
  if (kind === "resource-types") {
    return {
      ...(isCreate ? { code: draft.code.trim() } : { code: draft.code.trim() }),
      name: draft.name.trim(),
      unit: draft.unit,
      unit_label: draft.unit_label.trim(),
      analytic_kind: draft.analytic_kind,
      active: draft.active,
    };
  }
  if (kind === "maintenance-types") {
    const intervalTrimmed = draft.default_interval_days.trim();
    return {
      code: draft.code.trim(),
      name: draft.name.trim(),
      active: draft.active,
      default_interval_days: intervalTrimmed ? Number(intervalTrimmed) : null,
    };
  }
  return {
    code: draft.code.trim(),
    name: draft.name.trim(),
    active: draft.active,
  };
}

export function CatalogsTab({ scope }: CatalogsTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const [selectedKind, setSelectedKind] = useState<CatalogKind>("branch-types");
  const [editingItem, setEditingItem] = useState<AnyCatalogItem | null>(null);
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [draft, setDraft] = useState<CatalogDraft>(EMPTY_DRAFT);
  const [formError, setFormError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState(false);
  const attemptRef = useRef(createMutationAttempt());

  const queryKey = useMemo(
    () => scopedQueryKey(scope, "admin-catalog", { kind: selectedKind }),
    [scope, selectedKind],
  );

  const catalogQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchCatalog(client, selectedKind, signal),
  });

  const invalidateCatalogQueries = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey });
    if (selectedKind === "branch-types" || selectedKind === "equipment-types") {
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, selectedKind),
      });
    }
  }, [queryClient, queryKey, scope, selectedKind]);

  const createMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      createCatalogItem(client, selectedKind, payload, attemptRef.current.key),
    onSuccess: async () => {
      attemptRef.current.reset();
      setFormError(null);
      setIsFormOpen(false);
      setDraft(EMPTY_DRAFT);
      await invalidateCatalogQueries();
    },
    onError: (error) => {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось создать запись справочника.",
      );
    },
  });

  const updateMutation = useMutation({
    mutationFn: (params: { item: AnyCatalogItem; payload: Record<string, unknown> }) =>
      updateCatalogItem(
        client,
        selectedKind,
        params.item.id,
        normalizeEtag(params.item.version),
        params.payload,
      ),
    onSuccess: async () => {
      setFormError(null);
      setStaleConflict(false);
      setEditingItem(null);
      setIsFormOpen(false);
      setDraft(EMPTY_DRAFT);
      await invalidateCatalogQueries();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setStaleConflict(true);
        setFormError(
          "Запись справочника была изменена другим пользователем (412). Черновик сохранён: обновите список.",
        );
        return;
      }
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось сохранить запись справочника.",
      );
    },
  });

  const handleSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!draft.name.trim()) {
        setFormError("Укажите наименование записи.");
        return;
      }
      if (selectedKind !== "contractors" && !draft.code.trim()) {
        setFormError("Укажите код записи.");
        return;
      }
      if (selectedKind === "resource-types" && !draft.unit_label.trim()) {
        setFormError("Укажите отображаемую единицу измерения.");
        return;
      }
      if (selectedKind === "maintenance-types" && draft.default_interval_days.trim()) {
        const interval = Number(draft.default_interval_days.trim());
        if (!Number.isInteger(interval) || interval < 1) {
          setFormError("Интервал обслуживания должен быть целым положительным числом.");
          return;
        }
      }
      setFormError(null);
      const payload = buildCatalogPayload(selectedKind, draft, !editingItem);
      if (editingItem) {
        updateMutation.mutate({ item: editingItem, payload });
      } else {
        createMutation.mutate(payload);
      }
    },
    [createMutation, draft, editingItem, selectedKind, updateMutation],
  );

  const items = catalogQuery.data?.items.filter(item => !("code" in item) || item.code !== "work_services") ?? [];

  return (
    <div>
      <section className="surface-card" aria-label="Выбор справочника">
        <div className="feature-header">
          <div className="field-group" style={{ minWidth: 260 }}>
            <label htmlFor="catalog-kind-select" className="field-label">
              Справочник
            </label>
            <SelectField
              id="catalog-kind-select"
              className="field-select"
              value={selectedKind}
              onChange={(event) => {
                setSelectedKind(event.target.value as CatalogKind);
                setIsFormOpen(false);
                setEditingItem(null);
                setDraft(EMPTY_DRAFT);
                setFormError(null);
                setStaleConflict(false);
              }}
            >
              {CATALOG_OPTIONS.map((opt) => (
                <option key={opt.kind} value={opt.kind}>
                  {opt.label}
                </option>
              ))}
            </SelectField>
          </div>
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setEditingItem(null);
              setDraft(EMPTY_DRAFT);
              setFormError(null);
              setStaleConflict(false);
              setIsFormOpen((open) => !open);
            }}
          >
            {isFormOpen && !editingItem ? "Скрыть форму" : "Добавить запись"}
          </button>
        </div>

        {isFormOpen ? (
          <form onSubmit={handleSubmit} noValidate style={{ marginTop: 16 }}>
            <div className="form-grid">
              {selectedKind !== "contractors" ? (
                <div className="field-group">
                  <label htmlFor="cat-code" className="field-label">
                    Код *
                  </label>
                  <input
                    id="cat-code"
                    className="field-input"
                    value={draft.code}
                    onChange={(event) => {
                      const val = event.target.value;
                      setDraft((prev) => ({ ...prev, code: val }));
                    }}
                  />
                </div>
              ) : null}

              <div className="field-group">
                <label htmlFor="cat-name" className="field-label">
                  Наименование *
                </label>
                <input
                  id="cat-name"
                  className="field-input"
                  value={draft.name}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, name: val }));
                  }}
                />
              </div>

              {selectedKind === "resource-types" ? (
                <>
                  <div className="field-group">
                    <label htmlFor="cat-unit" className="field-label">
                      Системная единица *
                    </label>
                    <SelectField
                      id="cat-unit"
                      className="field-select"
                      value={draft.unit}
                      onChange={(event) => {
                        const val = event.target.value as ResourceTypeSchema["unit"];
                        setDraft((prev) => ({ ...prev, unit: val }));
                      }}
                    >
                      <option value="kwh">кВт·ч (kwh)</option>
                      <option value="gcal">Гкал (gcal)</option>
                      <option value="m3">м³ (m3)</option>
                      <option value="custom">Другая (custom)</option>
                    </SelectField>
                  </div>
                  <div className="field-group">
                    <label htmlFor="cat-unit-label" className="field-label">
                      Обозначение единицы *
                    </label>
                    <input
                      id="cat-unit-label"
                      className="field-input"
                      value={draft.unit_label}
                      onChange={(event) => {
                        const val = event.target.value;
                        setDraft((prev) => ({ ...prev, unit_label: val }));
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="cat-analytic" className="field-label">
                      Аналитическая группа *
                    </label>
                    <SelectField
                      id="cat-analytic"
                      className="field-select"
                      value={draft.analytic_kind}
                      onChange={(event) => {
                        const val = event.target.value as ResourceTypeSchema["analytic_kind"];
                        setDraft((prev) => ({ ...prev, analytic_kind: val }));
                      }}
                    >
                      <option value="electricity">Электроэнергия</option>
                      <option value="heat">Тепло</option>
                      <option value="water">Водоснабжение</option>
                      <option value="gas">Газ</option>
                      <option value="custom">Дополнительный ресурс</option>
                    </SelectField>
                  </div>
                </>
              ) : null}

              {selectedKind === "maintenance-types" ? (
                <div className="field-group">
                  <label htmlFor="cat-interval" className="field-label">
                    Интервал по умолчанию (дн.)
                  </label>
                  <input
                    id="cat-interval"
                    type="number"
                    min={1}
                    className="field-input"
                    value={draft.default_interval_days}
                    onChange={(event) => {
                      const val = event.target.value;
                      setDraft((prev) => ({ ...prev, default_interval_days: val }));
                    }}
                  />
                </div>
              ) : null}

              {selectedKind === "contractors" ? (
                <div className="field-group">
                  <label htmlFor="cat-contact" className="field-label">
                    Контактное лицо / телефон
                  </label>
                  <input
                    id="cat-contact"
                    className="field-input"
                    value={draft.contact_label}
                    onChange={(event) => {
                      const val = event.target.value;
                      setDraft((prev) => ({ ...prev, contact_label: val }));
                    }}
                  />
                </div>
              ) : (
                <div className="field-group">
                  <span className="field-label">Статус</span>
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
                    <span>Активен в формах</span>
                  </label>
                </div>
              )}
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
                        const refreshed = await catalogQuery.refetch();
                        const updated = refreshed.data?.items.find((x) => x.id === editingItem?.id);
                        if (updated) {
                          setEditingItem(updated);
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
                {editingItem ? "Сохранить изменения" : "Создать запись"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsFormOpen(false);
                  setEditingItem(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {catalogQuery.isPending ? (
        <LoadingState title="Загрузка справочника" description="Получаем элементы каталога…" />
      ) : catalogQuery.isError ? (
        <ErrorState
          error={catalogQuery.error}
          title="Не удалось загрузить справочник"
          onRetry={() => {
            void catalogQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Справочник пуст"
          description="Добавьте первую запись для использования в карточках."
        />
      ) : (
        <section className="surface-card">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Наименование</th>
                  {selectedKind !== "contractors" ? <th>Код</th> : <th>Контакты</th>}
                  {selectedKind === "resource-types" ? <th>Единица</th> : null}
                  {selectedKind === "maintenance-types" ? <th>Интервал</th> : null}
                  {selectedKind !== "contractors" ? <th>Статус</th> : null}
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td className="wrap-text">{item.name}</td>
                    <td>
                      {selectedKind === "contractors"
                        ? ((item as ContractorSchema).contact_label ?? "Не указаны")
                        : (item as Exclude<AnyCatalogItem, ContractorSchema>).code}
                    </td>
                    {selectedKind === "resource-types" ? (
                      <td>{(item as ResourceTypeSchema).unit_label}</td>
                    ) : null}
                    {selectedKind === "maintenance-types" ? (
                      <td>
                        {(item as MaintenanceTypeSchema).default_interval_days !== null
                          ? `${(item as MaintenanceTypeSchema).default_interval_days} дн.`
                          : "Не задан"}
                      </td>
                    ) : null}
                    {selectedKind !== "contractors" ? (
                      <td>
                        <StatusBadge
                          tone={
                            (item as Exclude<AnyCatalogItem, ContractorSchema>).active
                              ? "success"
                              : "neutral"
                          }
                        >
                          {(item as Exclude<AnyCatalogItem, ContractorSchema>).active
                            ? "Активен"
                            : "Скрыт"}
                        </StatusBadge>
                      </td>
                    ) : null}
                    <td>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => {
                          setEditingItem(item);
                          setDraft(itemToDraft(selectedKind, item));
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
