import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ImprovementsPanel } from "../../features/engineering/ImprovementsPanel";
import type { Diagnosis } from "../../features/engineering/engineeringApi";

afterEach(cleanup);

function option(id: string, title: string, payback: number | null, reason?: string, effect = "electricity") {
  const measure = { catalog_id: id, action: "install", target: "Освещение зала" };
  return {
    inputs: { start_month: "2027-01", measures: [measure] },
    estimate: {
      status: reason ? "missing" : "profitable", reasons: reason ? [reason] : [],
      lines: [{
        catalog_id: id, title, target: measure.target, status: reason ? "missing" : "profitable",
        cost: { total: "10000", life_months: 60 },
        effects: payback != null ? [{ resource: effect, savings: "1200" }] : [],
      }],
      scenarios: [{ name: "base", annual_net_rub: "2400", payback_months: payback }],
    },
  };
}

vi.mock("../../features/engineering/engineeringApi", async importOriginal => {
  const actual = await importOriginal<typeof import("../../features/engineering/engineeringApi")>();
  return {
    ...actual,
    useImprovementRecommendations: (_branch: string, _month: string, enabled: boolean) => ({
      data: enabled ? { candidates: [
        option("01", "LED-панель 36 Вт", 50),
        option("06", "Недельное реле", 40),
        option("04", "Фотореле", 60),
        option("12", "Частотный преобразователь", null, "Укажите часы работы."),
        option("15", "Рекуператор", 36, undefined, "heat"),
      ] } : undefined,
    }),
    useImprovementCatalog: () => ({ data: { items: ["01", "06", "04", "12", "15"].map(id => ({
      id, method: "power", resources: ["electricity"], application: "Мощность и режим работы",
    })) } }),
  };
});

const diagnosis = (status: Diagnosis["resources"][number]["status"]): Diagnosis => ({
  resources: [{
    resource: "electricity", unit: "кВт·ч", status,
    points: [{ month: "2026-11", actual: "1500", expected: "1000" }],
  }],
}) as Diagnosis;

const props = {
  branchId: "branch", month: "2026-11", resource: null,
  draftBlocked: false, onResource: vi.fn(), onCatalog: vi.fn(),
};

it("recommends equipment for the excess resource and omits payback reaching service life", () => {
  const onAdd = vi.fn();
  render(<ImprovementsPanel {...props} data={diagnosis("watch")} onAdd={onAdd} />);
  const relay = screen.getByRole("heading", { name: "Недельное реле" }).closest("li")!;
  expect(within(relay).getByText("40 мес.")).toBeVisible();
  expect(within(relay).getByText("60 мес.")).toBeVisible();
  expect(screen.getByText("Средняя окупаемость отобранных мер 45 мес.")).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Фотореле" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Рекуператор" })).not.toBeInTheDocument();
  expect(screen.getByText("Оборудование, для которого нужны замеры и условия расчёта")).toBeVisible();
  fireEvent.click(within(relay).getByRole("button", { name: "Добавить в расчёт" }));
  expect(onAdd).toHaveBeenCalledWith(
    { catalog_id: "06", action: "install", target: "Освещение зала" }, "2027-01",
  );
});

it("shows the catalogue handoff for a month with no excess", () => {
  render(<ImprovementsPanel {...props} data={diagnosis("normal")} onAdd={vi.fn()} />);
  expect(screen.getByText("За выбранный месяц диагностика не выявила перерасхода.")).toBeVisible();
  expect(screen.queryByText("Окупаемость")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Открыть каталог и расчёт" }));
  expect(props.onCatalog).toHaveBeenCalledOnce();
});
