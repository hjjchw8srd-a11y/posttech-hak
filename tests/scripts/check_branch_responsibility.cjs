const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("../../frontend/node_modules/playwright");

const baseURL = process.env.SITE_URL || "http://127.0.0.1:15175";
const state = path.resolve(__dirname, "../../data/demo-state.json");
const users = () => JSON.parse(fs.readFileSync(state, "utf8")).collections.users;
const signIn = async (page, role) => {
  await page.goto("/login");
  await page.locator("label.demo-user-option").filter({ hasText: role }).click();
  await page.getByRole("button", { name: "Войти в систему" }).click();
  await page.getByRole("navigation", { name: "Основная навигация" }).waitFor();
};

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ baseURL });
  const originalUsers = users();
  let original;
  try {
    await signIn(page, "Владелец сети ОПС");
    const registry = await (await page.request.get("/api/v1/branches?limit=100")).json();
    original = registry.items.find(branch => branch.responsible_user_ids.length <= 1);
    assert(original);
    const url = `/api/v1/branches/${original.id}`;
    const options = await (await page.request.get(url + "/responsible-users")).json();
    const candidate = options.candidates.find(user => !original.responsible_user_ids.includes(user.id)) ?? options.candidates[0];
    assert(candidate);
    await page.goto(`/branches/${original.id}`);
    const panel = page.getByRole("region", { name: "Ответственный за отделение" });
    const assign = async id => {
      await panel.getByRole("button", { name: "Назначить / изменить ответственного" }).click();
      await panel.getByLabel("Ответственный", { exact: true }).selectOption(id);
      const response = page.waitForResponse(r => r.url().endsWith(url) && r.request().method() === "PATCH");
      await panel.getByRole("button", { name: "Сохранить ответственного" }).click();
      assert.equal((await response).status(), 200);
      await panel.getByRole("status").waitFor();
    };
    await assign(candidate.id);
    const changed = await (await page.request.get(url)).json();
    assert.deepEqual(changed.responsible_user_ids, [candidate.id]);
    assert.deepEqual(users(), originalUsers);
    await assign("");
    assert.deepEqual((await (await page.request.get(url)).json()).responsible_user_ids, []);
    if (original.responsible_user_ids.length) await assign(original.responsible_user_ids[0]);
    assert.deepEqual((await (await page.request.get(url)).json()).responsible_user_ids, original.responsible_user_ids);
    const employee = await browser.newPage({ baseURL });
    await signIn(employee, "Сотрудник отделения");
    const own = await (await employee.request.get("/api/v1/branches")).json();
    await employee.goto(`/branches/${own.items[0].id}`);
    await employee.getByRole("heading", { name: "Ответственный за отделение" }).waitFor();
    assert.equal(await employee.getByRole("button", { name: "Назначить / изменить ответственного" }).count(), 0);
    assert.deepEqual(users(), originalUsers);
    console.log("PASS: assign, clear, restore, readonly employee; user records and access unchanged.");
  } finally {
    if (original) {
      const url = `/api/v1/branches/${original.id}`;
      const current = await (await page.request.get(url)).json();
      if (JSON.stringify(current.responsible_user_ids) !== JSON.stringify(original.responsible_user_ids)) {
        const restored = await page.request.patch(url, {
          data: { responsible_user_ids: original.responsible_user_ids },
          headers: { Origin: baseURL, "If-Match": `"${current.version}"` },
        });
        assert.equal(restored.status(), 200);
      }
    }
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
