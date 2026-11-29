import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { Pagination } from "../../shared/ui/Pagination";

afterEach(cleanup);

it("jumps to a specific page and rejects empty, fractional and out-of-range page numbers", async () => {
  const change = vi.fn();
  render(<Pagination page={1} totalPages={9687} total={242175} onPageChange={change} />);
  const user = userEvent.setup();
  const input = screen.getByRole("spinbutton", { name: "Страница" });
  expect(screen.getByRole("button", { name: "Назад" })).toBeDisabled();
  for (const invalid of ["", "0", "9688", "1.5"]) {
    await user.clear(input);
    if (invalid) await user.type(input, invalid);
    expect(screen.getByRole("button", { name: "Перейти" })).toBeDisabled();
    await user.keyboard("{Enter}");
  }
  expect(change).not.toHaveBeenCalled();
  await user.clear(input);
  await user.type(input, "8421{Enter}");
  expect(change).toHaveBeenCalledWith(8421);
});

it("resets the page draft after navigation or a change in filtered page count", async () => {
  const change = vi.fn();
  const view = render(<Pagination page={1} totalPages={5} onPageChange={change} />);
  const user = userEvent.setup();
  await user.clear(screen.getByRole("spinbutton"));
  await user.type(screen.getByRole("spinbutton"), "4");
  await user.click(screen.getByRole("button", { name: "Перейти" }));
  view.rerender(<Pagination page={4} totalPages={5} onPageChange={change} />);
  expect(screen.getByRole("spinbutton")).toHaveValue(4);
  view.rerender(<Pagination page={1} totalPages={1} onPageChange={change} />);
  expect(screen.getByRole("spinbutton")).toHaveValue(1);
  expect(screen.getByRole("button", { name: "Вперёд" })).toBeDisabled();
});
