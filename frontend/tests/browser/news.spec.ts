import { expect, test, type Page, type Route } from '@playwright/test';
import type { NewsItem, NewsRead, ProfileRead, ProfileWrite } from '../../src/shared/api/generated/types.gen';
import { emptyNews, newsPath } from './news-fixtures';

function newsId(index: number): string {
  return `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`;
}

const first: NewsItem = {
  id: newsId(1),
  title: 'What scientists learned about the ocean and the life it supports',
  url: 'https://www.sciencedaily.com/releases/2026/03/first.htm',
  source: 'Science Daily',
  published_at: '2026-03-02T00:30:00Z',
  rss_categories: ['science', 'health'],
  topics: ['biology_and_evolution', 'health_medicine_and_nutrition'],
  rating: null,
  reasons: [],
};
const second: NewsItem = {
  id: newsId(2),
  title: 'A new instrument for space exploration',
  url: 'https://www.nasa.gov/technology/second/',
  source: 'NASA',
  published_at: '2026-03-01T22:00:00Z',
  rss_categories: ['technology'],
  topics: ['space_and_astronomy'],
  rating: null,
  reasons: [],
};
const layoutItems: NewsItem[] = [first, second, {
  id: newsId(3),
  title: 'What a new study found about urban trees',
  url: 'https://www.sciencedaily.com/releases/2026/03/third.htm',
  source: 'Science Daily',
  published_at: '2026-03-01T20:00:00Z',
  rss_categories: ['science'],
  topics: [],
  rating: null,
  reasons: [],
}, {
  id: newsId(4),
  title: 'A new look at daily movement and sleep',
  url: 'https://www.sciencedaily.com/releases/2026/03/fourth.htm',
  source: 'Science Daily',
  published_at: '2026-03-01T16:00:00Z',
  rss_categories: ['health'],
  topics: ['health_medicine_and_nutrition'],
  rating: null,
  reasons: [],
}];
const partialFeeds: NewsRead['feeds'] = emptyNews.feeds.map((feed) => (
  feed.id === 'nasa-technology' ? { ...feed, status: 'unavailable' } : feed
));
const multipleUnavailableFeeds: NewsRead['feeds'] = emptyNews.feeds.map((feed) => (
  feed.id === 'nasa-technology' || feed.id === 'sciencedaily-health'
    ? { ...feed, status: 'unavailable' }
    : feed
));
const allUnavailableFeeds: NewsRead['feeds'] = emptyNews.feeds.map((feed) => ({
  ...feed,
  status: 'unavailable' as const,
}));

function pauseResponse() {
  let release: (() => void) | undefined;
  const wait = new Promise<void>((resolve) => { release = resolve; });
  return { wait, release: () => release?.() };
}

async function stubApi(page: Page, news: (route: Route) => Promise<void>, options: {
  sessionStatus?: number;
  sessionGate?: Promise<void>;
  profile?: (route: Route) => Promise<void>;
  newsAction?: (route: Route) => Promise<void>;
  managementDelete?: (route: Route) => Promise<void>;
  managementLoad?: (route: Route) => Promise<void>;
  managementCollect?: (route: Route) => Promise<void>;
  managementAssign?: (route: Route) => Promise<void>;
  managementAssignStatus?: (route: Route) => Promise<void>;
} = {}) {
  const newsRequests: string[] = [];
  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const isManagementAssignStatus = pathname === '/api/news/management/assign-topics/status'
      && request.method() === 'GET';
    if (isManagementAssignStatus) {
      if (options.managementAssignStatus) await options.managementAssignStatus(route);
      else await route.abort();
      return;
    }
    const isManagementAssign = pathname === '/api/news/management/assign-topics'
      && request.method() === 'POST';
    if (isManagementAssign) {
      if (options.managementAssign) await options.managementAssign(route);
      else await route.abort();
      return;
    }
    const isManagementCollect = pathname === '/api/news/management/collect'
      && request.method() === 'POST';
    if (isManagementCollect) {
      if (options.managementCollect) await options.managementCollect(route);
      else await route.abort();
      return;
    }
    const isManagementLoad = pathname === '/api/news/management/load-snapshot'
      && request.method() === 'POST';
    if (isManagementLoad) {
      if (options.managementLoad) await options.managementLoad(route);
      else await route.abort();
      return;
    }
    const isManagementDelete = pathname === '/api/news/management/articles'
      && request.method() === 'DELETE';
    if (isManagementDelete) {
      if (options.managementDelete) await options.managementDelete(route);
      else await route.abort();
      return;
    }
    const isRatingAction = /^\/api\/news\/[^/]+\/rating$/.test(pathname)
      && (request.method() === 'PUT' || request.method() === 'DELETE');
    const isResetAction = pathname === '/api/news/adaptation' && request.method() === 'DELETE';
    if (isRatingAction || isResetAction) {
      if (options.newsAction) await options.newsAction(route);
      else await route.abort();
      return;
    }
    switch (`${request.method()} ${pathname}`) {
      case 'GET /api/news':
        newsRequests.push(pathname + search);
        expect(pathname + search).toBe(newsPath);
        expect(request.postData()).toBeNull();
        await news(route);
        break;
      case 'POST /api/guest-session':
        await options.sessionGate;
        await route.fulfill({ status: options.sessionStatus ?? 204 });
        break;
      case 'GET /api/profile':
        if (options.profile) await options.profile(route);
        else await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
        break;
      case 'PUT /api/profile':
        if (options.profile) await options.profile(route);
        else await route.abort();
        break;
      case 'GET /api/habits':
        await route.fulfill({ json: { date: searchParams.get('date'), items: [], next_offset: null } });
        break;
      default:
        await route.abort();
    }
  });
  return newsRequests;
}

test.use({ timezoneId: 'America/Los_Angeles' });

