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
import type { BranchSchema } from "../branches/branchesApi";
import {
  canWriteTariffs,
  createTariff,
  createVisitor,
  fetchTariffs,
  fetchVisitors,
  normalizeDecimalInput,
  updateTariff,
  updateVisitor,
  type ResourceTypeSchema,
  type TariffCreateSchema,
  type TariffPatchSchema,
  type TariffSchema,
  type VisitorCreateSchema,
  type VisitorPatchSchema,
  type VisitorSchema,
} from "./resourcesApi";

const TARIFFS_VISITORS_PAGE_LIMIT = 50;

interface ListPaginationBarProps {
  page: number;
  totalPages: number;
  total: number;
  onPrev: () => void;
  onNext: () => void;
}

function ListPaginationBar({ page, totalPages, total, onPrev, onNext }: ListPaginationBarProps) {
  return (
    <div className="pagination-bar">
      <span className="meta-note">
        Страница {page} из {totalPages} (всего: {total})
      </span>
      <div className="button-row">
        <button
          type="button"
          className="secondary-button"
          disabled={page <= 1}
          onClick={onPrev}
        >
          Назад
        </button>
        <button
          type="button"
          className="secondary-button"
          disabled={page >= totalPages}
          onClick={onNext}
        >
          Вперёд
        </button>
      </div>
    </div>
  );
}

interface TariffsVisitorsTabProps {
  mode: "tariffs" | "visitors";
  scope: QueryScopeContext;
  roleCode: RoleCode;
  branchIdFilter: string;
  branches: readonly BranchSchema[];
  branchesById: ReadonlyMap<string, BranchSchema>;
  resourceTypes: readonly ResourceTypeSchema[];
  resourceTypesById: ReadonlyMap<string, ResourceTypeSchema>;
}

