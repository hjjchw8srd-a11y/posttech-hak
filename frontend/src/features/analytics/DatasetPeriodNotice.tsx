interface DatasetPeriodNoticeProps {
  month: string;
  months: readonly string[] | undefined;
  onSelect: (month: string) => void;
}

export function DatasetPeriodNotice({ month, months, onSelect }: DatasetPeriodNoticeProps) {
  const first = months?.[0];
  const last = months?.at(-1);
  if (!first || !last || (month >= first && month <= last)) return null;

  const nearest = month < first ? first : last;
  return (
    <div className="alert-box alert-warning" role="status">
      <span>Поставка содержит данные с {first} по {last}. За выбранный месяц используются показания, внесённые в систему.</span>
      <div className="state-actions">
        <button type="button" className="secondary-button" onClick={() => onSelect(nearest)}>
          Открыть {nearest}
        </button>
      </div>
    </div>
  );
}