for (const [width, columns] of [[320, 1], [768, 2], [1280, 2]]) {
  test(`карточки, ссылки и клавиатура: ${columns} колонок на ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const requests = await stubApi(page, (route) => route.fulfill({ json: {
      ...emptyNews, items: layoutItems,
    } satisfies NewsRead }));
    await page.route(first.url, (route) => route.fulfill({ body: 'Article' }));
    await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
    await page.goto('/');

    const tile = page.getByRole('region', { name: 'Новости' });
    const stories = tile.getByRole('list', { name: 'Статьи' });
    const links = stories.getByRole('link');
    const cards = stories.getByRole('listitem');
    const titles = layoutItems.map((item) => item.title);
    await expect(links).toHaveText(titles);
    for (const [index, item] of layoutItems.entries()) {
      await expect(links.nth(index)).toHaveAttribute('href', item.url);
    }
    await expect(cards.nth(0)).toContainText('Science Daily · Наука, Здоровье · 1 марта 2026 г.');
    await expect(cards.nth(0).getByText('Биология и эволюция', { exact: true })).toBeVisible();
    await expect(cards.nth(0).getByText('Здоровье, медицина и питание', { exact: true })).toBeVisible();
    await expect(cards.nth(1)).toContainText('NASA · Технологии · 1 марта 2026 г.');
    await expect(cards.nth(1).getByText('Космос и астрономия', { exact: true })).toBeVisible();
    await expect(tile.getByText(/из ваших интересов/)).toHaveCount(0);
    await expect(stories.locator('.news-topics span.is-profile-interest')).toHaveCount(0);
    await expect(stories.locator('.news-score-badge')).toHaveCount(0);
    await expect(stories.getByRole('img')).toHaveCount(0);
    await expect(stories.getByRole('time').first()).toHaveAttribute('datetime', first.published_at);
    await expect(page.getByLabel('Дата рождения')).toHaveValue('');

    const calendar = page.getByRole('region', { name: 'Календарь' });
    const habits = page.getByRole('region', { name: 'Привычки' });
    const dice = page.getByRole('region', { name: 'Кубик' });
    const tarot = page.getByRole('region', { name: 'Таро' });
    await expect(habits.getByText('Пока нет привычек', { exact: false })).toBeVisible();
    const calendarBox = await calendar.boundingBox();
    const habitsBox = await habits.boundingBox();
    const diceBox = await dice.boundingBox();
    const tarotBox = await tarot.boundingBox();
    const newsBox = await tile.boundingBox();
    if (!calendarBox || !habitsBox || !diceBox || !tarotBox || !newsBox) throw new Error('Плитка не отображается');
    expect(diceBox.y).toBeGreaterThan(Math.max(calendarBox.y + calendarBox.height, habitsBox.y + habitsBox.height));
    expect(newsBox.y).toBeGreaterThan(Math.max(diceBox.y + diceBox.height, tarotBox.y + tarotBox.height));
    expect(newsBox.x).toBeCloseTo(calendarBox.x, 0);
    expect(newsBox.x + newsBox.width).toBeCloseTo(habitsBox.x + habitsBox.width, 0);
    expect(diceBox.x).toBeCloseTo(newsBox.x, 0);
    expect(tarotBox.x + tarotBox.width).toBeCloseTo(newsBox.x + newsBox.width, 0);
    if (width === 320) {
      expect(newsBox.width).toBeCloseTo(calendarBox.width, 0);
      expect(tarotBox.y).toBeGreaterThan(diceBox.y + diceBox.height);
      expect(tarotBox.x).toBeCloseTo(diceBox.x, 0);
    } else {
      expect(newsBox.width).toBeGreaterThan(calendarBox.width + habitsBox.width);
      expect(tarotBox.y).toBeCloseTo(diceBox.y, 0);
      expect(tarotBox.x).toBeGreaterThan(diceBox.x + diceBox.width);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

    const positions = await cards.evaluateAll((elements) => elements.map((element) => {
      const { x, y } = element.getBoundingClientRect();
      return { x, y };
    }));
    for (const [index, { x, y }] of positions.entries()) {
      const column = index % columns;
      expect(x).toBe(positions[column].x);
      expect(y).toBe(positions[index - column].y);
      if (column > 0) expect(x).toBeGreaterThan(positions[index - 1].x);
      else if (index > 0) expect(y).toBeGreaterThan(positions[index - 1].y);
    }

    const habitsAfterDateChange = page.waitForResponse((response) => {
      const { pathname, searchParams } = new URL(response.url());
      return pathname === '/api/habits' && searchParams.get('date') === '2026-02-28';
    });
    await calendar.getByRole('button', { name: 'Предыдущий день' }).click();
    expect((await habitsAfterDateChange).status()).toBe(200);
    await expect(page.getByLabel('Выбранная дата')).toHaveValue('2026-02-28');
    await expect(links).toHaveText(titles);
    expect(requests).toEqual([newsPath]);

    await habits.getByRole('button', { name: 'Добавить привычку' }).press('Tab');
    const roll = dice.getByRole('button', { name: 'Бросить кубик' });
    await expect(roll).toBeFocused();
    await expect(roll).toHaveCSS('outline-style', 'solid');
    for (const number of [1, 2, 3]) {
      await page.keyboard.press('Tab');
      const card = tarot.getByRole('button', { name: `Открыть карту ${number}` });
      await expect(card).toBeFocused();
      await expect(card).toHaveCSS('outline-style', 'solid');
    }
    await page.keyboard.press('Tab');
    const deleteAllNews = page.getByRole('region', { name: /Проверка новостей/ })
      .getByRole('button', { name: 'Удалить все новости' });
    await expect(deleteAllNews).toBeFocused();
    await expect(deleteAllNews).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    const loadSnapshot = page.getByRole('region', { name: /Проверка новостей/ })
      .getByRole('button', { name: 'Загрузить из дампа готовые' });
    await expect(loadSnapshot).toBeFocused();
    await expect(loadSnapshot).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    const collectFromRss = page.getByRole('region', { name: /Проверка новостей/ })
      .getByRole('button', { name: 'Собрать из RSS' });
    await expect(collectFromRss).toBeFocused();
    await expect(collectFromRss).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    const assignTopics = page.getByRole('region', { name: /Проверка новостей/ })
      .getByRole('button', { name: 'Определить темы пачки' });
    await expect(assignTopics).toBeFocused();
    await expect(assignTopics).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    await expect(links.first()).toBeFocused();
    await expect(links.first()).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    const warning = cards.nth(0).getByRole('button', { name: /Почему недоступны действия/ });
    await expect(warning).toBeFocused();
    await expect(warning).toHaveCSS('outline-style', 'solid');
    await expect(cards.nth(0).getByRole('note', { name: /Недоступно/ }).getByText(
      'Сначала сохраните профиль — тогда можно будет оценивать новости и видеть причины подбора.',
      { exact: true },
    )).toBeVisible();
    await cards.nth(0).getByRole('note', { name: /Недоступно/ }).getByText(
      'Сначала сохраните профиль — тогда можно будет оценивать новости и видеть причины подбора.',
      { exact: true },
    ).hover();
    await expect(cards.nth(0).getByRole('note', { name: /Недоступно/ })).toBeVisible();
    await warning.press('Enter');
    await expect(cards.nth(0).getByRole('note', { name: /Недоступно/ }).getByText(
      'Сначала сохраните профиль — тогда можно будет оценивать новости и видеть причины подбора.',
      { exact: true },
    )).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(cards.nth(0).getByRole('note', { name: /Недоступно/ })).toHaveCount(0);
    await expect(warning).toBeFocused();
    for (let index = 1; index < layoutItems.length; index += 1) {
      await page.keyboard.press('Tab');
      await expect(links.nth(index)).toBeFocused();
      await page.keyboard.press('Tab');
    }
    await links.first().press('Enter');
    await expect(page).toHaveURL(first.url);
  });
}

test('новости загружаются до ответа гостевой сессии и остаются при её сбое', async ({ page }) => {
  const session = pauseResponse();
  const news = pauseResponse();
  const requests = await stubApi(page, async (route) => {
    await news.wait;
    await route.fulfill({ json: { ...emptyNews, items: [first] } });
  }, { sessionStatus: 500, sessionGate: session.wait });

  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  await expect(tile.getByRole('status')).toHaveText('Загружаем новости…');
  news.release();
  await expect(tile.getByRole('link')).toHaveText(first.title);
  await expect(page.getByText('Открываем гостевую сессию…')).toBeVisible();
  session.release();
  await expect(page.getByRole('alert')).toHaveText('Не удалось открыть гостевую сессию.');
  await expect(tile.getByRole('link')).toHaveText(first.title);
  expect(requests).toEqual([newsPath]);
});

test('серверный порядок новостей меняется после сохранения профиля, в том числе после перезагрузки', async ({ page }) => {
  const scienceDailyItems = Array.from({ length: 25 }, (_, index): NewsItem => ({
    id: newsId(100 + index),
    title: `Science Daily article ${index + 1}`,
    url: `https://www.sciencedaily.com/releases/2026/03/article-${index + 1}.htm`,
    source: 'Science Daily',
    published_at: new Date(Date.parse(first.published_at) - index * 60_000).toISOString(),
    rss_categories: [index % 2 === 0 ? 'science' : 'health'],
    topics: null,
    rating: null,
    reasons: [],
  }));
  const rankedSecond: NewsItem = {
    ...second,
    reasons: [{ kind: 'profile_interest', topics: ['space_and_astronomy'], score: 2 }],
  };
  const draft: ProfileWrite = { birth_date: '2000-05-01', interests: ['space_and_astronomy'] };
  const savedProfile: ProfileRead = { ...draft, age: 25, zodiac_sign: 'taurus' };
  const saveResponse = pauseResponse();
  const profileAfterReload = pauseResponse();
  const saveBodies: unknown[] = [];
  let saved = false;
  let profileLoads = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews,
    items: saved ? [rankedSecond, ...scienceDailyItems] : [...scienceDailyItems, second],
  } satisfies NewsRead }), {
    profile: async (route) => {
      if (route.request().method() === 'GET') {
        profileLoads += 1;
        if (saved) {
          await profileAfterReload.wait;
          await route.fulfill({ json: savedProfile });
        } else {
          await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
        }
      } else {
        saveBodies.push(route.request().postDataJSON());
        if (saved) await route.fulfill({ status: 500 });
        else {
          await saveResponse.wait;
          saved = true;
          await route.fulfill({ status: 201, json: savedProfile });
        }
      }
    },
  });

  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  const links = tile.getByRole('list', { name: 'Статьи' }).getByRole('link');
  const profile = page.getByRole('region', { name: 'Гостевой профиль' });
  const space = profile.getByRole('checkbox', { name: 'Космос и астрономия' });
  const save = profile.getByRole('button', { name: 'Сохранить профиль' });
  const freshTitles = scienceDailyItems.slice(0, 20).map((item) => item.title);
  const rankedTitles = [second.title, ...freshTitles.slice(0, 19)];
  const explanation = tile.getByRole('note', { name: /Причины подбора/ }).getByText('Космос и астрономия', { exact: true });

  await expect(links).toHaveText(freshTitles);
  await profile.getByLabel('Дата рождения').fill(draft.birth_date);
  await space.check();
  await expect(links).toHaveText(freshTitles);
  await expect(explanation).toHaveCount(0);
  expect(requests).toEqual([newsPath]);

  await save.click();
  await expect(profile.getByRole('status')).toHaveText('Сохранение профиля…');
  await expect(links).toHaveText(freshTitles);
  saveResponse.release();
  await expect(profile.getByRole('status')).toHaveText('Профиль сохранён.');
  await expect(links).toHaveText(rankedTitles);
  await tile.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  await expect(explanation).toBeVisible();
  const unratedInterestRow = tile.getByRole('list', { name: 'Веса тем новостей' })
    .getByRole('listitem');
  await expect(unratedInterestRow).toHaveText('Космос и астрономия');
  await expect(unratedInterestRow.getByRole('img', { name: 'Выше в подборке' })).toBeVisible();
  await expect(unratedInterestRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(unratedInterestRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(2);
  await expect(tile.getByRole('button', { name: 'Сбросить адаптацию' })).toHaveCount(0);
  expect(requests).toEqual([newsPath, newsPath]);

  await space.uncheck();
  await save.click();
  await expect(profile.getByRole('alert')).toContainText('Не удалось сохранить профиль');
  await expect(space).not.toBeChecked();
  await expect(links).toHaveText(rankedTitles);
  await tile.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  await expect(explanation).toBeVisible();
  expect(saveBodies).toEqual([draft, { ...draft, interests: [] }]);
  expect(requests).toEqual([newsPath, newsPath]);
  expect(profileLoads).toBe(1);

  await page.reload();
  await expect(profile.getByRole('status')).toHaveText('Загружаем профиль…');
  await expect(links).toHaveText(rankedTitles);
  await tile.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  await expect(explanation).toBeVisible();
  profileAfterReload.release();
  await expect(space).toBeChecked();
  await expect(links).toHaveText(rankedTitles);
  await tile.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  await expect(explanation).toBeVisible();
  await expect.poll(() => requests.length).toBe(4);
  expect(profileLoads).toBe(2);
});