export function TariffsVisitorsTab({
  mode,
  scope,
  roleCode,
  branchIdFilter,
  branches,
  branchesById,
  resourceTypes,
  resourceTypesById,
}: TariffsVisitorsTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();

  const [isTariffOpen, setIsTariffOpen] = useState(false);
  const [editingTariff, setEditingTariff] = useState<TariffSchema | null>(null);
  const [tariffBranchId, setTariffBranchId] = useState(branchIdFilter);
  const [tariffResourceId, setTariffResourceId] = useState("");
  const [tariffPrice, setTariffPrice] = useState("");
  const [tariffFrom, setTariffFrom] = useState("2026-11-01");
  const [tariffTo, setTariffTo] = useState("");
  const [tariffError, setTariffError] = useState<string | null>(null);
  const [tariffStale, setTariffStale] = useState(false);
  const tariffAttemptRef = useRef(createMutationAttempt());

  const [isVisitorOpen, setIsVisitorOpen] = useState(false);
  const [editingVisitor, setEditingVisitor] = useState<VisitorSchema | null>(null);
  const [visitorBranchId, setVisitorBranchId] = useState(branchIdFilter);
  const [visitorMonth, setVisitorMonth] = useState("2026-11");
  const [visitorCount, setVisitorCount] = useState("");
  const [visitorError, setVisitorError] = useState<string | null>(null);
  const [visitorStale, setVisitorStale] = useState(false);
  const visitorAttemptRef = useRef(createMutationAttempt());

  const [pagination, setPagination] = useState<{
    branchId: string;
    tariffPage: number;
    visitorPage: number;
  }>({
    branchId: branchIdFilter,
    tariffPage: 1,
    visitorPage: 1,
  });

  const tariffPage = pagination.branchId === branchIdFilter ? pagination.tariffPage : 1;
  const visitorPage = pagination.branchId === branchIdFilter ? pagination.visitorPage : 1;

  const tariffFilter = useMemo(
    () => ({
      branch_id: branchIdFilter || undefined,
      limit: TARIFFS_VISITORS_PAGE_LIMIT,
      offset: (tariffPage - 1) * TARIFFS_VISITORS_PAGE_LIMIT,
    }),
    [branchIdFilter, tariffPage],
  );
  const visitorFilter = useMemo(
    () => ({
      branch_id: branchIdFilter || undefined,
      limit: TARIFFS_VISITORS_PAGE_LIMIT,
      offset: (visitorPage - 1) * TARIFFS_VISITORS_PAGE_LIMIT,
    }),
    [branchIdFilter, visitorPage],
  );

  const tariffsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "tariffs", tariffFilter),
    queryFn: ({ signal }) => fetchTariffs(client, tariffFilter, signal),
    enabled: mode === "tariffs",
  });

  const visitorsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "visitors", visitorFilter),
    queryFn: ({ signal }) => fetchVisitors(client, visitorFilter, signal),
    enabled: mode === "visitors",
  });

  const createTariffMutation = useMutation({
    mutationFn: (payload: TariffCreateSchema) =>
      createTariff(client, payload, tariffAttemptRef.current.key),
    onSuccess: async () => {
      tariffAttemptRef.current.reset();
      setTariffError(null);
      setIsTariffOpen(false);
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "tariffs"],
      });
    },
    onError: (error) => {
      setTariffError(
        error instanceof ApiClientError ? error.message : "Не удалось сохранить тариф.",
      );
    },
  });

  const updateTariffMutation = useMutation({
    mutationFn: (params: { tariff: TariffSchema; payload: TariffPatchSchema }) =>
      updateTariff(
        client,
        params.tariff.id,
        normalizeEtag(params.tariff.version),
        params.payload,
      ),
    onSuccess: async () => {
      setTariffError(null);
      setTariffStale(false);
      setEditingTariff(null);
      setIsTariffOpen(false);
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "tariffs"],
      });
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setTariffStale(true);
        setTariffError("Тариф был обновлён другим пользователем (412). Обновите список.");
        return;
      }
      setTariffError(
        error instanceof ApiClientError ? error.message : "Не удалось обновить тариф.",
      );
    },
  });

  const createVisitorMutation = useMutation({
    mutationFn: (payload: VisitorCreateSchema) =>
      createVisitor(client, payload, visitorAttemptRef.current.key),
    onSuccess: async () => {
      visitorAttemptRef.current.reset();
      setVisitorError(null);
      setIsVisitorOpen(false);
      setVisitorCount("");
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "visitors"],
      });
    },
    onError: (error) => {
      setVisitorError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось сохранить данные о посещаемости.",
      );
    },
  });

  const updateVisitorMutation = useMutation({
    mutationFn: (params: { visitor: VisitorSchema; payload: VisitorPatchSchema }) =>
      updateVisitor(
        client,
        params.visitor.id,
        normalizeEtag(params.visitor.version),
        params.payload,
      ),
    onSuccess: async () => {
      setVisitorError(null);
      setVisitorStale(false);
      setEditingVisitor(null);
      setIsVisitorOpen(false);
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "visitors"],
      });
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setVisitorStale(true);
        setVisitorError("Запись посещаемости устарела (412). Обновите список.");
        return;
      }
      setVisitorError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось обновить данные о посещаемости.",
      );
    },
  });

  const handleTariffSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const targetBranch = tariffBranchId || branchIdFilter || branches[0]?.id || "";
      const normPrice = normalizeDecimalInput(tariffPrice, { allowZero: true });
      if (!editingTariff && (!targetBranch || !tariffResourceId)) {
        setTariffError("Выберите отделение и ресурс.");
        return;
      }
      if (!normPrice || !tariffFrom) {
        setTariffError("Укажите корректную ставку (например, 6.45) и дату начала действия.");
        return;
      }
      setTariffError(null);
      const validFromIso = `${tariffFrom}T00:00:00Z`;
      const validToIso = tariffTo.trim() ? `${tariffTo.trim()}T00:00:00Z` : null;
      if (editingTariff) {
        updateTariffMutation.mutate({
          tariff: editingTariff,
          payload: {
            price_per_unit: normPrice,
            valid_from: validFromIso,
            valid_to: validToIso,
            currency: "RUB",
          },
        });
      } else {
        createTariffMutation.mutate({
          branch_id: targetBranch,
          resource_type_id: tariffResourceId,
          price_per_unit: normPrice,
          valid_from: validFromIso,
          valid_to: validToIso,
          currency: "RUB",
        });
      }
    },
    [
      branchIdFilter,
      branches,
      createTariffMutation,
      editingTariff,
      tariffBranchId,
      tariffFrom,
      tariffPrice,
      tariffResourceId,
      tariffTo,
      updateTariffMutation,
    ],
  );

  const handleVisitorSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const targetBranch = visitorBranchId || branchIdFilter || branches[0]?.id || "";
      const count = Number(visitorCount);
      if (!editingVisitor && !targetBranch) {
        setVisitorError("Выберите отделение.");
        return;
      }
      if (!/^\d{4}-\d{2}$/.test(visitorMonth.trim())) {
        setVisitorError("Укажите месяц в формате ГГГГ-ММ.");
        return;
      }
      if (!Number.isInteger(count) || count < 0) {
        setVisitorError("Количество посетителей должно быть целым неотрицательным числом.");
        return;
      }
      setVisitorError(null);
      if (editingVisitor) {
        updateVisitorMutation.mutate({
          visitor: editingVisitor,
          payload: {
            month: visitorMonth.trim(),
            visitors: count,
          },
        });
      } else {
        createVisitorMutation.mutate({
          branch_id: targetBranch,
          month: visitorMonth.trim(),
          visitors: count,
        });
      }
    },
    [
      branchIdFilter,
      branches,
      createVisitorMutation,
      editingVisitor,
      updateVisitorMutation,
      visitorBranchId,
      visitorCount,
      visitorMonth,
    ],
  );

  if (mode === "tariffs") {
    const canEditTariff = canWriteTariffs(roleCode);
    const items = tariffsQuery.data?.items ?? [];
    const tariffTotal = tariffsQuery.data?.total ?? items.length;
    const tariffTotalPages = Math.max(1, Math.ceil(tariffTotal / TARIFFS_VISITORS_PAGE_LIMIT));

    const handlePrevTariffPage = () => {
      setPagination((prev) => ({
        branchId: branchIdFilter,
        tariffPage: Math.max(1, (prev.branchId === branchIdFilter ? prev.tariffPage : 1) - 1),
        visitorPage: prev.branchId === branchIdFilter ? prev.visitorPage : 1,
      }));
    };

    const handleNextTariffPage = () => {
      setPagination((prev) => ({
        branchId: branchIdFilter,
        tariffPage: Math.min(
          tariffTotalPages,
          (prev.branchId === branchIdFilter ? prev.tariffPage : 1) + 1,
        ),
        visitorPage: prev.branchId === branchIdFilter ? prev.visitorPage : 1,
      }));
    };

    return (
      <section className="surface-card" aria-labelledby="tariffs-heading">
        <div className="feature-header">
          <h2 id="tariffs-heading" className="card-title">
            Тарифы на ресурсы ({tariffTotal})
          </h2>
          {canEditTariff ? (
            <button
              type="button"
              className="action-button"
              onClick={() => {
                setEditingTariff(null);
                setTariffBranchId(branchIdFilter || branches[0]?.id || "");
                setTariffResourceId(resourceTypes[0]?.id || "");
                setTariffPrice("");
                setTariffFrom("2026-11-01");
                setTariffTo("");
                setTariffError(null);
                setTariffStale(false);
                setIsTariffOpen((open) => !open);
              }}
            >
              {isTariffOpen && !editingTariff ? "Скрыть форму" : "Добавить тариф"}
            </button>
          ) : null}
        </div>

        {isTariffOpen && canEditTariff ? (
          <form onSubmit={handleTariffSubmit} noValidate style={{ marginBottom: 16 }}>
            <div className="form-grid">
              {!editingTariff ? (
                <>
                  <div className="field-group">
                    <label htmlFor="tariff-branch" className="field-label">
                      Отделение *
                    </label>
                    <select
                      id="tariff-branch"
                      className="field-select"
                      value={tariffBranchId || branchIdFilter || branches[0]?.id || ""}
                      onChange={(event) => {
                        setTariffBranchId(event.target.value);
                      }}
                    >
                      {branches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.postal_code} · {b.address}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field-group">
                    <label htmlFor="tariff-resource" className="field-label">
                      Ресурс *
                    </label>
                    <select
                      id="tariff-resource"
                      className="field-select"
                      value={tariffResourceId}
                      onChange={(event) => {
                        setTariffResourceId(event.target.value);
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
                    </select>
                  </div>
                </>
              ) : null}

              <div className="field-group">
                <label htmlFor="tariff-price" className="field-label">
                  Ставка, RUB *
                </label>
                <input
                  id="tariff-price"
                  className="field-input"
                  inputMode="decimal"
                  value={tariffPrice}
                  onChange={(event) => {
                    setTariffPrice(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="tariff-from" className="field-label">
                  Действует с *
                </label>
                <input
                  id="tariff-from"
                  type="date"
                  className="field-input"
                  value={tariffFrom}
                  onChange={(event) => {
                    setTariffFrom(event.target.value);
                  }}
                />
              </div>

              <div className="field-group">
                <label htmlFor="tariff-to" className="field-label">
                  Действует по
                </label>
                <input
                  id="tariff-to"
                  type="date"
                  className="field-input"
                  value={tariffTo}
                  onChange={(event) => {
                    setTariffTo(event.target.value);
                  }}
                />
              </div>
            </div>

            {tariffError ? (
              <div className="alert-box alert-danger" role="alert">
                <span>{tariffError}</span>
                {tariffStale ? (
                  <div className="state-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={async () => {
                        setTariffStale(false);
                        setTariffError(null);
                        await tariffsQuery.refetch();
                      }}
                    >
                      Обновить тарифы
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="button-row">
              <button
                type="submit"
                className="action-button"
                disabled={createTariffMutation.isPending || updateTariffMutation.isPending}
              >
                {editingTariff ? "Сохранить тариф" : "Создать тариф"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIsTariffOpen(false);
                  setEditingTariff(null);
                }}
              >
                Отмена
              </button>
            </div>
          </form>
        ) : null}

        {tariffsQuery.isPending ? (
          <LoadingState title="Загрузка тарифов" description="Получаем историю ставок…" />
        ) : tariffsQuery.isError ? (
          <ErrorState
            error={tariffsQuery.error}
            title="Не удалось загрузить тарифы"
            onRetry={() => {
              void tariffsQuery.refetch();
            }}
          />
        ) : items.length === 0 && tariffTotal === 0 ? (
          <EmptyState
            title="Тарифы не заданы"
            description="Для выбранной области тарифы ещё не добавлены."
          />
        ) : items.length === 0 ? (
          <div>
            <p className="meta-note">На этой странице тарифов нет. Перейдите на предыдущую страницу.</p>
            <ListPaginationBar
              page={tariffPage}
              totalPages={tariffTotalPages}
              total={tariffTotal}
              onPrev={handlePrevTariffPage}
              onNext={handleNextTariffPage}
            />
          </div>
        ) : (
          <>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Отделение</th>
                    <th>Ресурс</th>
                    <th>Ставка</th>
                    <th>Действует с</th>
                    <th>Действует по</th>
                    {canEditTariff ? <th>Действия</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {items.map((tariff) => {
                    const branch = branchesById.get(tariff.branch_id);
                    const rt = resourceTypesById.get(tariff.resource_type_id);
                    return (
                      <tr key={tariff.id}>
                        <td>{branch ? branch.postal_code : "Отделение"}</td>
                        <td>{rt ? `${rt.name} (${rt.unit_label})` : "Ресурс"}</td>
                        <td>
                          {tariff.price_per_unit} {tariff.currency}
                        </td>
                        <td>{formatRuDateTime(tariff.valid_from)}</td>
                        <td>{tariff.valid_to ? formatRuDateTime(tariff.valid_to) : "Бессрочно"}</td>
                        {canEditTariff ? (
                          <td>
                            <button
                              type="button"
                              className="secondary-button"
                              onClick={() => {
                                setEditingTariff(tariff);
                                setTariffBranchId(tariff.branch_id);
                                setTariffResourceId(tariff.resource_type_id);
                                setTariffPrice(tariff.price_per_unit);
                                setTariffFrom(tariff.valid_from.slice(0, 10));
                                setTariffTo(tariff.valid_to ? tariff.valid_to.slice(0, 10) : "");
                                setTariffError(null);
                                setTariffStale(false);
                                setIsTariffOpen(true);
                              }}
                            >
                              Изменить тариф
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <ListPaginationBar
              page={tariffPage}
              totalPages={tariffTotalPages}
              total={tariffTotal}
              onPrev={handlePrevTariffPage}
              onNext={handleNextTariffPage}
            />
          </>
        )}
      </section>
    );
  }

  const visitors = visitorsQuery.data?.items ?? [];
  const visitorTotal = visitorsQuery.data?.total ?? visitors.length;
  const visitorTotalPages = Math.max(1, Math.ceil(visitorTotal / TARIFFS_VISITORS_PAGE_LIMIT));

  const handlePrevVisitorPage = () => {
    setPagination((prev) => ({
      branchId: branchIdFilter,
      tariffPage: prev.branchId === branchIdFilter ? prev.tariffPage : 1,
      visitorPage: Math.max(1, (prev.branchId === branchIdFilter ? prev.visitorPage : 1) - 1),
    }));
  };

  const handleNextVisitorPage = () => {
    setPagination((prev) => ({
      branchId: branchIdFilter,
      tariffPage: prev.branchId === branchIdFilter ? prev.tariffPage : 1,
      visitorPage: Math.min(
        visitorTotalPages,
        (prev.branchId === branchIdFilter ? prev.visitorPage : 1) + 1,
      ),
    }));
  };

  return (
    <section className="surface-card" aria-labelledby="visitors-heading">
      <div className="feature-header">
        <h2 id="visitors-heading" className="card-title">
          Посещаемость отделений ({visitorTotal})
        </h2>
        {roleCode === "employee" ? (
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setEditingVisitor(null);
              setVisitorBranchId(branchIdFilter || branches[0]?.id || "");
              setVisitorMonth("2026-11");
              setVisitorCount("");
              setVisitorError(null);
              setVisitorStale(false);
              setIsVisitorOpen((open) => !open);
            }}
          >
            {isVisitorOpen && !editingVisitor ? "Скрыть форму" : "Добавить посещаемость"}
          </button>
        ) : null}
      </div>

      {isVisitorOpen && roleCode === "employee" ? (
        <form onSubmit={handleVisitorSubmit} noValidate style={{ marginBottom: 16 }}>
          <div className="form-grid">
            {!editingVisitor ? (
              <div className="field-group">
                <label htmlFor="visitor-branch" className="field-label">
                  Отделение *
                </label>
                <select
                  id="visitor-branch"
                  className="field-select"
                  value={visitorBranchId || branchIdFilter || branches[0]?.id || ""}
                  onChange={(event) => {
                    setVisitorBranchId(event.target.value);
                  }}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.postal_code} · {b.address}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}

            <div className="field-group">
              <label htmlFor="visitor-month" className="field-label">
                Месяц *
              </label>
              <input
                id="visitor-month"
                type="month"
                className="field-input"
                value={visitorMonth}
                onChange={(event) => {
                  setVisitorMonth(event.target.value);
                }}
              />
            </div>

            <div className="field-group">
              <label htmlFor="visitor-count" className="field-label">
                Количество посетителей *
              </label>
              <input
                id="visitor-count"
                type="number"
                min={0}
                className="field-input"
                value={visitorCount}
                onChange={(event) => {
                  setVisitorCount(event.target.value);
                }}
              />
            </div>
          </div>

          {visitorError ? (
            <div className="alert-box alert-danger" role="alert">
              <span>{visitorError}</span>
              {visitorStale ? (
                <div className="state-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={async () => {
                      setVisitorStale(false);
                      setVisitorError(null);
                      await visitorsQuery.refetch();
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
              disabled={createVisitorMutation.isPending || updateVisitorMutation.isPending}
            >
              {editingVisitor ? "Сохранить изменения" : "Сохранить посещаемость"}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setIsVisitorOpen(false);
                setEditingVisitor(null);
              }}
            >
              Отмена
            </button>
          </div>
        </form>
      ) : null}

      {visitorsQuery.isPending ? (
        <LoadingState title="Загрузка посещаемости" description="Получаем данные по месяцам…" />
      ) : visitorsQuery.isError ? (
        <ErrorState
          error={visitorsQuery.error}
          title="Не удалось загрузить посещаемость"
          onRetry={() => {
            void visitorsQuery.refetch();
          }}
        />
      ) : visitors.length === 0 && visitorTotal === 0 ? (
        <EmptyState
          title="Нет данных о посещаемости"
          description="Внесите месячное количество посетителей для расчёта удельных показателей на backend."
        />
      ) : visitors.length === 0 ? (
        <div>
          <p className="meta-note">На этой странице записей посещаемости нет. Перейдите на предыдущую страницу.</p>
          <ListPaginationBar
            page={visitorPage}
            totalPages={visitorTotalPages}
            total={visitorTotal}
            onPrev={handlePrevVisitorPage}
            onNext={handleNextVisitorPage}
          />
        </div>
      ) : (
        <>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Отделение</th>
                  <th>Месяц</th>
                  <th>Посетителей</th>
                  {roleCode === "employee" ? <th>Действия</th> : null}
                </tr>
              </thead>
              <tbody>
                {visitors.map((item) => {
                  const branch = branchesById.get(item.branch_id);
                  return (
                    <tr key={item.id}>
                      <td>{branch ? branch.postal_code : "Отделение"}</td>
                      <td>{item.month}</td>
                      <td>{item.visitors}</td>
                      {roleCode === "employee" ? (
                        <td>
                          <button
                            type="button"
                            className="secondary-button"
                            onClick={() => {
                              setEditingVisitor(item);
                              setVisitorBranchId(item.branch_id);
                              setVisitorMonth(item.month);
                              setVisitorCount(String(item.visitors));
                              setVisitorError(null);
                              setVisitorStale(false);
                              setIsVisitorOpen(true);
                            }}
                          >
                            Изменить
                          </button>
                        </td>
                      ) : null}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ListPaginationBar
            page={visitorPage}
            totalPages={visitorTotalPages}
            total={visitorTotal}
            onPrev={handlePrevVisitorPage}
            onNext={handleNextVisitorPage}
          />
        </>
      )}
    </section>
  );
}
