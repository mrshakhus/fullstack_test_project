import { useState } from 'react';
import { assignPendingBatchTopics, collectNewsFromRss, deleteAllNewsArticles, getAssignTopicsStatus, loadNewsSnapshot } from '../../shared/api/news';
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
  const [isAssigning, setIsAssigning] = useState(false);
  const [message, setMessage] = useState<ActionMessage | null>(null);
  const isBusy = isDeleting || isLoadingSnapshot || isCollecting || isAssigning;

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
        setMessage({ kind: 'success', text: 'Новостей без разметки нет.' });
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
      <p className="dashboard-note">
        Служебная плитка: удаление затронет все статьи в базе, их отметки и адаптацию.
        Профили и привычки сохранятся. Дамп и сбор из RSS можно выполнить, только когда
        новостей в базе нет. Разметка выполняется по одной пачке до 20 статей за нажатие.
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
              {isLoadingSnapshot ? 'Загружаем дамп…' : 'Загрузить из дампа готовые (с темами уже, без Cloudflare AI)'}
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={!canManage || isBusy}
              onClick={() => void handleCollectFromRss()}
            >
              {isCollecting ? 'Собираем из RSS…' : 'Собрать из RSS (без тем)'}
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={!canManage || isBusy}
              onClick={() => void handleAssignTopics()}
            >
              {isAssigning ? 'Размечаем пачку…' : 'Определить темы пачки (до 20 новостей, через Cloudflare AI)'}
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
      {isAssigning && (
        <p role="status" className="dashboard-note">
          Размечаем до 20 заголовков через Workers AI… В среднем занимает около 25 секунд;
          при сбоях сервиса — до ~2 минут.
        </p>
      )}
    </section>
  );
}
