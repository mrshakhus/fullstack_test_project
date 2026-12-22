import { useState } from 'react';
import { collectNewsFromRss, deleteAllNewsArticles, loadNewsSnapshot } from '../../shared/api/news';
import './news-admin.css';

type NewsAdminTileProps = {
  canManage: boolean;
  onNewsChanged: () => void;
};

type ActionMessage = { kind: 'success'; text: string } | { kind: 'error'; text: string };

export function NewsAdminTile({ canManage, onNewsChanged }: NewsAdminTileProps) {
  const [isConfirming, setIsConfirming] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isLoadingSnapshot, setIsLoadingSnapshot] = useState(false);
  const [isCollecting, setIsCollecting] = useState(false);
  const [message, setMessage] = useState<ActionMessage | null>(null);
  const isBusy = isDeleting || isLoadingSnapshot || isCollecting;

  async function handleConfirmDelete() {
    setIsDeleting(true);
    setMessage(null);
    try {
      await deleteAllNewsArticles();
      setIsConfirming(false);
      setMessage({ kind: 'success', text: 'Все новости удалены. Лента ниже обновится.' });
      onNewsChanged();
    } catch {
      setIsConfirming(false);
      setMessage({ kind: 'error', text: 'Не удалось удалить новости. Попробуйте ещё раз.' });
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

  return (
    <section className="dashboard-tile dashboard-news-admin" aria-labelledby="news-admin-title">
      <h2 id="news-admin-title">
        Проверка новостей <span className="news-admin-badge">для проверяющего</span>
      </h2>
      <p className="dashboard-note">
        Служебная плитка: удаление затронет все статьи в базе, их отметки и адаптацию.
        Профили и привычки сохранятся. Дамп и сбор из RSS можно выполнить, только когда
        новостей в базе нет.
      </p>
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
        {!isConfirming && (
          <>
            <button
              type="button"
              className="dashboard-button news-admin-delete-button"
              disabled={!canManage || isBusy}
              onClick={() => {
                setMessage(null);
                setIsConfirming(true);
              }}
            >
              Удалить все новости
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={!canManage || isBusy}
              onClick={() => void handleLoadSnapshot()}
            >
              {isLoadingSnapshot ? 'Загружаем дамп…' : 'Загрузить из дампа'}
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={!canManage || isBusy}
              onClick={() => void handleCollectFromRss()}
            >
              {isCollecting ? 'Собираем из RSS…' : 'Собрать из RSS'}
            </button>
          </>
        )}
        {isConfirming && (
          <>
            <button
              type="button"
              className="dashboard-button news-admin-confirm-button"
              disabled={isBusy}
              onClick={() => void handleConfirmDelete()}
            >
              {isDeleting ? 'Удаляем все новости…' : 'Да, удалить все новости'}
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={isBusy}
              onClick={() => setIsConfirming(false)}
            >
              Отмена
            </button>
          </>
        )}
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
    </section>
  );
}
