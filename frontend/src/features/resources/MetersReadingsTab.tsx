import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";

import {
  ApiClientError,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";
import { invalidateAnalyticsQueries, scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatRuDateTime } from "../../shared/lib/format";
import type { RoleCode } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { Pagination } from "../../shared/ui/Pagination";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { BranchSchema } from "../branches/branchesApi";
import {
  canWriteMeters,
  canWriteReadings,
  createMeter,
  createReading,
  fetchReadings,
  normalizeDecimalInput,
  READING_QUALITY_LABELS,
  READING_SOURCE_LABELS,
  updateMeter,
  updateReading,
  type MeterCreateSchema,
  type MeterPatchSchema,
  type MeterSchema,
  type ReadingCreateSchema,
  type ReadingPatchSchema,
  type ReadingSchema,
  type ResourceTypeSchema,
} from "./resourcesApi";

interface MetersReadingsTabProps {
  scope: QueryScopeContext;
  roleCode: RoleCode;
  branchIdFilter: string;
  branches: readonly BranchSchema[];
  branchesById: ReadonlyMap<string, BranchSchema>;
  meters: readonly MeterSchema[];
  metersById: ReadonlyMap<string, MeterSchema>;
  resourceTypes: readonly ResourceTypeSchema[];
  resourceTypesById: ReadonlyMap<string, ResourceTypeSchema>;
}

const READINGS_LIMIT = 25;

export function MetersReadingsTab({
  scope,
  roleCode,
  branchIdFilter,
  branches,
  branchesById,
  meters,
  metersById,
  resourceTypes,
  resourceTypesById,
}: MetersReadingsTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();

  const [meterSearch, setMeterSearch] = useState("");
  const [meterPage, setMeterPage] = useState(1);
  const [meterFilter, setMeterFilter] = useState("");
  const [monthFilter, setMonthFilter] = useState("");
  const [page, setPage] = useState(1);

  const [isMeterFormOpen, setIsMeterFormOpen] = useState(false);
  const [editingMeter, setEditingMeter] = useState<MeterSchema | null>(null);
  const [meterBranchId, setMeterBranchId] = useState(branchIdFilter);
  const [meterResourceId, setMeterResourceId] = useState("");
  const [meterSerial, setMeterSerial] = useState("");
  const [meterMultiplier, setMeterMultiplier] = useState("1");
  const [meterInitialValue, setMeterInitialValue] = useState("0");
  const [meterInstalledAt, setMeterInstalledAt] = useState("2026-01-01");
  const [meterError, setMeterError] = useState<string | null>(null);
  const [meterStaleConflict, setMeterStaleConflict] = useState(false);
  const meterAttemptRef = useRef(createMutationAttempt());

  const [isReadingFormOpen, setIsReadingFormOpen] = useState(false);
  const [editingReading, setEditingReading] = useState<ReadingSchema | null>(null);
  const [readingMeterId, setReadingMeterId] = useState("");
  const [readingMeasuredAt, setReadingMeasuredAt] = useState("2026-11-25T09:00");
  const [readingValue, setReadingValue] = useState("");
  const [readingQuality, setReadingQuality] = useState<ReadingSchema["quality"]>("actual");
  const [readingError, setReadingError] = useState<string | null>(null);
  const [readingStaleConflict, setReadingStaleConflict] = useState(false);
  const readingAttemptRef = useRef(createMutationAttempt());

  const readingsFilter = useMemo(
    () => ({
      limit: READINGS_LIMIT,
      offset: (page - 1) * READINGS_LIMIT,
      branch_id: branchIdFilter || undefined,
      meter_id: meterFilter || undefined,
      month: monthFilter || undefined,
    }),
    [branchIdFilter, meterFilter, monthFilter, page],
  );

  const readingsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "readings", readingsFilter),
    queryFn: ({ signal }) => fetchReadings(client, readingsFilter, signal),
  });

  const invalidateMeters = useCallback(async () => {
    await invalidateAnalyticsQueries(queryClient, scope);
    await queryClient.invalidateQueries({
      queryKey: [scope.userId, scope.scopeRevision, "meters"],
    });
  }, [queryClient, scope]);

  const invalidateReadings = useCallback(async () => {
    await invalidateAnalyticsQueries(queryClient, scope);
    await queryClient.invalidateQueries({
      queryKey: [scope.userId, scope.scopeRevision, "readings"],
    });
  }, [queryClient, scope]);

  const createMeterMutation = useMutation({
    mutationFn: (payload: MeterCreateSchema) =>
      createMeter(client, payload, meterAttemptRef.current.key),
    onSuccess: async () => {
      meterAttemptRef.current.reset();
      setMeterError(null);
      setIsMeterFormOpen(false);
      await invalidateMeters();
    },
    onError: (error) => {
      setMeterError(
        error instanceof ApiClientError ? error.message : "Не удалось создать прибор учёта.",
      );
    },
  });

  const updateMeterMutation = useMutation({
    mutationFn: (params: { meter: MeterSchema; payload: MeterPatchSchema }) =>
      updateMeter(
        client,
        params.meter.id,
        normalizeEtag(params.meter.version),
        params.payload,
      ),
    onSuccess: async () => {
      setMeterError(null);
      setMeterStaleConflict(false);
      setEditingMeter(null);
      setIsMeterFormOpen(false);
      await invalidateMeters();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setMeterStaleConflict(true);
        setMeterError(
          "Версия прибора устарела (412). Черновик сохранён: обновите список приборов.",
        );
        return;
      }
      setMeterError(
        error instanceof ApiClientError ? error.message : "Не удалось обновить прибор учёта.",
      );
    },
  });

  const createReadingMutation = useMutation({
    mutationFn: (payload: ReadingCreateSchema) =>
      createReading(client, payload, readingAttemptRef.current.key),
    onSuccess: async () => {
      readingAttemptRef.current.reset();
      setReadingError(null);
      setIsReadingFormOpen(false);
      setReadingValue("");
      await invalidateReadings();
    },
    onError: (error) => {
      setReadingError(
        error instanceof ApiClientError ? error.message : "Не удалось сохранить показание.",
      );
    },
  });

  const updateReadingMutation = useMutation({
    mutationFn: (params: { reading: ReadingSchema; payload: ReadingPatchSchema }) =>
      updateReading(
        client,
        params.reading.id,
        normalizeEtag(params.reading.version),
        params.payload,
      ),
    onSuccess: async () => {
      setReadingError(null);
      setReadingStaleConflict(false);
      setEditingReading(null);
      setIsReadingFormOpen(false);
      await invalidateReadings();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setReadingStaleConflict(true);
        setReadingError(
          "Показание было изменено другим пользователем (412). Черновик сохранён: обновите историю.",
        );
        return;
      }
      setReadingError(
        error instanceof ApiClientError ? error.message : "Не удалось обновить показание.",
      );
    },
  });

  const handleMeterSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const targetBranchId = meterBranchId || branchIdFilter || branches[0]?.id || "";
      const normMultiplier = normalizeDecimalInput(meterMultiplier, { allowZero: false });
      const normInitial = normalizeDecimalInput(meterInitialValue, { allowZero: true });
      if (!targetBranchId || (!editingMeter && !meterResourceId)) {
        setMeterError("Выберите отделение и тип ресурса.");
        return;
      }
      if (!normMultiplier || !normInitial) {
        setMeterError("Проверьте коэффициент (> 0) и начальное значение (>= 0).");
        return;
      }
      setMeterError(null);
      const installedIso = `${meterInstalledAt}T00:00:00Z`;
      if (editingMeter) {
        updateMeterMutation.mutate({
          meter: editingMeter,
          payload: {
            serial_number: meterSerial.trim() || null,
            multiplier: normMultiplier,
            initial_value: normInitial,
            installed_at: installedIso,
          },
        });
      } else {
        createMeterMutation.mutate({
          branch_id: targetBranchId,
          resource_type_id: meterResourceId,
          serial_number: meterSerial.trim() || null,
          multiplier: normMultiplier,
          initial_value: normInitial,
          installed_at: installedIso,
          retired_at: null,
          replacement_of_id: null,
          equipment_id: null,
        });
      }
    },
    [
      branchIdFilter,
      branches,
      createMeterMutation,
      editingMeter,
      meterBranchId,
      meterInitialValue,
      meterInstalledAt,
      meterMultiplier,
      meterResourceId,
      meterSerial,
      updateMeterMutation,
    ],
  );

  const handleReadingSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const targetMeterId = readingMeterId || meters[0]?.id || "";
      const normValue = normalizeDecimalInput(readingValue, { allowZero: true });
      if (!editingReading && !targetMeterId) {
        setReadingError("Выберите прибор учёта.");
        return;
      }
      if (!normValue) {
        setReadingError("Введите корректное числовое значение показания (например, 1250.5).");
        return;
      }
      if (!readingMeasuredAt) {
        setReadingError("Укажите дату и время снятия показания.");
        return;
      }
      setReadingError(null);
      const measuredIso = readingMeasuredAt.endsWith("Z")
        ? readingMeasuredAt
        : readingMeasuredAt.length === 16
          ? `${readingMeasuredAt}:00Z`
          : readingMeasuredAt;

      if (editingReading) {
        updateReadingMutation.mutate({
          reading: editingReading,
          payload: {
            measured_at: measuredIso,
            value: normValue,
            quality: readingQuality,
          },
        });
      } else {
        createReadingMutation.mutate({
          meter_id: targetMeterId,
          measured_at: measuredIso,
          value: normValue,
          source: "manual",
          quality: readingQuality,
        });
      }
    },
    [
      createReadingMutation,
      editingReading,
      meters,
      readingMeasuredAt,
      readingMeterId,
      readingQuality,
      readingValue,
      updateReadingMutation,
    ],
  );

  const canEditMeters = canWriteMeters(roleCode);
  const canEditReadings = canWriteReadings(roleCode);
  const readings = readingsQuery.data?.items ?? [];
  const totalReadings = readingsQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalReadings / READINGS_LIMIT));

  const filteredMeters = useMemo(() => {
    const query = meterSearch.trim().toLocaleLowerCase("ru-RU").replaceAll("ё", "е");
    return meters.filter(meter => {
      const resource = resourceTypesById.get(meter.resource_type_id);
      const branch = branchesById.get(meter.branch_id);
      return `${meter.serial_number ?? "Б/Н"} ${resource?.name ?? ""} ${branch?.postal_code ?? ""} ${branch?.address ?? ""}`
        .toLocaleLowerCase("ru-RU").replaceAll("ё", "е").includes(query);
    });
  }, [meters, meterSearch, resourceTypesById, branchesById]);
  const meterTotalPages = Math.max(1, Math.ceil(filteredMeters.length / 50));
  const currentMeterPage = Math.min(meterPage, meterTotalPages);
  const visibleMeters = filteredMeters.slice((currentMeterPage - 1) * 50, currentMeterPage * 50);

  return (
    <div>
      <section className="surface-card" aria-labelledby="meters-heading">
        <div className="feature-header">
          <h2 id="meters-heading" className="card-title">
            Приборы учёта ({filteredMeters.length})
          </h2>
          {canEditMeters ? (
            <button
              type="button"
              className="action-button"
              onClick={() => {
                setEditingMeter(null);
                setMeterBranchId(branchIdFilter || branches[0]?.id || "");
                setMeterResourceId(resourceTypes[0]?.id || "");
                setMeterSerial("");
                setMeterMultiplier("1");
                setMeterInitialValue("0");
                setMeterError(null);
                setMeterStaleConflict(false);
                setIsMeterFormOpen((open) => !open);
              }}
            >
              {isMeterFormOpen && !editingMeter ? "Скрыть форму прибора" : "Добавить прибор"}
            </button>
          ) : null}
        </div>

        {isMeterFormOpen && canEditMeters ? (
          <form onSubmit={handleMeterSubmit} noValidate style={{ marginBottom: 16 }}>
            <div className="form-grid">
              {!editingMeter ? (
                <>
                  <div className="field-group">
                    <label htmlFor="meter-branch" className="field-label">
                      Отделение *
                    </label>
                    <SearchableSelect id="meter-branch" value={meterBranchId || branchIdFilter || branches[0]?.id || ""}
 options={branches.map(branch => ({ value: branch.id, label: `${branch.postal_code} · ${branch.address}` }))}
 onChange={setMeterBranchId} />
                  </div>
                  <div className="field-group">
                    <label htmlFor="meter-resource" className="field-label">
                      Ресурс *
                    </label>
                    <SelectField
                      id="meter-resource"
                      className="field-select"
                      value={meterResourceId}
                      onChange={(event) => {
                        setMeterResourceId(event.target.value);
                      }}
                    >
                      <option value="">Выберите ресурс</option>
                      {resourceTypes
                        .filter((r) => r.active)
                        .map((rt) => (
                          <option key={rt.id} value={rt.id}>
                            {rt.name} ({rt.unit_label})
                          </option>
                        ))}
                    </SelectField>
                  </div>
                </>
              ) : null}

              <div className="field-group">
                <label htmlFor="meter-serial" className="field-label">
                  Заводской номер
                </label>
                <input
                  id="meter-serial"
                  className="field-input"
                  value={meterSerial}
                  onChange={(event) => {
                    setMeterSerial(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="meter-multiplier" className="field-label">
                  Коэффициент трансформации *
                </label>
                <input
                  id="meter-multiplier"
                  className="field-input"
                  inputMode="decimal"
                  value={meterMultiplier}
                  onChange={(event) => {
                    setMeterMultiplier(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="meter-initial" className="field-label">
                  Начальное показание *
                </label>
                <input
                  id="meter-initial"
                  className="field-input"
                  inputMode="decimal"
                  value={meterInitialValue}
                  onChange={(event) => {
                    setMeterInitialValue(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="meter-installed" className="field-label">
                  Дата ввода *
                </label>
                <input
                  id="meter-installed"
                  type="date"
                  className="field-input"
                  value={meterInstalledAt}
                  onChange={(event) => {
                    setMeterInstalledAt(event.target.value);
                  }}
                />
              </div>
            </div>

            {meterError ? (
              <div className="alert-box alert-danger" role="alert">
                <span>{meterError}</span>
                {meterStaleConflict ? (
                  <div className="state-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={async () => {
                        setMeterStaleConflict(false);
                        setMeterError(null);
                        await invalidateMeters();
                      }}
                    >
                      Обновить приборы
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="button-row">
              <button
                type="submit"
                className="action-button"
                disabled={createMeterMutation.isPending || updateMeterMutation.isPending}
              >
                {editingMeter ? "Сохранить прибор" : "Создать прибор"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsMeterFormOpen(false);
                  setEditingMeter(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}

        <div className="field-group list-search">
          <label htmlFor="meter-search" className="field-label">Поиск прибора по номеру, ресурсу или отделению</label>
          <SearchableSelect id="meter-search" value={meterSearch} allowFreeText placeholder="Введите номер прибора или ресурс"
            options={Array.from(new Map(meters.map(meter => {
              const resource = resourceTypesById.get(meter.resource_type_id)?.name ?? "Ресурс";
              const value = meter.serial_number ?? resource;
              return [value, { value, label: `${value} · ${resource} · ${branchesById.get(meter.branch_id)?.postal_code ?? ""}` }];
            })).values())}
            onChange={value => { setMeterSearch(value); setMeterPage(1); }} />
        </div>
        {filteredMeters.length === 0 ? (
          <p className="page-subtitle">Приборы не найдены. Измените поиск или выбранное отделение.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Отделение</th>
                  <th>Ресурс и единица</th>
                  <th>Номер</th>
                  <th>Множитель</th>
                  <th>Начальное</th>
                  {canEditMeters ? <th>Действия</th> : null}
                </tr>
              </thead>
              <tbody>
                {visibleMeters.map((meter) => {
                  const branch = branchesById.get(meter.branch_id);
                  const rt = resourceTypesById.get(meter.resource_type_id);
                  return (
                    <tr key={meter.id}>
                      <td>{branch ? branch.postal_code : "Отделение"}</td>
                      <td>
                        {rt ? `${rt.name} (${rt.unit_label})` : "Ресурс"}
                      </td>
                      <td>{meter.serial_number ?? "Б/Н"}</td>
                      <td>{meter.multiplier}</td>
                      <td>
                        {meter.initial_value} {rt?.unit_label ?? ""}
                      </td>
                      {canEditMeters ? (
                        <td>
                          <button
                            type="button"
                            className="secondary-button"
                            onClick={() => {
                              setEditingMeter(meter);
                              setMeterBranchId(meter.branch_id);
                              setMeterResourceId(meter.resource_type_id);
                              setMeterSerial(meter.serial_number ?? "");
                              setMeterMultiplier(meter.multiplier);
                              setMeterInitialValue(meter.initial_value);
                              setMeterInstalledAt(meter.installed_at.slice(0, 10));
                              setMeterError(null);
                              setMeterStaleConflict(false);
                              setIsMeterFormOpen(true);
                            }}
                          >
                            Изменить прибор
                          </button>
                        </td>
                      ) : null}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <Pagination page={currentMeterPage} totalPages={meterTotalPages} total={filteredMeters.length} onPageChange={setMeterPage} />
      </section>

      <section className="surface-card" aria-labelledby="readings-heading">
        <div className="feature-header">
          <h2 id="readings-heading" className="card-title">
            Показания приборов ({totalReadings})
          </h2>
          {canEditReadings && meters.length > 0 ? (
            <button
              type="button"
              className="action-button"
              onClick={() => {
                setEditingReading(null);
                setReadingMeterId(meterFilter || meters[0]?.id || "");
                setReadingMeasuredAt("2026-11-25T09:00");
                setReadingValue("");
                setReadingQuality("actual");
                setReadingError(null);
                setReadingStaleConflict(false);
                setIsReadingFormOpen((open) => !open);
              }}
            >
              {isReadingFormOpen && !editingReading ? "Скрыть форму ввода" : "Ввести показание"}
            </button>
          ) : null}
        </div>

        <div className="filter-grid" style={{ marginBottom: 16 }}>
          <div className="field-group">
            <label htmlFor="reading-filter-meter" className="field-label">
              Прибор учёта
            </label>
            <SearchableSelect id="reading-filter-meter" value={meterFilter}
 options={[{ value: "", label: "Все приборы" }, ...meters.map(meter => ({ value: meter.id,
 label: `${meter.serial_number ?? "Б/Н"} · ${resourceTypesById.get(meter.resource_type_id)?.name ?? "Ресурс"}`,
 searchText: branchesById.get(meter.branch_id)?.postal_code }))]}
 onChange={value => { setMeterFilter(value); setPage(1); }} />
          </div>

          <div className="field-group">
            <label htmlFor="reading-filter-month" className="field-label">
              Месяц (ГГГГ-ММ)
            </label>
            <input
              id="reading-filter-month"
              type="month"
              className="field-input"
              value={monthFilter}
              onChange={(event) => {
                setMonthFilter(event.target.value);
                setPage(1);
              }}
            />
          </div>
        </div>

        {isReadingFormOpen && canEditReadings ? (
          <form onSubmit={handleReadingSubmit} noValidate style={{ marginBottom: 16 }}>
            <div className="form-grid">
              {!editingReading ? (
                <div className="field-group">
                  <label htmlFor="reading-meter" className="field-label">
                    Прибор *
                  </label>
                  <SearchableSelect id="reading-meter" value={readingMeterId || meters[0]?.id || ""}
 options={meters.map(meter => ({ value: meter.id,
 label: `${meter.serial_number ?? "Б/Н"} · ${resourceTypesById.get(meter.resource_type_id)?.name ?? "Ресурс"}`,
 searchText: branchesById.get(meter.branch_id)?.postal_code }))} onChange={setReadingMeterId} />
                </div>
              ) : null}

              <div className="field-group">
                <label htmlFor="reading-measured-at" className="field-label">
                  Дата и время снятия *
                </label>
                <input
                  id="reading-measured-at"
                  type="datetime-local"
                  className="field-input"
                  value={readingMeasuredAt}
                  onChange={(event) => {
                    setReadingMeasuredAt(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="reading-value" className="field-label">
                  Показание *
                </label>
                <input
                  id="reading-value"
                  className="field-input"
                  inputMode="decimal"
                  value={readingValue}
                  onChange={(event) => {
                    setReadingValue(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="reading-quality" className="field-label">
                  Тип значения
                </label>
                <SelectField
                  id="reading-quality"
                  className="field-select"
                  value={readingQuality}
                  onChange={(event) => {
                    setReadingQuality(event.target.value as ReadingSchema["quality"]);
                  }}
                >
                  <option value="actual">Фактическое</option>
                  <option value="estimated">Расчётное</option>
                </SelectField>
              </div>
            </div>

            {readingError ? (
              <div className="alert-box alert-danger" role="alert">
                <span>{readingError}</span>
                {readingStaleConflict ? (
                  <div className="state-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={async () => {
                        setReadingStaleConflict(false);
                        setReadingError(null);
                        await readingsQuery.refetch();
                      }}
                    >
                      Обновить историю
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="button-row">
              <button
                type="submit"
                className="action-button"
                disabled={createReadingMutation.isPending || updateReadingMutation.isPending}
              >
                {editingReading ? "Сохранить изменение" : "Сохранить показание"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsReadingFormOpen(false);
                  setEditingReading(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}

        {readingsQuery.isPending ? (
          <LoadingState title="Загрузка показаний" description="Получаем историю измерений…" />
        ) : readingsQuery.isError ? (
          <ErrorState
            error={readingsQuery.error}
            title="Не удалось загрузить показания"
            onRetry={() => {
              void readingsQuery.refetch();
            }}
          />
        ) : readings.length === 0 ? (
          <EmptyState
            title="Показания не найдены"
            description="Введите новое показание вручную или загрузите файл импорта."
          />
        ) : (
          <>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Прибор</th>
                    <th>Дата снятия</th>
                    <th>Показание</th>
                    <th>Источник</th>
                    <th>Качество</th>
                    {canEditReadings ? <th>Действия</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {readings.map((reading) => {
                    const meter = metersById.get(reading.meter_id);
                    const rt = meter ? resourceTypesById.get(meter.resource_type_id) : undefined;
                    return (
                      <tr key={reading.id}>
                        <td>
                          {meter
                            ? `${meter.serial_number ?? "Б/Н"} · ${rt?.name ?? "Ресурс"}`
                            : "Прибор"}
                        </td>
                        <td>{formatRuDateTime(reading.measured_at)}</td>
                        <td>
                          {reading.value} {rt?.unit_label ?? ""}
                        </td>
                        <td>{READING_SOURCE_LABELS[reading.source]}</td>
                        <td>
                          <StatusBadge
                            tone={reading.quality === "actual" ? "success" : "warning"}
                          >
                            {READING_QUALITY_LABELS[reading.quality]}
                          </StatusBadge>
                        </td>
                        {canEditReadings ? (
                          <td>
                            <button
                              type="button"
                              className="secondary-button"
                              onClick={() => {
                                setEditingReading(reading);
                                setReadingMeterId(reading.meter_id);
                                setReadingMeasuredAt(reading.measured_at.slice(0, 16));
                                setReadingValue(reading.value);
                                setReadingQuality(reading.quality);
                                setReadingError(null);
                                setReadingStaleConflict(false);
                                setIsReadingFormOpen(true);
                              }}
                            >
                              Исправить
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <Pagination page={page} totalPages={totalPages} total={totalReadings} onPageChange={setPage} />
          </>
        )}
      </section>
    </div>
  );
}
