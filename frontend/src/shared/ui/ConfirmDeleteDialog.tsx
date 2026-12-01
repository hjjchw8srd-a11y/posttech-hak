import { useEffect, useId, useRef, type ReactNode } from "react";

interface ConfirmDeleteDialogProps {
  title: string;
  description: string;
  confirmLabel: string;
  pending: boolean;
  disableConfirm?: boolean;
  children?: ReactNode;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmDeleteDialog({
  title, description, confirmLabel, pending, disableConfirm, children, onCancel, onConfirm,
}: ConfirmDeleteDialogProps) {
  const titleId = useId();
  const descriptionId = useId();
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

  return (
    <dialog
      ref={dialogRef}
      className="confirm-delete-dialog"
      aria-labelledby={titleId}
      aria-describedby={descriptionId}
      aria-busy={pending}
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) onCancel();
      }}
    >
      <h2 id={titleId} className="card-title">{title}</h2>
      <p id={descriptionId}>{description}</p>
      {children}
      <div className="button-row confirm-delete-actions">
        <button ref={cancelRef} type="button" className="secondary-button" disabled={pending} onClick={onCancel}>
          Отмена
        </button>
        <button type="button" className="danger-button" disabled={pending || disableConfirm} onClick={onConfirm}>
          {pending ? "Удаление…" : confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
