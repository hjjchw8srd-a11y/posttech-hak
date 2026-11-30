import { Link } from "react-router";

import type { BranchDataset } from "./branchDataset";
import { formatCurrencyValue } from "./analyticsApi";

const RESOURCE_NAMES: Record<string, string> = {
  heat: "Тепло",
  electricity: "Электроэнергия",
  water: "Вода",
  gas: "Газ",
  personnel: "Затраты на персонал",
};
const UNITS: Record<string, string> = { gcal: "Гкал", kwh: "кВт·ч", m3: "м³", RUB: "₽" };
const quantity = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

export function DatasetForecast({ dataset, month }: { dataset: BranchDataset; month: string }) {
  return (
    <section className="surface-card">
      <h2 className="card-title">Факт и прогноз ОПС {dataset.branch_code}</h2>
      <p className="meta-note">Расчётный месяц {month}</p>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr><th>Ресурс</th><th>Факт</th><th>Начислено</th><th>Прогноз модели</th></tr></thead>
          <tbody>
            {dataset.items.map((item) => {
              const unit = UNITS[item.unit] ?? item.unit;
              const formatValue = (value: string | null) => {
                if (value === null) return "Нет данных";
                if (item.resource === "personnel") return formatCurrencyValue(value);
                return `${quantity.format(Number(value))} ${unit}`;
              };
              return (
                <tr key={item.resource}>
                  <th scope="row">{RESOURCE_NAMES[item.resource] ?? item.resource}</th>
                  <td>{formatValue(item.actual)}</td>
                  <td>{item.resource === "personnel" ? "—" : formatCurrencyValue(item.cost_rub)}</td>
                  <td>{item.forecast === null ? "Нет прогноза" : formatValue(item.forecast)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="state-actions">
      <Link to={`/analytics?tab=consumption&month=${month}`} className="text-action">
        Сравнение своего ОПС с аналогами →
      </Link>
      <Link to="/readings?tab=import" className="text-action">
        Загрузить показания из CSV или XLSX →
      </Link>
      </div>
    </section>
  );
}
