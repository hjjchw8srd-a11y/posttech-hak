import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { Resource, Status } from "./mlDemoApi";
import { RESOURCES } from "./presentation";

const STATUS_LABELS: Record<Status, string> = {
  available: "Прогноз доступен",
  missing: "За выбранный период прогнозов нет",
  stale: "Прогноз устарел",
  failed: "Не удалось загрузить прогноз",
  unsupported: "Для этого ресурса ML-модель недоступна",
  not_applicable: "Прогноз неприменим",
  insufficient_data: "Недостаточно данных для прогноза",
};

const monthFormat = new Intl.DateTimeFormat("ru-RU", {
  month: "long", year: "numeric", timeZone: "UTC",
});
export function MlPeriods({ months, month, resource, onChange }: {
  months: string[];
  month: string;
  resource: Resource;
  onChange: (changes: Record<string, string>) => void;
}) {
  return (
    <div className="filter-grid">
      <div className="field-group">
        <label className="field-label" htmlFor="ml-period">Период</label>
        <select id="ml-period" className="field-select" value={month} disabled={!months.length}
          onChange={(event) => onChange({ month: event.target.value })}>
          {!months.length ? <option value="">Нет доступных периодов</option> : null}
          {months.map((value) => (
            <option key={value} value={value}>
              {monthFormat.format(new Date(`${value}-01T00:00:00Z`))}
            </option>
          ))}
        </select>
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="ml-resource">Ресурс</label>
        <select id="ml-resource" className="field-select" value={resource}
          onChange={(event) => onChange({ resource: event.target.value })}>
          {Object.entries(RESOURCES).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
      </div>
    </div>
  );
}

export function MlForecastStatus({ status }: { status: Status }) {
  return <StatusBadge tone={status === "available" ? "success" : "neutral"}>
    {STATUS_LABELS[status]}
  </StatusBadge>;
}

export function MlPagination({ total, offset, limit, onPage }: {
  total: number;
  offset: number;
  limit: number;
  onPage: (page: number) => void;
}) {
  const current = Math.floor(offset / limit) + 1;
  return (
    <div className="pagination-bar">
      <span className="meta-note">
        Показано {offset < total ? offset + 1 : 0}–{offset < total ? Math.min(offset + limit, total) : 0} из {total}
      </span>
      <div className="button-row">
        <button type="button" className="secondary-button" disabled={offset === 0}
          onClick={() => onPage(current - 1)}>Назад</button>
        <button type="button" className="secondary-button" disabled={offset + limit >= total}
          onClick={() => onPage(current + 1)}>Вперёд</button>
      </div>
    </div>
  );
}