test('порядок и причины из API сохраняются, остальные темы остаются видимыми', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  const repeatedTopic: NewsItem = {
    ...layoutItems[2],
    published_at: '2026-03-03T00:00:00Z',
    topics: ['physics_and_chemistry', 'physics_and_chemistry'],
    reasons: [{ kind: 'profile_interest', topics: ['physics_and_chemistry'], score: 2 }],
  };
  const multiTopic: NewsItem = {
    ...first,
    rss_categories: ['science', 'health', 'technology'],
    topics: ['physics_and_chemistry', 'health_medicine_and_nutrition', 'engineering_and_technology'],
    reasons: [{
      kind: 'profile_interest',
      topics: ['physics_and_chemistry', 'health_medicine_and_nutrition'],
      score: 4,
    }],
  };
  const healthTopic: NewsItem = {
    ...layoutItems[3],
    reasons: [{ kind: 'profile_interest', topics: ['health_medicine_and_nutrition'], score: 2 }],
  };
  const profile: ProfileRead = {
    birth_date: '2000-05-01',
    interests: ['physics_and_chemistry', 'health_medicine_and_nutrition', 'education'],
    age: 25,
    zodiac_sign: 'taurus',
  };
  await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [multiTopic, repeatedTopic, healthTopic, second],
  } satisfies NewsRead }), { profile: (route) => route.fulfill({ json: profile }) });

  await page.goto('/');
  const stories = page.getByRole('list', { name: 'Статьи' });
  await expect(stories.getByRole('link')).toHaveText([multiTopic.title, repeatedTopic.title, layoutItems[3].title, second.title]);
  const firstCard = stories.getByRole('listitem').first();
  await expect(firstCard.locator('.news-topics span')).toHaveText([
    'Здоровье, медицина и питание',
    'Физика и химия',
    'Инженерия и технологии',
  ]);
  await firstCard.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  const firstCardReasons = firstCard.getByRole('note', { name: /Причины подбора/ });
  await expect(firstCardReasons.getByText('По вашим интересам:', { exact: true })).toBeVisible();
  await expect(firstCardReasons.getByText('Физика и химия', { exact: true })).toBeVisible();
  await expect(firstCardReasons.getByText('Здоровье, медицина и питание', { exact: true })).toBeVisible();
  await expect(firstCard.getByText('Инженерия и технологии', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await stories.getByRole('listitem').nth(1).getByRole('button', { name: /Подробнее о подборе/ }).hover();
  await expect(stories.getByRole('listitem').nth(1).getByRole('note', { name: /Причины подбора/ }).getByText(
    'Физика и химия',
    { exact: true },
  )).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});

