import type { ApiClient } from "../../shared/api/client";
import type { components, paths } from "../../shared/api/schema";
import type { BadgeTone } from "../../shared/ui/StatusBadge";
import { MAX_API_LIMIT } from "../branches/branchesApi";

export type CostPartSchema = components["schemas"]["CostPart"];
export type CostPeriodSchema = components["schemas"]["CostPeriod"];
export type ConsumptionSchema = components["schemas"]["Consumption"];
export type ConsumptionListSchema = components["schemas"]["ConsumptionList"];
export type AnomalySchema = components["schemas"]["Anomaly"];
export type AnomalyListSchema = components["schemas"]["AnomalyList"];
export type RecommendationSchema = components["schemas"]["Recommendation"];
export type RecommendationListSchema = components["schemas"]["RecommendationList"];
export type AttentionSchema = components["schemas"]["Attention"];
export type DashboardSchema = components["schemas"]["Dashboard"];
export type DataQuality = DashboardSchema["quality"];
export type BenefitSchema = components["schemas"]["Benefit"];
export function fetchBenefitPeriod(client: ApiClient, branchId: string, signal?: AbortSignal) {
  return client.request<components["schemas"]["BenefitPeriodDTO"]>({ method: "GET", path: "/analytics/benefit-period", query: { branch_id: branchId }, signal });
}
type BenefitQuery = paths["/analytics/benefit"]["get"]["parameters"]["query"];

export function fetchBenefit(client: ApiClient, query: BenefitQuery, signal?: AbortSignal) {
  return client.request<components["schemas"]["BenefitList"]>({
    method: "GET", path: "/analytics/benefit",
    query: { ...query, branch_id: query.branch_id ?? undefined, demo_branch: query.demo_branch ?? undefined },
    signal,
  });
}

export type AnalyticsDashboardQuery = paths["/analytics/dashboard"]["get"]["parameters"]["query"];
export type AnalyticsConsumptionQuery = paths["/analytics/consumption"]["get"]["parameters"]["query"];
export type AnalyticsAnomalyQuery = paths["/analytics/anomalies"]["get"]["parameters"]["query"];
export type AnalyticsRecommendationQuery =
  paths["/analytics/recommendations"]["get"]["parameters"]["query"];

export const DEFAULT_ANALYTICS_MONTH = "2026-10";
export const ANALYTICS_PAGE_LIMIT = 25;

export const QUALITY_LABELS: Readonly<Record<DataQuality, string>> = {
  complete: "Полные данные",
  partial: "Частичные данные",
  insufficient: "Недостаточно данных",
};

export const QUALITY_TONES: Readonly<Record<DataQuality, BadgeTone>> = {
  complete: "success",
  partial: "warning",
  insufficient: "danger",
};

export const UNIT_LABELS: Readonly<Record<CostPartSchema["unit"], string>> = {
  kwh: "кВт·ч",
  gcal: "Гкал",
  m3: "м³",
  custom: "ед.",
};

const REASON_LABELS: Readonly<Record<string, string>> = {
  peer_wider_area_band: "Ориентир по аналогам с тем же графиком и площадью от ½ до 2 площадей этого ОПС",
  anomaly_detected: "Обнаружено отклонение потребления",
  estimated_reading: "Показание расчётное: нужны фактические показания",
  overdue_maintenance: "Просрочено техническое обслуживание",
  zero_area: "Не указана положительная площадь отделения",
  missing_cohort_factors: "Для сравнения заполните паспорт ОПС и климатическую зону",
  visitors_missing: "Нет данных о посещаемости",
  missing_boundary_reading: "Отсутствуют граничные показания периода",
  missing_readings: "Неполные показания приборов за период",
  tariff_gap: "Пробел действия тарифа в периоде",
  tariff_boundary_reading_missing: "Отсутствует показание на границе смены тарифа",
  zero_visitors: "Нулевая или отсутствующая посещаемость",
  missing_visitors: "Нет данных о посещаемости",
  insufficient_peers: "Меньше 5 сопоставимых ОПС с данными за месяц",
  non_positive_expected: "Медианный удельный расход сопоставимых ОПС равен нулю",
  incomplete_period_coverage: "Приборы не покрывают весь выбранный месяц",
  replacement_chain_broken: "Проверьте связь показаний при замене счётчика",
  negative_reading_delta: "Показание на конец периода меньше начального",
  no_active_meter: "За выбранный месяц нет действующего прибора учёта",
  unsupported_resource: "Для этой категории сравнение расхода не предусмотрено",
  variable_tariff_estimate_unavailable: "Переменный тариф не позволяет оценить экономию",
  estimated_readings: "В периоде есть расчётные (не фактические) показания",
  not_comparable_history: "Нет сопоставимого аналогичного периода прошлого года",
  non_positive_area: "Некорректная площадь объекта",
  expected_non_positive: "Ожидаемое значение меньше или равно нулю",
};

