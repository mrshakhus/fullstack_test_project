import { useId } from 'react';
import type { RefObject } from 'react';
import './confirm-delete-dialog.css';
import { TrashIcon } from './TrashIcon';

export function ConfirmDeleteDialog({ title, description, confirmLabel, confirmAriaLabel, deletingLabel, deleting, failed, dialogRef, onConfirm, onCancel }: {
  title: string;
  description: string;
  confirmLabel: string;
  confirmAriaLabel: string;
  deletingLabel: string;
  deleting: boolean;
  failed: boolean;
  dialogRef: RefObject<HTMLDialogElement | null>;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const uid = useId().replaceAll(':', '');
  const titleId = `${uid}-title`;
  const textId = `${uid}-text`;
  return (
    <dialog ref={dialogRef} className="confirm-delete-dialog"
      aria-labelledby={titleId} aria-describedby={textId}
      onClick={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}>
      <div className="confirm-delete-dialog-icon" aria-hidden="true">
        <TrashIcon size={24} />
      </div>
      <h3 id={titleId}>{title}</h3>
      <p id={textId}>{description}</p>
      {failed && <p className="dashboard-error" role="alert">Не удалось удалить. Попробуйте ещё раз.</p>}
      <p className="confirm-delete-visually-hidden" role="status">{deleting ? deletingLabel : ''}</p>
      <div className="confirm-delete-dialog-actions">
        <button type="button" className="dashboard-button" autoFocus aria-disabled={deleting} onClick={onCancel}>
          Отмена
        </button>
        <button type="button" className="dashboard-button confirm-delete-dialog-confirm-button"
          aria-label={confirmAriaLabel} aria-disabled={deleting} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
