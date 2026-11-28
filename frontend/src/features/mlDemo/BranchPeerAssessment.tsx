import type { components } from "../../shared/api/schema";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { mlMoney, mlQuantity } from "./presentation";

type Peer = components["schemas"]["SourcePeerDTO"];

const reasons: Record<string, string> = {
  insufficient_peers: "Недостаточно сопоставимых ОПС",
  wide_peer_range: "Расход аналогов слишком сильно различается",
  invalid_expectation: "Невозможно оценить нормальный расход",
  electric_heating: "Отделение отапливается электричеством",
  shared_meter: "Общедомовой счётчик без отдельного учёта ОПС",
  heat_and_hot_water: "Отопление и горячая вода учтены вместе",
  no_heat_meter: "Нет прибора учёта тепла",
  missing_area: "Не указана отапливаемая площадь",
  missing_month_boundary: "Нет показания на границе закрытого месяца",
  invalid_consumption: "Некорректный расход",
  low_heating_load: "Недостаточная отопительная нагрузка",
  unknown_operating_hours: "Неизвестен режим работы отделения",
  modified_operations: "Сокращённый режим работы отделения",
  missing_peer_features: "Не хватает паспортных данных",
  heat_quality_review: "Требуется проверка качества отопления",
};

export function PeerAssessmentStatus({ data }: { data: Peer | null | undefined }) {
  if (!data) return <span>Оценка недоступна</span>;
  if (data.reason) return <span>{reasons[data.reason] ?? "Оценка недоступна"}</span>;
  if (data.alert) return <StatusBadge tone="warning">Перерасход по аналогам</StatusBadge>;
  if (data.review === "city") return <StatusBadge tone="warning">Общая проверка города</StatusBadge>;
  if (data.review === "check_low_use") return <span>Проверить комфорт и режим работы</span>;
  return <span>В пределах нормы</span>;
}

export function BranchPeerAssessment({ data }: { data: Peer }) {
  return (
    <>
      <PeerAssessmentStatus data={data} />
      {data.method_used ? <p className="meta-note">
        {data.method_used === "peer_exact" ? "Точные исторические аналоги"
          : data.method_used === "peer_relaxed" ? "Расширенный подбор исторических аналогов"
            : data.method_used === "history_norm" ? "Оценка по истории ОПС" : "Оценка по паспорту и погоде"}
        {data.fallback_reason === "no_branch_history" ? " · Недостаточно истории" : ""}
      </p> : null}
      <dl className="info-grid">
        <div className="info-item"><dt>Факт</dt><dd>{mlQuantity(data.actual, "Гкал")}</dd></div>
        <div className="info-item"><dt>Ожидаемый расход</dt><dd>{mlQuantity(data.expected, "Гкал")}</dd></div>
        <div className="info-item"><dt>Диапазон аналогов</dt><dd>{data.lower && data.upper
          ? `${mlQuantity(data.lower)} — ${mlQuantity(data.upper, "Гкал")}` : "—"}</dd></div>
        <div className="info-item"><dt>Аналогов за {data.month}</dt><dd>{data.count}</dd></div>
        <div className="info-item"><dt>Порог проверки</dt><dd>{mlQuantity(data.threshold, "Гкал")}</dd></div>
        <div className="info-item"><dt>Оценка стоимости лишнего тепла</dt><dd>{mlMoney(data.excess_cost)}</dd></div>
      </dl>
      <p className="meta-note">Отбор по типу и размещению ОПС, отоплению, климату, площади и часам работы.
        Норма учитывает градусо-сутки за тот же месяц.</p>
      {data.advice ? <p>{data.advice}</p> : null}
    </>
  );
}
