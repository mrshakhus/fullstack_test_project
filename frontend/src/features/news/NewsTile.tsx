import { useEffect, useRef, useState } from 'react';
import type { NewsFeed, NewsTopic, RssCategory } from '../../shared/api/generated/types.gen';
import { getNews, type NewsResult } from '../../shared/api/news';
import { newsTopicLabels } from '../../shared/lib/news-topics';
import { rankNews } from './rankNews';
import './news.css';

const rssCategoryLabels: Record<RssCategory, string> = {
  science: 'Наука',
  health: 'Здоровье',
  technology: 'Технологии',
  environment: 'Природа и экология',
  society: 'Общество и образование',
};
const dateFormatter = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'long' });
const maxVisibleItems = 20;

type NewsState = { status: 'loading' } | NewsResult;

function UnavailableFeeds({ feeds }: { feeds: NewsFeed[] }) {
  if (feeds.length === 0) return null;
  if (feeds.length === 1) {
    const feed = feeds[0];
    return (
      <div className="news-warning">
        <p>
          Лента {feed.source} — {rssCategoryLabels[feed.rss_category]} недоступна: новости из неё могут быть устаревшими.
        </p>
      </div>
    );
  }
  return (
    <div className="news-warning">
      <p>Недоступные ленты — новости по ним могут быть устаревшими:</p>
      <ul>
        {feeds.map((feed) => <li key={feed.id}>{feed.source} — {rssCategoryLabels[feed.rss_category]}</li>)}
      </ul>
    </div>
  );
}

export function NewsTile({ savedInterests }: { savedInterests: readonly NewsTopic[] }) {
  const [state, setState] = useState<NewsState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    // StrictMode сразу очищает пробный эффект: не запускаем лишний запрос новостей.
    queueMicrotask(() => {
      if (signal.aborted) return;
      void getNews(signal).then(
        (result) => { if (!signal.aborted) setState(result); },
        () => { if (!signal.aborted) setState({ status: 'error' }); },
      );
    });
    return () => controller.abort();
  }, [attempt]);

  const visibleItems = state.status === 'ready'
    ? rankNews(state.news.items, savedInterests).slice(0, maxVisibleItems)
    : [];
  const feeds = state.status === 'ready' ? state.news.feeds : [];
  const unavailable = feeds.filter((feed) => feed.status === 'unavailable');
  const hasAvailableFeed = feeds.some((feed) => feed.status === 'ok');

  return (
    <section className="dashboard-tile dashboard-news" aria-labelledby="news-title">
      <h2 id="news-title" tabIndex={-1} ref={heading}>Новости</h2>
      <div role="status">
        {state.status === 'loading' && <p className="dashboard-note">Загружаем новости…</p>}
        {state.status === 'ready' && visibleItems.length === 0 && (
          <p className="dashboard-empty">
            {hasAvailableFeed && unavailable.length ? 'В доступных лентах пока нет новостей.' : 'Пока нет новостей.'}
          </p>
        )}
        {state.status === 'ready' && unavailable.length > 0 && <UnavailableFeeds feeds={unavailable} />}
      </div>
      {state.status === 'error' && (
        <>
          <p role="alert" className="dashboard-error">Не удалось загрузить новости.</p>
          <button type="button" className="dashboard-button news-retry" onClick={() => {
            heading.current?.focus();
            setState({ status: 'loading' });
            setAttempt((previous) => previous + 1);
          }}>
            Повторить
          </button>
        </>
      )}
      {visibleItems.length > 0 && (
        <ol className="news-list" role="list" aria-label="Статьи">
          {visibleItems.map(({ item, matchedTopics }) => (
            <li className="news-card" key={item.url}>
              {item.rss_categories.length > 0 && (
                <p className="news-topics">
                  {[...new Set(item.rss_categories)].map((topic) => <span key={topic}>{rssCategoryLabels[topic]}</span>)}
                </p>
              )}
              <h3 className="news-title">
                <a className="news-headline" href={item.url} lang="en">{item.title}</a>
              </h3>
              {matchedTopics.length > 0 && (
                <p className="news-reason">По вашим интересам: {matchedTopics.map((topic) => newsTopicLabels[topic]).join(', ')}</p>
              )}
              <p className="news-meta">
                <span>{item.source}</span>
                {' · '}
                <time dateTime={item.published_at}>{dateFormatter.format(new Date(item.published_at))}</time>
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
