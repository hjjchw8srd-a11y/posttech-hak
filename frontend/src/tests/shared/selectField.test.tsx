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
