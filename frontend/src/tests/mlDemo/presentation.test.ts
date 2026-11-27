import { describe, expect, it } from "vitest";

import { mlBranchLink, mlMoney, mlQuantity, monthBounds } from "../../features/mlDemo/presentation";

describe("ML presentation", () => {
  it("preserves null and actual zero independently", () => {
    expect(mlQuantity(null, "Гкал")).toBe("—");
    expect(mlMoney(null)).toBe("—");
    expect(mlQuantity("0", "Гкал")).toBe("0 Гкал");
    expect(mlMoney("0")).toMatch(/^0,00\s₽$/u);
  });

  it("formats historical query bounds and carries their month to the passport", () => {
    expect(monthBounds("2025-12")).toEqual({ from: "2025-12-01", to: "2026-01-01" });
    expect(monthBounds("")).toEqual({});
    expect(mlBranchLink("source/id", "2025-12", "heat")).toBe(
      "/ml-demo/branches/source%2Fid?month=2025-12&resource=heat",
    );
  });
});
