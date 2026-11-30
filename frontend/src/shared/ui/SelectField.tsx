import { Children, isValidElement, useId, useMemo, useRef, useState, type ReactNode, type SelectHTMLAttributes } from "react";
import { SearchableSelect, type SearchOption } from "./SearchableSelect";

interface OptionProps {
  value?: string | number;
  label?: string;
  children?: ReactNode;
  disabled?: boolean;
}

function optionText(children: ReactNode): string {
  return Children.toArray(children).map(child => typeof child === "string" || typeof child === "number"
    ? String(child) : isValidElement<OptionProps>(child) ? optionText(child.props.children) : "").join("");
}

function collectOptions(children: ReactNode, groupDisabled = false): SearchOption[] {
  return Children.toArray(children).flatMap(child => {
    if (!isValidElement<OptionProps>(child)) return [];
    if (child.type === "option") {
      const label = child.props.label ?? optionText(child.props.children);
      return [{ value: String(child.props.value ?? label), label, disabled: groupDisabled || child.props.disabled }];
    }
    return collectOptions(child.props.children, groupDisabled || child.props.disabled);
  });
}

export function SelectField(props: SelectHTMLAttributes<HTMLSelectElement>) {
  if (props.multiple) {
    return <select {...props} />;
  }
  return <SingleSelectField {...props} />;
}

function SingleSelectField({ id, value, defaultValue, children, className, style, disabled, required, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  const native = useRef<HTMLSelectElement>(null);
  const [showMissingValue, setShowMissingValue] = useState(false);
  const options = useMemo(() => collectOptions(children), [children]);
  const selectedValue = String(value ?? defaultValue ?? options[0]?.value ?? "");
  const errorId = showMissingValue && required && !disabled && !selectedValue
    ? `${controlId}-required-error` : undefined;
  const description = [props["aria-describedby"], errorId].filter(Boolean).join(" ") || undefined;

  return <div className="select-field">
    <SearchableSelect id={controlId} value={selectedValue} options={options} disabled={disabled} required={required}
      className={className} style={style} ariaLabel={props["aria-label"]} ariaDescribedBy={description}
      onChange={next => {
        if (native.current) {
          setShowMissingValue(false);
          native.current.value = next;
          native.current.dispatchEvent(new Event("change", { bubbles: true }));
        }
      }} />
    <select {...props} ref={native} hidden aria-hidden="true" tabIndex={-1} value={value} defaultValue={defaultValue}
      disabled={disabled} required={required}
      onInvalid={event => {
        props.onInvalid?.(event);
        if (event.defaultPrevented || !event.currentTarget.validity.valueMissing) return;
        event.preventDefault();
        setShowMissingValue(true);
        document.getElementById(controlId)?.focus();
      }}>{children}</select>
    {errorId ? <span className="field-error" id={errorId} role="alert">Выберите значение.</span> : null}
  </div>;
}
