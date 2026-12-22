import type {
  AssignPendingBatchTopicsApiNewsManagementAssignTopicsPostData,
  CollectNewsFromRssApiNewsManagementCollectPostData,
  DeleteAllArticlesApiNewsManagementArticlesDeleteData,
  ListNewsApiNewsGetData,
  LoadNewsSnapshotApiNewsManagementLoadSnapshotPostData,
  NewsAdaptationRead,
  NewsAssignTopicsResult,
  NewsCollectResult,
  GetAssignTopicsStatusApiNewsManagementAssignTopicsStatusGetData,
  NewsFeed,
  NewsItem,
  NewsRatingValue,
  NewsRead,
  NewsReason,
  NewsSnapshotLoadResult,
  RssCategory,
  ResetAdaptationApiNewsAdaptationDeleteData,
} from './generated/types.gen';
import { isNewsTopic } from '../lib/news-topics';
import { apiRequest } from './request';

const path: ListNewsApiNewsGetData['url'] = '/api/news';
const adaptationPath: ResetAdaptationApiNewsAdaptationDeleteData['url'] = '/api/news/adaptation';
const managementArticlesPath: DeleteAllArticlesApiNewsManagementArticlesDeleteData['url'] =
  '/api/news/management/articles';
const loadSnapshotPath: LoadNewsSnapshotApiNewsManagementLoadSnapshotPostData['url'] =
  '/api/news/management/load-snapshot';
const collectPath: CollectNewsFromRssApiNewsManagementCollectPostData['url'] =
  '/api/news/management/collect';
const assignTopicsPath: AssignPendingBatchTopicsApiNewsManagementAssignTopicsPostData['url'] =
  '/api/news/management/assign-topics';
const assignTopicsStatusPath: GetAssignTopicsStatusApiNewsManagementAssignTopicsStatusGetData['url'] =
  '/api/news/management/assign-topics/status';
const maxCandidates = 120;
const timestamp = /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function ratingPath(articleId: string): `/api/news/${string}/rating` {
  return `${path}/${encodeURIComponent(articleId)}/rating`;
}

export type NewsResult =
  | { status: 'ready'; news: NewsRead }
  | { status: 'error' };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isRssCategory(value: unknown): value is RssCategory {
  return value === 'science' || value === 'health' || value === 'technology'
    || value === 'environment' || value === 'society';
}

function isUuid(value: unknown): value is string {
  return typeof value === 'string' && uuid.test(value);
}

function isNewsRatingValue(value: unknown): value is NewsRatingValue {
  return value === 'interesting' || value === 'not_interesting';
}

function isNewsReason(value: unknown): value is NewsReason {
  return isRecord(value)
    && (value.kind === 'profile_interest' || value.kind === 'positive_rating' || value.kind === 'negative_rating')
    && Array.isArray(value.topics) && value.topics.length > 0 && value.topics.every(isNewsTopic)
    && typeof value.score === 'number' && Number.isInteger(value.score);
}

function isNewsAdaptation(value: unknown): value is NewsAdaptationRead {
  return isRecord(value) && Array.isArray(value.weights)
    && value.weights.every((weight) => isRecord(weight) && typeof weight.topic === 'string' && isNewsTopic(weight.topic)
      && typeof weight.weight === 'number' && Number.isInteger(weight.weight)
      && weight.weight >= -2 && weight.weight <= 2
      && typeof weight.positive_count === 'number' && Number.isInteger(weight.positive_count)
      && weight.positive_count >= 0
      && typeof weight.negative_count === 'number' && Number.isInteger(weight.negative_count)
      && weight.negative_count >= 0)
    && typeof value.ratings_count === 'number' && Number.isInteger(value.ratings_count)
    && value.ratings_count >= 0;
}

function isPublishedAt(value: unknown): value is string {
  if (typeof value !== 'string' || !timestamp.test(value) || !Number.isFinite(Date.parse(value))) {
    return false;
  }
  // Date.parse может перенести несуществующий день, например 30 февраля, на следующий месяц.
  const day = value.slice(0, 10);
  return new Date(day).toISOString().startsWith(day);
}

function isArticleUrl(value: unknown): value is string {
  if (typeof value !== 'string' || !/^https:\/\//i.test(value)) return false;
  const url = URL.parse(value);
  return url !== null && url.protocol === 'https:' && !url.username && !url.password;
}

function isNewsItem(value: unknown): value is NewsItem {
  return isRecord(value) && isUuid(value.id) && isText(value.title) && isText(value.source)
    && isArticleUrl(value.url) && isPublishedAt(value.published_at)
    && Array.isArray(value.rss_categories) && value.rss_categories.every(isRssCategory)
    && (value.topics === null || (Array.isArray(value.topics) && value.topics.every(isNewsTopic)))
    && (value.rating === null || isNewsRatingValue(value.rating))
    && Array.isArray(value.reasons) && value.reasons.every(isNewsReason);
}

function isNewsFeed(value: unknown): value is NewsFeed {
  return isRecord(value) && isText(value.id) && isText(value.source)
    && isRssCategory(value.rss_category)
    && (value.status === 'ok' || value.status === 'unavailable');
}

function isNewsRead(value: unknown): value is NewsRead {
  return isRecord(value) && Array.isArray(value.items) && value.items.length <= maxCandidates
    && value.items.every(isNewsItem) && Array.isArray(value.feeds) && value.feeds.length > 0
    && value.feeds.every(isNewsFeed) && isNewsAdaptation(value.adaptation);
}

export async function getNews(signal?: AbortSignal): Promise<NewsResult> {
  const response = await apiRequest(path, { signal });
  if (response.status !== 200) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }

  const news: unknown = await response.json();
  if (isNewsRead(news)) return { status: 'ready', news };
  throw new Error('Invalid news API response');
}

