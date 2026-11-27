import {
  Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import type { components } from "../../shared/api/schema";

type Period = components["schemas"]["SourcePeriodStatsDTO"];

export function SourceTrend({ periods, cost = false }: {
  periods: Period[];
  cost?: boolean;
}) {
  const observed = periods.map((period) => ({
    month: period.month,
    actual: period.actual === null ? null : Number(period.actual),
    cost: period.known_cost === null ? null : Number(period.known_cost),
    pairedActual: period.paired_actual === null ? null : Number(period.paired_actual),
    forecast: period.forecast === null ? null : Number(period.forecast),
  }));
  if (!observed.some((period) => (cost ? period.cost : period.actual) !== null)) {
    return <p className="meta-note" role="status">{cost
      ? "Нет подтверждённых начислений по применимым тарифам."
      : "Нет учтённого потребления за показанные месяцы."}</p>;
  }
  const paired = !cost && observed.some((period) => period.forecast !== null);
  return (
    <div className="chart-canvas-box" role="img"
      aria-label={cost ? "График динамики известных начислений" : "График динамики потребления"}>
      <ResponsiveContainer width="100%" height={220} minWidth={240} minHeight={180}>
        <ComposedChart data={observed} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e0e5ec" vertical={false} />
          <XAxis dataKey="month" tick={{ fontSize: 12, fill: "#526176" }} />
          <YAxis tick={{ fontSize: 12, fill: "#526176" }} width={68} />
          <Tooltip />
          <Legend />
          <Bar dataKey={cost ? "cost" : "actual"} radius={[4, 4, 0, 0]}
            name={cost ? "Известные начисления, ₽" : "Все учтённые показания, Гкал"}
            fill="#9bb4da" />
          {paired ? <Line dataKey="pairedActual" name="Факт для ОПС с прогнозом"
            stroke="#0055bb" connectNulls={false} /> : null}
          {paired ? <Line dataKey="forecast" name="Прогноз для тех же ОПС"
            stroke="#c26726" connectNulls={false} /> : null}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
