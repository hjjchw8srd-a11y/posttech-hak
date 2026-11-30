import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useSearchParams, useNavigate } from "react-router";

import { useAuth } from "../auth/authContext";
import { ApiClientError, createMutationAttempt } from "../../shared/api/client";
import { invalidateAnalyticsQueries, scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";
import { Pagination } from "../../shared/ui/Pagination";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  canWriteBranches,
  createBranch,
  fetchBranches,
  fetchAllBranches,
  fetchBranchTypes,
  fetchCustomFieldDefinitions,
  fetchRegions,
  fetchSettlements,
  HEATING_KIND_LABELS,
  PLACEMENT_LABELS,
  type BranchCreateSchema,
  type HeatingKind,
} from "./branchesApi";
import {
  validateAndCollectCustomValues,
  type CustomFieldDraftMap,
  type CustomFieldDraftValue,
} from "./customFieldsHelpers";
import { DynamicCustomFieldInputs } from "./DynamicCustomFieldsSection";
import "./feature-layout.css";

const PAGE_LIMIT = 20;

interface CreateBranchDraft {
  region_id: string;
  settlement_id: string;
  branch_type_id: string;
  postal_code: string;
  address: string;
  area_m2: string;
  heated_area_m2: string;
  placement_type: keyof typeof PLACEMENT_LABELS | "";
  floors: string;
  days: number[];
  opens: string;
  closes: string;
  timezone: string;
  heating_kind: HeatingKind | "";
}

const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

function clockMinutes(time: string) {
  const [hours, minutes] = time.split(":").map(Number);
  return hours === undefined || minutes === undefined ? NaN : hours * 60 + minutes;
}

function buildEmptyBranchDraft(defaultTimezone = "Europe/Moscow"): CreateBranchDraft {
  return {
    region_id: "",
    settlement_id: "",
    branch_type_id: "",
    postal_code: "",
    address: "",
    area_m2: "",
    heated_area_m2: "",
    placement_type: "",
    floors: "",
    days: [1, 2, 3, 4, 5],
    opens: "09:00",
    closes: "18:00",
    timezone: defaultTimezone,
    heating_kind: "",
  };
}

