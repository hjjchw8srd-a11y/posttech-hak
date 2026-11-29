import { within, waitFor } from "@testing-library/react";
import type userEvent from "@testing-library/user-event";

export async function chooseOption(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, value: string) {
  const field = input.closest(".select-field");
  const native = field?.querySelector("select");
  if (!native) throw new Error("Поле выбора не найдено");
  const option = await waitFor(() => {
    const found = Array.from(native.options).find(item => item.value === value);
    if (!found) throw new Error(`Вариант ${value} не найден`);
    return found;
  });
  await user.click(input);
  await user.clear(input);
  await user.type(input, option.textContent?.trim() || " ");
  await user.click(within(field as HTMLElement).getByRole("option", { name: option.textContent?.trim() }));
}

export function fieldValue(input: HTMLElement): string {
  const select = input.closest(".select-field")?.querySelector("select");
  if (!select) throw new Error("Поле выбора не найдено");
  return select.value;
}