test('отметка уходит в API, а порядок и состояние берутся из повторной выдачи', async ({ page }) => {
  const newer: NewsItem = { ...second, published_at: '2026-03-03T00:00:00Z' };
  const older: NewsItem = { ...first };
  const ratedNewer: NewsItem = {
    ...newer,
    rating: 'not_interesting',
    reasons: [{ kind: 'negative_rating', topics: ['space_and_astronomy'], score: -1 }],
  };
  const profile: ProfileRead = {
    birth_date: '2000-05-01',
    interests: ['space_and_astronomy'],
    age: 25,
    zodiac_sign: 'taurus',
  };
  let rated = false;
  let removed = false;
  let failNextRating = false;
  const actions: { method: string; pathname: string; body: unknown }[] = [];
  const requests = await stubApi(page, async (route) => {
    const items = removed ? [newer, older] : rated ? [older, ratedNewer] : [newer, older];
    const adaptation = rated && !removed
      ? {
        weights: [{
          topic: 'space_and_astronomy' as const,
          weight: -1,
          positive_count: 0,
          negative_count: 1,
        }],
        ratings_count: 1,
      }
      : emptyNews.adaptation;
    await route.fulfill({ json: { ...emptyNews, items, adaptation } });
  }, {
    profile: (route) => route.fulfill({ json: profile }),
    newsAction: async (route) => {
      const request = route.request();
      const { pathname } = new URL(request.url());
      actions.push({
        method: request.method(),
        pathname,
        body: request.postData() ? request.postDataJSON() : null,
      });
      if (request.method() === 'PUT' && failNextRating) {
        failNextRating = false;
        await route.fulfill({ status: 500 });
      } else if (request.method() === 'PUT') {
        rated = true;
        await route.fulfill({ status: 204 });
      } else {
        removed = true;
        await route.fulfill({ status: 204 });
      }
    },
  });

  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  const stories = tile.getByRole('list', { name: 'Статьи' });
  const links = stories.getByRole('link');
  const cards = stories.getByRole('listitem');
  await expect(links).toHaveText([newer.title, older.title]);
  await expect.poll(() => requests.length).toBe(2);

  const firstCard = cards.first();
  const menuButton = firstCard.getByRole('button', { name: /Ещё действия/ });
  await expect(menuButton).toHaveAttribute('aria-expanded', 'false');
  await expect(firstCard.getByRole('menuitemradio', { name: /Отметить как неинтересную/ })).toHaveCount(0);
  await menuButton.click();
  await expect(menuButton).toHaveAttribute('aria-expanded', 'true');
  const notInteresting = firstCard.getByRole('menuitemradio', { name: /Отметить как неинтересную/ });
  await expect(notInteresting).toHaveAttribute('aria-checked', 'false');
  await page.keyboard.press('Escape');
  await expect(menuButton).toHaveAttribute('aria-expanded', 'false');
  await expect(menuButton).toBeFocused();
  await menuButton.click();
  await tile.getByRole('heading', { name: 'Новости' }).click();
  await expect(menuButton).toHaveAttribute('aria-expanded', 'false');
  await menuButton.click();
  await notInteresting.click();
  await expect(links).toHaveText([older.title, newer.title]);
  const ratedCard = cards.nth(1);
  await ratedCard.getByRole('button', { name: /Ещё действия/ }).click();
  await expect(ratedCard.getByRole('menuitemradio', { name: /Отметить как неинтересную/ }))
    .toHaveAttribute('aria-checked', 'true');
  await ratedCard.getByRole('button', { name: /Подробнее о подборе/ }).hover();
  const ratedReasons = ratedCard.getByRole('note', { name: /Причины подбора/ });
  await expect(ratedReasons.getByText('По отметкам «Не интересно»:', { exact: true })).toBeVisible();
  await expect(ratedReasons.getByText('Космос и астрономия', { exact: true })).toBeVisible();
  await expect(tile.getByRole('heading', { name: /Адаптация подборки/ })).toContainText('Отметок: 1');
  const ratedAdaptationRow = tile.getByRole('list', { name: 'Веса тем новостей' }).getByRole('listitem');
  await expect(ratedAdaptationRow).toHaveText('Космос и астрономия');
  await expect(ratedAdaptationRow.getByRole('img', { name: 'Выше в подборке' })).toBeVisible();
  const ratedTopicLabel = ratedAdaptationRow.locator('.news-adaptation-topic-label.is-profile-interest');
  await expect(ratedTopicLabel).toHaveText('Космос и астрономия');
  await expect(ratedTopicLabel).toHaveCSS('border-color', 'rgb(28, 96, 69)');
  const ratedScoreBadge = ratedCard.getByRole('img', { name: 'Вес новости в подборке: -1' });
  await expect(ratedScoreBadge).toBeVisible();
  await expect(ratedScoreBadge).toContainText('-1');
  await expect(ratedAdaptationRow.getByRole('img', { name: 'Вклад темы в подборку: +1' }))
    .toBeVisible();
  await expect(ratedAdaptationRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(ratedAdaptationRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(1);
  await expect(ratedAdaptationRow.locator('.news-adaptation-dot.is-negative')).toHaveCount(0);

  await ratedCard.getByRole('button', { name: /Ещё действия/ }).click();
  await ratedCard.getByRole('menuitemradio', { name: /Отметить как неинтересную/ }).click();
  await expect(links).toHaveText([newer.title, older.title]);
  await cards.first().getByRole('button', { name: /Ещё действия/ }).click();
  await expect(cards.first().getByRole('menuitemradio', { name: /Отметить как неинтересную/ }))
    .toHaveAttribute('aria-checked', 'false');
  await expect(tile.getByRole('button', { name: 'Сбросить адаптацию' })).toHaveCount(0);
  await page.keyboard.press('Escape');

  failNextRating = true;
  await cards.first().getByRole('button', { name: /Ещё действия/ }).click();
  await cards.first().getByRole('menuitemradio', { name: /Отметить как интересную/ }).click();
  await expect(tile.getByRole('alert')).toHaveText('Не удалось сохранить отметку новости. Попробуйте ещё раз.');
  await cards.first().getByRole('button', { name: /Ещё действия/ }).click();
  await expect(cards.first().getByRole('menuitemradio', { name: /Отметить как интересную/ }))
    .toHaveAttribute('aria-checked', 'false');
  expect(actions).toEqual([
    { method: 'PUT', pathname: `/api/news/${newer.id}/rating`, body: { value: 'not_interesting' } },
    { method: 'DELETE', pathname: `/api/news/${newer.id}/rating`, body: null },
    { method: 'PUT', pathname: `/api/news/${newer.id}/rating`, body: { value: 'interesting' } },
  ]);
});

test('сброс адаптации очищает сводку, но сохраняет серверные причины по интересам', async ({ page }) => {
  const ratedSpace: NewsItem = {
    ...second,
    rating: 'interesting',
    reasons: [
      { kind: 'profile_interest', topics: ['space_and_astronomy'], score: 2 },
      { kind: 'positive_rating', topics: ['space_and_astronomy'], score: 1 },
    ],
  };
  const interestOnly: NewsItem = {
    ...second,
    reasons: [{ kind: 'profile_interest', topics: ['space_and_astronomy'], score: 2 }],
  };
  const profile: ProfileRead = {
    birth_date: '2000-05-01',
    interests: ['space_and_astronomy', 'physics_and_chemistry', 'biology_and_evolution'],
    age: 25,
    zodiac_sign: 'taurus',
  };
  let resetDone = false;
  const actions: { method: string; pathname: string }[] = [];
  const requests = await stubApi(page, async (route) => {
    const items = resetDone ? [interestOnly, first] : [ratedSpace, first];
    const adaptation = resetDone
      ? emptyNews.adaptation
      : {
        weights: [
          {
            topic: 'space_and_astronomy' as const,
            weight: 1,
            positive_count: 1,
            negative_count: 0,
          },
          {
            topic: 'energy' as const,
            weight: -2,
            positive_count: 0,
            negative_count: 2,
          },
          {
            topic: 'physics_and_chemistry' as const,
            weight: -2,
            positive_count: 0,
            negative_count: 2,
          },
          {
            topic: 'biology_and_evolution' as const,
            weight: 2,
            positive_count: 2,
            negative_count: 0,
          },
          {
            topic: 'history_and_archaeology' as const,
            weight: 1,
            positive_count: 1,
            negative_count: 0,
          },
          {
            topic: 'education' as const,
            weight: 0,
            positive_count: 1,
            negative_count: 1,
          },
        ],
        ratings_count: 1,
      };
    await route.fulfill({ json: { ...emptyNews, items, adaptation } });
  }, {
    profile: (route) => route.fulfill({ json: profile }),
    newsAction: async (route) => {
      const request = route.request();
      const { pathname } = new URL(request.url());
      actions.push({ method: request.method(), pathname });
      if (request.method() === 'DELETE' && pathname === '/api/news/adaptation') {
        resetDone = true;
        await route.fulfill({ status: 204 });
      } else {
        await route.abort();
      }
    },
  });

  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  const stories = tile.getByRole('list', { name: 'Статьи' });
  await expect(stories.getByRole('link')).toHaveText([second.title, first.title]);
  await expect.poll(() => requests.length).toBe(2);
  await expect(tile.getByRole('heading', { name: /Адаптация подборки/ })).toContainText('Отметок: 1');
  const adaptationList = tile.getByRole('list', { name: 'Веса тем новостей' });
  const adaptationRows = adaptationList.getByRole('listitem');
  await expect(adaptationRows).toHaveText([
    'Биология и эволюция',
    'Космос и астрономия',
    'Физика и химия',
    'История и археология',
    'Образование',
    'Энергетика',
  ]);
  const plainNegativeRow = adaptationRows.nth(5);
  await expect(plainNegativeRow.getByRole('img', { name: 'Вклад темы в подборку: -2' }))
    .toBeVisible();
  await expect(plainNegativeRow.locator('.news-adaptation-topic-label.is-profile-interest'))
    .toHaveCount(0);
  await expect(plainNegativeRow.locator('.news-adaptation-topic-label'))
    .toHaveCSS('background-color', 'rgb(226, 239, 230)');
  await expect(plainNegativeRow.locator('.news-adaptation-dot')).toHaveCount(2);
  await expect(plainNegativeRow.locator('.news-adaptation-dot.is-negative')).toHaveCount(2);
  await expect(plainNegativeRow.getByRole('img', { name: 'Ниже в подборке' })).toBeVisible();
  const cancelledRow = adaptationRows.nth(2);
  await expect(cancelledRow.locator('.news-adaptation-topic-label.is-profile-interest'))
    .toHaveText('Физика и химия');
  await expect(cancelledRow.getByRole('img', { name: 'Вклад темы в подборку: 0' }))
    .toBeVisible();
  await expect(cancelledRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(cancelledRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(0);
  await expect(cancelledRow.locator('.news-adaptation-dot.is-negative')).toHaveCount(0);
  await expect(cancelledRow.locator('.news-adaptation-direction')).toHaveCount(0);
  const maxRow = adaptationRows.first();
  await expect(maxRow.getByRole('img', { name: 'Вклад темы в подборку: +4' })).toBeVisible();
  await expect(maxRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(4);
  const interestRow = adaptationRows.nth(1);
  await expect(interestRow.locator('.news-adaptation-topic-label.is-profile-interest'))
    .toHaveText('Космос и астрономия');
  await expect(interestRow.getByRole('img', { name: 'Вклад темы в подборку: +3' }))
    .toBeVisible();
  await expect(interestRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(interestRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(3);
  const plainPositiveRow = adaptationRows.nth(3);
  await expect(plainPositiveRow.locator('.news-adaptation-topic-label.is-profile-interest'))
    .toHaveCount(0);
  await expect(plainPositiveRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(plainPositiveRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(1);
  await expect(plainPositiveRow.getByRole('img', { name: 'Выше в подборке' })).toBeVisible();
  const mixedZeroRow = adaptationRows.nth(4);
  await expect(mixedZeroRow).toHaveText('Образование');
  await expect(mixedZeroRow.locator('.news-adaptation-topic-label.is-profile-interest'))
    .toHaveCount(0);
  await expect(mixedZeroRow.getByRole('img', { name: 'Вклад темы в подборку: 0' })).toBeVisible();
  await expect(mixedZeroRow.locator('.news-adaptation-dot')).toHaveCount(4);
  await expect(mixedZeroRow.locator('.news-adaptation-dot.is-positive')).toHaveCount(0);
  await expect(mixedZeroRow.locator('.news-adaptation-dot.is-negative')).toHaveCount(0);
  await expect(mixedZeroRow.locator('.news-adaptation-direction')).toHaveCount(0);
  const firstScaleBox = await plainNegativeRow.locator('.news-adaptation-scale').boundingBox();
  const mixedScaleBox = await mixedZeroRow.locator('.news-adaptation-scale').boundingBox();
  const firstDirectionBox = await plainNegativeRow.locator('.news-adaptation-direction')
    .boundingBox();
  const positiveDirectionBox = await plainPositiveRow.locator('.news-adaptation-direction')
    .boundingBox();
  if (!firstScaleBox || !mixedScaleBox || !firstDirectionBox || !positiveDirectionBox) {
    throw new Error('Не отображаются шкала или направление адаптации');
  }
  expect(Math.abs(mixedScaleBox.x - firstScaleBox.x)).toBeLessThan(1);
  expect(Math.abs(positiveDirectionBox.x - firstDirectionBox.x)).toBeLessThan(1);

  const legend = tile.locator('.news-topics-legend');
  await expect(legend).toContainText('Тема с рамкой — из ваших интересов');
  await expect(legend.locator('.news-topics-legend-sample')).toHaveCount(1);
  const adaptationBox = await adaptationList.boundingBox();
  const legendBox = await legend.boundingBox();
  const storiesBox = await stories.boundingBox();
  if (!adaptationBox || !legendBox || !storiesBox) {
    throw new Error('Не отображаются адаптация, легенда или новости');
  }
  expect(legendBox.y).toBeGreaterThan(adaptationBox.y + adaptationBox.height);
  expect(legendBox.y).toBeLessThan(storiesBox.y);
  const storyCards = stories.getByRole('listitem');
  const spaceChip = storyCards.first().locator('.news-topics span.is-profile-interest');
  await expect(spaceChip).toHaveText('Космос и астрономия');
  await expect(spaceChip).toHaveCSS('border-color', 'rgb(28, 96, 69)');
  await expect(spaceChip).toHaveCSS('background-color', 'rgb(217, 236, 223)');
  const spaceScoreBadge = storyCards.first().getByRole('img', {
    name: 'Вес новости в подборке: +3',
  });
  await expect(spaceScoreBadge).toBeVisible();
  await expect(spaceScoreBadge).toContainText('+3');
  await expect(spaceScoreBadge).toHaveCSS('background-color', 'rgb(226, 239, 230)');
  await expect(spaceScoreBadge).toHaveCSS('font-weight', '400');
  await expect(spaceScoreBadge).toHaveCSS('font-size', '14px');
  await expect(spaceScoreBadge).toHaveCSS('border-top-style', 'none');
  const spaceCardBox = await storyCards.first().boundingBox();
  const spaceScoreBadgeBox = await spaceScoreBadge.boundingBox();
  const spaceMetaBox = await storyCards.first().locator('.news-meta').boundingBox();
  if (!spaceCardBox || !spaceScoreBadgeBox || !spaceMetaBox) {
    throw new Error('Не отображаются карточка, метаданные или бейдж веса');
  }
  expect(
    Math.abs(
      spaceCardBox.x + spaceCardBox.width - (spaceScoreBadgeBox.x + spaceScoreBadgeBox.width)
        - (spaceCardBox.y + spaceCardBox.height - (spaceScoreBadgeBox.y + spaceScoreBadgeBox.height)),
    ),
  ).toBeLessThan(1);
  expect(
    Math.abs(
      spaceScoreBadgeBox.y + spaceScoreBadgeBox.height / 2 - (spaceMetaBox.y + spaceMetaBox.height / 2),
    ),
  ).toBeLessThan(3);
  await expect(storyCards.nth(1).locator('.news-topics span.is-profile-interest'))
    .toHaveText('Биология и эволюция');
  await expect(storyCards.nth(1).locator('.news-topics span:text-is("Здоровье, медицина и питание")'))
    .not.toHaveClass(/is-profile-interest/);

  await tile.getByRole('button', { name: 'Сбросить адаптацию' }).click();

  await expect(tile.getByRole('button', { name: 'Сбросить адаптацию' })).toHaveCount(0);
  await expect(tile.getByRole('heading', { name: 'Адаптация подборки' })).toBeVisible();
  await expect(tile.getByRole('list', { name: 'Веса тем новостей' }).getByRole('listitem'))
    .toHaveText(['Биология и эволюция', 'Космос и астрономия', 'Физика и химия']);
  await stories.getByRole('listitem').first().getByRole('button', { name: /Подробнее о подборе/ }).hover();
  const resetReasons = stories.getByRole('listitem').first().getByRole('note', { name: /Причины подбора/ });
  await expect(resetReasons.getByText('По вашим интересам:', { exact: true })).toBeVisible();
  await expect(resetReasons.getByText('Космос и астрономия', { exact: true })).toBeVisible();
  const firstCard = stories.getByRole('listitem').first();
  await firstCard.getByRole('button', { name: /Ещё действия/ }).click();
  await expect(firstCard.getByRole('menuitemradio', { name: /Отметить как интересную/ }))
    .toHaveAttribute('aria-checked', 'false');
  expect(actions).toEqual([{ method: 'DELETE', pathname: '/api/news/adaptation' }]);
});

const fullCandidateSet = emptyNews.feeds.flatMap(({ id, source, rss_category }, feedIndex) => (
  Array.from({ length: 20 }, (_, index): NewsItem => ({
    ...first,
    id: newsId(200 + feedIndex * 20 + index),
    title: `${source} ${rss_category} article ${index + 1}`,
    url: new URL(`${id}-${index + 1}`, source === 'NASA' ? second.url : first.url).href,
    source,
    rss_categories: [rss_category],
  }))
));

test('принимает 120 кандидатов, но показывает только 20 карточек', async ({ page }) => {
  await stubApi(page, (route) => route.fulfill({ json: { ...emptyNews, items: fullCandidateSet } satisfies NewsRead }));
  await page.goto('/');
  const links = page.getByRole('list', { name: 'Статьи' }).getByRole('link');
  await expect(links).toHaveText(fullCandidateSet.slice(0, 20).map((item) => item.title));
});

const singleUnavailableMessage = 'Лента NASA — Технологии недоступна: новости из неё могут быть устаревшими.';
const multipleUnavailableMessage = 'Недоступные ленты — новости по ним могут быть устаревшими:';
const allUnavailableFeedLabels = [
  'Science Daily — Наука', 'Science Daily — Здоровье', 'Science Daily — Технологии',
  'Science Daily — Природа и экология', 'Science Daily — Общество и образование', 'NASA — Технологии',
];

type SuccessfulResponse = {
  label: string;
  items: NewsItem[];
  feeds: NewsRead['feeds'];
  message: string;
  warning: string | null;
  unavailableList: string[];
};

const successfulResponses: SuccessfulResponse[] = [
  {
    label: 'все ленты пусты',
    items: [],
    feeds: emptyNews.feeds,
    message: 'Пока нет новостей.',
    warning: null,
    unavailableList: [],
  },
  {
    label: 'одна лента недоступна и статей нет',
    items: [],
    feeds: partialFeeds,
    message: 'В доступных лентах пока нет новостей.',
    warning: singleUnavailableMessage,
    unavailableList: [],
  },
  {
    label: 'одна лента недоступна, статьи есть',
    items: [first],
    feeds: partialFeeds,
    message: '',
    warning: singleUnavailableMessage,
    unavailableList: [],
  },
  {
    label: 'несколько лент недоступно',
    items: [first],
    feeds: multipleUnavailableFeeds,
    message: '',
    warning: multipleUnavailableMessage,
    unavailableList: ['Science Daily — Здоровье', 'NASA — Технологии'],
  },
  {
    label: 'все ленты недоступны, статей нет',
    items: [],
    feeds: allUnavailableFeeds,
    message: 'Пока нет новостей.',
    warning: multipleUnavailableMessage,
    unavailableList: allUnavailableFeedLabels,
  },
  {
    label: 'все ленты недоступны, статьи есть',
    items: [first],
    feeds: allUnavailableFeeds,
    message: '',
    warning: multipleUnavailableMessage,
    unavailableList: allUnavailableFeedLabels,
  },
];

for (const { label, items, feeds, message, warning, unavailableList } of successfulResponses) {
  test(`ответ 200: ${label}`, async ({ page }) => {
    await stubApi(page, (route) => route.fulfill({ json: { ...emptyNews, items, feeds } satisfies NewsRead }));
    await page.goto('/');
    const tile = page.getByRole('region', { name: 'Новости' });
    if (message) await expect(tile.getByRole('status')).toContainText(message);
    if (items.length) await expect(tile.getByRole('link')).toHaveText(first.title);
    else await expect(tile.getByRole('link')).toHaveCount(0);
    if (warning) await expect(tile.getByText(warning, { exact: true })).toBeVisible();
    else await expect(tile.getByText('устаревшими', { exact: false })).toHaveCount(0);
    for (const feedLabel of unavailableList) {
      await expect(tile.getByText(feedLabel, { exact: true })).toBeVisible();
    }
    await expect(tile.getByRole('alert')).toHaveCount(0);
    await expect(tile.getByRole('button', { name: 'Повторить' })).toHaveCount(0);
  });
}

test('ответ 503 считается ошибкой, повтор возвращает статьи', async ({ page }) => {
  const retryResponse = pauseResponse();
  let attempt = 0;
  const requests = await stubApi(page, async (route) => {
    attempt += 1;
    if (attempt === 1) {
      await route.fulfill({ status: 503, json: { ...emptyNews, items: [first] } satisfies NewsRead });
    } else {
      await retryResponse.wait;
      await route.fulfill({ json: { ...emptyNews, items: [first] } });
    }
  });
  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  const retry = tile.getByRole('button', { name: 'Повторить' });
  await expect(tile.getByRole('alert')).toHaveText('Не удалось загрузить новости.');
  await expect(tile.getByRole('link')).toHaveCount(0);
  await expect(tile.getByText('устаревшими', { exact: false })).toHaveCount(0);
  await retry.press('Enter');
  await expect(tile.getByRole('status')).toHaveText('Загружаем новости…');
  await expect(tile.getByRole('heading', { name: 'Новости' })).toBeFocused();
  retryResponse.release();
  await expect(tile.getByRole('link')).toHaveText(first.title);
  await expect(tile.getByRole('alert')).toHaveCount(0);
  await expect(tile.getByText('устаревшими', { exact: false })).toHaveCount(0);
  await expect(retry).toHaveCount(0);
  expect(requests).toEqual([newsPath, newsPath]);
});

const failures: { label: string; respond: (route: Route) => Promise<void> }[] = [
  { label: 'сетевой сбой', respond: (route) => route.abort('failed') },
  { label: 'некорректный JSON', respond: (route) => route.fulfill({ status: 200, body: '<html>' }) },
  { label: 'неизвестный статус ленты', respond: (route) => route.fulfill({ json: {
    ...emptyNews, feeds: [{ ...emptyNews.feeds[0], status: 'unknown' }],
  } }) },
  { label: 'ссылка без HTTPS', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [{ ...first, url: 'http://www.sciencedaily.com/releases/2026/03/first.htm' }],
  } }) },
  { label: 'некорректная дата статьи', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [{ ...first, published_at: '2026-02-30T00:30:00Z' }],
  } }) },
  { label: 'неизвестная тема статьи', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [{ ...first, topics: ['unknown'] }],
  } }) },
  { label: 'нет поля topics', respond: (route) => route.fulfill({ json: {
    ...emptyNews,
    items: [{
      id: first.id,
      title: first.title,
      url: first.url,
      source: first.source,
      published_at: first.published_at,
      rss_categories: first.rss_categories,
      rating: first.rating,
      reasons: first.reasons,
    }],
  } }) },
  { label: 'больше 120 кандидатов', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [...fullCandidateSet, first],
  } }) },
];

