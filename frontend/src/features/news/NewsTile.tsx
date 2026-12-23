import { useEffect, useRef, useState } from 'react';
import type {
  NewsFeed,
  NewsItem,
  NewsRatingValue,
  NewsReasonKind,
  NewsTopic,
  RssCategory,
} from '../../shared/api/generated/types.gen';
import {
  getNews,
  rateNews,
  removeNewsRating,
  resetNewsAdaptation,
  type NewsResult,
} from '../../shared/api/news';
import { shortMonthName } from '../../shared/lib/calendar-date';
import { newsTopicLabels } from '../../shared/lib/news-topics';
import './news.css';

const rssCategoryLabels: Record<RssCategory, string> = {
  science: 'Наука',
  health: 'Здоровье',
  technology: 'Технологии',
  environment: 'Природа и экология',
  society: 'Общество и образование',
};
const reasonLabels: Record<NewsReasonKind, string> = {
  profile_interest: 'По вашим интересам',
  positive_rating: 'По отметкам «Интересно»',
  negative_rating: 'По отметкам «Не интересно»',
};
const publishedDateFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'numeric',
  year: 'numeric',
});

function formatPublishedDate(value: string): string {
  const parts = publishedDateFormatter.formatToParts(new Date(value));
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value ?? '';
  return `${Number(part('day'))} ${shortMonthName(Number(part('month')))} ${part('year')}`;
}
const maxVisibleItems = 20;

type NewsState = { status: 'loading' } | NewsResult;
type NewsTileProps = { savedProfileInterests?: readonly NewsTopic[]; reloadKey: number };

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

function DirectionArrowIcon({ isUp, size }: { isUp: boolean; size: number }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {isUp ? (
        <>
          <path d="M12 19V5" />
          <path d="m5 12 7-7 7 7" />
        </>
      ) : (
        <>
          <path d="M12 5v14" />
          <path d="m19 12-7 7-7-7" />
        </>
      )}
    </svg>
  );
}