export function formatReasonLabel(reason: string | null | undefined): string {
  if (!reason) {
    return "Нет уточнения";
  }
  return REASON_LABELS[reason] ?? reason;
}

export function isValidIsoMonth(value: string): boolean {
  const match = /^(\d{4})-(\d{2})$/.exec(value.trim());
  if (!match) {
    return false;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  return Number.isInteger(year) && year >= 1970 && year <= 9999 && month >= 1 && month <= 12;
}

export function formatDeviation(value: string | null): string {
  if (value === null || value.trim() === "" || !Number.isFinite(Number(value))) return "Нет данных";
  const amount = Number(value);
  if (amount !== 0 && Math.abs(amount) < 0.005) return `Менее 0,01% ${amount < 0 ? "ниже" : "выше"} ориентира`;
  const percent = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Math.abs(amount));
  if (amount === 0) return "На уровне ориентира";
  return `На ${percent}% ${amount < 0 ? "ниже" : "выше"} ориентира`;
}

export function formatReduction(value: string): string {
  const amount = Number(value);
  if (!value.trim() || !Number.isFinite(amount)) return "Нет данных";
  if (amount === 0) return "Без изменений";
  const percent = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Math.abs(amount));
  return `${amount < 0 ? "Рост" : "Снижение"} ${Math.abs(amount) < 0.005 ? "менее 0,01%" : `на ${percent}%`}`;
}

export function formatCurrencyValue(value: string | null): string {
  if (value === null) {
    return "Недостаточно данных";
  }
  return new Intl.NumberFormat("ru-RU", {
    style: "currency", currency: "RUB", minimumFractionDigits: 0, maximumFractionDigits: 2,
  }).format(Number(value));
}

export function formatMetricOrMissing(value: string | null, suffix = ""): string {
  if (value === null) {
    return "Нет данных";
  }
  const number = Number(value);
  if (!value.trim() || !Number.isFinite(number)) return "Нет данных";
  const formatted = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(number);
  return suffix ? `${formatted} ${suffix}` : formatted;
}

export function fetchDashboard(
  client: ApiClient,
  query: AnalyticsDashboardQuery,
  signal?: AbortSignal,
): Promise<DashboardSchema> {
  return client.request<DashboardSchema>({
    method: "GET",
    path: "/analytics/dashboard",
    query: {
      month: query.month,
      resource_id: query.resource_id || undefined,
      branch_id: query.branch_id || undefined,
      region_id: query.region_id || undefined,
      settlement_id: query.settlement_id || undefined,
    },
    signal,
  });
}

export function fetchConsumption(
  client: ApiClient,
  query: AnalyticsConsumptionQuery,
  signal?: AbortSignal,
): Promise<ConsumptionListSchema> {
  return client.request<ConsumptionListSchema>({
    method: "GET",
    path: "/analytics/consumption",
    query: {
      month: query.month,
      resource_id: query.resource_id || undefined,
      branch_id: query.branch_id || undefined,
      region_id: query.region_id || undefined,
      settlement_id: query.settlement_id || undefined,
      q: query.q?.trim() || undefined,
      sort: query.sort || undefined,
      limit: Math.min(query.limit ?? ANALYTICS_PAGE_LIMIT, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function fetchAnomalies(
  client: ApiClient,
  query: AnalyticsAnomalyQuery,
  signal?: AbortSignal,
): Promise<AnomalyListSchema> {
  return client.request<AnomalyListSchema>({
    method: "GET",
    path: "/analytics/anomalies",
    query: {
      month: query.month,
      resource_id: query.resource_id || undefined,
      branch_id: query.branch_id || undefined,
      region_id: query.region_id || undefined,
      settlement_id: query.settlement_id || undefined,
      q: query.q?.trim() || undefined,
      sort: query.sort || undefined,
      limit: Math.min(query.limit ?? ANALYTICS_PAGE_LIMIT, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function fetchRecommendations(
  client: ApiClient,
  query: AnalyticsRecommendationQuery,
  signal?: AbortSignal,
): Promise<RecommendationListSchema> {
  return client.request<RecommendationListSchema>({
    method: "GET",
    path: "/analytics/recommendations",
    query: {
      month: query.month,
      resource_id: query.resource_id || undefined,
      branch_id: query.branch_id || undefined,
      region_id: query.region_id || undefined,
      settlement_id: query.settlement_id || undefined,
      q: query.q?.trim() || undefined,
      sort: query.sort || undefined,
      limit: Math.min(query.limit ?? ANALYTICS_PAGE_LIMIT, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}
