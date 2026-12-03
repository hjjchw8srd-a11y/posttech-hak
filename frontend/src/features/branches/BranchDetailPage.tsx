import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { EngineerMetersPanel } from "./EngineerMetersPanel";
import { ElectricEquipmentForm } from "./ElectricEquipmentForm";
import { OwnerReceiptComparison } from "../analytics/ReceiptMonthComparison";
import { useAuth } from "../auth/authContext";
import { BenefitCalculator } from "../analytics/BenefitCalculator";
import { isValidIsoMonth } from "../analytics/analyticsApi";
import {
  ApiClientError,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";
import { invalidateAnalyticsQueries, scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { previousMonth } from "../../shared/lib/format";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  archiveBranch,
  canWriteBranches,
  canDeleteBranch,
  canWriteCustomValues,
  canWriteEquipment,
  archiveEquipment,
  createEquipment,
  deleteBranchPhoto,
  fetchBranchCustomValues,
  fetchBranchDetail,
  fetchBranchEquipment,
  fetchBranchTypes,
  fetchCustomFieldDefinitions,
  fetchEquipmentCustomValues,
  fetchEquipmentTypes,
  fetchRegions,
  fetchSettlements,
  HEATING_KIND_LABELS,
  PLACEMENT_LABELS,
  saveBranchCustomValues,
  saveEquipmentCustomValues,
  updateBranch,
  updateEquipment,
  uploadBranchPhoto,
  type BranchPatchSchema,
  type BranchSchema,
  type CustomValueSchema,
  type EquipmentCreateSchema,
  type EquipmentPatchSchema,
  type EquipmentSchema,
  type HeatingKind,
} from "./branchesApi";
import {
  validateAndCollectCustomValues,
  type CustomFieldDraftMap,
  type CustomFieldDraftValue,
} from "./customFieldsHelpers";
import {
  DynamicCustomFieldInputs,
  DynamicCustomFieldsSection,
} from "./DynamicCustomFieldsSection";
import "./feature-layout.css";
import { DeleteBranchDialog } from "./DeleteBranchDialog";
import { BranchResponsibilityPanel } from "./BranchResponsibilityPanel";

const ClosurePanel = lazy(async () => ({
  default: (await import("../engineering/ClosurePanel")).ClosurePanel,
}));

type DetailTab = "meters" | "passport" | "equipment" | "resources" | "maintenance" | "analytics";

interface BranchEditDraft {
  region_id: string;
  settlement_id: string;
  branch_type_id: string;
  postal_code: string;
  address: string;
  area_m2: string;
  heated_area_m2: string;
  placement_type: keyof typeof PLACEMENT_LABELS | "";
  floors: string;
  weekly_open_hours: string;
  timezone: string;
  heating_kind: HeatingKind;
}

interface EquipmentEditDraft {
  name: string;
  equipment_type_id: string;
  serial_number: string;
  installed_on: string;
}

const WEEKDAY_NAMES: Readonly<Record<number, string>> = {
  1: "Пн",
  2: "Вт",
  3: "Ср",
  4: "Чт",
  5: "Пт",
  6: "Сб",
  7: "Вс",
};

function branchToDraft(
  branch: BranchSchema,
  settlementRegionMap: ReadonlyMap<string, string>,
): BranchEditDraft {
  return {
    region_id: settlementRegionMap.get(branch.settlement_id) ?? "",
    settlement_id: branch.settlement_id,
    branch_type_id: branch.branch_type_id,
    postal_code: branch.postal_code,
    address: branch.address,
    area_m2: branch.area_m2,
    heated_area_m2: branch.heated_area_m2 ?? "",
    placement_type: branch.placement_type ?? "",
    floors: String(branch.floors),
    weekly_open_hours: branch.weekly_open_hours,
    timezone: branch.timezone,
    heating_kind: branch.heating_kind,
  };
}

export function BranchDetailPage() {
  const { branchId = "" } = useParams<{ branchId: string }>();
  const navigate = useNavigate();
  const client = useApiClient();
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [isDeleted, setIsDeleted] = useState(false);
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { user, handleSessionExpired } = useAuth();

  const [activeTab, setActiveTab] = useState<DetailTab>(() => searchParams.get("tab") === "equipment" ? "equipment" : "passport");
  const [closureOpened, setClosureOpened] = useState(false);
  const [isEditingBranch, setIsEditingBranch] = useState(false);
  const [branchDraft, setBranchDraft] = useState<BranchEditDraft | null>(null);
  const [branchSaveError, setBranchSaveError] = useState<string | null>(null);
  const [branchStaleConflict, setBranchStaleConflict] = useState(false);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const photoUploadAttemptRef = useRef(createMutationAttempt());

  const [showExpectation, setShowExpectation] = useState(false);
  const [energyEditing, setEnergyEditing] = useState<EquipmentSchema | null>(null);
  const [isAddingEquipment, setIsAddingEquipment] = useState(() => searchParams.get("add_equipment") === "1");
  const [newEquipmentName, setNewEquipmentName] = useState("");
  const [newEquipmentTypeId, setNewEquipmentTypeId] = useState("");
  const [newEquipmentSerial, setNewEquipmentSerial] = useState("");
  const [newEquipmentInstalledOn, setNewEquipmentInstalledOn] = useState("");
  const [newEqCustomDraft, setNewEqCustomDraft] = useState<CustomFieldDraftMap>({});
  const [newEqCustomErrors, setNewEqCustomErrors] = useState<Record<string, string>>({});
  const [equipmentFormError, setEquipmentFormError] = useState<string | null>(null);
  const equipmentCreateAttemptRef = useRef(createMutationAttempt());

  const [selectedEquipment, setSelectedEquipment] = useState<EquipmentSchema | null>(null);
  const [equipmentEditDraft, setEquipmentEditDraft] = useState<EquipmentEditDraft | null>(null);
  const [equipmentEditError, setEquipmentEditError] = useState<string | null>(null);
  const [equipmentStaleConflict, setEquipmentStaleConflict] = useState(false);
  const [equipmentToDelete, setEquipmentToDelete] = useState<EquipmentSchema | null>(null);
  const [equipmentDeleteError, setEquipmentDeleteError] = useState<string | null>(null);

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

  const branchQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branch-detail", { branchId }),
    queryFn: ({ signal }) => fetchBranchDetail(client, branchId, signal),
    enabled: Boolean(user) && Boolean(branchId),
  });

  const regionsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "regions", { all: true }),
    queryFn: ({ signal }) => fetchRegions(client, undefined, signal),
    enabled: Boolean(user),
  });

  const settlementsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "settlements", { all: true }),
    queryFn: ({ signal }) => fetchSettlements(client, undefined, signal),
    enabled: Boolean(user),
  });

  const branchTypesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branch-types"),
    queryFn: ({ signal }) => fetchBranchTypes(client, signal),
    enabled: Boolean(user),
  });

  const equipmentTypesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "equipment-types"),
    queryFn: ({ signal }) => fetchEquipmentTypes(client, signal),
    enabled: Boolean(user),
  });

  const equipmentQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
    queryFn: ({ signal }) => fetchBranchEquipment(client, branchId, signal),
    enabled: Boolean(user) && Boolean(branchId),
  });

  const branchFieldsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "custom-fields", { entity_type: "branch" }),
    queryFn: ({ signal }) => fetchCustomFieldDefinitions(client, "branch", signal),
    enabled: Boolean(user),
  });

  const equipmentFieldsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "custom-fields", { entity_type: "equipment" }),
    queryFn: ({ signal }) => fetchCustomFieldDefinitions(client, "equipment", signal),
    enabled: Boolean(user),
  });

  const branchValuesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branch-custom-values", { branchId }),
    queryFn: ({ signal }) => fetchBranchCustomValues(client, branchId, signal),
    enabled: Boolean(user) && Boolean(branchId),
  });

  const selectedEquipmentId = selectedEquipment?.id ?? "";
  const equipmentValuesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "equipment-custom-values", {
      equipmentId: selectedEquipmentId,
    }),
    queryFn: ({ signal }) => fetchEquipmentCustomValues(client, selectedEquipmentId, signal),
    enabled: Boolean(user) && Boolean(selectedEquipmentId),
  });

  const regionsById = useMemo(
    () => new Map((regionsQuery.data?.items ?? []).map((item) => [item.id, item])),
    [regionsQuery.data?.items],
  );
  const settlementsById = useMemo(
    () => new Map((settlementsQuery.data?.items ?? []).map((item) => [item.id, item])),
    [settlementsQuery.data?.items],
  );
  const settlementRegionMap = useMemo(
    () => new Map((settlementsQuery.data?.items ?? []).map((item) => [item.id, item.region_id])),
    [settlementsQuery.data?.items],
  );
  const branchTypesById = useMemo(
    () => new Map((branchTypesQuery.data?.items ?? []).map((item) => [item.id, item])),
    [branchTypesQuery.data?.items],
  );
  const equipmentTypesById = useMemo(
    () => new Map((equipmentTypesQuery.data?.items ?? []).map((item) => [item.id, item])),
    [equipmentTypesQuery.data?.items],
  );

  const branchData = branchQuery.data?.branch;
  const branchEtag =
    branchQuery.data?.etag ?? (branchData ? normalizeEtag(branchData.version) : '"1"');

  useEffect(() => {
    if (branchData && isEditingBranch && !branchDraft) {
      setBranchDraft(branchToDraft(branchData, settlementRegionMap));
    }
  }, [branchData, branchDraft, isEditingBranch, settlementRegionMap]);

  const invalidateBranchQueries = useCallback(async () => {
    await invalidateAnalyticsQueries(queryClient, scope);
    await queryClient.invalidateQueries({
      queryKey: scopedQueryKey(scope, "branch-detail", { branchId }),
    });
    await queryClient.invalidateQueries({
      queryKey: [scope.userId, scope.scopeRevision, "branches"],
    });
    await queryClient.invalidateQueries({
      queryKey: scopedQueryKey(scope, "branch-custom-values", { branchId }),
    });
  }, [branchId, queryClient, scope]);

  const branchDeleteMutation = useMutation({
    mutationFn: () => archiveBranch(client, branchId, branchEtag),
    onSuccess: async () => {
      setIsDeleteOpen(false);
      setIsDeleted(true);
      await queryClient.invalidateQueries({ queryKey: scopedQueryKey(scope, "branch-detail", { branchId }), refetchType: "none" });
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({ predicate: query => query.queryKey[0] === scope.userId
        && query.queryKey[1] === scope.scopeRevision
        && ["branches", "meters", "readings", "tariffs", "visitors", "tasks"].includes(String(query.queryKey[2])) });
    },
  });

  useEffect(() => {
    if (!isDeleted) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(() => navigate("/branches", { replace: true, state: { branchDeleted: true } }), reduced ? 0 : 140);
    return () => window.clearTimeout(timer);
  }, [isDeleted, navigate]);

  const branchPatchMutation = useMutation({
    mutationFn: (payload: BranchPatchSchema) =>
      updateBranch(client, branchId, branchEtag, payload),
    onSuccess: async () => {
      setBranchSaveError(null);
      setBranchStaleConflict(false);
      setIsEditingBranch(false);
      setBranchDraft(null);
      await invalidateBranchQueries();
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setBranchStaleConflict(true);
        setBranchSaveError(
          "Паспорт был обновлён другим пользователем (412). Черновик сохранён: загрузите свежую версию.",
        );
        return;
      }
      setBranchSaveError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось сохранить изменения паспорта.",
      );
    },
  });

  const handleSaveBranchEdit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!branchDraft) {
        return;
      }
      const areaNormalized = branchDraft.area_m2.trim().replace(",", ".");
      const heatedArea = branchDraft.heated_area_m2.trim().replace(",", ".");
      const floorsNum = Number(branchDraft.floors);
      if (!branchDraft.settlement_id || !branchDraft.branch_type_id) {
        setBranchSaveError("Выберите населённый пункт и тип отделения.");
        return;
      }
      if (!/^\d{6}$/.test(branchDraft.postal_code.trim()) || branchDraft.address.trim().length < 3) {
        setBranchSaveError("Проверьте индекс (6 цифр) и адрес отделения.");
        return;
      }
      if (!Number.isFinite(Number(areaNormalized)) || Number(areaNormalized) <= 0 || floorsNum < 1) {
        setBranchSaveError("Проверьте площадь и этажность отделения.");
        return;
      }
      if (heatedArea && (!Number.isFinite(Number(heatedArea)) || Number(heatedArea) <= 0
        || Number(heatedArea) > Number(areaNormalized))) {
        setBranchSaveError("Отапливаемая площадь должна быть больше 0 и не больше общей.");
        return;
      }
      setBranchSaveError(null);
      branchPatchMutation.mutate({
        postal_code: branchDraft.postal_code.trim(),
        settlement_id: branchDraft.settlement_id,
        branch_type_id: branchDraft.branch_type_id,
        address: branchDraft.address.trim(),
        area_m2: areaNormalized,
        heated_area_m2: heatedArea || undefined,
        placement_type: branchDraft.placement_type || undefined,
        floors: floorsNum,
        weekly_open_hours: branchDraft.weekly_open_hours.trim().replace(",", "."),
        timezone: branchDraft.timezone.trim(),
        heating_kind: branchDraft.heating_kind,
      });
    },
    [branchDraft, branchPatchMutation],
  );

  const handleSaveBranchCustomValues = useCallback(
    async (values: CustomValueSchema[]) => {
      await saveBranchCustomValues(client, branchId, branchEtag, values);
      await invalidateBranchQueries();
    },
    [branchEtag, branchId, client, invalidateBranchQueries],
  );

  const photoUploadMutation = useMutation({
    mutationFn: (file: File) =>
      uploadBranchPhoto({
        client,
        branchId,
        file,
        idempotencyKey: photoUploadAttemptRef.current.key,
        onUnauthorized: () => handleSessionExpired(),
      }),
    onSuccess: async () => {
      photoUploadAttemptRef.current.reset();
      setSelectedFile(null);
      setPhotoError(null);
      await invalidateBranchQueries();
    },
    onError: (error) => {
      setPhotoError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось загрузить фотографию отделения.",
      );
    },
  });

  const photoDeleteMutation = useMutation({
    mutationFn: (photoId: string) => deleteBranchPhoto(client, photoId),
    onSuccess: async () => {
      setPhotoError(null);
      await invalidateBranchQueries();
    },
    onError: async (error) => {
      setPhotoError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось удалить фотографию.",
      );
      if (error instanceof ApiClientError && [404, 412].includes(error.status)) {
        await invalidateBranchQueries();
      }
    },
  });

  const deleteEquipmentMutation = useMutation({
    mutationFn: (equipment: EquipmentSchema) =>
      archiveEquipment(client, equipment.id, equipment.version),
    onSuccess: async (_, equipment) => {
      setEquipmentToDelete(null);
      setEquipmentDeleteError(null);
      if (selectedEquipment?.id === equipment.id) {
        setSelectedEquipment(null);
        setEquipmentEditDraft(null);
        setEquipmentEditError(null);
        setEquipmentStaleConflict(false);
      }
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
      });
    },
    onError: async (error) => {
      setEquipmentDeleteError(
        error instanceof ApiClientError && error.status === 412
          ? "Оборудование изменено другим пользователем. Список обновлён: выберите оборудование и подтвердите удаление ещё раз."
          : error instanceof ApiClientError ? error.message : "Не удалось удалить оборудование.",
      );
      setEquipmentToDelete(null);
      if (error instanceof ApiClientError && [404, 412].includes(error.status)) {
        await queryClient.invalidateQueries({
          queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
        });
      }
    },
  });

  const createEquipmentMutation = useMutation({
    mutationFn: (payload: EquipmentCreateSchema) =>
      createEquipment(client, payload, equipmentCreateAttemptRef.current.key),
    onSuccess: async () => {
      equipmentCreateAttemptRef.current.reset();
      setEquipmentFormError(null);
      setNewEqCustomErrors({});
      setIsAddingEquipment(false);
      setNewEquipmentName("");
      setNewEquipmentSerial("");
      setNewEquipmentInstalledOn("");
      setNewEqCustomDraft({});
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
      });
    },
    onError: (error) => {
      setEquipmentFormError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось добавить оборудование.",
      );
      if (error instanceof ApiClientError && error.status === 422) {
        void equipmentFieldsQuery.refetch();
      }
    },
  });

  const handleNewEqCustomChange = useCallback(
    (definitionId: string, nextValue: CustomFieldDraftValue) => {
      setNewEqCustomDraft((prev) => ({ ...prev, [definitionId]: nextValue }));
      setNewEqCustomErrors((prev) => {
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

  const updateEquipmentMutation = useMutation({
    mutationFn: (params: { equipment: EquipmentSchema; payload: EquipmentPatchSchema }) =>
      updateEquipment(
        client,
        params.equipment.id,
        normalizeEtag(params.equipment.version),
        params.payload,
      ),
    onSuccess: async (updated) => {
      setEquipmentEditError(null);
      setEquipmentStaleConflict(false);
      setSelectedEquipment(updated);
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
      });
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "precondition") {
        setEquipmentStaleConflict(true);
        setEquipmentEditError(
          "Оборудование изменено другим пользователем (412). Черновик сохранён: обновите список.",
        );
        return;
      }
      setEquipmentEditError(
        error instanceof ApiClientError ? error.message : "Не удалось обновить оборудование.",
      );
    },
  });

  const handleSaveEquipmentCustomValues = useCallback(
    async (values: CustomValueSchema[]) => {
      if (!selectedEquipment) {
        return;
      }
      const updated = await saveEquipmentCustomValues(
        client,
        selectedEquipment.id,
        normalizeEtag(selectedEquipment.version),
        values,
      );
      setSelectedEquipment(updated);
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }),
      });
      await queryClient.invalidateQueries({
        queryKey: scopedQueryKey(scope, "equipment-custom-values", {
          equipmentId: selectedEquipment.id,
        }),
      });
    },
    [branchId, client, queryClient, scope, selectedEquipment],
  );

  if (!user) {
    return null;
  }

  if (branchQuery.isPending) {
    return (
      <LoadingState
        title="Загрузка карточки отделения"
        description="Получаем паспорт, параметры и оборудование…"
      />
    );
  }

  if (branchQuery.isError) {
    return (
      <ErrorState
        error={branchQuery.error}
        title="Не удалось открыть карточку отделения"
        backTo="/branches"
        onRetry={() => {
          void branchQuery.refetch();
        }}
      />
    );
  }

  if (!branchData) {
    return <EmptyState title="Отделение не найдено" description="Проверьте адрес ссылки." actionTo="/branches" actionLabel="К реестру отделений" />;
  }

  const settlement = settlementsById.get(branchData.settlement_id);
  const region = settlement ? regionsById.get(settlement.region_id) : undefined;
  const branchType = branchTypesById.get(branchData.branch_type_id);
  const canEditBranch = canWriteBranches(user.role_code);
  const selectedMonth = searchParams.get("month") ?? "";
  const closureMonth = isValidIsoMonth(selectedMonth) ? selectedMonth : previousMonth();
  const isEngineer = user.role_code === "engineer";
  const canEditEquipment = canWriteEquipment(user.role_code);
  const canEditBranchValues = canWriteCustomValues(user.role_code);
  const canEditEquipmentValues = canWriteCustomValues(user.role_code);
  const equipmentItems = equipmentQuery.data?.items ?? [];
  const equipmentTypes = (equipmentTypesQuery.data?.items ?? []).filter((item) => item.active);
  const branchTypes = (branchTypesQuery.data?.items ?? []).filter((item) => item.active);
  const regions = regionsQuery.data?.items ?? [];
  const editSettlements = (settlementsQuery.data?.items ?? []).filter(
    (item) => !branchDraft?.region_id || item.region_id === branchDraft.region_id,
  );

  return (
    <div className={isDeleted ? "branch-detail branch-deleted" : "branch-detail"} inert={isDeleted}>
      <div className="feature-header">
        <div>
          <Link to="/branches" className="table-link">
            ← Вернуться к реестру отделений
          </Link>
          <h1 className="page-title">
            Отделение {branchData.postal_code} ·{" "}
            {settlement ? settlement.name : "Населённый пункт не указан"}
          </h1>
          <p className="page-subtitle wrap-text">
            {region ? `${region.name}, ` : ""}
            {branchData.address}
          </p>
        </div>
        <div className="button-row">
          {isEngineer && <Link className="secondary-button"
            to={`/engineering/${branchId}`}>Техническое состояние</Link>}
          <StatusBadge tone="info">Версия паспорта: {branchData.version}</StatusBadge>
          {canDeleteBranch(user.role_code, user.id, branchData) ? <button type="button" className="danger-button"
            disabled={isDeleted || branchDeleteMutation.isPending}
            onClick={() => { branchDeleteMutation.reset(); setIsDeleteOpen(true); }}>Удалить ОПС</button> : null}
        </div>
      </div>

      {isDeleteOpen && canDeleteBranch(user.role_code, user.id, branchData) ? <DeleteBranchDialog
        postalCode={branchData.postal_code} pending={branchDeleteMutation.isPending}
        error={branchDeleteMutation.error ? (branchDeleteMutation.error instanceof ApiClientError ? branchDeleteMutation.error.message : "Не удалось удалить ОПС. Попробуйте ещё раз.") : null}
        errorAction={branchDeleteMutation.error instanceof ApiClientError && (
          branchDeleteMutation.error.code === "BRANCH_HAS_ACTIVE_METERS"
            ? <Link to={`/readings?branch_id=${branchId}`}>Перейти к приборам учёта</Link>
            : branchDeleteMutation.error.code === "BRANCH_HAS_ACTIVE_TASKS"
              ? <Link to={`/maintenance?branch_id=${branchId}`}>Перейти к регламентным работам</Link>
              : null
        )}
        stale={branchDeleteMutation.error instanceof ApiClientError && branchDeleteMutation.error.kind === "precondition"}
        onCancel={() => setIsDeleteOpen(false)} onConfirm={() => { if (!branchDeleteMutation.isPending) branchDeleteMutation.mutate(); }}
        onReload={() => { void branchQuery.refetch().then(result => { if (!result.isError) branchDeleteMutation.reset(); }); }} /> : null}

      {isEngineer && <div className="button-row list-search">
        <Link className="secondary-button" to={`/requests?branch_id=${branchId}`}>Заявки ОПС</Link>
        <Link className="secondary-button" to={`/work-orders?branch_id=${branchId}`}>Работы ОПС</Link>
      </div>}
      <div className="tab-row" role="tablist" aria-label="Разделы карточки отделения">
        {(
          [
            ["passport", "Паспорт"],
            ["equipment", "Оборудование"],
            ["meters", "Приборы учёта"],
            ["resources", "Ресурсы и показания"],
            ["maintenance", "Работы и журнал"],
            ["analytics", "Аналитика"],
          ] as const
        ).filter(([tabKey]) => isEngineer ? ["passport", "equipment", "meters"].includes(tabKey) : tabKey !== "meters").map(([tabKey, label]) => (
          <button
            key={tabKey}
            type="button"
            role="tab"
            aria-selected={activeTab === tabKey}
            className={activeTab === tabKey ? "tab-button tab-button-active" : "tab-button"}
            onClick={() => {
              setActiveTab(tabKey);
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === "passport" ? (
        <div className="passport-layout">
          <section className="surface-card" aria-labelledby="passport-heading">
            <div className="feature-header">
              <h2 id="passport-heading" className="card-title">
                Паспорт отделения
              </h2>
              {canEditBranch ? (
                <div className="button-row">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => {
                      if (isEditingBranch) {
                        setIsEditingBranch(false);
                        setBranchDraft(null);
                        setBranchSaveError(null);
                        setBranchStaleConflict(false);
                      } else {
                        setBranchDraft(branchToDraft(branchData, settlementRegionMap));
                        setIsEditingBranch(true);
                      }
                    }}
                  >
                    {isEditingBranch ? "Отменить редактирование" : "Редактировать паспорт"}
                  </button>
                </div>
              ) : null}
            </div>

            {!isEditingBranch || !branchDraft ? (
              <dl className="info-grid">
                <div className="info-item">
                  <dt>Индекс</dt>
                  <dd>{branchData.postal_code}</dd>
                </div>
                <div className="info-item">
                  <dt>Населённый пункт</dt>
                  <dd>{settlement ? settlement.name : "Не указан"}</dd>
                </div>
                <div className="info-item">
                  <dt>Регион</dt>
                  <dd>{region ? region.name : "Не указан"}</dd>
                </div>
                <div className="info-item">
                  <dt>Тип отделения</dt>
                  <dd>{branchType ? branchType.name : "Не указан"}</dd>
                </div>
                <div className="info-item">
                  <dt>Отопление</dt>
                  <dd>{HEATING_KIND_LABELS[branchData.heating_kind]}</dd>
                </div>
                <div className="info-item">
                  <dt>Площадь</dt>
                  <dd>{branchData.area_m2} м²</dd>
                </div>
                <div className="info-item">
                  <dt>Отапливаемая площадь</dt>
                  <dd>{branchData.heated_area_m2 == null ? "—" : `${branchData.heated_area_m2} м²`}</dd>
                </div>
                <div className="info-item">
                  <dt>Размещение</dt>
                  <dd>{branchData.placement_type ? PLACEMENT_LABELS[branchData.placement_type] : "—"}</dd>
                </div>
                <div className="info-item">
                  <dt>Этажность</dt>
                  <dd>{branchData.floors}</dd>
                </div>
                <div className="info-item">
                  <dt>Часов в неделю</dt>
                  <dd>{branchData.weekly_open_hours} ч</dd>
                </div>
                <div className="info-item">
                  <dt>Часовой пояс</dt>
                  <dd>{branchData.timezone}</dd>
                </div>
                <div className="info-item">
                  <dt>График работы</dt>
                  <dd>
                    {branchData.schedule.length > 0
                      ? branchData.schedule
                          .map(
                            (slot) =>
                              `${WEEKDAY_NAMES[slot.weekday] ?? slot.weekday}: ${slot.open}–${slot.close}`,
                          )
                          .join(", ")
                      : "Не задан"}
                  </dd>
                </div>
              </dl>
            ) : (
              <form onSubmit={handleSaveBranchEdit} noValidate>
                <div className="form-grid">
                  <div className="field-group">
                    <label className="field-label">Отапливаемая площадь, м²
                      <input className="field-input" inputMode="decimal" value={branchDraft.heated_area_m2}
                        onChange={(event) => {
                          const val = event.target.value;
                          setBranchDraft((prev) => prev ? { ...prev, heated_area_m2: val } : prev);
                        }} />
                    </label>
                  </div>
                  <div className="field-group">
                    <label htmlFor="branch-placement" className="field-label">Размещение</label>
                    <SelectField id="branch-placement" className="field-select" value={branchDraft.placement_type}
                      onChange={(event) => {
                        const val = event.target.value as BranchEditDraft["placement_type"];
                        setBranchDraft((prev) => prev ? { ...prev, placement_type: val } : prev);
                      }}>
                      <option value="">Выберите размещение</option>
                      {Object.entries(PLACEMENT_LABELS).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                    </SelectField>
                  </div>
                  <div className="field-group">
                    <label htmlFor="edit-region" className="field-label">
                      Регион
                    </label>
                    <SelectField
                      id="edit-region"
                      className="field-select"
                      value={branchDraft.region_id}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) =>
                          prev ? { ...prev, region_id: val, settlement_id: "" } : prev,
                        );
                      }}
                    >
                      <option value="">Выберите регион</option>
                      {regions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name}
                        </option>
                      ))}
                    </SelectField>
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-settlement" className="field-label">
                      Населённый пункт
                    </label>
                    <SelectField
                      id="edit-settlement"
                      className="field-select"
                      value={branchDraft.settlement_id}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) =>
                          prev ? { ...prev, settlement_id: val } : prev,
                        );
                      }}
                    >
                      <option value="">Выберите населённый пункт</option>
                      {editSettlements.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name}
                        </option>
                      ))}
                    </SelectField>
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-branch-type" className="field-label">
                      Тип отделения
                    </label>
                    <SelectField
                      id="edit-branch-type"
                      className="field-select"
                      value={branchDraft.branch_type_id}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) =>
                          prev ? { ...prev, branch_type_id: val } : prev,
                        );
                      }}
                    >
                      {branchTypes.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name}
                        </option>
                      ))}
                    </SelectField>
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-postal" className="field-label">
                      Почтовый индекс
                    </label>
                    <input
                      id="edit-postal"
                      className="field-input"
                      value={branchDraft.postal_code}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) =>
                          prev ? { ...prev, postal_code: val } : prev,
                        );
                      }}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-address" className="field-label">
                      Адрес
                    </label>
                    <input
                      id="edit-address"
                      className="field-input"
                      value={branchDraft.address}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) => (prev ? { ...prev, address: val } : prev));
                      }}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-area" className="field-label">
                      Площадь, м²
                    </label>
                    <input
                      id="edit-area"
                      className="field-input"
                      inputMode="decimal"
                      value={branchDraft.area_m2}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) => (prev ? { ...prev, area_m2: val } : prev));
                      }}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-floors" className="field-label">
                      Этажей
                    </label>
                    <input
                      id="edit-floors"
                      type="number"
                      min={1}
                      className="field-input"
                      value={branchDraft.floors}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) => (prev ? { ...prev, floors: val } : prev));
                      }}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-hours" className="field-label">
                      Часов в неделю
                    </label>
                    <input
                      id="edit-hours"
                      className="field-input"
                      inputMode="decimal"
                      value={branchDraft.weekly_open_hours}
                      onChange={(event) => {
                        const val = event.target.value;
                        setBranchDraft((prev) =>
                          prev ? { ...prev, weekly_open_hours: val } : prev,
                        );
                      }}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor="edit-heating" className="field-label">
                      Отопление
                    </label>
                    <SelectField
                      id="edit-heating"
                      className="field-select"
                      value={branchDraft.heating_kind}
                      onChange={(event) => {
                        const val = event.target.value as HeatingKind;
                        setBranchDraft((prev) => (prev ? { ...prev, heating_kind: val } : prev));
                      }}
                    >
                      {Object.entries(HEATING_KIND_LABELS).map(([code, label]) => (
                        <option key={code} value={code}>
                          {label}
                        </option>
                      ))}
                    </SelectField>
                  </div>
                </div>

                {branchSaveError ? (
                  <div className="alert-box alert-danger" role="alert">
                    <span>{branchSaveError}</span>
                    {branchStaleConflict ? (
                      <div className="state-actions">
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={async () => {
                            setBranchStaleConflict(false);
                            setBranchSaveError(null);
                            const refreshed = await branchQuery.refetch();
                            if (refreshed.data?.branch) {
                              setBranchDraft(
                                branchToDraft(refreshed.data.branch, settlementRegionMap),
                              );
                            }
                          }}
                        >
                          Загрузить актуальную версию
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                <button
                  type="submit"
                  className="action-button"
                  disabled={branchPatchMutation.isPending}
                >
                  {branchPatchMutation.isPending ? "Сохранение…" : "Сохранить паспорт"}
                </button>
              </form>
            )}
          </section>

          <DynamicCustomFieldsSection
            title="Дополнительные параметры отделения"
            definitions={branchFieldsQuery.data?.items ?? []}
            initialValues={branchValuesQuery.data?.values ?? []}
            canEdit={canEditBranchValues}
            isSaving={false}
            onSave={handleSaveBranchCustomValues}
            onReload={invalidateBranchQueries}
          />

          <BranchResponsibilityPanel branchId={branchId} version={branchData.version} scope={scope} canEdit={canEditBranch} />

          <section className="surface-card" aria-labelledby="photos-heading">
            <h2 id="photos-heading" className="card-title">
              Фотографии объекта ({branchData.photo_ids.length})
            </h2>

            {canEditBranch ? (
              <div className="button-row" style={{ marginBottom: 12 }}>
                <label htmlFor="branch-photo-file" className="field-label">
                  Загрузить JPEG (до 5 МБ)
                </label>
                <input
                  id="branch-photo-file"
                  type="file"
                  accept="image/jpeg,.jpg,.jpeg"
                  onChange={(event) => {
                    const file = event.target.files?.[0] ?? null;
                    setSelectedFile(file);
                    setPhotoError(null);
                    photoUploadAttemptRef.current.reset();
                  }}
                />
                <button
                  type="button"
                  className="action-button"
                  disabled={!selectedFile || photoUploadMutation.isPending}
                  onClick={() => {
                    if (selectedFile) {
                      photoUploadMutation.mutate(selectedFile);
                    }
                  }}
                >
                  {photoUploadMutation.isPending ? "Загрузка…" : "Загрузить фото"}
                </button>
              </div>
            ) : null}

            {photoError ? (
              <div className="alert-box alert-danger" role="alert">
                {photoError}
              </div>
            ) : null}

            {branchData.photo_ids.length === 0 ? (
              <p className="page-subtitle">Фотографии отделения ещё не загружены.</p>
            ) : (
              <div className="photo-grid">
                {branchData.photo_ids.map((photoId, idx) => (
                  <div key={photoId} className="photo-card">
                    <img
                      src={`/api/v1/photos/${photoId}`}
                      alt={`Фотография отделения ${branchData.postal_code} #${idx + 1}`}
                      className="photo-thumb"
                    />
                    {canEditBranch ? (
                      <button
                        type="button"
                        className="danger-button"
                        disabled={photoDeleteMutation.isPending}
                        onClick={() => {
                          photoDeleteMutation.mutate(photoId);
                        }}
                      >
                        Удалить фото
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </section>

        </div>
      ) : null}

      {activeTab === "equipment" ? (
        <div>
          <section className="surface-card" aria-labelledby="equipment-heading">
            <div className="feature-header">
              <h2 id="equipment-heading" className="card-title">
                Оборудование отделения ({equipmentItems.length})
              </h2>
              {canEditEquipment || isEngineer ? (
                <button
                  type="button"
                  className="action-button"
                  onClick={() => {
                    setEnergyEditing(null);
                    setIsAddingEquipment((prev) => !prev);
                    setEquipmentFormError(null);
                  }}
                >
                  {isAddingEquipment ? "Скрыть форму" : isEngineer ? "Добавить электрооборудование" : "Добавить оборудование"}
                </button>
              ) : null}
            </div>

            {isAddingEquipment && isEngineer ? (
              <ElectricEquipmentForm key={branchId} branchId={branchId} scope={scope}
                types={equipmentTypes} equipment={equipmentItems} onClose={() => setIsAddingEquipment(false)} />
            ) : null}
            {energyEditing && isEngineer ? (
              <ElectricEquipmentForm key={energyEditing.id} branchId={branchId} scope={scope}
                types={equipmentTypes} equipment={equipmentItems} editing={energyEditing} onClose={() => setEnergyEditing(null)} />
            ) : null}
            {isAddingEquipment && canEditEquipment ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const activeEqFields = (equipmentFieldsQuery.data?.items ?? []).filter(
                    (f) => f.active && f.archived_at === null,
                  );
                  const customValidation = validateAndCollectCustomValues(
                    activeEqFields,
                    newEqCustomDraft,
                  );
                  setNewEqCustomErrors(customValidation.errors);
                  if (
                    !newEquipmentName.trim() ||
                    !newEquipmentTypeId ||
                    Object.keys(customValidation.errors).length > 0
                  ) {
                    setEquipmentFormError("Проверьте наименование, тип и параметры оборудования.");
                    return;
                  }
                  setEquipmentFormError(null);
                  createEquipmentMutation.mutate({
                    branch_id: branchId,
                    name: newEquipmentName.trim(),
                    equipment_type_id: newEquipmentTypeId,
                    serial_number: newEquipmentSerial.trim() || null,
                    installed_on: newEquipmentInstalledOn.trim() || null,
                    custom_values: customValidation.values,
                  });
                }}
                noValidate
                style={{ marginBottom: 16 }}
              >
                <div className="form-grid">
                  <div className="field-group">
                    <label htmlFor="new-eq-name" className="field-label">
                      Наименование *
                    </label>
                    <input
                      id="new-eq-name"
                      className="field-input"
                      value={newEquipmentName}
                      onChange={(event) => {
                        setNewEquipmentName(event.target.value);
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="new-eq-type" className="field-label">
                      Тип оборудования *
                    </label>
                    <SelectField
                      id="new-eq-type"
                      className="field-select"
                      value={newEquipmentTypeId}
                      onChange={(event) => {
                        setNewEquipmentTypeId(event.target.value);
                      }}
                    >
                      <option value="">Выберите тип</option>
                      {equipmentTypes.map((eqType) => (
                        <option key={eqType.id} value={eqType.id}>
                          {eqType.name}
                        </option>
                      ))}
                    </SelectField>
                  </div>
                  <div className="field-group">
                    <label htmlFor="new-eq-serial" className="field-label">
                      Серийный номер
                    </label>
                    <input
                      id="new-eq-serial"
                      className="field-input"
                      value={newEquipmentSerial}
                      onChange={(event) => {
                        setNewEquipmentSerial(event.target.value);
                      }}
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="new-eq-date" className="field-label">
                      Дата установки
                    </label>
                    <input
                      id="new-eq-date"
                      type="date"
                      className="field-input"
                      value={newEquipmentInstalledOn}
                      onChange={(event) => {
                        setNewEquipmentInstalledOn(event.target.value);
                      }}
                    />
                  </div>
                </div>
                {(equipmentFieldsQuery.data?.items ?? []).some(
                  (f) => f.active && f.archived_at === null,
                ) ? (
                  <DynamicCustomFieldInputs
                    definitions={(equipmentFieldsQuery.data?.items ?? []).filter(
                      (f) => f.active && f.archived_at === null,
                    )}
                    draft={newEqCustomDraft}
                    fieldErrors={newEqCustomErrors}
                    idPrefix="new-eq-cf"
                    onChange={handleNewEqCustomChange}
                  />
                ) : null}
                {equipmentFormError ? (
                  <div className="alert-box alert-danger" role="alert">
                    {equipmentFormError}
                  </div>
                ) : null}
                <button
                  type="submit"
                  className="action-button"
                  disabled={createEquipmentMutation.isPending}
                >
                  {createEquipmentMutation.isPending ? "Сохранение…" : "Сохранить оборудование"}
                </button>
              </form>
            ) : null}

            {equipmentQuery.isPending ? (
              <LoadingState title="Загрузка оборудования" description="Получаем список единиц…" />
            ) : equipmentQuery.isError ? (
              <ErrorState
                error={equipmentQuery.error}
                title="Не удалось загрузить оборудование"
                onRetry={() => {
                  void equipmentQuery.refetch();
                }}
              />
            ) : equipmentItems.length === 0 ? (
              <p className="page-subtitle">В этом отделении оборудование пока не добавлено.</p>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Наименование</th>
                      <th>Тип</th>
                      <th>Серийный номер</th>
                      <th>Дата установки</th>
                      <th>Действия</th>
                    </tr>
                  </thead>
                  <tbody>
                    {equipmentItems.map((item) => {
                      const eqType = equipmentTypesById.get(item.equipment_type_id);
                      const isSelected = selectedEquipment?.id === item.id;
                      return (
                        <tr key={item.id} id={`equipment-${item.id}`}>
                          <td className="wrap-text">{item.name}
                            {item.energy_history?.length ? <div className="meta-note">
                              {item.energy_history.at(-1)?.profile.power_w} Вт × {item.energy_history.at(-1)?.profile.quantity}
                              {item.energy_history.at(-1)?.profile.retired_on ? ` · вывод ${item.energy_history.at(-1)?.profile.retired_on}` : ""}
                            </div> : null}
                          </td>
                          <td>{eqType ? eqType.name : "Не указан"}</td>
                          <td>{item.serial_number ?? "Не указан"}</td>
                          <td>{item.installed_on ?? "Не указана"}</td>
                          <td>
                            <button
                              type="button"
                              className="secondary-button"
                              onClick={() => {
                                if (isSelected) {
                                  setSelectedEquipment(null);
                                  setEquipmentEditDraft(null);
                                  setEquipmentEditError(null);
                                  setEquipmentStaleConflict(false);
                                } else {
                                  setSelectedEquipment(item);
                                  setEquipmentEditDraft({
                                    name: item.name,
                                    equipment_type_id: item.equipment_type_id,
                                    serial_number: item.serial_number ?? "",
                                    installed_on: item.installed_on ?? "",
                                  });
                                  setEquipmentEditError(null);
                                  setEquipmentStaleConflict(false);
                                }
                              }}
                            >
                              {isSelected ? "Свернуть" : "Карточка / параметры"}
                            </button>
                            {isEngineer ? (
                              <button type="button" className="secondary-button" onClick={() => {
                                setIsAddingEquipment(false);
                                setEnergyEditing(item);
                              }}>
                                Энергетические параметры
                              </button>
                            ) : null}
                            {canEditEquipment && !item.energy_history?.length ? (
                              <button
                                type="button"
                                className="danger-button"
                                disabled={deleteEquipmentMutation.isPending}
                                onClick={() => {
                                  setEquipmentDeleteError(null);
                                  setEquipmentToDelete(item);
                                }}
                                aria-label={`Удалить оборудование: ${item.name}`}
                              >
                                Удалить
                              </button>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {equipmentDeleteError ? <p role="alert">{equipmentDeleteError}</p> : null}
            {equipmentToDelete && canEditEquipment ? (
              <div role="group" aria-label="Подтверждение удаления оборудования">
                <p>Удалить «{equipmentToDelete.name}»? Оборудование будет архивировано, история сохранится.</p>
                <button
                  type="button"
                  className="danger-button"
                  disabled={deleteEquipmentMutation.isPending}
                  onClick={() => deleteEquipmentMutation.mutate(equipmentToDelete)}
                >
                  {deleteEquipmentMutation.isPending ? "Удаление…" : "Подтвердить удаление"}
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={deleteEquipmentMutation.isPending}
                  onClick={() => setEquipmentToDelete(null)}
                >
                  Отмена
                </button>
              </div>
            ) : null}
          </section>

          {user.role_code === "network_owner" ? (
            <details className="surface-card" onToggle={(event) => setShowExpectation(event.currentTarget.open)}>
              <summary>Ожидаемый расход ресурсов</summary>
              {showExpectation ? <OwnerReceiptComparison branchId={branchId} scope={scope} /> : null}
            </details>
          ) : null}
          {selectedEquipment && equipmentEditDraft ? (
            <div>
              {canEditEquipment && !selectedEquipment.energy_history?.length ? (
                <section className="surface-card" aria-labelledby="edit-eq-heading">
                  <h2 id="edit-eq-heading" className="card-title">
                    Редактирование оборудования: {selectedEquipment.name}
                  </h2>
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      if (!equipmentEditDraft.name.trim()) {
                        setEquipmentEditError("Укажите наименование оборудования.");
                        return;
                      }
                      updateEquipmentMutation.mutate({
                        equipment: selectedEquipment,
                        payload: {
                          name: equipmentEditDraft.name.trim(),
                          equipment_type_id: equipmentEditDraft.equipment_type_id,
                          serial_number: equipmentEditDraft.serial_number.trim() || null,
                          installed_on: equipmentEditDraft.installed_on.trim() || null,
                        },
                      });
                    }}
                    noValidate
                  >
                    <div className="form-grid">
                      <div className="field-group">
                        <label htmlFor="edit-eq-name" className="field-label">
                          Наименование *
                        </label>
                        <input
                          id="edit-eq-name"
                          className="field-input"
                          value={equipmentEditDraft.name}
                          onChange={(event) => {
                            const val = event.target.value;
                            setEquipmentEditDraft((prev) => (prev ? { ...prev, name: val } : prev));
                          }}
                        />
                      </div>
                      <div className="field-group">
                        <label htmlFor="edit-eq-serial" className="field-label">
                          Серийный номер
                        </label>
                        <input
                          id="edit-eq-serial"
                          className="field-input"
                          value={equipmentEditDraft.serial_number}
                          onChange={(event) => {
                            const val = event.target.value;
                            setEquipmentEditDraft((prev) =>
                              prev ? { ...prev, serial_number: val } : prev,
                            );
                          }}
                        />
                      </div>
                    </div>
                    {equipmentEditError ? (
                      <div className="alert-box alert-danger" role="alert">
                        <span>{equipmentEditError}</span>
                        {equipmentStaleConflict ? (
                          <div className="state-actions">
                            <button
                              type="button"
                              className="secondary-button"
                              onClick={async () => {
                                setEquipmentStaleConflict(false);
                                setEquipmentEditError(null);
                                const refreshed = await equipmentQuery.refetch();
                                const latest = refreshed.data?.items.find(
                                  (eq) => eq.id === selectedEquipment.id,
                                );
                                if (latest) {
                                  setSelectedEquipment(latest);
                                  setEquipmentEditDraft({
                                    name: latest.name,
                                    equipment_type_id: latest.equipment_type_id,
                                    serial_number: latest.serial_number ?? "",
                                    installed_on: latest.installed_on ?? "",
                                  });
                                }
                              }}
                            >
                              Обновить оборудование
                            </button>
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                    <button
                      type="submit"
                      className="action-button"
                      disabled={updateEquipmentMutation.isPending}
                    >
                      {updateEquipmentMutation.isPending ? "Сохранение…" : "Сохранить оборудование"}
                    </button>
                  </form>
                </section>
              ) : null}

              <DynamicCustomFieldsSection
                title={`Параметры оборудования: ${selectedEquipment.name}`}
                definitions={equipmentFieldsQuery.data?.items ?? []}
                initialValues={equipmentValuesQuery.data?.values ?? []}
                canEdit={canEditEquipmentValues}
                isSaving={false}
                onSave={handleSaveEquipmentCustomValues}
                onReload={async () => {
                  await equipmentValuesQuery.refetch();
                }}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      {isEngineer && activeTab === "meters" && <EngineerMetersPanel branchId={branchId} />}
      {activeTab === "resources" ? (
        <EmptyState
          title="Ресурсы и показания отделения"
          description="Управление приборами учёта, показаниями и тарифами выполняется в профильном разделе."
          actionTo={`/readings?branch_id=${branchId}`}
          actionLabel="Открыть «Ресурсы и показания»"
        />
      ) : null}

      {activeTab === "maintenance" ? (
        <EmptyState
          title="Регламентные работы и журнал"
          description="Календарь технического обслуживания и журнал выполнения находятся в модуле эксплуатации."
          actionTo={`/maintenance?branch_id=${branchId}`}
          actionLabel="Открыть «Эксплуатация»"
        />
      ) : null}

      {activeTab === "analytics" ? (
        <>
          <BenefitCalculator branchId={branchId} />
          <Link to={`/analytics?${new URLSearchParams(searchParams.has("month") ? { branch_id: branchId, month: searchParams.get("month")! } : { branch_id: branchId })}`} className="table-link">
            Открыть аналитику отделения
          </Link>
          {user.role_code === "network_owner" ? (
            <details className="section-disclosure" onToggle={event => {
              if (event.currentTarget.open) setClosureOpened(true);
            }}>
              <summary>Сравнить варианты обслуживания</summary>
              {closureOpened ? (
                <Suspense fallback={<LoadingState title="Открываем расчёт" />}>
                  <ClosurePanel key={`${branchId}:${closureMonth}`} branchId={branchId} month={closureMonth} />
                </Suspense>
              ) : null}
            </details>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
