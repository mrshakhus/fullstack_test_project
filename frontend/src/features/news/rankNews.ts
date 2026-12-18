import type { InterestCode, NewsItem } from '../../shared/api/generated/types.gen';

/** Ранжирует кандидатов по совпадениям, сохраняя порядок API при равном балле. */
export function rankNews(candidates: readonly NewsItem[], savedInterests: readonly InterestCode[]) {
  const interests = new Set<string>(savedInterests);

  return candidates.map((item) => {
    const matchedTopics = [...new Set(item.rss_categories)].filter((topic) => interests.has(topic));
    return { item, matchedTopics, score: matchedTopics.length * 2 };
  }).sort((left, right) => right.score - left.score);
}
