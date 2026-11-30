import { useEffect, useRef, type ReactNode } from "react";

interface DeleteBranchDialogProps {
  postalCode: string;
  pending: boolean;
  error: string | null;
  errorAction?: ReactNode;
  stale: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  onReload: () => void;
}

export function DeleteBranchDialog({ postalCode, pending, error, errorAction, stale, onCancel, onConfirm, onReload }: DeleteBranchDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      if (dialog.showModal) dialog.showModal();
      else dialog.setAttribute("open", "");
    }
    cancelRef.current?.focus();
    return () => {
      if (dialog?.open && dialog.close) dialog.close();
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, []);

  return <dialog ref={dialogRef} className="branch-delete-dialog" aria-labelledby="delete-branch-title"
    aria-describedby="delete-branch-description" aria-busy={pending}
    onCancel={event => { event.preventDefault(); if (!pending) onCancel(); }}>
    <h2 id="delete-branch-title" className="card-title">Удалить ОПС {postalCode}?</h2>
    <p id="delete-branch-description">Отделение исчезнет из рабочих списков. История показаний, оборудования и работ сохранится в архиве.</p>
    <p className="meta-note">Удаление доступно только автору создания. Действующие приборы учёта и незавершённые работы нужно сначала закрыть.</p>
    {error ? <div role="alert" className="alert-box alert-danger"><p>{error}</p>{errorAction}</div> : null}
    {stale ? <button type="button" className="secondary-button" onClick={onReload}>Обновить паспорт</button> : null}
    <div className="button-row branch-delete-actions">
      <button ref={cancelRef} type="button" className="secondary-button" disabled={pending} onClick={onCancel}>Отмена</button>
      <button type="button" className="danger-button" disabled={pending || stale} onClick={onConfirm}>
        {pending ? "Удаление…" : "Подтвердить удаление ОПС"}
      </button>
    </div>
  </dialog>;
}
