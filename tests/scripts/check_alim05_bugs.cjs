const assert = require("node:assert/strict");
const { chromium } = require("../../frontend/node_modules/playwright");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ baseURL: process.env.SITE_URL || "http://127.0.0.1:15175" });
    await page.goto("/login");
    await page.locator("label.demo-user-option").filter({ hasText: "Руководитель сети" }).click();
    await page.getByRole("button", { name: "Войти в систему" }).click();
    await page.getByRole("navigation", { name: "Основная навигация" }).waitFor();
    const errors = [];
    page.on("response", response => {
      if (response.url().includes("/api/") && response.status() >= 400) {
        errors.push({ url: response.url(), status: response.status() });
      }
    });
    await page.goto("/maintenance");
    await page.getByRole("button", { name: "Открыть карточку" }).first().click();
    const heading = page.getByRole("heading", { name: /Карточка работы:/ });
    const box = await heading.boundingBox();
    assert(box && box.y >= 64 && box.y + box.height <= page.viewportSize().height);
    assert(await heading.evaluate(element => document.activeElement === element));
    await page.getByRole("button", { name: "Закрыть карточку" }).click();
    await page.goto("/rating");
    const resources = await (await page.request.get("/api/v1/catalogs/resource-types")).json();
    const selectResource = async code => {
      await page.getByLabel("Ресурс", { exact: true }).selectOption(resources.items.find(item => item.code === code).id);
      await page.waitForFunction(expected => document.getElementById("lb-metric-full")?.value === expected,
        code === "water" ? "intensity_visitors" : "intensity_area");
      await page.waitForLoadState("networkidle");
      assert.equal(await page.getByText("Не удалось загрузить рейтинг", { exact: true }).count(), 0);
      assert.equal(await page.getByLabel("Метрика сравнения").inputValue(), code === "water" ? "intensity_visitors" : "intensity_area");
    };
    for (const code of ["water", "solid_fuel", "electricity"]) await selectResource(code);
    await page.getByRole("button", { name: "Населённый пункт", exact: true }).click();
    await page.getByLabel("Населённый пункт", { exact: true }).selectOption({ label: "Остров" });
    for (const code of ["water", "solid_fuel"]) await selectResource(code);
    assert.deepEqual(errors, []);
    console.log("PASS: visible focused task card; water, solid fuel, electricity and city filters without API errors.");
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
