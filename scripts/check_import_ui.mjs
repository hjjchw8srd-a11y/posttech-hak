import { readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const directory = path.resolve("outputs/postgres-import-2.1");
const accounts = JSON.parse(await readFile("outputs/zont-demo/credentials.json", "utf8"));
const account = accounts.find(row => row.role === "engineer");
let browser;
let stage = "launch";
const result = { errors: [] };
try {
  browser = await chromium.launch({ channel: "chrome", headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  page.on("pageerror", error => result.errors.push(error.message.replaceAll(account.password, "***")));
  await page.route("**/*", route => {
    const host = new URL(route.request().url()).hostname;
    return host === "127.0.0.1" || host === "localhost" ? route.continue() : route.abort();
  });
  stage = "login";
  await page.goto("http://127.0.0.1:15174/login");
  await page.getByLabel("Логин", { exact: true }).fill(account.login);
  await page.getByLabel("Пароль", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "Войти в систему", exact: true }).click();
  await page.waitForURL(url => url.pathname !== "/login", { timeout: 60000 });
  await page.goto("http://127.0.0.1:15174/monitoring");
  stage = "monitoring";
  await page.getByRole("heading", { name: "Мониторинг оборудования", exact: true }).waitFor({ timeout: 60000 });
  await page.locator(".zont-device").first().waitFor();
  result.devices = await page.locator(".zont-device").count();
  if (result.devices !== 2) throw new Error("device count");
  await page.locator(".zont-device").first().click();
  stage = "history";
  await page.locator(".recharts-surface").first().waitFor({ timeout: 30000 });
  stage = "equipment branch";
  const equipmentBranch = page.getByRole("combobox", { name: "Отделение", exact: true });
  await equipmentBranch.fill("900133");
  await page.getByRole("option", { name: /^ОПС 900133/ }).click();
  result.equipmentOps = await equipmentBranch.inputValue();
  if (await page.locator(".zont-device").count() !== 2) throw new Error("filtered device count");
  stage = "demo branch";
  await page.getByLabel("Найти ОПС для ZONT", { exact: true }).fill("Санкт-Петербург");
  await page.getByText(/Найдено ОПС: 5\./).waitFor();
  const branch = page.getByRole("combobox", { name: "Демонстрационное ОПС", exact: true });
  await branch.click();
  await branch.fill("900133");
  await page.getByRole("option", { name: /^900133/ }).click();
  result.selectedOps = await branch.inputValue();
  result.citySearch = "5 accessible offices";
  stage = "desktop";
  await page.screenshot({ path: path.join(directory, "ui-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  result.mobileOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  await page.screenshot({ path: path.join(directory, "ui-mobile.png"), fullPage: true });
  if (result.mobileOverflow || result.errors.length) throw new Error("layout or page errors");
  result.status = "passed";
  console.log(JSON.stringify({ status: "passed", devices: result.devices, citySearch: result.citySearch, mobileOverflow: false }));
} catch {
  result.status = "failed";
  result.stage = stage;
  console.error("UI check failed at stage: " + stage);
  process.exitCode = 1;
} finally {
  await browser?.close();
  await writeFile(path.join(directory, "ui-verification.json"), JSON.stringify(result, null, 2));
}
