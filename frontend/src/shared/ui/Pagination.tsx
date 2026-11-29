import { useId, useState } from "react";

interface PaginationProps {
  page: number;
  totalPages: number;
  total?: number;
  onPageChange: (page: number) => void;
}

export function Pagination({ page, totalPages, total, onPageChange }: PaginationProps) {
  return <PaginationControls key={`${page}:${totalPages}`} page={page} totalPages={totalPages} total={total} onPageChange={onPageChange} />;
}

function PaginationControls({ page, totalPages, total, onPageChange }: PaginationProps) {
  const id = useId();
  const [draft, setDraft] = useState<{ page: number; value: string }>({ page, value: String(page) });
  const value = draft.page === page ? draft.value : String(page);
  const target = Number(value);
  const valid = /^\d+$/.test(value) && Number.isSafeInteger(target) && target >= 1 && target <= totalPages;
  const go = () => { if (valid) onPageChange(target); };

  return <div className="pagination-bar">
    <span className="meta-note">Страница {page} из {totalPages}{total === undefined ? "" : ` (всего: ${total})`}</span>
    <div className="button-row pagination-controls">
      <button type="button" className="secondary-button" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>Назад</button>
      <div className="page-jump">
        <label htmlFor={id}>Страница</label>
        <input id={id} className="field-input" type="number" inputMode="numeric" min={1} max={totalPages} step={1}
          value={value} aria-invalid={!valid} onChange={event => setDraft({ page, value: event.target.value })}
          onKeyDown={event => { if (event.key === "Enter") { event.preventDefault(); go(); } }} />
        <button type="button" className="secondary-button" disabled={!valid || target === page} onClick={go}>Перейти</button>
      </div>
      <button type="button" className="secondary-button" disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>Вперёд</button>
    </div>
  </div>;
}
