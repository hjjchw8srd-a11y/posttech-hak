import type { ReactNode } from "react";

import { ConfirmDeleteDialog } from "../../shared/ui/ConfirmDeleteDialog";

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
  return <ConfirmDeleteDialog
    title={`Удалить ОПС ${postalCode}?`}
    description="Отделение исчезнет из рабочих списков. История показаний, оборудования и работ сохранится в архиве."
    confirmLabel="Подтвердить удаление ОПС"
    pending={pending}
    disableConfirm={stale}
    onCancel={onCancel}
    onConfirm={onConfirm}
  >
    <p className="meta-note">Удаление доступно только автору создания. Действующие приборы учёта и незавершённые работы нужно сначала закрыть.</p>
    {error ? <div role="alert" className="alert-box alert-danger"><p>{error}</p>{errorAction}</div> : null}
    {stale ? <button type="button" className="secondary-button" onClick={onReload}>Обновить паспорт</button> : null}
  </ConfirmDeleteDialog>;
}
