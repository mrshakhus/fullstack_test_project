import type { NewsRead } from '../../src/shared/api/generated/types.gen';

export const newsCandidatesPath = '/api/news?view=candidates';

export const emptyNews: NewsRead = {
  items: [],
  feeds: [
    { id: 'sciencedaily-science', source: 'Science Daily', topic: 'science', status: 'ok' },
    { id: 'sciencedaily-health', source: 'Science Daily', topic: 'health', status: 'ok' },
    { id: 'nasa-technology', source: 'NASA', topic: 'technology', status: 'ok' },
  ],
};
