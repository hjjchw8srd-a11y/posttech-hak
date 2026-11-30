import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { MonthInput } from "../../features/analytics/MonthInput";

afterEach(cleanup);

it("keeps the draft year in the field and commits only a complete month", () => {
  const onChange = vi.fn();
  const { rerender } = render(
    <><label htmlFor="period">Период</label><MonthInput id="period" value="2025-01" onChange={onChange} /></>,
  );
  const field = screen.getByLabelText("Период");

  for (const value of ["", "0002-01", "0020-01", "0202-01"]) {
    fireEvent.change(field, { target: { value } });
    expect(field).toHaveValue(value);
  }
  expect(onChange).not.toHaveBeenCalled();

  fireEvent.change(field, { target: { value: "2024-01" } });
  expect(onChange).toHaveBeenCalledExactlyOnceWith("2024-01");

  rerender(
    <><label htmlFor="period">Период</label><MonthInput id="period" value="2023-04" onChange={onChange} /></>,
  );
  expect(field).toHaveValue("2023-04");
  fireEvent.change(field, { target: { value: "" } });
  fireEvent.blur(field);
  expect(field).toHaveValue("2023-04");
});