for (const { label, respond } of failures) {
  test(`ошибка загрузки: ${label}`, async ({ page }) => {
    await stubApi(page, respond);
    await page.goto('/');
    const tile = page.getByRole('region', { name: 'Новости' });
    await expect(tile.getByRole('alert')).toHaveText('Не удалось загрузить новости.');
    await expect(tile.getByRole('button', { name: 'Повторить' })).toBeVisible();
    await expect(tile.getByRole('link')).toHaveCount(0);
    await expect(tile.getByText('устаревшими', { exact: false })).toHaveCount(0);
  });
}

test('служебная плитка удаляет новости после подтверждения и обновляет ленту', async ({ page }) => {
  let deleted = false;
  let deleteRequests = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: deleted ? [] : [first],
  } satisfies NewsRead }), {
    managementDelete: async (route) => {
      deleteRequests += 1;
      deleted = true;
      await route.fulfill({ status: 204 });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });
  const newsTile = page.getByRole('region', { name: 'Новости' });
  await expect(adminTile.getByRole('heading', { name: /Проверка новостей/ })).toBeVisible();
  await expect(adminTile.getByText('для проверяющего', { exact: true })).toBeVisible();
  await expect(newsTile.getByRole('link')).toHaveText(first.title);
  const adminBox = await adminTile.boundingBox();
  const newsBox = await newsTile.boundingBox();
  expect(adminBox).not.toBeNull();
  expect(newsBox).not.toBeNull();
  expect(adminBox?.y).toBeLessThan(newsBox?.y ?? 0);

  const deleteButton = adminTile.getByRole('button', { name: 'Удалить все новости' });
  await expect(deleteButton).toHaveCSS('background-color', 'rgb(255, 245, 245)');
  await expect(deleteButton).toHaveAttribute('aria-describedby', 'news-admin-delete-hint');
  const deleteHint = adminTile.locator('#news-admin-delete-hint');
  await expect(deleteHint).toContainText('В том числе адаптацию. Интересы из профиля сохраняются');
  await expect(deleteHint.locator('svg')).toHaveCount(1);
  const adminButtons = [
    deleteButton,
    adminTile.getByRole('button', { name: 'Загрузить из дампа готовые' }),
    adminTile.getByRole('button', { name: 'Собрать из RSS' }),
    adminTile.getByRole('button', { name: 'Определить темы пачки' }),
  ];
  const adminBoxes = await Promise.all(adminButtons.map((button) => button.boundingBox()));
  for (const box of adminBoxes) expect(box).not.toBeNull();
  const adminYs = adminBoxes.map((box) => box?.y ?? 0);
  const adminHeights = adminBoxes.map((box) => box?.height ?? 0);
  expect(Math.max(...adminYs) - Math.min(...adminYs)).toBeLessThanOrEqual(1);
  expect(Math.max(...adminHeights) - Math.min(...adminHeights)).toBeLessThanOrEqual(1);
  await deleteButton.click();
  const dialog = adminTile.getByRole('dialog', { name: 'Удалить все новости?' });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate(
    (element) => getComputedStyle(element, '::backdrop').backdropFilter,
  )).toContain('blur');
  const confirmButton = dialog.getByRole('button', { name: 'Да, удалить все новости' });
  await page.mouse.move(0, 0);
  await expect(confirmButton).toHaveCSS('background-color', 'rgb(178, 58, 58)');
  await dialog.getByRole('button', { name: 'Отмена' }).click();
  await expect(dialog).toBeHidden();
  await expect(deleteButton).toBeVisible();
  expect(deleteRequests).toBe(0);

  await deleteButton.click();
  await confirmButton.click();

  await expect(adminTile.getByRole('status')).toHaveText('Все новости удалены. Лента ниже обновится.');
  await expect(newsTile.getByRole('link')).toHaveCount(0);
  await expect(newsTile.getByText('Пока нет новостей.', { exact: true })).toBeVisible();
  expect(deleteRequests).toBe(1);
  expect(requests).toEqual([newsPath, newsPath]);
});

