const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const { chromium } = require("../../frontend/node_modules/playwright");

const baseURL = process.env.SITE_URL || "http://127.0.0.1:15175";
const statePath = path.resolve(__dirname, "../../data/demo-state.json");
const jpegPath = path.resolve(__dirname, "../../../outputs/local-alim_05/test-photo.jpg");
const users = () => JSON.parse(fs.readFileSync(statePath, "utf8")).collections.users;

async function signIn(page, role) {
  await page.goto("/login");
  await page.locator("label.demo-user-option").filter({ hasText: role }).click();
  await page.getByRole("button", { name: "Войти в систему" }).click();
  await page.getByRole("navigation", { name: "Основная навигация" }).waitFor();
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ baseURL });
  const originalUsers = users();
  let photoId;
  let equipment;
  try {
    await signIn(page, "Владелец сети ОПС");
    const registry = await (await page.request.get("/api/v1/branches?limit=100")).json();
    const branch = registry.items.find(item => item.photo_ids.length < 5);
    assert(branch);
    await page.goto(`/branches/${branch.id}`);
    await page.getByLabel("Загрузить JPEG (до 5 МБ)").setInputFiles(jpegPath);
    const uploaded = page.waitForResponse(response => response.url().endsWith(`/branches/${branch.id}/photos`) && response.request().method() === "POST");
    await page.getByRole("button", { name: "Загрузить фото" }).click();
    const uploadResponse = await uploaded;
    assert.equal(uploadResponse.status(), 201);
    photoId = (await uploadResponse.json()).id;
    const currentBranch = await (await page.request.get(`/api/v1/branches/${branch.id}`)).json();
    const metadata = await (await page.request.get(`/api/v1/photos/${photoId}/metadata`)).json();
    assert.notEqual(currentBranch.version, metadata.version);
    const photoCard = page.locator(".photo-card").filter({ has: page.locator(`img[src="/api/v1/photos/${photoId}"]`) });
    const deleted = page.waitForResponse(response => response.url().endsWith(`/photos/${photoId}`) && response.request().method() === "DELETE");
    await photoCard.getByRole("button", { name: "Удалить фото" }).click();
    const deleteResponse = await deleted;
    assert.equal(deleteResponse.status(), 204);
    assert.equal(deleteResponse.request().headers()["if-match"], `"${metadata.version}"`);
    await photoCard.waitFor({ state: "detached" });
    assert.deepEqual((await (await page.request.get(`/api/v1/branches/${branch.id}`)).json()).photo_ids, branch.photo_ids);
    photoId = null;

    const types = await (await page.request.get("/api/v1/catalogs/equipment-types?limit=100")).json();
    const created = await page.request.post("/api/v1/equipment", {
      data: { branch_id: branch.id, equipment_type_id: types.items.find(item => item.active).id, name: `Проверка удаления ${randomUUID()}`, serial_number: null, installed_on: null, custom_values: [] },
      headers: { Origin: baseURL, "Idempotency-Key": randomUUID() },
    });
    assert.equal(created.status(), 201, await created.text());
    equipment = await created.json();
    await page.reload();
    await page.getByRole("tab", { name: "Оборудование", exact: true }).click();
    const deleteButton = page.getByRole("button", { name: `Удалить оборудование: ${equipment.name}`, exact: true });
    await deleteButton.click();
    const confirmation = page.getByRole("group", { name: "Подтверждение удаления оборудования" });
    await confirmation.getByRole("button", { name: "Отмена", exact: true }).click();
    assert.equal((await page.request.get(`/api/v1/equipment/${equipment.id}`)).status(), 200);
    await deleteButton.click();
    const archived = page.waitForResponse(response => response.url().endsWith(`/equipment/${equipment.id}`) && response.request().method() === "DELETE");
    await confirmation.getByRole("button", { name: "Подтвердить удаление" }).click();
    assert.equal((await archived).status(), 204);
    await deleteButton.waitFor({ state: "detached" });
    assert.equal((await page.request.get(`/api/v1/equipment/${equipment.id}`)).status(), 404);
    equipment = null;
    const employee = await browser.newPage({ baseURL });
    await signIn(employee, "Сотрудник отделения");
    const own = await (await employee.request.get("/api/v1/branches")).json();
    await employee.goto(`/branches/${own.items[0].id}`);
    await employee.getByRole("tab", { name: "Оборудование", exact: true }).click();
    await employee.getByRole("heading", { name: /Оборудование отделения/ }).waitFor();
    assert.equal(await employee.getByRole("button", { name: /Удалить оборудование:/ }).count(), 0);
    assert.deepEqual(users(), originalUsers);
    console.log("PASS: photo upload/delete with its own version, equipment cancel/archive, employee read-only, existing photos and user access preserved.");
  } finally {
    if (photoId) {
      const response = await page.request.get(`/api/v1/photos/${photoId}/metadata`);
      if (response.ok()) await page.request.delete(`/api/v1/photos/${photoId}`, { headers: { Origin: baseURL, "If-Match": `"${(await response.json()).version}"` } });
    }
    if (equipment) await page.request.delete(`/api/v1/equipment/${equipment.id}`, { headers: { Origin: baseURL, "If-Match": `"${equipment.version}"` } });
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
