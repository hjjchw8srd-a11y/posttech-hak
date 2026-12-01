import { expect, test } from "../../frontend/node_modules/@playwright/test";

import { fillLogin } from "./support/login";
import { E2EStack } from "./support/stack";

test("Тестовый стенд изолирован от унаследованных PostgreSQL и реального ZONT", async ({ page }) => {
  const inherited = {
    STORAGE_BACKEND: "postgres",
    DEMO_MODE: "false",
    ZONT_MODE: "real",
    AUTH_DATABASE_DSN: "postgresql://isolated:unused@127.0.0.1:1/isolated_auth",
    OPS_DATABASE_DSN: "postgresql://isolated:unused@127.0.0.1:1/isolated_ops",
    OPS_METADATA_RUNTIME: "true",
    ZONT_TOKEN: "inherited-test-token",
    ZONT_CLIENT: "inherited-test-client",
    VITE_API_BASE_URL: "http://127.0.0.1:1/api/v1",
  };
  const previous = Object.fromEntries(Object.keys(inherited).map(key => [key, process.env[key]]));
  Object.assign(process.env, inherited);
  const stack = new E2EStack({ backendPort: 18202, frontendPort: 15202 });
  try {
    await stack.start();
    const health = await page.request.get(`${stack.origin}/api/v1/health`);
    expect(health.status()).toBe(200);
    expect(await health.json()).toEqual({ status: "ok", is_demo: true });
    await page.goto(`${stack.origin}/login`);
    await fillLogin(page, "Демо-инженер");
    await expect(page.getByRole("button", { name: "Профиль", exact: true })).toBeVisible();
    await page.goto(`${stack.origin}/monitoring`);
    await expect(page.getByText("Демонстрационный режим", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Нормальная работа", exact: true })).toBeVisible();
  } finally {
    await stack.stop();
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});