export function NewsTile({ savedProfileInterests, reloadKey }: NewsTileProps) {
  const [state, setState] = useState<NewsState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [pendingArticleId, setPendingArticleId] = useState<string | null>(null);
  const [isResetPending, setIsResetPending] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [openMenuArticleId, setOpenMenuArticleId] = useState<string | null>(null);
  const [openInfoArticleId, setOpenInfoArticleId] = useState<string | null>(null);
  const [pinnedInfoArticleId, setPinnedInfoArticleId] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement | null>(null);
  const infoTriggerRef = useRef<HTMLButtonElement | null>(null);
  const suppressInfoFocusRef = useRef(false);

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
  }, [attempt, reloadKey]);

  useEffect(() => {
    if (openMenuArticleId === null) return;
    const closeOnOutsidePointerDown = (event: PointerEvent) => {
      if (!(event.target instanceof Element) || !event.target.closest('[data-open-news-menu]')) {
        setOpenMenuArticleId(null);
      }
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpenMenuArticleId(null);
        menuTriggerRef.current?.focus();
      }
    };
    document.addEventListener('pointerdown', closeOnOutsidePointerDown);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('pointerdown', closeOnOutsidePointerDown);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [openMenuArticleId]);

  useEffect(() => {
    if (openInfoArticleId === null && pinnedInfoArticleId === null) return;
    const closeOnOutsidePointerDown = (event: PointerEvent) => {
      if (!(event.target instanceof Element) || !event.target.closest('[data-open-info-menu]')) {
        setOpenInfoArticleId(null);
        setPinnedInfoArticleId(null);
      }
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpenInfoArticleId(null);
        setPinnedInfoArticleId(null);
        suppressInfoFocusRef.current = true;
        infoTriggerRef.current?.focus();
      }
    };
    document.addEventListener('pointerdown', closeOnOutsidePointerDown);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('pointerdown', closeOnOutsidePointerDown);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [openInfoArticleId, pinnedInfoArticleId]);

  const news = state.status === 'ready' ? state.news : null;
  const visibleItems = news ? news.items.slice(0, maxVisibleItems) : [];
  const feeds = news?.feeds ?? [];
  const unavailable = feeds.filter((feed) => feed.status === 'unavailable');
  const hasAvailableFeed = feeds.some((feed) => feed.status === 'ok');
  const adaptation = news?.adaptation;
  const hasSavedProfile = savedProfileInterests !== undefined;
  const profileInterestSet = new Set(savedProfileInterests ?? []);
  const hasProfileInterests = profileInterestSet.size > 0;
  const hasAdaptation = adaptation !== undefined
    && (hasProfileInterests || adaptation.weights.length > 0 || adaptation.ratings_count > 0);
  const ratedAdaptationTopics = new Set(
    (adaptation?.weights ?? []).map((weight) => weight.topic),
  );
  const unratedProfileInterestWeights = [...profileInterestSet]
    .filter((topic) => !ratedAdaptationTopics.has(topic))
    .map((topic) => ({ topic, weight: 0, positive_count: 0, negative_count: 0 }));
  const sortedAdaptationWeights = adaptation
    ? [...adaptation.weights, ...unratedProfileInterestWeights].sort((left, right) => {
      const leftIsProfileInterest = profileInterestSet.has(left.topic);
      const rightIsProfileInterest = profileInterestSet.has(right.topic);
      if (leftIsProfileInterest !== rightIsProfileInterest) {
        return leftIsProfileInterest ? -1 : 1;
      }
      if (left.weight !== right.weight) {
        return right.weight - left.weight;
      }
      return newsTopicLabels[left.topic].localeCompare(newsTopicLabels[right.topic], 'ru');
    })
    : [];
  const isUpdating = pendingArticleId !== null || isResetPending;

  function previewInfo(articleId: string) {
    setOpenInfoArticleId(articleId);
    setOpenMenuArticleId(null);
  }

  function previewInfoOnFocus(articleId: string) {
    if (suppressInfoFocusRef.current) {
      suppressInfoFocusRef.current = false;
      return;
    }
    previewInfo(articleId);
  }

  function togglePinnedInfo(articleId: string) {
    if (pinnedInfoArticleId === articleId) {
      setPinnedInfoArticleId(null);
      setOpenInfoArticleId(null);
    } else {
      setPinnedInfoArticleId(articleId);
      setOpenMenuArticleId(null);
    }
  }

  async function reloadAfterAction() {
    const result = await getNews();
    if (result.status !== 'ready') throw new Error('Invalid news API response');
    setState(result);
  }

  async function handleRating(item: NewsItem, value: NewsRatingValue) {
    if (isUpdating || !hasSavedProfile) return;
    setOpenMenuArticleId(null);
    setOpenInfoArticleId(null);
    setPinnedInfoArticleId(null);
    setPendingArticleId(item.id);
    setActionError(null);
    try {
      try {
        if (item.rating === value) await removeNewsRating(item.id);
        else await rateNews(item.id, value);
      } catch {
        setActionError(item.rating === value
          ? 'Не удалось снять отметку новости. Попробуйте ещё раз.'
          : 'Не удалось сохранить отметку новости. Попробуйте ещё раз.');
        return;
      }
      try {
        await reloadAfterAction();
      } catch {
        setActionError('Отметка сохранена, но не удалось обновить новости.');
      }
    } finally {
      setPendingArticleId(null);
    }
  }

  async function handleReset() {
    if (isUpdating || !hasSavedProfile) return;
    setOpenMenuArticleId(null);
    setOpenInfoArticleId(null);
    setPinnedInfoArticleId(null);
    setIsResetPending(true);
    setActionError(null);
    try {
      try {
        await resetNewsAdaptation();
      } catch {
        setActionError('Не удалось сбросить адаптацию новостей. Попробуйте ещё раз.');
        return;
      }
      try {
        await reloadAfterAction();
      } catch {
        setActionError('Адаптация сброшена, но не удалось обновить новости.');
      }
    } finally {
      setIsResetPending(false);
    }
  }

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
            setActionError(null);
            setAttempt((previous) => previous + 1);
          }}>
            Повторить
          </button>
        </>
      )}
      {news && adaptation && hasAdaptation && (
        <div className="news-adaptation">
          <div className="news-adaptation-head">
            <h3>
              Адаптация подборки
              {adaptation.ratings_count > 0 && (
                <span className="news-adaptation-count"> · Отметок: {adaptation.ratings_count}</span>
              )}
            </h3>
            {hasSavedProfile && adaptation.ratings_count > 0 && (
              <button
                type="button"
                className="dashboard-button news-reset"
                disabled={isUpdating}
                onClick={() => void handleReset()}
              >
                {isResetPending ? 'Сбрасываем…' : 'Сбросить адаптацию'}
              </button>
            )}
          </div>
          {sortedAdaptationWeights.length > 0 && (
            <ul aria-label="Веса тем новостей">
              {sortedAdaptationWeights.map((weight) => {
                const isProfileInterest = profileInterestSet.has(weight.topic);
                const topicContribution = weight.weight + (isProfileInterest ? 2 : 0);
                const filledDotCount = isProfileInterest
                  ? topicContribution
                  : Math.abs(weight.weight);
                const filledDotClass = !isProfileInterest && weight.weight < 0
                  ? ' is-negative'
                  : ' is-positive';
                const dotCount = topicContribution < 0 ? 2 : 4;
                return (
                  <li key={weight.topic}>
                    <span className="news-adaptation-topic">
                      <span
                        className={`news-adaptation-topic-label${isProfileInterest ? ' is-profile-interest' : ''}`}
                      >
                        {newsTopicLabels[weight.topic]}
                      </span>
                    </span>
                    <span
                      className="news-adaptation-scale"
                      role="img"
                      aria-label={`Вклад темы в подборку: ${topicContribution > 0 ? `+${topicContribution}` : topicContribution}${isProfileInterest ? ' · тема из интересов профиля' : ''}`}
                    >
                      {Array.from({ length: dotCount }, (_, index) => (
                        <span
                          key={index}
                          aria-hidden="true"
                          className={`
                            news-adaptation-dot${index < filledDotCount ? filledDotClass : ''}`}
                        />
                      ))}
                    </span>
                    {topicContribution !== 0 && (
                      <span
                        className={`news-adaptation-direction${topicContribution > 0 ? ' is-up' : ' is-down'}`}
                        role="img"
                        aria-label={topicContribution > 0 ? 'Выше в подборке' : 'Ниже в подборке'}
                      >
                        <DirectionArrowIcon isUp={topicContribution > 0} size={16} />
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
      {actionError && <p className="dashboard-error" role="alert">{actionError}</p>}
      {hasProfileInterests && visibleItems.length > 0 && (
        <p className="news-topics-legend">
          <span className="news-topics-legend-sample" aria-hidden="true" />
          <span>Тема с рамкой — из ваших интересов</span>
        </p>
      )}
      {visibleItems.length > 0 && (
        <ol className="news-list" role="list" aria-label="Статьи">
          {visibleItems.map((item) => {
            const hasTopics = (item.topics?.length ?? 0) > 0;
            const canRate = hasSavedProfile && hasTopics;
            const showWarning = !canRate && item.reasons.length === 0;
            const isMenuOpen = openMenuArticleId === item.id;
            const isInfoOpen = openInfoArticleId === item.id || pinnedInfoArticleId === item.id;
            const sortedItemTopics = [...new Set(item.topics ?? [])].sort((left, right) => {
              const leftIsProfileInterest = profileInterestSet.has(left);
              const rightIsProfileInterest = profileInterestSet.has(right);
              if (leftIsProfileInterest !== rightIsProfileInterest) {
                return leftIsProfileInterest ? -1 : 1;
              }
              return newsTopicLabels[left].localeCompare(newsTopicLabels[right], 'ru');
            });
            const articleScore = item.reasons.reduce((sum, reason) => sum + reason.score, 0);
            return (
              <li className="news-card" key={item.id}>
                {item.topics && item.topics.length > 0 && (
                  <p className="news-topics">
                    {sortedItemTopics.map((topic) => (
                      <span
                        key={topic}
                        className={profileInterestSet.has(topic) ? 'is-profile-interest' : undefined}
                      >
                        {newsTopicLabels[topic]}
                      </span>
                    ))}
                  </p>
                )}
                <h3 className="news-title">
                  <a className="news-headline" href={item.url} lang="en">{item.title}</a>
                </h3>
                {(canRate || item.reasons.length > 0 || showWarning) && (
                  <div
                    className="news-card-menu"
                    data-open-news-menu={isMenuOpen ? '' : undefined}
                    data-open-info-menu={isInfoOpen ? '' : undefined}
                    onMouseLeave={() => setOpenInfoArticleId(null)}
                    onBlur={(event) => {
                      const next = event.relatedTarget;
                      if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
                        setOpenInfoArticleId(null);
                      }
                    }}
                  >
                    <div className="news-card-menu-buttons">
                    {item.reasons.length > 0 && (
                      <>
                        <button
                          ref={(element) => { if (isInfoOpen) infoTriggerRef.current = element; }}
                          type="button"
                          className="news-card-menu-button news-card-info-button"
                          aria-expanded={isInfoOpen}
                          aria-label={`Подробнее о подборе: ${item.title}`}
                          onMouseEnter={() => previewInfo(item.id)}
                          onFocus={() => previewInfoOnFocus(item.id)}
                          onClick={() => togglePinnedInfo(item.id)}
                        >
                          <svg aria-hidden="true" className="news-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                            <circle cx="12" cy="12" r="9" />
                            <path d="M12 11v5" />
                            <path d="M12 8h.01" strokeWidth="3" />
                          </svg>
                        </button>
                      </>
                    )}
                    {showWarning && (
                      <button
                        ref={(element) => { if (isInfoOpen) infoTriggerRef.current = element; }}
                        type="button"
                        className="news-card-menu-button news-card-warning-button"
                        aria-expanded={isInfoOpen}
                        aria-label={`Почему недоступны действия: ${item.title}`}
                        onMouseEnter={() => previewInfo(item.id)}
                        onFocus={() => previewInfoOnFocus(item.id)}
                        onClick={() => togglePinnedInfo(item.id)}
                      >
                        <svg aria-hidden="true" className="news-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                          <circle cx="12" cy="12" r="9" />
                          <path d="M12 8v5" />
                          <path d="M12 16.5h.01" strokeWidth="3" />
                        </svg>
                      </button>
                    )}
                    {canRate && (
                      <>
                    <button
                      ref={(element) => { if (isMenuOpen) menuTriggerRef.current = element; }}
                      type="button"
                      className="news-card-menu-button news-dots-button"
                      aria-haspopup="menu"
                      aria-expanded={isMenuOpen}
                      aria-label={`Ещё действия: ${item.title}`}
                      disabled={isUpdating}
                      onClick={() => {
                        if (isMenuOpen) {
                          setOpenMenuArticleId(null);
                        } else {
                          setOpenMenuArticleId(item.id);
                          setOpenInfoArticleId(null);
                          setPinnedInfoArticleId(null);
                        }
                      }}
                    >
                      <svg aria-hidden="true" className="news-icon" viewBox="0 0 24 24" fill="currentColor">
                        <circle cx="12" cy="5" r="1.8" />
                        <circle cx="12" cy="12" r="1.8" />
                        <circle cx="12" cy="19" r="1.8" />
                      </svg>
                    </button>
                      </>
                    )}
                    </div>
                    {item.reasons.length > 0 && isInfoOpen && (
                      <div className="news-info-popover" role="note" aria-label={`Причины подбора: ${item.title}`}>
                        {item.reasons.map((reason) => (
                          <div className="news-info-group" key={reason.kind}>
                            <p className="news-info-group-title">{reasonLabels[reason.kind]}:</p>
                            <ul className="news-info-topics">
                              {reason.topics.map((topic) => (
                                <li key={topic}>{newsTopicLabels[topic]}</li>
                              ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    )}
                    {showWarning && isInfoOpen && (
                      <div className="news-info-popover" role="note" aria-label={`Недоступно: ${item.title}`}>
                        {!hasSavedProfile && (
                          <p>Сначала сохраните профиль — тогда можно будет оценивать новости и видеть причины подбора.</p>
                        )}
                        {!hasTopics && (
                          <p>У этой новости нет тем — её нельзя оценить.</p>
                        )}
                      </div>
                    )}
                    {canRate && isMenuOpen && (
                      <div className="news-rating-menu" role="menu" aria-label={`Отметка статьи: ${item.title}`}>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={item.rating === 'interesting'}
                          aria-label={`Отметить как интересную: ${item.title}`}
                          disabled={isUpdating}
                          onClick={() => void handleRating(item, 'interesting')}
                        >
                          Интересно
                        </button>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={item.rating === 'not_interesting'}
                          aria-label={`Отметить как неинтересную: ${item.title}`}
                          disabled={isUpdating}
                          onClick={() => void handleRating(item, 'not_interesting')}
                        >
                          Не интересно
                        </button>
                      </div>
                    )}
                  </div>
                )}
                <p className="news-meta">
                  <span className="news-meta-text">
                    <span>{item.source}</span>
                    {item.rss_categories.length > 0 && (
                      <>
                        {' · '}
                        {[...new Set(item.rss_categories)].map((category) => rssCategoryLabels[category]).join(', ')}
                      </>
                    )}
                    {' · '}
                    <time dateTime={item.published_at}>{formatPublishedDate(item.published_at)}</time>
                  </span>
                  {articleScore !== 0 && (
                    <span
                      className={`news-score-badge${articleScore > 0 ? ' is-up' : ' is-down'}`}
                      role="img"
                      aria-label={`Вес новости в подборке: ${articleScore > 0 ? `+${articleScore}` : articleScore}`}
                    >
                      <DirectionArrowIcon isUp={articleScore > 0} size={12} />
                      {articleScore > 0 ? `+${articleScore}` : articleScore}
                    </span>
                  )}
                </p>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
