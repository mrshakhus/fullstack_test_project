import { useState } from 'react';
import { deleteAllNewsArticles } from '../../shared/api/news';
import './news-admin.css';

type NewsAdminTileProps = {
  canManage: boolean;
  onNewsChanged: () => void;
};

type ActionMessage = { kind: 'success'; text: string } | { kind: 'error'; text: string };

export function NewsAdminTile({ canManage, onNewsChanged }: NewsAdminTileProps) {
  const [isConfirming, setIsConfirming] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [message, setMessage] = useState<ActionMessage | null>(null);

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

  return (
    <section className="dashboard-tile dashboard-news-admin" aria-labelledby="news-admin-title">
      <h2 id="news-admin-title">
        Проверка новостей <span className="news-admin-badge">для проверяющего</span>
      </h2>
      <p className="dashboard-note">
        Служебная плитка: удаление затронет все статьи в базе, их отметки и адаптацию.
        Профили и привычки сохранятся.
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
          <button
            type="button"
            className="dashboard-button news-admin-delete-button"
            disabled={!canManage || isDeleting}
            onClick={() => {
              setMessage(null);
              setIsConfirming(true);
            }}
          >
            Удалить все новости
          </button>
        )}
        {isConfirming && (
          <>
            <button
              type="button"
              className="dashboard-button news-admin-confirm-button"
              disabled={isDeleting}
              onClick={() => void handleConfirmDelete()}
            >
              {isDeleting ? 'Удаляем все новости…' : 'Да, удалить все новости'}
            </button>
            <button
              type="button"
              className="dashboard-button"
              disabled={isDeleting}
              onClick={() => setIsConfirming(false)}
            >
              Отмена
            </button>
          </>
        )}
      </div>
    </section>
  );
}
