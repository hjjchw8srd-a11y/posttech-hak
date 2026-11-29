import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";

afterEach(cleanup);

it("finds options beyond the visible list by city, region and street and supports keyboard selection", async () => {
  const onChange = vi.fn();
  render(<><label htmlFor="place">Отделение</label><SearchableSelect id="place" value=""
    options={Array.from({ length: 120 }, (_, index) => ({
      value: String(index), label: `ОПС ${index}`, searchText: index === 105 ? "Орёл Орловская область улица Ленина" : "Москва",
    }))} onChange={onChange} /></>);
  const user = userEvent.setup();
  const input = screen.getByRole("combobox", { name: "Отделение" });
  await user.type(input, "орел");
  expect(screen.getByRole("option", { name: "ОПС 105" })).toBeVisible();
  await user.keyboard("{Enter}");
  expect(onChange).toHaveBeenCalledWith("105");
  expect(input).toHaveAttribute("aria-expanded", "false");
  await user.click(input);
  await user.type(input, "Ленина");
  expect(screen.getByRole("option", { name: "ОПС 105" })).toBeVisible();
});

it("cancels a search with Escape without changing the selected value", async () => {
  const onChange = vi.fn();
  render(<SearchableSelect id="place" value="1" options={[{ value: "1", label: "Москва" }]} onChange={onChange} />);
  const user = userEvent.setup();
  const input = screen.getByRole("combobox");
  await user.type(input, "Несуществующий город");
  expect(screen.getByRole("status")).toHaveTextContent("Совпадений нет");
  await user.keyboard("{Escape}");
  expect(input).toHaveValue("Москва");
  expect(onChange).not.toHaveBeenCalled();
});
