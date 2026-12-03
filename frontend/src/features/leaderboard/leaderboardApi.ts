import type { ApiClient } from "../../shared/api/client";
import type { components, paths } from "../../shared/api/schema";
import type { BranchOptionSchema, BranchSchema } from "../branches/branchesApi";
import { MAX_API_LIMIT } from "../branches/branchesApi";
import type { ResourceTypeSchema } from "../resources/resourcesApi";

export type LeaderboardSchema = components["schemas"]["Leaderboard"];
export type RankRowSchema = components["schemas"]["RankRow"];
export type ExcludedReasonSchema = components["schemas"]["ExcludedReason"];
export type MethodologySchema = components["schemas"]["Methodology"];
export type GetLeaderboardQuery = paths["/leaderboard"]["get"]["parameters"]["query"];

export type LeaderboardLevel = GetLeaderboardQuery["level"];
export type LeaderboardMetric = GetLeaderboardQuery["metric"];
export type LeaderboardDirection = NonNullable<GetLeaderboardQuery["direction"]>;

export const LEADERBOARD_PAGE_LIMIT = 25;

export const LEADERBOARD_LEVEL_LABELS: Readonly<Record<LeaderboardLevel, string>> = {
  country: "Россия (доступная сеть)",
  region: "Регион",
  city: "Населённый пункт",
};

export const LEADERBOARD_METRIC_LABELS: Readonly<Record<LeaderboardMetric, string>> = {
  intensity_area: "Удельное потребление на м²",
  intensity_visitors: "Удельное потребление на посетителя",
  reduction_pct: "Снижение к аналогичному месяцу прошлого года (%)",
  deviation_pct: "Отклонение от ожидаемого (%)",
};

export const LEADERBOARD_DIRECTION_LABELS: Readonly<Record<LeaderboardDirection, string>> = {
  leaders: "Лидеры эффективности",
  attention: "Требуют внимания первым",
};

const EXCLUDED_OR_HISTORY_REASON_LABELS: Readonly<Record<string, string>> = {
  estimated_reading: "Расчётное показание вместо фактического",
  visitors_missing: "Нет данных о посещаемости",
  zero_area: "Не указана положительная площадь",
  missing_cohort_factors: "Недостаточно характеристик для подбора аналогов",
  unsupported_resource: "Ресурс не поддерживает выбранное сравнение",
  previous_year_missing: "Нет показаний за аналогичный месяц прошлого года",
  previous_year_estimated: "За прошлый год доступны только расчётные показания",
  previous_year_zero: "Нулевой расход за аналогичный месяц прошлого года",
  incomparable_period_duration: "Разная продолжительность сравниваемых периодов",
  visitors_incomparable: "Недостаточно данных о посещаемости для сравнения",
  visitors_changed_gt_10pct: "Посещаемость изменилась более чем на 10%",
  non_positive_expected: "Недостаточно данных для положительного ориентира",
  missing_boundary_reading: "Отсутствуют граничные фактические показания периода",
  missing_readings: "Неполные показания приборов за месяц",
  estimated_readings: "Использованы расчётные показания (требуются фактические)",
  zero_visitors: "Нулевая посещаемость (деление на ноль запрещено)",
  missing_visitors: "Нет данных о посещаемости за месяц",
  non_positive_area: "Площадь объекта не задана или <= 0",
  insufficient_peers: "Менее 5 сопоставимых аналогов в группе",
  not_comparable_history: "Нет сопоставимой истории за аналогичный период прошлого года",
  outside_cohort: "Отделение относится к другой сопоставимой группе",
  outside_geography: "Отделение не входит в выбранный регион или населённый пункт",
  outside_scope: "Отделение находится вне вашей области доступа",
  excluded_from_ranking: "Отделение исключено из рейтинга из-за неполноты данных",
  no_primary_branch: "Для роли не закреплено основное отделение",
  period_not_closed: "Месяц ещё не закрыт по локальному времени отделений",
  incompatible_regime: "Режим работы или параметры объекта изменились за год",
};

export function formatLeaderboardReason(reason: string | null | undefined): string {
  if (!reason) {
    return "Нет уточнения";
  }
  return EXCLUDED_OR_HISTORY_REASON_LABELS[reason] ?? reason;
}

export function getLeaderboardMetricUnit(
  metric: LeaderboardMetric,
  resourceType?: ResourceTypeSchema,
): string {
  if (metric === "intensity_area") {
    return `${resourceType?.unit_label ?? "ед."}/м²`;
  }
  if (metric === "intensity_visitors") {
    return `${resourceType?.unit_label ?? "ед."}/посет.`;
  }
  return "%";
}

export function formatLeaderboardScore(score: string): string {
  const number = Number(score);
  if (!score.trim() || !Number.isFinite(number)) return "Нет данных";
  return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(number);
}

export function formatDeltaRank(deltaRank: number | null): string {
  if (deltaRank === null) {
    return "—";
  }
  if (deltaRank > 0) {
    return `+${deltaRank}`;
  }
  if (deltaRank < 0) {
    return `${deltaRank}`;
  }
  return "0";
}

export function pickDefaultMetricForResource(resourceType?: ResourceTypeSchema): LeaderboardMetric {
  if (resourceType?.analytic_kind === "water") {
    return "intensity_visitors";
  }
  return "intensity_area";
}

export function getLeaderboardMetrics(resourceType?: ResourceTypeSchema): LeaderboardMetric[] {
  const intensity = pickDefaultMetricForResource(resourceType);
  return resourceType?.analytic_kind === "custom"
    ? [intensity]
    : [intensity, "reduction_pct", "deviation_pct"];
}

type CohortBranch = BranchOptionSchema & Partial<Pick<BranchSchema, "archived_at">>;

export function pickTerritoryCohort(branches: readonly CohortBranch[]): string {
  const groups = new Map<string, { branchId: string; count: number }>();
  const ordered = [...branches].sort((a, b) => a.postal_code.localeCompare(b.postal_code) || a.id.localeCompare(b.id));
  for (const branch of ordered) {
    const area = Number(branch.area_m2);
    const hours = Number(branch.weekly_open_hours);
    if (branch.archived_at || !Number.isFinite(area) || area <= 0 || !Number.isFinite(hours) || hours <= 0) continue;
    const areaBand = [100, 250, 500].findIndex(limit => area < limit);
    const key = JSON.stringify([branch.branch_type_id, branch.heating_kind, hours, areaBand]);
    const group = groups.get(key);
    if (group) group.count += 1;
    else groups.set(key, { branchId: branch.id, count: 1 });
  }
  return [...groups.values()].sort((a, b) => b.count - a.count)[0]?.branchId ?? "";
}

export function fetchLeaderboard(
  client: ApiClient,
  query: GetLeaderboardQuery,
  signal?: AbortSignal,
): Promise<LeaderboardSchema> {
  return client.request<LeaderboardSchema>({
    method: "GET",
    path: "/leaderboard",
    query: {
      level: query.level,
      month: query.month,
      resource_id: query.resource_id,
      metric: query.metric,
      cohort_branch_id: query.cohort_branch_id,
      region_id: query.level === "country" ? undefined : query.region_id || undefined,
      settlement_id: query.level === "city" ? query.settlement_id || undefined : undefined,
      direction: query.direction ?? "leaders",
      q: query.q?.trim() || undefined,
      limit: Math.min(query.limit ?? LEADERBOARD_PAGE_LIMIT, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function fetchLeaderboardMethodology(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<MethodologySchema> {
  return client.request<MethodologySchema>({
    method: "GET",
    path: "/leaderboard/methodology",
    signal,
  });
}
