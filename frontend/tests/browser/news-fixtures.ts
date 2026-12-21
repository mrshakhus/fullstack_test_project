import type { NewsRead } from '../../src/shared/api/generated/types.gen';

export const newsPath = '/api/news';

export const emptyNews: NewsRead = {
  items: [],
  adaptation: { weights: [], ratings_count: 0 },
  feeds: [
    { id: 'sciencedaily-science', source: 'Science Daily', rss_category: 'science', status: 'ok' },
    { id: 'sciencedaily-health', source: 'Science Daily', rss_category: 'health', status: 'ok' },
    { id: 'sciencedaily-technology', source: 'Science Daily', rss_category: 'technology', status: 'ok' },
    { id: 'sciencedaily-environment', source: 'Science Daily', rss_category: 'environment', status: 'ok' },
    { id: 'sciencedaily-society', source: 'Science Daily', rss_category: 'society', status: 'ok' },
    { id: 'nasa-technology', source: 'NASA', rss_category: 'technology', status: 'ok' },
  ],
};