function expectNoContent(response: Response, action: string) {
  if (response.status !== 204) {
    throw new Error(`News ${action} returned HTTP ${response.status}`);
  }
}

export async function rateNews(articleId: string, value: NewsRatingValue): Promise<void> {
  const response = await apiRequest(ratingPath(articleId), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ value }),
  });
  expectNoContent(response, 'rating');
}

export async function removeNewsRating(articleId: string): Promise<void> {
  const response = await apiRequest(ratingPath(articleId), { method: 'DELETE' });
  expectNoContent(response, 'rating removal');
}

export async function resetNewsAdaptation(): Promise<void> {
  const response = await apiRequest(adaptationPath, { method: 'DELETE' });
  expectNoContent(response, 'adaptation reset');
}

export async function deleteAllNewsArticles(): Promise<void> {
  const response = await apiRequest(managementArticlesPath, { method: 'DELETE' });
  expectNoContent(response, 'deletion');
}

function isSnapshotLoadResult(value: unknown): value is NewsSnapshotLoadResult {
  return isRecord(value)
    && typeof value.articles_inserted === 'number'
    && Number.isInteger(value.articles_inserted)
    && value.articles_inserted >= 0
    && typeof value.feed_links_inserted === 'number'
    && Number.isInteger(value.feed_links_inserted)
    && value.feed_links_inserted >= 0
    && typeof value.feed_statuses_inserted === 'number'
    && Number.isInteger(value.feed_statuses_inserted)
    && value.feed_statuses_inserted >= 0;
}

export async function loadNewsSnapshot(): Promise<NewsSnapshotLoadResult> {
  const response = await apiRequest(loadSnapshotPath, { method: 'POST' });
  if (response.status === 409) {
    throw new Error('Новости уже есть в базе — сначала удалите все новости.');
  }
  if (response.status === 503) {
    throw new Error('Файл дампа новостей недоступен.');
  }
  if (response.status !== 200) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }
  const result: unknown = await response.json();
  if (!isSnapshotLoadResult(result)) {
    throw new Error('Invalid news API response');
  }
  return result;
}

function isCollectResult(value: unknown): value is NewsCollectResult {
  return isRecord(value)
    && typeof value.feeds_read === 'number'
    && Number.isInteger(value.feeds_read)
    && value.feeds_read >= 0
    && typeof value.articles_added === 'number'
    && Number.isInteger(value.articles_added)
    && value.articles_added >= 0
    && Array.isArray(value.unavailable_feeds)
    && value.unavailable_feeds.every((feed: unknown) => typeof feed === 'string');
}

export async function collectNewsFromRss(): Promise<NewsCollectResult> {
  const response = await apiRequest(collectPath, { method: 'POST' }, 60_000);
  if (response.status === 409) {
    throw new Error('Новости уже есть в базе — сначала удалите все новости.');
  }
  if (response.status === 502) {
    throw new Error('RSS-ленты временно недоступны.');
  }
  if (response.status !== 200) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }
  const result: unknown = await response.json();
  if (!isCollectResult(result)) {
    throw new Error('Invalid news API response');
  }
  return result;
}

function isAssignTopicsResult(value: unknown): value is NewsAssignTopicsResult {
  return isRecord(value)
    && (value.state === 'idle' || value.state === 'running'
      || value.state === 'succeeded' || value.state === 'failed')
    && typeof value.batches_processed === 'number'
    && Number.isInteger(value.batches_processed)
    && value.batches_processed >= 0
    && typeof value.articles_updated === 'number'
    && Number.isInteger(value.articles_updated)
    && value.articles_updated >= 0
    && (value.pending_remaining === null
      || (typeof value.pending_remaining === 'number'
        && Number.isInteger(value.pending_remaining)
        && value.pending_remaining >= 0))
    && (value.error === null || typeof value.error === 'string');
}

export async function assignPendingBatchTopics(): Promise<NewsAssignTopicsResult> {
  const response = await apiRequest(assignTopicsPath, { method: 'POST' });
  if (response.status === 503) {
    throw new Error('Сервис разметки не настроен.');
  }
  if (response.status !== 202) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }
  const result: unknown = await response.json();
  if (!isAssignTopicsResult(result)) {
    throw new Error('Invalid news API response');
  }
  return result;
}

export async function getAssignTopicsStatus(): Promise<NewsAssignTopicsResult> {
  const response = await apiRequest(assignTopicsStatusPath);
  if (response.status !== 200) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }
  const result: unknown = await response.json();
  if (!isAssignTopicsResult(result)) {
    throw new Error('Invalid news API response');
  }
  return result;
}
