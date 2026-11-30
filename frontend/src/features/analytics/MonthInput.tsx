import { useEffect, useRef } from "react";

import { isValidIsoMonth } from "./analyticsApi";

interface MonthInputProps {
  id?: string;
  value: string;
  onChange: (month: string) => void;
  disabled?: boolean;
  min?: string;
  max?: string;
}

export function MonthInput({ id, value, onChange, disabled, min, max }: MonthInputProps) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (input.current && input.current.value !== value) {
      input.current.value = value;
    }
  }, [value]);

  return (
    <input
      ref={input}
      id={id}
      type="month"
      className="field-input"
      defaultValue={value}
      disabled={disabled}
      min={min}
      max={max}
      onChange={({ currentTarget }) => {
        const month = currentTarget.value;
        if (currentTarget.validity.valid && isValidIsoMonth(month) && month !== value) {
          onChange(month);
        }
      }}
      onBlur={({ currentTarget }) => {
        if (!currentTarget.validity.valid || !isValidIsoMonth(currentTarget.value)) {
          currentTarget.value = value;
        }
      }}
    />
  );
}
