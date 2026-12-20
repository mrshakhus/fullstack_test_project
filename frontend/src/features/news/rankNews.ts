import type { NewsItem, NewsTopic } from '../../shared/api/generated/types.gen';

/** Ранжирует кандидатов по совпадениям, сохраняя порядок API при равном балле. */
export function rankNews(candidates: readonly NewsItem[], savedInterests: readonly NewsTopic[]) {
  const interests = new Set<NewsTopic>(savedInterests);

  return candidates.map((item) => {
    const matchedTopics = [...new Set(item.topics ?? [])].filter((topic) => interests.has(topic));
    return { item, matchedTopics, score: matchedTopics.length * 2 };
  }).sort((left, right) => right.score - left.score);
}
