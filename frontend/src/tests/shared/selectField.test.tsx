import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { SelectField } from "../../shared/ui/SelectField";

afterEach(cleanup);

it("searches a rounded list, preserves native form values and sends the original change event", async () => {
  const changed = vi.fn();
  function Form() {
    const [value, setValue] = useState("planned");
    return <form aria-label="Работа"><label htmlFor="status">Статус</label>
      <SelectField id="status" name="status" value={value} onChange={event => { setValue(event.target.value); changed(event.target.value); }}>
        <><option value="planned">Запланирована</option><option value="completed">Выполнена</option></>
        <option value="cancelled" disabled>Отменена</option>
      </SelectField></form>;
  }
  render(<Form />);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Статус"), "вып");
  await user.click(screen.getByRole("option", { name: "Выполнена" }));
  expect(changed).toHaveBeenCalledWith("completed");
  expect(screen.getByLabelText("Статус")).toHaveValue("Выполнена");
  expect(new FormData(screen.getByRole("form") as HTMLFormElement).get("status")).toBe("completed");
  await user.click(screen.getByRole("button", { name: "Показать варианты" }));
  await user.click(screen.getByRole("option", { name: "Отменена" }));
  expect(changed).toHaveBeenCalledTimes(1);
});

it("focuses the visible field when a required selection is missing", async () => {
  const submitted = vi.fn();
  function Form() {
    const [value, setValue] = useState("");
    return (
      <form onSubmit={event => { event.preventDefault(); submitted(); }}>
        <label htmlFor="equipment-kind">Тип оборудования</label>
        <SelectField id="equipment-kind" required value={value} onChange={event => setValue(event.target.value)}>
          <option value="">Выберите тип</option>
          <option value="computer">Компьютер</option>
        </SelectField>
        <button type="submit">Сохранить</button>
      </form>
    );
  }
  render(<Form />);
  const user = userEvent.setup();
  const field = screen.getByRole("combobox", { name: "Тип оборудования" });
  const save = screen.getByRole("button", { name: "Сохранить" });

  await user.click(save);
  expect(submitted).not.toHaveBeenCalled();
  expect(field).toHaveFocus();
  expect(field).toHaveAccessibleDescription("Выберите значение.");

  await user.click(screen.getByRole("option", { name: "Компьютер" }));
  await user.click(save);
  expect(submitted).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
