import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { QUALITY_LABELS, type CostPeriodSchema } from "./analyticsApi";

interface OverviewChartsProps {
  dynamics: readonly CostPeriodSchema[];
}

interface DynamicsChartPoint {
  month: string;
  chartCostRub: number | null;
  rawCostRub: string | null;
  knownTotalRub: string;
  qualityLabel: string;
}

export default function OverviewCharts({ dynamics }: OverviewChartsProps) {
  const chartData: DynamicsChartPoint[] = dynamics.map((item) => {
    const parsed = item.cost_rub !== null ? Number(item.cost_rub) : null;
    return {
      month: item.month,
      chartCostRub: parsed !== null && Number.isFinite(parsed) ? parsed : null,
      rawCostRub: item.cost_rub,
      knownTotalRub: item.known_total_rub,
      qualityLabel: QUALITY_LABELS[item.quality],
    };
  });

  const hasChartablePoint = chartData.some((point) => point.chartCostRub !== null);

  if (chartData.length === 0 || !hasChartablePoint) {
    return (
      <p className="meta-note" role="status">
        График динамики недоступен: за выбранные месяцы нет полных данных о стоимости (пропуски не заменяются нулём).
      </p>
    );
  }

  return (
    <div className="chart-canvas-box" role="img" aria-label="График динамики расходов по месяцам">
      <ResponsiveContainer width="100%" height={220} minWidth={240} minHeight={180}>
        <BarChart data={chartData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e0e5ec" vertical={false} />
          <XAxis dataKey="month" tick={{ fontSize: 12, fill: "#526176" }} />
          <YAxis tick={{ fontSize: 12, fill: "#526176" }} width={68} />
          <Tooltip
            formatter={(_value, _name, item) => {
              const payload = item?.payload as DynamicsChartPoint | undefined;
              if (!payload || payload.rawCostRub === null) {
                return [
                  `Недостаточно данных (известно: ${payload?.knownTotalRub ?? "—"} ₽)`,
                  "Расходы",
                ];
              }
              return [`${payload.rawCostRub} ₽ (${payload.qualityLabel})`, "Расходы"];
            }}
          />
          <Bar dataKey="chartCostRub" name="Расходы, ₽" radius={[4, 4, 0, 0]}>
            {chartData.map((entry, index) => (
              <Cell
                key={entry.month}
                fill={index === chartData.length - 1 ? "#0055bb" : "#9bb4da"}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