test('служебная плитка загружает дамп на пустую базу и обновляет ленту', async ({ page }) => {
  let loaded = false;
  let loadRequests = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: loaded ? [first] : [],
  } satisfies NewsRead }), {
    managementLoad: async (route) => {
      loadRequests += 1;
      loaded = true;
      await route.fulfill({ json: {
        articles_inserted: 1,
        feed_links_inserted: 2,
        feed_statuses_inserted: 6,
      } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });
  const newsTile = page.getByRole('region', { name: 'Новости' });
  await expect(newsTile.getByText('Пока нет новостей.', { exact: true })).toBeVisible();

  const loadButton = adminTile.getByRole('button', { name: 'Загрузить из дампа готовые' });
  await expect(loadButton).toHaveAttribute('aria-describedby', 'news-admin-dump-hint');
  const dumpHint = adminTile.locator('#news-admin-dump-hint');
  await expect(dumpHint).toContainText('С темами уже, без Cloudflare AI');
  await expect(dumpHint.locator('svg')).toHaveCount(1);
  await loadButton.click();

  await expect(adminTile.getByRole('status')).toHaveText(
    'Дамп загружен: статей 1, связей с лентами 2, статусов лент 6. Лента ниже обновится.',
  );
  await expect(newsTile.getByRole('link')).toHaveText(first.title);
  expect(loadRequests).toBe(1);
  expect(requests).toEqual([newsPath, newsPath]);
});

