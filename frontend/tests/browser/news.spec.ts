import { expect, test, type Page, type Route } from '@playwright/test';
import type { NewsItem, NewsRead } from '../../src/shared/api/generated/types.gen';
import { emptyNews } from './news-fixtures';

const first: NewsItem = {
  title: 'What scientists learned about the ocean and the life it supports',
  url: 'https://www.sciencedaily.com/releases/2026/03/first.htm',
  source: 'Science Daily',
  published_at: '2026-03-02T00:30:00Z',
  topics: ['science', 'health'],
};
const second: NewsItem = {
  title: 'A new instrument for space exploration',
  url: 'https://www.nasa.gov/technology/second/',
  source: 'NASA',
  published_at: '2026-03-01T22:00:00Z',
  topics: ['technology'],
};
const partialFeeds: NewsRead['feeds'] = emptyNews.feeds.map((feed) => (
  feed.topic === 'technology' ? { ...feed, status: 'unavailable' } : feed
));

function pauseResponse() {
  let release: (() => void) | undefined;
  const wait = new Promise<void>((resolve) => { release = resolve; });
  return { wait, release: () => release?.() };
}

async function stubApi(page: Page, news: (route: Route) => Promise<void>, options: {
  sessionStatus?: number;
  sessionGate?: Promise<void>;
} = {}) {
  const newsRequests: string[] = [];
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    switch (`${request.method()} ${pathname}`) {
      case 'GET /api/news':
        newsRequests.push(pathname + search);
        expect(search).toBe('');
        expect(request.postData()).toBeNull();
        await news(route);
        break;
      case 'POST /api/guest-session':
        await options.sessionGate;
        await route.fulfill({ status: options.sessionStatus ?? 204 });
        break;
      case 'GET /api/profile':
        await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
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

for (const width of [320, 1280]) {
  test(`ссылки, метаданные и клавиатура, экран ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const requests = await stubApi(page, (route) => route.fulfill({ json: {
      ...emptyNews, items: [first, second],
    } satisfies NewsRead }));
    await page.route(first.url, (route) => route.fulfill({ body: 'Article' }));
    await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
    await page.goto('/');

    const tile = page.getByRole('region', { name: 'Новости' });
    const stories = tile.getByRole('list', { name: 'Статьи' });
    const links = stories.getByRole('link');
    await expect(links).toHaveText([first.title, second.title]);
    await expect(links.nth(0)).toHaveAttribute('href', first.url);
    await expect(links.nth(1)).toHaveAttribute('href', second.url);
    await expect(stories.getByRole('listitem').nth(0)).toContainText('Science Daily · 1 марта 2026 г. · Наука, Здоровье');
    await expect(stories.getByRole('listitem').nth(1)).toContainText('NASA · 1 марта 2026 г. · Технологии');
    await expect(stories.getByRole('time').first()).toHaveAttribute('datetime', first.published_at);
    await expect(page.getByLabel('Дата рождения')).toHaveValue('');

    const calendar = page.getByRole('region', { name: 'Календарь' });
    const habits = page.getByRole('region', { name: 'Привычки' });
    await expect(habits.getByText('Пока нет привычек', { exact: false })).toBeVisible();
    const calendarBox = await calendar.boundingBox();
    const habitsBox = await habits.boundingBox();
    const newsBox = await tile.boundingBox();
    if (!calendarBox || !habitsBox || !newsBox) throw new Error('Плитка не отображается');
    expect(newsBox.y).toBeGreaterThan(Math.max(calendarBox.y + calendarBox.height, habitsBox.y + habitsBox.height));
    expect(newsBox.x).toBeCloseTo(calendarBox.x, 0);
    expect(newsBox.x + newsBox.width).toBeCloseTo(habitsBox.x + habitsBox.width, 0);
    if (width === 320) expect(newsBox.width).toBeCloseTo(calendarBox.width, 0);
    else expect(newsBox.width).toBeGreaterThan(calendarBox.width + habitsBox.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

    const habitsAfterDateChange = page.waitForResponse((response) => {
      const { pathname, searchParams } = new URL(response.url());
      return pathname === '/api/habits' && searchParams.get('date') === '2026-02-28';
    });
    await calendar.getByRole('button', { name: 'Предыдущий день' }).click();
    expect((await habitsAfterDateChange).status()).toBe(200);
    await expect(page.getByLabel('Выбранная дата')).toHaveValue('2026-02-28');
    await expect(links).toHaveText([first.title, second.title]);
    expect(requests).toEqual(['/api/news']);

    await habits.getByRole('button', { name: 'Добавить привычку' }).press('Tab');
    await expect(links.first()).toBeFocused();
    await expect(links.first()).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Tab');
    await expect(links.nth(1)).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await page.keyboard.press('Enter');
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
  expect(requests).toEqual(['/api/news']);
});

const successfulResponses = [
  { label: 'все ленты пусты', items: [], feeds: emptyNews.feeds, message: 'Пока нет новостей.' },
  { label: 'частичный сбой и нет статей', items: [], feeds: partialFeeds, message: 'В доступных лентах пока нет новостей.' },
  { label: 'частичный сбой со статьями', items: [first], feeds: partialFeeds, message: '' },
];

for (const { label, items, feeds, message } of successfulResponses) {
  test(`ответ 200: ${label}`, async ({ page }) => {
    await stubApi(page, (route) => route.fulfill({ json: { items, feeds } satisfies NewsRead }));
    await page.goto('/');
    const tile = page.getByRole('region', { name: 'Новости' });
    if (message) await expect(tile.getByRole('status')).toContainText(message);
    if (items.length) await expect(tile.getByRole('link')).toHaveText(first.title);
    else await expect(tile.getByRole('link')).toHaveCount(0);
    const warning = tile.getByText('NASA — Технологии');
    if (feeds === partialFeeds) await expect(warning).toBeVisible();
    else await expect(warning).toHaveCount(0);
    await expect(tile.getByRole('alert')).toHaveCount(0);
    await expect(tile.getByRole('button', { name: 'Повторить' })).toHaveCount(0);
  });
}

test('ответ 503 показывает недоступные ленты, повтор возвращает статьи', async ({ page }) => {
  const retryResponse = pauseResponse();
  let attempt = 0;
  const requests = await stubApi(page, async (route) => {
    attempt += 1;
    if (attempt === 1) {
      const feeds = emptyNews.feeds.map((feed) => ({ ...feed, status: 'unavailable' as const }));
      await route.fulfill({ status: 503, json: { items: [], feeds } satisfies NewsRead });
    } else {
      await retryResponse.wait;
      await route.fulfill({ json: { ...emptyNews, items: [first] } });
    }
  });
  await page.goto('/');
  const tile = page.getByRole('region', { name: 'Новости' });
  const retry = tile.getByRole('button', { name: 'Повторить' });
  await expect(tile.getByRole('alert')).toHaveText('Не удалось загрузить новости.');
  await expect(tile.getByRole('listitem')).toHaveText(['Science Daily — Наука', 'Science Daily — Здоровье', 'NASA — Технологии']);
  await expect(tile.getByRole('link')).toHaveCount(0);
  await retry.press('Enter');
  await expect(tile.getByRole('status')).toHaveText('Загружаем новости…');
  await expect(tile.getByRole('heading', { name: 'Новости' })).toBeFocused();
  retryResponse.release();
  await expect(tile.getByRole('link')).toHaveText(first.title);
  await expect(tile.getByRole('alert')).toHaveCount(0);
  await expect(tile.getByText('Недоступные ленты:')).toHaveCount(0);
  await expect(retry).toHaveCount(0);
  expect(requests).toEqual(['/api/news', '/api/news']);
});

const failures: { label: string; respond: (route: Route) => Promise<void> }[] = [
  { label: 'сетевой сбой', respond: (route) => route.abort('failed') },
  { label: 'некорректный JSON при 503', respond: (route) => route.fulfill({ status: 503, body: '<html>' }) },
  { label: 'неизвестный статус ленты', respond: (route) => route.fulfill({ json: {
    ...emptyNews, feeds: [{ ...emptyNews.feeds[0], status: 'unknown' }],
  } }) },
  { label: 'ссылка без HTTPS', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [{ ...first, url: 'http://www.sciencedaily.com/releases/2026/03/first.htm' }],
  } }) },
  { label: 'некорректная дата статьи', respond: (route) => route.fulfill({ json: {
    ...emptyNews, items: [{ ...first, published_at: '2026-02-30T00:30:00Z' }],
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
    await expect(tile.getByText('Недоступные ленты:')).toHaveCount(0);
  });
}