export function BranchesRegistryPage() {
  const client = useApiClient();
  const navigate = useNavigate();
  const location = useLocation();
  const addEquipmentAfterCreate = useRef(false);
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const qParam = searchParams.get("q") ?? "";
  const regionParam = searchParams.get("region_id") ?? "";
  const settlementParam = searchParams.get("settlement_id") ?? "";
  const sortParam = searchParams.get("sort") ?? "postal_code";
  const rawPage = Number(searchParams.get("page") ?? "1");
  const currentPage = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage : 1;
  const offset = (currentPage - 1) * PAGE_LIMIT;

  const [searchInput, setSearchInput] = useState(qParam);
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [draft, setDraft] = useState<CreateBranchDraft>(() => buildEmptyBranchDraft());
  const [customDraft, setCustomDraft] = useState<CustomFieldDraftMap>({});
  const [formErrors, setFormErrors] = useState<Partial<Record<keyof CreateBranchDraft, string>>>(
    {},
  );
  const [customFieldErrors, setCustomFieldErrors] = useState<Record<string, string>>({});
  const [createError, setCreateError] = useState<string | null>(null);
  const attemptRef = useRef(createMutationAttempt());

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

  const branchQueryFilters = useMemo(
    () => ({
      limit: PAGE_LIMIT,
      offset,
      q: qParam.trim() || undefined,
      region_id: regionParam || undefined,
      settlement_id: settlementParam || undefined,
      sort: sortParam || undefined,
    }),
    [offset, qParam, regionParam, settlementParam, sortParam],
  );

  const branchesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", branchQueryFilters),
    queryFn: ({ signal }) => fetchBranches(client, branchQueryFilters, signal),
    enabled: Boolean(user),
  });

  const branchChoicesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal),
    enabled: Boolean(user),
  });

  const regionsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "regions", { all: true }),
    queryFn: ({ signal }) => fetchRegions(client, undefined, signal),
    enabled: Boolean(user),
  });

  const filterSettlementsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "settlements", { region_id: regionParam || "all" }),
    queryFn: ({ signal }) =>
      fetchSettlements(
        client,
        { region_id: regionParam || undefined },
        signal,
      ),
    enabled: Boolean(user),
  });

  const formSettlementsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "settlements", {
      region_id: draft.region_id || "all-form",
    }),
    queryFn: ({ signal }) =>
      fetchSettlements(
        client,
        { region_id: draft.region_id || undefined },
        signal,
      ),
    enabled: Boolean(user) && isCreateOpen && Boolean(draft.region_id),
  });

  const branchTypesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branch-types"),
    queryFn: ({ signal }) => fetchBranchTypes(client, signal),
    enabled: Boolean(user),
  });

  const branchFieldsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "custom-fields", { entity_type: "branch" }),
    queryFn: ({ signal }) => fetchCustomFieldDefinitions(client, "branch", signal),
    enabled: user !== null && canWriteBranches(user.role_code),
  });

  const activeBranchFields = useMemo(
    () =>
      (branchFieldsQuery.data?.items ?? []).filter(
        (item) => item.active && item.archived_at === null,
      ),
    [branchFieldsQuery.data?.items],
  );

  const regionsById = useMemo(
    () => new Map((regionsQuery.data?.items ?? []).map((item) => [item.id, item])),
    [regionsQuery.data?.items],
  );

  const settlementsById = useMemo(
    () => new Map((filterSettlementsQuery.data?.items ?? []).map((item) => [item.id, item])),
    [filterSettlementsQuery.data?.items],
  );

  const branchTypesById = useMemo(
    () => new Map((branchTypesQuery.data?.items ?? []).map((item) => [item.id, item])),
    [branchTypesQuery.data?.items],
  );

  const updateFilters = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams);
      for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === "") {
          next.delete(key);
        } else {
          next.set(key, value);
        }
      }
      setSearchParams(next);
    },
    [searchParams, setSearchParams],
  );

  const handleSearchSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      updateFilters({ q: searchInput.trim() || null, page: "1" });
    },
    [searchInput, updateFilters],
  );

  const handleResetFilters = useCallback(() => {
    setSearchInput("");
    setSearchParams({});
  }, [setSearchParams]);

  const createMutation = useMutation({
    mutationFn: (payload: BranchCreateSchema) =>
      createBranch(client, payload, attemptRef.current.key),
    onSuccess: async (created) => {
      await invalidateAnalyticsQueries(queryClient, scope);
      attemptRef.current.reset();
      setCreateError(null);
      setCustomFieldErrors({});
      setIsCreateOpen(false);
      if (addEquipmentAfterCreate.current) navigate(`/branches/${created.id}?tab=equipment&add_equipment=1`);
      setDraft(buildEmptyBranchDraft());
      setCustomDraft({});
      void queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "branches"],
      });
    },
    onError: (error) => {
      setCreateError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось создать отделение. Повторите попытку.",
      );
      if (error instanceof ApiClientError && error.status === 422) {
        void branchFieldsQuery.refetch();
      }
    },
  });

  const handleCustomFieldChange = useCallback(
    (definitionId: string, nextValue: CustomFieldDraftValue) => {
      setCustomDraft((prev) => ({ ...prev, [definitionId]: nextValue }));
      setCustomFieldErrors((prev) => {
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
      addEquipmentAfterCreate.current = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("name") === "with_equipment";
      const nextErrors: Partial<Record<keyof CreateBranchDraft, string>> = {};
      if (!draft.region_id) {
        nextErrors.region_id = "Выберите регион.";
      }
      if (!draft.settlement_id) {
        nextErrors.settlement_id = "Выберите населённый пункт.";
      }
      if (!draft.branch_type_id) {
        nextErrors.branch_type_id = "Выберите тип отделения.";
      }
      if (!/^\d{6}$/.test(draft.postal_code.trim())) {
        nextErrors.postal_code = "Индекс должен состоять ровно из 6 цифр.";
      }
      if (draft.address.trim().length < 3) {
        nextErrors.address = "Введите адрес (минимум 3 символа).";
      }
      const normalizedArea = draft.area_m2.trim().replace(",", ".");
      const areaNum = Number(normalizedArea);
      if (!normalizedArea || !Number.isFinite(areaNum) || areaNum <= 0) {
        nextErrors.area_m2 = "Площадь должна быть больше 0.";
      }
      const heatedArea = draft.heated_area_m2.trim().replace(",", ".");
      if (!Number.isFinite(Number(heatedArea)) || Number(heatedArea) <= 0 || Number(heatedArea) > areaNum) {
        nextErrors.heated_area_m2 = "Укажите отапливаемую площадь больше 0 и не больше общей.";
      }
      if (!draft.placement_type) {
        nextErrors.placement_type = "Выберите размещение отделения.";
      }
      const floorsNum = Number(draft.floors);
      if (!Number.isInteger(floorsNum) || floorsNum < 1) {
        nextErrors.floors = "Количество этажей — целое число от 1.";
      }
      if (!draft.heating_kind) {
        nextErrors.heating_kind = "Выберите тип отопления.";
      }
      const hoursNum = draft.days.length * (clockMinutes(draft.closes) - clockMinutes(draft.opens)) / 60;
      if (!Number.isFinite(hoursNum) || hoursNum <= 0) {
        nextErrors.days = "Выберите рабочие дни и укажите время закрытия позже времени открытия.";
      }

      const customValidation = validateAndCollectCustomValues(activeBranchFields, customDraft);

      setFormErrors(nextErrors);
      setCustomFieldErrors(customValidation.errors);
      if (
        !draft.placement_type || !draft.heating_kind || Object.keys(nextErrors).length > 0 ||
        Object.keys(customValidation.errors).length > 0
      ) {
        setCreateError("Проверьте корректность заполнения обязательных полей формы.");
        return;
      }

      setCreateError(null);
      createMutation.mutate({
        postal_code: draft.postal_code.trim(),
        settlement_id: draft.settlement_id,
        branch_type_id: draft.branch_type_id,
        address: draft.address.trim(),
        area_m2: normalizedArea,
        heated_area_m2: heatedArea,
        placement_type: draft.placement_type,
        floors: floorsNum,
        weekly_open_hours: String(Number(hoursNum.toFixed(6))),
        timezone: draft.timezone.trim() || "Europe/Moscow",
        schedule: [...draft.days].sort((a, b) => a - b).map((weekday) => ({
          weekday, open: draft.opens, close: draft.closes,
        })),
        responsible_user_ids: user ? [user.id] : [],
        heating_kind: draft.heating_kind,
        custom_values: customValidation.values,
      });
    },
    [activeBranchFields, createMutation, customDraft, draft, user],
  );

  if (!user) {
    return null;
  }

  const canWrite = canWriteBranches(user.role_code);
  const branches = branchesQuery.data?.items ?? [];
  const totalCount = branchesQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_LIMIT));
  const regions = regionsQuery.data?.items ?? [];
  const filterSettlements = filterSettlementsQuery.data?.items ?? [];
  const formSettlements = formSettlementsQuery.data?.items ?? [];
  const branchTypes = (branchTypesQuery.data?.items ?? []).filter((item) => item.active);

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">{user?.role_code === "engineer" ? "Мои ОПС" : "Отделения"}</h1>
          <p className="page-subtitle">
            Реестр отделений связи в вашей области доступа, паспорта, параметры и оборудование.
          </p>
        </div>

        {canWrite ? (
          <button
            type="button"
            className="action-button"
            onClick={() => {
              setIsCreateOpen((open) => !open);
              setCreateError(null);
            }}
          >
            {isCreateOpen ? "Скрыть форму создания" : "Добавить отделение"}
          </button>
        ) : null}
      </div>

      {location.state?.branchDeleted ? <div className="alert-box alert-success action-feedback" role="status">ОПС удалено из рабочих списков. История сохранена.</div> : null}

      {isCreateOpen && canWrite ? (
        <section className="surface-card branch-create-panel" aria-labelledby="create-branch-heading">
          <h2 id="create-branch-heading" className="card-title">
            Новое отделение
          </h2>
          <p className="meta-note">Заполните поля со звёздочкой. Паспорт нужен для подбора аналогов при первой квитанции.</p>
          <form onSubmit={handleCreateSubmit} noValidate>
            <div className="form-grid">
              <div className="field-group">
                <label htmlFor="create-region" className="field-label">
                  Регион *
                </label>
                <SelectField
                  id="create-region"
                  className="field-select"
                  value={draft.region_id}
                  onChange={(event) => {
                    const nextRegion = event.target.value;
                    setDraft((prev) => ({
                      ...prev,
                      region_id: nextRegion,
                      settlement_id: "",
                    }));
                  }}
                >
                  <option value="">Выберите регион</option>
                  {regions.map((region) => (
                    <option key={region.id} value={region.id}>
                      {region.name}
                    </option>
                  ))}
                </SelectField>
                {formErrors.region_id ? (
                  <span className="field-error" role="alert">
                    {formErrors.region_id}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-settlement" className="field-label">
                  Населённый пункт *
                </label>
                <SelectField
                  id="create-settlement"
                  className="field-select"
                  value={draft.settlement_id}
                  disabled={!draft.region_id}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, settlement_id: val }));
                  }}
                >
                  <option value="">
                    {draft.region_id
                      ? "Выберите населённый пункт"
                      : "Сначала выберите регион"}
                  </option>
                  {formSettlements.map((settlement) => (
                    <option key={settlement.id} value={settlement.id}>
                      {settlement.name}
                    </option>
                  ))}
                </SelectField>
                {formErrors.settlement_id ? (
                  <span className="field-error" role="alert">
                    {formErrors.settlement_id}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-branch-type" className="field-label">
                  Тип отделения *
                </label>
                <SelectField
                  id="create-branch-type"
                  className="field-select"
                  value={draft.branch_type_id}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, branch_type_id: val }));
                  }}
                >
                  <option value="">Выберите тип</option>
                  {branchTypes.map((bt) => (
                    <option key={bt.id} value={bt.id}>
                      {bt.name}
                    </option>
                  ))}
                </SelectField>
                {formErrors.branch_type_id ? (
                  <span className="field-error" role="alert">
                    {formErrors.branch_type_id}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-postal-code" className="field-label">
                  Почтовый индекс *
                </label>
                <input
                  id="create-postal-code"
                  className="field-input"
                  value={draft.postal_code}
                  placeholder="170000"
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, postal_code: val }));
                  }}
                />
                {formErrors.postal_code ? (
                  <span className="field-error" role="alert">
                    {formErrors.postal_code}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-address" className="field-label">
                  Адрес *
                </label>
                <input
                  id="create-address"
                  className="field-input"
                  value={draft.address}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, address: val }));
                  }}
                />
                {formErrors.address ? (
                  <span className="field-error" role="alert">
                    {formErrors.address}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-area" className="field-label">
                  Площадь, м² *
                </label>
                <input
                  id="create-area"
                  className="field-input"
                  inputMode="decimal"
                  value={draft.area_m2}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, area_m2: val }));
                  }}
                />
                {formErrors.area_m2 ? (
                  <span className="field-error" role="alert">
                    {formErrors.area_m2}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-floors" className="field-label">
                  Этажей *
                </label>
                <input
                  id="create-floors"
                  type="number"
                  min={1}
                  className="field-input"
                  value={draft.floors}
                  onChange={(event) => {
                    const val = event.target.value;
                    setDraft((prev) => ({ ...prev, floors: val }));
                  }}
                />
                {formErrors.floors ? (
                  <span className="field-error" role="alert">
                    {formErrors.floors}
                  </span>
                ) : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-heated-area" className="field-label">Отапливаемая площадь, м² *</label>
                <input id="create-heated-area" className="field-input" inputMode="decimal"
                  value={draft.heated_area_m2}
                  onChange={(event) => setDraft({ ...draft, heated_area_m2: event.target.value })} />
                {formErrors.heated_area_m2 ? <span className="field-error" role="alert">{formErrors.heated_area_m2}</span> : null}
              </div>
              <div className="field-group">
                <label htmlFor="create-placement" className="field-label">Размещение *</label>
                <SelectField id="create-placement" className="field-select" value={draft.placement_type}
                  onChange={(event) => setDraft({ ...draft, placement_type: event.target.value as CreateBranchDraft["placement_type"] })}>
                  <option value="">Выберите размещение</option>
                  {Object.entries(PLACEMENT_LABELS).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                </SelectField>
                {formErrors.placement_type ? <span className="field-error" role="alert">{formErrors.placement_type}</span> : null}
              </div>

              <div className="field-group">
                <label htmlFor="create-heating" className="field-label">
                  Отопление *
                </label>
                <SelectField
                  id="create-heating"
                  className="field-select"
                  value={draft.heating_kind}
                  onChange={(event) => {
                    const val = event.target.value as CreateBranchDraft["heating_kind"];
                    setDraft((prev) => ({ ...prev, heating_kind: val }));
                  }}
                >
                  <option value="">Выберите отопление</option>
                  {Object.entries(HEATING_KIND_LABELS).map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </SelectField>
                {formErrors.heating_kind ? <span className="field-error" role="alert">{formErrors.heating_kind}</span> : null}
              </div>
            </div>
            <fieldset className="field-group">
              <legend className="field-label">График работы *</legend>
              <div className="button-row">
                {WEEKDAYS.map((day, index) => (
                  <label key={day} className="field-label">
                    <input type="checkbox" checked={draft.days.includes(index + 1)} onChange={(event) => {
                      const checked = event.target.checked;
                      setDraft((prev) => ({
                        ...prev,
                        days: checked ? [...prev.days, index + 1] : prev.days.filter((value) => value !== index + 1),
                      }));
                    }} /> {day}
                  </label>
                ))}
              </div>
              <div className="form-grid">
                <label className="field-label">Открытие
                  <input type="time" className="field-input" value={draft.opens}
                    onChange={(event) => setDraft({ ...draft, opens: event.target.value })} />
                </label>
                <label className="field-label">Закрытие
                  <input type="time" className="field-input" value={draft.closes}
                    onChange={(event) => setDraft({ ...draft, closes: event.target.value })} />
                </label>
              </div>
              {formErrors.days ? <span className="field-error" role="alert">{formErrors.days}</span> : null}
            </fieldset>

            {activeBranchFields.length > 0 ? (
              <div style={{ marginBottom: 16 }}>
                <h3 className="card-title">Дополнительные параметры</h3>
                <DynamicCustomFieldInputs
                  definitions={activeBranchFields}
                  draft={customDraft}
                  fieldErrors={customFieldErrors}
                  idPrefix="create-branch-cf"
                  onChange={handleCustomFieldChange}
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
                disabled={createMutation.isPending}
              >
                {createMutation.isPending ? "Сохранение…" : "Создать отделение"}
              </button>
              <button type="submit" name="with_equipment" className="secondary-button" disabled={createMutation.isPending}>
                Создать и добавить оборудование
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

      <section className="surface-card" aria-label="Фильтры реестра">
        <form onSubmit={handleSearchSubmit} className="filter-grid">
          <div className="field-group">
            <label htmlFor="filter-q" className="field-label">
              Поиск по индексу, городу, области или улице
            </label>
            <SearchableSelect id="filter-q" value={searchInput} allowFreeText
              placeholder="Введите индекс, город или улицу"
              options={[{ value: "", label: "Все доступные отделения" }, ...(branchChoicesQuery.data?.items ?? [])
                .filter(branch => (!settlementParam || branch.settlement_id === settlementParam)
                  && (!regionParam || settlementsById.get(branch.settlement_id)?.region_id === regionParam))
                .map(branch => ({ value: branch.postal_code, label: `${branch.postal_code} · ${branch.address}`,
                  searchText: `${settlementsById.get(branch.settlement_id)?.name ?? ""} ${regionsById.get(settlementsById.get(branch.settlement_id)?.region_id ?? "")?.name ?? ""}` }))]}
              onChange={setSearchInput} />
          </div>

          <div className="field-group">
            <label htmlFor="filter-region" className="field-label">
              Регион
            </label>
            <SearchableSelect id="filter-region" value={regionParam}
              options={[{ value: "", label: "Все доступные регионы" }, ...regions.map(item => ({ value: item.id, label: item.name }))]}
              onChange={value => updateFilters({ region_id: value || null, settlement_id: null, page: "1" })} />
          </div>

          <div className="field-group">
            <label htmlFor="filter-settlement" className="field-label">
              Населённый пункт
            </label>
            <SearchableSelect id="filter-settlement" value={settlementParam}
              options={[{ value: "", label: "Все населённые пункты" }, ...filterSettlements.map(item => ({ value: item.id, label: item.name }))]}
              onChange={value => updateFilters({ settlement_id: value || null, page: "1" })} />
          </div>

          <div className="field-group">
            <label htmlFor="filter-sort" className="field-label">
              Сортировка
            </label>
            <SelectField
              id="filter-sort"
              className="field-select"
              value={sortParam}
              onChange={(event) => {
                updateFilters({ sort: event.target.value, page: "1" });
              }}
            >
              <option value="postal_code">Индекс (по возрастанию)</option>
              <option value="-postal_code">Индекс (по убыванию)</option>
              <option value="area_m2">Площадь (по возрастанию)</option>
              <option value="-area_m2">Площадь (по убыванию)</option>
              <option value="-updated_at">Недавно обновлённые</option>
            </SelectField>
          </div>

          <div className="button-row registry-filter-actions">
            <button type="button" className="secondary-button" onClick={handleResetFilters}>
              Сбросить
            </button>
            <button type="submit" className="action-button">
              Применить
            </button>
          </div>
        </form>
      </section>

      {branchesQuery.isPending ? (
        <LoadingState
          title="Загрузка реестра отделений"
          description="Получаем отделения в вашей области доступа…"
        />
      ) : null}

      {branchesQuery.isError ? (
        <ErrorState
          error={branchesQuery.error}
          title="Не удалось загрузить реестр отделений"
          onRetry={() => {
            void branchesQuery.refetch();
          }}
        />
      ) : null}

      {!branchesQuery.isPending && !branchesQuery.isError && branches.length === 0 ? (
        <EmptyState
          title="Отделения не найдены"
          description="Попробуйте изменить параметры поиска или сбросить фильтры."
          actionLabel="Сбросить фильтры"
          onAction={handleResetFilters}
        />
      ) : null}

      {!branchesQuery.isPending && !branchesQuery.isError && branches.length > 0 ? (
        <section className="surface-card" aria-label="Таблица отделений">
          <div className="feature-header">
            <h2 className="card-title">Найдено отделений: {totalCount}</h2>
            <StatusBadge tone="info">
              Страница {currentPage} из {totalPages}
            </StatusBadge>
          </div>

          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Индекс</th>
                  <th>Населённый пункт</th>
                  <th>Адрес</th>
                  <th>Тип</th>
                  <th>Отопление</th>
                  <th>Площадь, м²</th>
                  <th>Этажей</th>
                </tr>
              </thead>
              <tbody>
                {branches.map((branch) => {
                  const settlement = settlementsById.get(branch.settlement_id);
                  const region = settlement ? regionsById.get(settlement.region_id) : undefined;
                  const branchType = branchTypesById.get(branch.branch_type_id);
                  return (
                    <tr key={branch.id}>
                      <td>
                        <Link to={`/branches/${branch.id}`} className="table-link">
                          {branch.postal_code}
                        </Link>
                      </td>
                      <td>
                        <div className="wrap-text">
                          {settlement ? settlement.name : "Не указан"}
                        </div>
                        {region ? <div className="meta-note">{region.name}</div> : null}
                      </td>
                      <td className="wrap-text">{branch.address}</td>
                      <td>{branchType ? branchType.name : "Не указан"}</td>
                      <td>{HEATING_KIND_LABELS[branch.heating_kind]}</td>
                      <td>{branch.area_m2}</td>
                      <td>{branch.floors}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <Pagination page={currentPage} totalPages={totalPages} total={totalCount}
            onPageChange={page => updateFilters({ page: String(page) })} />
        </section>
      ) : null}
    </div>
  );
}
