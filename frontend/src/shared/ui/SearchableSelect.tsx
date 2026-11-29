import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";

interface SearchOption { value: string; label: string; searchText?: string }
interface SearchableSelectProps {
  id: string;
  value: string;
  options: readonly SearchOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
}

const normalize = (value: string) => value.toLocaleLowerCase("ru-RU").replaceAll("ё", "е");

export function SearchableSelect({ id, value, options, onChange, disabled }: SearchableSelectProps) {
  const root = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const selected = options.find(option => option.value === value);
  const filtered = options.filter(option => normalize(`${option.label} ${option.searchText ?? ""}`).includes(normalize(query)));
  const visible = filtered.slice(0, 60);
  const choose = (option: SearchOption) => { onChange(option.value); setOpen(false); setQuery(""); };

  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [open]);

  return <div className="searchable-select" ref={root} onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }}>
    <input id={id} className="field-input" role="combobox" autoComplete="off"
      aria-autocomplete="list" aria-expanded={open && !disabled} aria-controls={`${id}-options`}
      aria-activedescendant={open && visible[active] ? `${id}-option-${active}` : undefined}
      disabled={disabled} value={open ? query : selected?.label ?? ""}
      placeholder="Введите название для поиска"
      onFocus={() => { setOpen(true); setQuery(""); setActive(0); }}
      onClick={() => { if (!open) { setOpen(true); setQuery(""); setActive(0); } }}
      onChange={event => { setQuery(event.target.value); setActive(0); setOpen(true); }}
      onKeyDown={event => {
        if (event.key === "Escape" && open) { event.preventDefault(); event.stopPropagation(); setOpen(false); }
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault(); setOpen(true);
          const next = Math.max(0, Math.min(visible.length - 1, active + (event.key === "ArrowDown" ? 1 : -1)));
          setActive(next); document.getElementById(`${id}-option-${next}`)?.scrollIntoView({ block: "nearest" });
        }
        if (event.key === "Enter" && open) { event.preventDefault(); if (visible[active]) choose(visible[active]); }
      }} />
    <ChevronDown className="searchable-select-chevron" size={15} aria-hidden="true" />
    {open && !disabled ? <div className="searchable-select-popup">
      <div role="listbox" id={`${id}-options`} aria-labelledby={id}>
        {visible.map((option, index) => <div key={option.value} role="option"
          id={`${id}-option-${index}`} aria-selected={value === option.value}
          className={active === index ? "search-option search-option-active" : "search-option"}
          onPointerDown={event => event.preventDefault()} onClick={() => choose(option)}>
          {option.label}
        </div>)}
      </div>
      {visible.length === 0 ? <p role="status">Совпадений нет. Измените запрос.</p> : null}
      {filtered.length > visible.length ? <p role="status">Показаны первые 60. Уточните название или адрес.</p> : null}
    </div> : null}
  </div>;
}
