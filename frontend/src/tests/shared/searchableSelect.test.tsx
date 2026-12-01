import { useState } from "react";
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

it("keeps free-text searches on Enter and supports picking a suggested branch", async () => {
  const submitted = vi.fn();
  function SearchForm() {
    const [value, setValue] = useState("");
    return <form onSubmit={event => { event.preventDefault(); submitted(value); }}>
      <label htmlFor="ops">Отделение</label>
      <SearchableSelect id="ops" value={value} onChange={setValue} allowFreeText
        options={[{ value: "900130", label: "900130 · улица Ленина" }]} />
      <button type="submit">Применить</button>
    </form>;
  }
  render(<SearchForm />);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Отделение"), "Ленина{Enter}");
  expect(submitted).toHaveBeenLastCalledWith("Ленина");
  await user.click(screen.getByRole("button", { name: "Показать варианты" }));
  await user.click(screen.getByRole("option", { name: "900130 · улица Ленина" }));
  expect(screen.getByLabelText("Отделение")).toHaveValue("900130");
  expect(screen.getByLabelText("Отделение")).toHaveAttribute("aria-expanded", "false");
});

it("allows browsing beyond the initial options without typing", async () => {
  const changed = vi.fn();
  render(<SearchableSelect id="ops" value="" onChange={changed}
    options={Array.from({ length: 120 }, (_, index) => ({ value: String(index), label: `ОПС ${index}` }))} />);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Показать варианты" }));
  await user.click(screen.getByRole("button", { name: /Показать ещё/ }));
  await user.click(screen.getByRole("option", { name: "ОПС 105" }));
  expect(changed).toHaveBeenCalledWith("105");
  expect(screen.getByRole("combobox")).toHaveAttribute("aria-expanded", "false");
});

it("keeps server-filtered options and requests the next page", async () => {
  const search = vi.fn();
  const loadMore = vi.fn();
  const changed = vi.fn();
  render(<SearchableSelect id="ops" value="" onChange={changed}
    options={[{ value: "900304", label: "ОПС 900304 · ул. Садовая" }]}
    remote={{ onSearch: search, loading: false, loadMore }} />);
  const user = userEvent.setup();
  const control = screen.getByRole("combobox");
  await user.type(control, "Великий Устюг");
  expect(search).toHaveBeenLastCalledWith("Великий Устюг");
  expect(screen.getByRole("option", { name: /900304/ })).toBeVisible();
  await user.click(screen.getByRole("button", { name: /^Показать ещё$/ }));
  expect(loadMore).toHaveBeenCalledOnce();
  expect(control).toHaveFocus();
  expect(control).toHaveValue("Великий Устюг");
  await user.click(screen.getByRole("option", { name: /900304/ }));
  expect(changed).toHaveBeenCalledWith("900304");
});
