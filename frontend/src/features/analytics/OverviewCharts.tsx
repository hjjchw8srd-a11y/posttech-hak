import {
  Line,
  LineChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useReducedMotion } from "../../shared/lib/useReducedMotion";

import { QUALITY_LABELS, type CostPeriodSchema } from "./analyticsApi";

const tooltipMoney = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });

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
  const reducedMotion = useReducedMotion();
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
      <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={160}>
        <LineChart data={chartData} margin={{ top: 12, right: 12, left: 0, bottom: 4 }}>
          <CartesianGrid stroke="#edf0f5" vertical={false} />
          <XAxis dataKey="month" tick={{ fontSize: 11, fill: "#637086" }} tickLine={false} axisLine={false} />
          <YAxis tick={{ fontSize: 11, fill: "#637086" }} tickFormatter={value => new Intl.NumberFormat("ru-RU", { notation: "compact", maximumFractionDigits: 1 }).format(Number(value))} tickLine={false} axisLine={false} width={52} />
          <Tooltip
            formatter={(_value, _name, item) => {
              const payload = item?.payload as DynamicsChartPoint | undefined;
              if (!payload || payload.rawCostRub === null) {
                return [
                  `Недостаточно данных (известно: ${payload ? tooltipMoney.format(Number(payload.knownTotalRub)) : "—"})`,
                  "Расходы",
                ];
              }
              return [`${tooltipMoney.format(Number(payload.rawCostRub))} (${payload.qualityLabel})`, "Расходы"];
            }}
          />
          <Line dataKey="chartCostRub" name="Расходы, ₽" stroke="#0055bb" strokeWidth={2} dot={{ r: 3, fill: "#fff", strokeWidth: 2 }} activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={!reducedMotion} animationDuration={700} animationEasing="ease-out" />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
