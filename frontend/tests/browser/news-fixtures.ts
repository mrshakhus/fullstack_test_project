import type { NewsRead } from '../../src/shared/api/generated/types.gen';

export const newsCandidatesPath = '/api/news?view=candidates';

export const emptyNews: NewsRead = {
  items: [],
  feeds: [
    { id: 'sciencedaily-science', source: 'Science Daily', topic: 'science', status: 'ok' },
    { id: 'sciencedaily-health', source: 'Science Daily', topic: 'health', status: 'ok' },
    { id: 'sciencedaily-technology', source: 'Science Daily', topic: 'technology', status: 'ok' },
    { id: 'sciencedaily-environment', source: 'Science Daily', topic: 'environment', status: 'ok' },
    { id: 'sciencedaily-society', source: 'Science Daily', topic: 'society', status: 'ok' },
    { id: 'nasa-technology', source: 'NASA', topic: 'technology', status: 'ok' },
  ],
};