test('служебная плитка показывает причину отказа загрузки дампа на непустую базу', async ({ page }) => {
  await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [first],
  } satisfies NewsRead }), {
    managementLoad: async (route) => {
      await route.fulfill({ status: 409, json: { detail: 'Новости уже есть в базе' } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });

  await adminTile.getByRole('button', { name: 'Загрузить из дампа готовые' }).click();

  await expect(adminTile.getByRole('alert')).toHaveText(
    'Новости уже есть в базе — сначала удалите все новости.',
  );
});

test('служебная плитка собирает новости из RSS на пустую базу и обновляет ленту', async ({ page }) => {
  const collectResponse = pauseResponse();
  let collected = false;
  let collectRequests = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: collected ? [first] : [],
  } satisfies NewsRead }), {
    managementCollect: async (route) => {
      collectRequests += 1;
      await collectResponse.wait;
      collected = true;
      await route.fulfill({ json: {
        feeds_read: 6,
        articles_added: 258,
        unavailable_feeds: [],
      } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });
  const newsTile = page.getByRole('region', { name: 'Новости' });
  await expect(newsTile.getByText('Пока нет новостей.', { exact: true })).toBeVisible();
  const collectButton = adminTile.getByRole('button', { name: 'Собрать из RSS' });

  await collectButton.click();

  await expect(adminTile.getByRole('status')).toHaveText(
    'Собираем новости из RSS… Обычно несколько секунд; при недоступных источниках — до ~40 секунд.',
  );
  await expect(adminTile.getByRole('button', { name: 'Собираем из RSS…' })).toBeDisabled();
  await expect(adminTile.getByRole('button', { name: 'Удалить все новости' })).toBeDisabled();
  collectResponse.release();
  await expect(adminTile.getByRole('status')).toHaveText(
    'Собрано из RSS: добавлено статей 258, прочитано лент 6. Лента ниже обновится.',
  );
  await expect(newsTile.getByRole('link')).toHaveText(first.title);
  expect(collectRequests).toBe(1);
  expect(requests).toEqual([newsPath, newsPath]);
});

