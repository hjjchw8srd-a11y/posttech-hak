import { describe, expect, it } from "vitest";
import { formatDeviation, formatReasonLabel, formatReduction } from "../../features/analytics/analyticsApi";
import { formatLeaderboardReason } from "../../features/leaderboard/leaderboardApi";

describe("Понятное представление отклонений и качества", () => {
  it("объясняет знак отклонения и округляет только отображение", () => {
    expect(formatDeviation("-16.666667")).toBe("На 16,67% ниже ориентира");
    expect(formatDeviation("16.666667")).toBe("На 16,67% выше ориентира");
    expect(formatDeviation("0")).toBe("На уровне ориентира");
    expect(formatDeviation(null)).toBe("Нет данных");
    expect(formatDeviation("")).toBe("Нет данных");
    expect(formatDeviation("-0.000001")).toBe("Менее 0,01% ниже ориентира");
    expect(formatReduction("-16.666667")).toBe("Рост на 16,67%");
    expect(formatReduction("16.666667")).toBe("Снижение на 16,67%");
  });
  it("переводит реальные коды демоданных", () => {
    expect(formatReasonLabel("estimated_reading")).toBe("Показание расчётное: нужны фактические показания");
    expect(formatLeaderboardReason("estimated_reading")).toBe("Расчётное показание вместо фактического");
    expect(formatReasonLabel("overdue_maintenance")).toBe("Просрочено техническое обслуживание");
  });
});
