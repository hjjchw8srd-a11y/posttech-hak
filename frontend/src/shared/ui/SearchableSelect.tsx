import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { ChevronDown } from "lucide-react";

export interface SearchOption {
  value: string;
  label: string;
  searchText?: string;
  disabled?: boolean;
}

interface SearchableSelectProps {
  id: string;
  value: string;
  options: readonly SearchOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  allowFreeText?: boolean;
  placeholder?: string;
  className?: string;
  style?: CSSProperties;
  required?: boolean;
  ariaLabel?: string;
  ariaDescribedBy?: string;
  selectedLabel?: string;
  remote?: {
    onSearch: (query: string) => void;
    loading: boolean;
    loadMore?: () => void;
    retry?: () => void;
  };
}

const normalize = (value: string) => value.toLocaleLowerCase("ru-RU").replaceAll("ё", "е");

export function SearchableSelect({ id, value, options, onChange, disabled, allowFreeText = false,
  placeholder = "Введите название для поиска", className = "", style, required, ariaLabel, ariaDescribedBy,
  selectedLabel, remote }: SearchableSelectProps) {
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(-1);
  const [visibleCount, setVisibleCount] = useState(60);
  const [above, setAbove] = useState(false);
  const selected = options.find(option => option.value === value);
  const serverSearch = Boolean(remote);
  const filtered = useMemo(() => {
    if (serverSearch) return options;
    const needle = normalize(query);
    return options.filter(option => normalize(`${option.label} ${option.searchText ?? ""}`).includes(needle));
  }, [options, query, serverSearch]);
  const visible = serverSearch ? filtered : filtered.slice(0, visibleCount);
  const expanded = open && !disabled;

  const show = () => {
    const bounds = root.current?.getBoundingClientRect();
    setAbove(Boolean(bounds && window.innerHeight - bounds.bottom < 280 && bounds.top > window.innerHeight - bounds.bottom));
    setOpen(true); setQuery(""); setActive(-1); setVisibleCount(60);
    remote?.onSearch("");
  };
  const choose = (option: SearchOption) => {
    if (option.disabled) return;
    input.current?.focus();
    onChange(option.value); setOpen(false); setQuery("");
  };

  useEffect(() => {
    if (!expanded) return;
    const close = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [expanded]);

  return <div className="searchable-select" ref={root} onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }}>
    <input ref={input} id={id} className={`field-input ${className}`} role="combobox" autoComplete="off"
      aria-autocomplete="list" aria-expanded={expanded} aria-controls={expanded ? `${id}-options` : undefined}
      aria-label={ariaLabel} aria-describedby={ariaDescribedBy} aria-required={required} style={style}
      aria-activedescendant={expanded && visible[active] ? `${id}-option-${active}` : undefined}
      disabled={disabled} value={allowFreeText ? value : expanded ? query : selected?.label ?? selectedLabel ?? ""}
      placeholder={placeholder}
      onFocus={() => { if (!expanded) show(); }} onClick={() => { if (!expanded) show(); }}
      onChange={event => {
        setQuery(event.target.value); setActive(allowFreeText ? -1 : 0); setVisibleCount(60); setOpen(true);
        remote?.onSearch(event.target.value);
        if (allowFreeText) onChange(event.target.value);
      }}
      onKeyDown={event => {
        if (event.key === "Escape" && expanded) { event.preventDefault(); event.stopPropagation(); setOpen(false); }
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault(); if (!expanded) show();
          const direction = event.key === "ArrowDown" ? 1 : -1;
          let next = active;
          do { next += direction; } while (visible[next]?.disabled);
          next = Math.max(0, Math.min(visible.length - 1, next));
          setActive(next); document.getElementById(`${id}-option-${next}`)?.scrollIntoView?.({ block: "nearest" });
        }
        if (event.key === "Enter" && expanded) {
          if (visible[active] && !visible[active].disabled) { event.preventDefault(); choose(visible[active]); }
          else if (allowFreeText) setOpen(false);
          else event.preventDefault();
        }
      }} />
    <button type="button" className="select-toggle" tabIndex={-1} disabled={disabled}
      aria-label="Показать варианты" aria-expanded={expanded} aria-controls={expanded ? `${id}-options` : undefined}
      onPointerDown={event => event.preventDefault()}
      onClick={() => { if (expanded) setOpen(false); else { input.current?.focus(); show(); } }}>
      <ChevronDown size={15} aria-hidden="true" />
    </button>
    {expanded ? <div className="searchable-select-popup" data-side={above ? "above" : "below"}>
      <div role="listbox" id={`${id}-options`} aria-label={ariaLabel ?? "Варианты"} aria-busy={remote?.loading}>
        {visible.map((option, index) => <div key={option.value} role="option"
          id={`${id}-option-${index}`} aria-selected={value === option.value} aria-disabled={option.disabled || undefined}
          className={active === index ? "search-option search-option-active" : "search-option"}
          onPointerDown={event => event.preventDefault()} onClick={event => { event.preventDefault(); choose(option); }}>
          {option.label}
        </div>)}
      </div>
      {remote?.loading && <p role="status">Загружаем варианты…</p>}
      {remote?.retry && <button type="button" className="select-show-more" onClick={() => {
        input.current?.focus();
        remote.retry?.();
      }}>Не удалось загрузить. Повторить</button>}
      {visible.length === 0 && !remote?.loading && !remote?.retry ? <p role="status">Совпадений нет. Измените запрос.</p> : null}
      {remote?.loadMore && <button type="button" className="select-show-more" disabled={remote.loading}
        onClick={() => {
          input.current?.focus();
          remote.loadMore?.();
        }}>Показать ещё</button>}
      {filtered.length > visible.length ? <button type="button" className="select-show-more"
        onClick={event => { event.preventDefault(); setVisibleCount(count => count + 60); }}>Показать ещё · осталось {filtered.length - visible.length}</button> : null}
    </div> : null}
  </div>;
}
