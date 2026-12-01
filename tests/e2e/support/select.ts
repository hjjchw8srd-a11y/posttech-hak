import { expect, type Locator, type Page } from "../../../frontend/node_modules/@playwright/test";

export function readOptions(control: Locator) {
  return control.evaluate((element) => {
    const native = element instanceof HTMLSelectElement
      ? element : element.closest(".select-field")?.querySelector("select");
    return Array.from(native?.options ?? []).map(({ value, label }) => ({ value, label }));
  });
}

export async function chooseSelect(
  page: Page, control: Locator,
  selection: { value: string } | { label: string } | { labelIncludes: string },
) {
  const find = async () => (await readOptions(control)).find((option) => {
    if ("value" in selection) return option.value === selection.value;
    if ("label" in selection) return option.label === selection.label;
    return option.label.includes(selection.labelIncludes);
  });
  await expect.poll(find).toBeDefined();
  const option = (await find())!;
  if (await control.evaluate((element) => element instanceof HTMLSelectElement)) {
    await control.selectOption(option.value);
  } else {
    await control.click();
    await control.fill(option.label);
    await page.getByRole("option", { name: option.label, exact: true }).click();
  }
}
