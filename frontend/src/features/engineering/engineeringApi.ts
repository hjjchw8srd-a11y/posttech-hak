import { useQuery } from "@tanstack/react-query";

import { useAuth } from "../auth/authContext";
import { useApiClient } from "../../shared/lib/apiContext";
import type { components } from "../../shared/api/schema";
import { scopedQueryKey } from "../../shared/api/queries";

type Schemas = components["schemas"];
export type Diagnosis = Schemas["EngineeringDiagnosis"];
export type BranchList = Schemas["EngineeringBranchList"];
export type Equipment = Schemas["EquipmentChoice"];
export type Resource = Diagnosis["resources"][number]["resource"];
export type Catalog = Schemas["ImprovementCatalog"];
export type CatalogItem = Schemas["ImprovementItem"];
export type Estimate = Schemas["Estimate"];
type Rate = Pick<Schemas["MonthlyTariff-Input"], "kind"> & Partial<Omit<Schemas["MonthlyTariff-Input"], "kind">>;
type TariffDraft = { rate?: Rate | null; months?: Record<string, Rate> };
export type Measure = Pick<Schemas["MeasureInput-Input"], "target"> &
  Partial<Omit<Schemas["MeasureInput-Input"], "target" | "budget">> &
  { budget?: Partial<Schemas["MeasureBudget-Input"]> };
export type EstimateInput = Pick<Schemas["EstimateInput-Input"], "start_month"> &
  Partial<Omit<Schemas["EstimateInput-Input"], "start_month" | "measures" | "tariffs">> &
  { measures: Measure[]; tariffs?: Partial<Record<Resource, TariffDraft>> };
export type Plan = Schemas["PlanView"];
export type PlanInput = Omit<Schemas["PlanInput-Input"], "estimate"> & { estimate: EstimateInput };
export type PlanEffect = Schemas["VerifiedPlanEffect"];
export type Recommendations = Schemas["RecommendationSet"];
export type InspectionInput = Schemas["InspectionInput-Input"];
export type Inspection = Schemas["InspectionView"];
export type Profile = Schemas["TechnicalProfile-Input"];
export type ProfileView = Schemas["ProfileView"];
export type ClosureInput = Pick<Schemas["ClosureInput"], "month"> & Partial<Omit<Schemas["ClosureInput"], "month">>;
export type ClosureResult = Schemas["ClosureResult"];
export type Monitoring = Schemas["MonitoringView"];
export type Gateway = Schemas["GatewayCredential"];
export type GatewayInput = Schemas["GatewayRegistration"];
export type Incident = Schemas["Incident"];
export type TelemetryNotices = Schemas["TelemetryNotices"];

export const RESOURCE_NAMES: Readonly<Record<Resource, string>> = {
  electricity: "Электричество",
  heat: "Тепло",
  water: "Вода",
  gas: "Газ",
};

export const RESOURCE_UNITS: Readonly<Record<Resource, string>> = {
  electricity: "кВт·ч", heat: "Гкал", water: "м³", gas: "м³",
};

export const RESOURCES = Object.keys(RESOURCE_NAMES) as Resource[];
export const STATUS_LABELS: Record<Estimate["status"], string> = {
  profitable: "Выгодно",
  conditional: "Зависит от условий",
  unprofitable: "Убыточно даже в оптимистичном сценарии",
  break_even: "У границы окупаемости",
  missing: "Нужны данные",
  inapplicable: "Неприменимо",
  not_within_term: "Вне доступного бюджета или срока",
};

export const PHASE_NAMES = {
  conservative: "Консервативный", base: "Базовый", optimistic: "Оптимистичный",
};

export const quoteTone = (status: Estimate["status"]) =>
  status === "profitable" ? "success" : status === "unprofitable" ? "danger" : "neutral";

export const num = (value: string | number | null | undefined, digits = 2) =>
  value == null ? "—" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: digits }).format(Number(value));
export const rub = (value: string | number | null | undefined) => value == null ? "—" : `${num(value, 0)} ₽`;

export function currentMonth(date = new Date(), timeZone = "Europe/Moscow") {
  const values = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit",
  }).formatToParts(date);
  return `${values.find(value => value.type === "year")?.value}-${values.find(value => value.type === "month")?.value}`;
}

export function createPlanDraft(month: string, proposal?: { id?: string; title: string }): PlanInput {
  return {
    title: "План работ ОПС", assessment_month: month,
    estimate: {
      start_month: currentMonth(), horizon_months: 120, discount_rate: "0.08",
      measures: proposal ? [{
        equipment_id: proposal.id, action: "maintain", target: proposal.title.slice(0, 100),
        reason: proposal.title, quantity: 1,
      }] : [],
    },
  };
}

export function telemetryLink(incident: Incident) {
  if (incident.detail) return `/monitoring?device=${incident.device_id}&incident=${incident.id}`;
  const search = new URLSearchParams({
    tab: "monitor", incident: incident.id, observedAt: incident.opened_at,
  });
  return `/engineering/${incident.branch_id}?${search}`;
}

export function useEngineeringClient() {
  const { user, isDemoMode } = useAuth();
  const client = useApiClient();
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  return {
    user, client, isDemoMode,
    key: (section: string, filters?: Record<string, unknown>) => scopedQueryKey(scope, section, filters),
  };
}

export function useImprovementRecommendations(
  branchId: string, month: string, enabled: boolean, budget?: EstimateInput["budget_limit_rub"],
) {
  const { client, key } = useEngineeringClient();
  return useQuery({
    queryKey: key("improvement-recommendations", { branchId, month, budget }),
    queryFn: ({ signal }) => client.request<Recommendations>({
      method: "GET", path: `/engineering/branches/${branchId}/recommendations`, signal,
      query: { month, budget_rub: budget == null ? undefined : Number(budget) },
    }),
    enabled,
  });
}

export function useImprovementCatalog(enabled = true) {
  const { client, key } = useEngineeringClient();
  return useQuery({
    queryKey: key("improvement-catalog"),
    queryFn: ({ signal }) => client.request<Catalog>({ method: "GET", path: "/engineering/catalog", signal }),
    staleTime: 300000,
    enabled,
  });
}
