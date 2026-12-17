import { expect, test, type Page } from '@playwright/test';
import { emptyNews, newsCandidatesPath } from './news-fixtures';

const today = '2026-03-01';
const yesterday = '2026-02-28';
const earlier = '2026-02-27';

test.use({ timezoneId: 'Europe/Moscow' });

async function openDashboard(page: Page, sessionStatus = 204) {
  await page.clock.setFixedTime(new Date('2026-03-01T10:00:00Z'));
  await page.addInitScript(() => { Math.random = () => 0; });
  const unexpectedRequests: string[] = [];
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    switch (call) {
      case 'POST /api/guest-session':
        await route.fulfill({ status: sessionStatus });
        break;
      case 'GET /api/profile':
        await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
        break;
      case 'GET /api/habits':
        await route.fulfill({ json: { date: searchParams.get('date'), items: [], next_offset: null } });
        break;
      case `GET ${newsCandidatesPath}`:
        await route.fulfill({ json: emptyNews });
        break;
      default:
        unexpectedRequests.push(call);
        await route.abort();
    }
  });
  await page.goto('/');
  return unexpectedRequests;
}

test('Таро открывает только выбранную карту и восстанавливает выбор по датам', async ({ page }) => {
  const unexpectedRequests = await openDashboard(page);
  const tarot = page.getByRole('region', { name: 'Таро' });
  const cards = tarot.getByRole('button', { name: /^Открыть карту \d$/ });
  const result = tarot.getByRole('status');
  const date = page.getByLabel('Выбранная дата');
  await expect(page.getByLabel('Дата рождения')).toHaveValue('');
  await expect(date).toHaveValue(today);
  await expect(tarot.getByText('Это игра, а не предсказание.', { exact: false })).toBeVisible();
  await expect(cards).toHaveCount(3);
  await expect(result).toBeEmpty();
  await expect(tarot.getByRole('heading', { level: 3 })).toHaveCount(0);

  await cards.nth(1).press('Enter');
  await expect(cards).toHaveCount(0);
  await expect(result.getByRole('heading', { name: 'Маг' })).toBeVisible();
  await expect(result).toContainText('Вспомните один навык');
  await expect(tarot.getByRole('heading', { name: 'Таро' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(result.getByRole('heading')).toHaveText('Маг');

  // При фиксированной случайности проверяем, что три позиции дают разные карты.
  await date.fill(yesterday);
  await expect(tarot.getByRole('time')).toHaveAttribute('datetime', yesterday);
  await expect(result).toBeEmpty();
  await cards.nth(0).click();
  await expect(result.getByRole('heading')).toHaveText('Шут');
  await date.fill(earlier);
  await cards.nth(2).click();
  await expect(result.getByRole('heading')).toHaveText('Верховная Жрица');
  await date.fill(today);
  await expect(result.getByRole('heading')).toHaveText('Маг');
  await expect(cards).toHaveCount(0);

  await page.reload();
  for (const [day, name] of [[today, 'Маг'], [yesterday, 'Шут'], [earlier, 'Верховная Жрица']]) {
    await date.fill(day);
    await expect(result.getByRole('heading')).toHaveText(name);
    await expect(cards).toHaveCount(0);
  }
  expect(unexpectedRequests).toEqual([]);
});

test('Таро работает без гостевой сессии, а при ошибке записи помнит выбор до перезагрузки', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.addInitScript(() => {
    Storage.prototype.setItem = () => { throw new DOMException('Storage blocked', 'QuotaExceededError'); };
  });
  await openDashboard(page, 500);
  await expect(page.getByRole('alert')).toHaveText('Не удалось открыть гостевую сессию.');
  await expect(page.getByRole('region', { name: 'Привычки' })).toHaveCount(0);
  const tarot = page.getByRole('region', { name: 'Таро' });
  const dice = page.getByRole('region', { name: 'Кубик' });
  const calendar = page.getByRole('region', { name: 'Календарь' });
  const news = page.getByRole('region', { name: 'Новости' });
  const [calendarBox, diceBox, tarotBox, newsBox] = await Promise.all(
    [calendar, dice, tarot, news].map((tile) => tile.boundingBox()),
  );
  if (!calendarBox || !diceBox || !tarotBox || !newsBox) throw new Error('Плитка не отображается');
  expect(diceBox.y).toBeGreaterThan(calendarBox.y + calendarBox.height);
  expect(tarotBox.y).toBeCloseTo(diceBox.y, 0);
  expect(tarotBox.x).toBeGreaterThan(diceBox.x + diceBox.width);
  expect(newsBox.y).toBeGreaterThan(Math.max(diceBox.y + diceBox.height, tarotBox.y + tarotBox.height));

  const warning = tarot.getByText('Не удалось сохранить выбор в браузере.', { exact: false });
  const date = page.getByLabel('Выбранная дата');
  const cards = tarot.getByRole('button', { name: /^Открыть карту \d$/ });
  const chosen = tarot.getByRole('heading', { name: 'Шут' });
  await expect(warning).toHaveCount(0);
  await cards.first().click();
  await expect(chosen).toBeVisible();
  await expect(warning).toBeVisible();
  await date.fill(yesterday);
  await expect(cards).toHaveCount(3);
  await date.fill(today);
  await expect(chosen).toBeVisible();
  await expect(cards).toHaveCount(0);

  await page.reload();
  await expect(cards).toHaveCount(3);
  await expect(chosen).toHaveCount(0);
});
