import { useRef, useState, type ReactNode } from 'react';
import { assignPendingBatchTopics, collectNewsFromRss, deleteAllNewsArticles, getAssignTopicsStatus, loadNewsSnapshot } from '../../shared/api/news';
import { ConfirmDeleteDialog } from '../../shared/ui/ConfirmDeleteDialog';
import './news-admin.css';

type NewsAdminTileProps = {
  canManage: boolean;
  onNewsChanged: () => void;
};

type ActionMessage = { kind: 'success'; text: string } | { kind: 'error'; text: string };

function ActionHint({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p className="news-admin-hint" id={id}>
      <svg
        aria-hidden="true"
        focusable="false"
        viewBox="0 0 24 24"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
      >
        <circle cx="12" cy="12" r="9" />
        <path d="M12 11v5" />
        <path d="M12 8h.01" strokeWidth="3.5" strokeLinecap="round" />
      </svg>
      <span>{children}</span>
    </p>
  );
}

export function NewsAdminTile({ canManage, onNewsChanged }: NewsAdminTileProps) {
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteFailed, setDeleteFailed] = useState(false);
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
  const [isLoadingSnapshot, setIsLoadingSnapshot] = useState(false);
  const [isCollecting, setIsCollecting] = useState(false);
  const [isAssigning, setIsAssigning] = useState(false);
  const [message, setMessage] = useState<ActionMessage | null>(null);
  const isBusy = isDeleting || isLoadingSnapshot || isCollecting || isAssigning;

  function openDeleteDialog() {
    setDeleteFailed(false);
    deleteDialogRef.current?.showModal();
  }

  function closeDeleteDialog() {
    if (isDeleting) return;
    deleteDialogRef.current?.close();
  }

  async function handleConfirmDelete() {
    setIsDeleting(true);
    setDeleteFailed(false);
    setMessage(null);
    try {
      await deleteAllNewsArticles();
      deleteDialogRef.current?.close();
      setMessage({ kind: 'success', text: 'Все новости удалены. Лента ниже обновится.' });
      onNewsChanged();
    } catch {
      setDeleteFailed(true);
    } finally {
      setIsDeleting(false);
    }
  }

  async function handleLoadSnapshot() {
    setIsLoadingSnapshot(true);
    setMessage(null);
    try {
      const result = await loadNewsSnapshot();
      setMessage({
        kind: 'success',
        text: `Дамп загружен: статей ${result.articles_inserted}, связей с лентами `
          + `${result.feed_links_inserted}, статусов лент ${result.feed_statuses_inserted}. `
          + 'Лента ниже обновится.',
      });
      onNewsChanged();
    } catch (error) {
      const knownMessage = error instanceof Error
        && (error.message.startsWith('Новости уже есть') || error.message.startsWith('Файл дампа'));
      setMessage({
        kind: 'error',
        text: knownMessage ? error.message : 'Не удалось загрузить дамп. Попробуйте ещё раз.',
      });
    } finally {
      setIsLoadingSnapshot(false);
    }
  }

  async function handleCollectFromRss() {
    setIsCollecting(true);
    setMessage(null);
    try {
      const result = await collectNewsFromRss();
      const unavailable = result.unavailable_feeds.length > 0
        ? ` Недоступные ленты: ${result.unavailable_feeds.join(', ')}.`
        : '';
      setMessage({
        kind: 'success',
        text: `Собрано из RSS: добавлено статей ${result.articles_added}, прочитано лент `
          + `${result.feeds_read}.${unavailable} Лента ниже обновится.`,
      });
      onNewsChanged();
    } catch (error) {
      const knownMessage = error instanceof Error
        && (error.message.startsWith('Новости уже есть') || error.message.startsWith('RSS-ленты'));
      setMessage({
        kind: 'error',
        text: knownMessage ? error.message : 'Не удалось собрать новости из RSS. Попробуйте ещё раз.',
      });
    } finally {
      setIsCollecting(false);
    }
  }

  async function handleAssignTopics() {
    setIsAssigning(true);
    setMessage(null);
    try {
      let status = await assignPendingBatchTopics();
      while (status.state === 'running') {
        await new Promise((resolve) => { setTimeout(resolve, 7_000); });
        status = await getAssignTopicsStatus();
      }
      if (status.state === 'failed') {
        const text = status.error?.startsWith('Сервис разметки')
          ? status.error
          : 'Не удалось разметить пачку. Попробуйте ещё раз.';
        setMessage({ kind: 'error', text });
      } else if (status.batches_processed === 0) {
        setMessage({ kind: 'success', text: 'Все новости уже с метками.' });
      } else {
        const remaining = status.pending_remaining === null
          ? ''
          : `, осталось без разметки ${status.pending_remaining}`;
        setMessage({
          kind: 'success',
          text: `Пачка размечена: обновлено статей ${status.articles_updated}${remaining}. `
            + 'Лента ниже обновится.',
        });
        onNewsChanged();
      }
    } catch (error) {
      const knownMessage = error instanceof Error
        && error.message.startsWith('Сервис разметки');
      setMessage({
        kind: 'error',
        text: knownMessage ? error.message : 'Не удалось разметить пачку. Попробуйте ещё раз.',
      });
    } finally {
      setIsAssigning(false);
    }
  }

  return (
    <section className="dashboard-tile dashboard-news-admin" aria-labelledby="news-admin-title">
      <h2 id="news-admin-title">
        Проверка новостей <span className="news-admin-badge">для проверяющего</span>
      </h2>
      {!canManage && (
        <p className="dashboard-note">Сначала откроется гостевая сессия — тогда плитка станет активной.</p>
      )}
      {message?.kind === 'success' && (
        <p role="status" className="dashboard-success">{message.text}</p>
      )}
      {message?.kind === 'error' && (
        <p role="alert" className="dashboard-error">{message.text}</p>
      )}
      <div className="news-admin-actions">
            <div className="news-admin-action">
              <button
                type="button"
                className="dashboard-button news-admin-delete-button"
                aria-describedby="news-admin-delete-hint"
                disabled={!canManage || isBusy}
                onClick={() => {
                  setMessage(null);
                  openDeleteDialog();
                }}
              >
                Удалить все новости
              </button>
              <ActionHint id="news-admin-delete-hint">
                В том числе адаптацию. Интересы из профиля сохраняются
              </ActionHint>
            </div>
            <div className="news-admin-action">
              <button
                type="button"
                className="dashboard-button"
                aria-describedby="news-admin-dump-hint"
                disabled={!canManage || isBusy}
                onClick={() => void handleLoadSnapshot()}
              >
                {isLoadingSnapshot ? 'Загружаем дамп…' : 'Загрузить из дампа готовые'}
              </button>
              <ActionHint id="news-admin-dump-hint">С темами уже, без Cloudflare AI</ActionHint>
            </div>
            <div className="news-admin-action">
              <button
                type="button"
                className="dashboard-button"
                aria-describedby="news-admin-collect-hint"
                disabled={!canManage || isBusy}
                onClick={() => void handleCollectFromRss()}
              >
                {isCollecting ? 'Собираем из RSS…' : 'Собрать из RSS'}
              </button>
              <ActionHint id="news-admin-collect-hint">Без тем</ActionHint>
            </div>
            <div className="news-admin-action">
              <button
                type="button"
                className="dashboard-button"
                aria-describedby="news-admin-assign-hint"
                disabled={!canManage || isBusy}
                onClick={() => void handleAssignTopics()}
              >
                {isAssigning ? 'Размечаем пачку…' : 'Определить темы пачки'}
              </button>
              <ActionHint id="news-admin-assign-hint">До 20 новостей, через Cloudflare AI</ActionHint>
            </div>
      </div>
      {isLoadingSnapshot && (
        <p role="status" className="dashboard-note">
          Загружаем дамп… Обычно это занимает несколько секунд.
        </p>
      )}
      {isCollecting && (
        <p role="status" className="dashboard-note">
          Собираем новости из RSS… Обычно несколько секунд; при недоступных источниках — до ~40 секунд.
        </p>
      )}
      {isAssigning && (
        <p role="status" className="dashboard-note">
          Размечаем до 20 заголовков через Workers AI… В среднем занимает около 25 секунд;
          при сбоях сервиса — до ~2 минут.
        </p>
      )}
      <ConfirmDeleteDialog
        title="Удалить все новости?"
        description="Все новости и адаптация будут удалены. Интересы из профиля сохраняются."
        confirmLabel="Да, удалить"
        confirmAriaLabel="Да, удалить все новости"
        deletingLabel="Удаляем все новости…"
        deleting={isDeleting}
        failed={deleteFailed}
        dialogRef={deleteDialogRef}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={closeDeleteDialog}
      />
    </section>
  );
}
