import type {
  ListNewsApiNewsGetData,
  NewsFeed,
  NewsItem,
  NewsRead,
  NewsTopic,
  RssCategory,
} from './generated/types.gen';
import { apiRequest } from './request';

const path: ListNewsApiNewsGetData['url'] = '/api/news';
const query = { view: 'candidates' } satisfies NonNullable<ListNewsApiNewsGetData['query']>;
const maxCandidates = 120;
const timestamp = /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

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

function isNewsTopic(value: unknown): value is NewsTopic {
  return value === 'space_and_astronomy' || value === 'engineering_and_technology'
    || value === 'earth_and_environment' || value === 'physics_and_chemistry'
    || value === 'biology_and_evolution' || value === 'energy'
    || value === 'health_medicine_and_nutrition' || value === 'psychology_and_behavior'
    || value === 'history_and_archaeology' || value === 'education'
    || value === 'business_and_industry' || value === 'ai_and_computing';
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
  return isRecord(value) && isText(value.title) && isText(value.source)
    && isArticleUrl(value.url) && isPublishedAt(value.published_at)
    && Array.isArray(value.rss_categories) && value.rss_categories.every(isRssCategory)
    && (value.topics === null || (Array.isArray(value.topics) && value.topics.every(isNewsTopic)));
}

function isNewsFeed(value: unknown): value is NewsFeed {
  return isRecord(value) && isText(value.id) && isText(value.source)
    && isRssCategory(value.rss_category)
    && (value.status === 'ok' || value.status === 'unavailable');
}

function isNewsRead(value: unknown): value is NewsRead {
  return isRecord(value) && Array.isArray(value.items) && value.items.length <= maxCandidates
    && value.items.every(isNewsItem) && Array.isArray(value.feeds) && value.feeds.length > 0
    && value.feeds.every(isNewsFeed);
}

export async function getNews(signal: AbortSignal): Promise<NewsResult> {
  const response = await apiRequest(`${path}?${new URLSearchParams(query)}`, { signal });
  if (response.status !== 200) {
    throw new Error(`News API returned HTTP ${response.status}`);
  }

  const news: unknown = await response.json();
  if (isNewsRead(news)) return { status: 'ready', news };
  throw new Error('Invalid news API response');
}
