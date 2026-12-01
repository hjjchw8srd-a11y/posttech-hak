import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { E2EStack, REPO_ROOT } from "./support/stack";

test("Все разделы трёх ролей, вкладки и адаптивность", async ({ page }) => {
  test.setTimeout(180_000);
  const stack = new E2EStack({ backendPort: 18075, frontendPort: 15195 });
  const findings: unknown[] = [];
  const errors: string[] = [];
  const output = join(REPO_ROOT, "outputs", "role-audit");
  mkdirSync(output, { recursive: true });
  page.on("pageerror", error => errors.push(error.message));
  page.on("response", response => {
    if (response.status() >= 500) errors.push(`${response.status()} ${response.url()}`);
  });
  try {
    await stack.start();
    for (const role of ["Владелец сети ОПС", "Инженер", "Сотрудник отделения"]) {
      await page.goto(`${stack.origin}/login`);
      await page.locator("label.demo-user-option").filter({ hasText: role }).first().click();
      await page.getByRole("button", { name: "Войти в систему", exact: true }).click();
      await expect(page.getByRole("button", { name: "Выйти", exact: true })).toBeVisible();
      const links = await page.locator("#primary-navigation a").evaluateAll(items =>
        items.map(item => ({ label: item.textContent, href: item.getAttribute("href")! })),
      );
      for (const [i, link] of links.entries()) {
        await page.goto(stack.origin + link.href);
        await page.waitForLoadState("networkidle");
        await expect(page.locator(".skeleton-stack")).toHaveCount(0);
        for (const tab of await page.getByRole("tab").all()) {
          await tab.click();
          await page.waitForLoadState("networkidle");
          await expect(page.locator(".skeleton-stack")).toHaveCount(0);
        }
        for (const width of [360, 768, 1440]) {
          await page.setViewportSize({ width, height: 1000 });
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2);
          if (overflow) errors.push(`${role} ${link.href} overflow ${width}`);
          await page.screenshot({ path: join(output, `${role}-${i}-${width}.png`), fullPage: true });
        }
        if (link.href === "/branches") {
          const branch = page.locator("table tbody a").first();
          if (await branch.count()) {
            await branch.click();
            await expect(page.locator("h1")).toBeVisible();
            await page.waitForLoadState("networkidle");
          await expect(page.locator(".skeleton-stack")).toHaveCount(0);
            for (const tab of await page.getByRole("tab").all()) {
              await tab.click();
              await page.waitForLoadState("networkidle");
              await expect(page.locator(".skeleton-stack")).toHaveCount(0);
            }
          }
        }
        await expect(page.locator("h1")).toBeVisible();
        const result = { role, path: link.href, title: await page.locator("h1").allTextContents(), alerts: await page.locator(".alert-danger").allTextContents() };
        findings.push(result);
        console.log(JSON.stringify(result));
      }
      await page.getByRole("button", { name: "Выйти", exact: true }).click();
      await page.waitForURL("**/login");
    }
    expect(errors).toEqual([]);
  } finally {
    writeFileSync(join(output, "result.json"), JSON.stringify({ findings, errors }, null, 2));
    await stack.stop();
  }
});