for (const [status, message] of [
  [409, 'Новости уже есть в базе — сначала удалите все новости.'],
  [502, 'RSS-ленты временно недоступны.'],
] as const) {
  test(`служебная плитка показывает ошибку сбора из RSS при ответе ${status}`, async ({ page }) => {
    await stubApi(page, (route) => route.fulfill({ json: {
      ...emptyNews, items: [first],
    } satisfies NewsRead }), {
      managementCollect: async (route) => {
        await route.fulfill({ status, json: { detail: 'Ошибка сбора' } });
      },
    });

    await page.goto('/');
    const adminTile = page.getByRole('region', { name: /Проверка новостей/ });

    await adminTile.getByRole('button', { name: 'Собрать из RSS' }).click();

    await expect(adminTile.getByRole('alert')).toHaveText(message);
  });
}

test('служебная плитка размечает одну пачку из RSS и обновляет ленту', async ({ page }) => {
  let assignRequests = 0;
  let statusRequests = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [first],
  } satisfies NewsRead }), {
    managementAssign: async (route) => {
      assignRequests += 1;
      await route.fulfill({ status: 202, json: {
        state: 'running',
        batches_processed: 0,
        articles_updated: 0,
        pending_remaining: null,
        error: null,
      } });
    },
    managementAssignStatus: async (route) => {
      statusRequests += 1;
      await route.fulfill({ json: {
        state: 'succeeded',
        batches_processed: 1,
        articles_updated: 20,
        pending_remaining: 5,
        error: null,
      } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });
  const assignButton = adminTile.getByRole('button', { name: 'Определить темы пачки' });

  await assignButton.click();

  await expect(adminTile.getByRole('status')).toHaveText(
    'Размечаем до 20 заголовков через Workers AI… В среднем занимает около 25 секунд; '
    + 'при сбоях сервиса — до ~2 минут.',
  );
  await expect(adminTile.getByRole('button', { name: 'Размечаем пачку…' })).toBeDisabled();
  await expect(adminTile.getByRole('button', { name: 'Удалить все новости' })).toBeDisabled();
  await expect(adminTile.getByRole('status')).toHaveText(
    'Пачка размечена: обновлено статей 20, осталось без разметки 5. Лента ниже обновится.',
    { timeout: 15_000 },
  );
  await expect(page.getByRole('link')).toHaveText(first.title);
  expect(assignRequests).toBe(1);
  expect(statusRequests).toBe(1);
  expect(requests).toEqual([newsPath, newsPath]);
});

test('служебная плитка сразу сообщает, что все новости уже с метками', async ({ page }) => {
  let statusRequests = 0;
  const requests = await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [first],
  } satisfies NewsRead }), {
    managementAssign: async (route) => {
      await route.fulfill({ status: 202, json: {
        state: 'succeeded',
        batches_processed: 0,
        articles_updated: 0,
        pending_remaining: 0,
        error: null,
      } });
    },
    managementAssignStatus: async (route) => {
      statusRequests += 1;
      await route.fulfill({ json: {
        state: 'succeeded',
        batches_processed: 0,
        articles_updated: 0,
        pending_remaining: 0,
        error: null,
      } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });

  await adminTile.getByRole('button', { name: 'Определить темы пачки' }).click();

  await expect(adminTile.getByRole('status')).toHaveText('Все новости уже с метками.');
  expect(statusRequests).toBe(0);
  expect(requests).toEqual([newsPath]);
});

test('служебная плитка показывает ошибку разметки при ответе 503', async ({ page }) => {
  await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [first],
  } satisfies NewsRead }), {
    managementAssign: async (route) => {
      await route.fulfill({ status: 503, json: { detail: 'Ошибка разметки' } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });

  await adminTile.getByRole('button', { name: 'Определить темы пачки' }).click();

  await expect(adminTile.getByRole('alert')).toHaveText('Сервис разметки не настроен.');
});

test('служебная плитка показывает ошибку разметки Cloudflare из статуса задачи', async ({ page }) => {
  await stubApi(page, (route) => route.fulfill({ json: {
    ...emptyNews, items: [first],
  } satisfies NewsRead }), {
    managementAssign: async (route) => {
      await route.fulfill({ status: 202, json: {
        state: 'running',
        batches_processed: 0,
        articles_updated: 0,
        pending_remaining: null,
        error: null,
      } });
    },
    managementAssignStatus: async (route) => {
      await route.fulfill({ json: {
        state: 'failed',
        batches_processed: 0,
        articles_updated: 0,
        pending_remaining: 20,
        error: 'Сервис разметки Cloudflare временно недоступен',
      } });
    },
  });

  await page.goto('/');
  const adminTile = page.getByRole('region', { name: /Проверка новостей/ });

  await adminTile.getByRole('button', { name: 'Определить темы пачки' }).click();

  await expect(adminTile.getByRole('alert')).toHaveText(
    'Сервис разметки Cloudflare временно недоступен',
    { timeout: 15_000 },
  );
});
