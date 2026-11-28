import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { E2EStack, REPO_ROOT } from "./support/stack";

test("v2 warehouse, embedded passport and cold start work in the live application", async ({ browser }) => {
  test.setTimeout(240_000);
  const stack = new E2EStack();
  const page = await browser.newPage({ baseURL: `http://127.0.0.1:${process.env.E2E_FRONTEND_PORT ?? "5173"}` });
  const cases = JSON.parse(execFileSync(join(REPO_ROOT, "backend/.venv/Scripts/python.exe"), ["-B", "-c",
    "import csv,json; r=list(csv.DictReader(open('data/synthetic/energy_v2/public/branches.csv',encoding='utf-8'))); m={x['branch_id'] for x in csv.DictReader(open('data/synthetic/energy_v2/public/meters.csv',encoding='utf-8')) if x['accounting_boundary']=='branch_individual' and x['meter_scope']=='heating_only'}; print(json.dumps([next(x['branch_id'] for x in r if x['object_type']=='warehouse' and x['branch_id'] in m),next(x['branch_id'] for x in r if x['placement_type']=='embedded' and x['roof_material']=='no_roof'),next(x['branch_id'] for x in r if x['active_from']=='2025-01-01' and x['branch_id'] in m)]))",
  ], { cwd: REPO_ROOT, encoding: "utf8" })) as string[];
  try {
    await stack.startPrimary("data/synthetic/energy_v2/heat-operations-v2.zip");
    await page.goto("/login");
    await page.locator("label.demo-user-option").filter({ hasText: "Руководитель сети" }).click();
    await page.getByRole("button", { name: "Войти в систему" }).click();
    await expect(page.getByRole("navigation", { name: "Основная навигация" })).toBeVisible();
    for (const sourceId of cases) {
      await page.goto("/branches?month=2025-02");
      await page.getByRole("textbox", { name: "Поиск ОПС" }).fill(sourceId);
      await page.getByRole("button", { name: "Найти", exact: true }).click();
      await page.getByRole("link", { name: sourceId, exact: true }).click();
      await expect(page.getByRole("heading", { name: sourceId, exact: true })).toBeVisible();
      await page.getByText("Энергетический паспорт v2", { exact: true }).click();
      await expect(page.getByText("Отапливаемый объём, м³", { exact: true })).toBeVisible();
      await page.getByRole("combobox", { name: "Период", exact: true }).selectOption("2025-02");
      await expect(page.getByRole("alert")).toHaveCount(0);
      if (sourceId === cases[1]) await expect(page.getByText("Крыша вне теплового контура", { exact: true })).toBeVisible();
      if (sourceId === cases[2]) {
        const history = page.getByText("Прогноз LightGBM по истории ОПС", { exact: true });
        if (await history.locator("..").getAttribute("open") === null) await history.click();
        await expect(page.getByText(/По паспорту и погоде/).first()).toBeVisible();
      }
    }
  } finally {
    await page.close();
    await stack.stop();
  }
});
