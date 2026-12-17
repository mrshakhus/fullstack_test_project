import { expect, test, type Page } from '@playwright/test';
import { emptyNews, newsCandidatesPath } from './news-fixtures';

const today = '2026-03-01';
const yesterday = '2026-02-28';
const storageKey = 'dayspace:dice-rolls';

test.use({ timezoneId: 'Europe/Moscow' });

async function openDashboard(page: Page, sessionStatus = 204) {
  const calls: string[] = [];
  await page.clock.setFixedTime(new Date('2026-03-01T10:00:00Z'));
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    calls.push(call);
    switch (call) {
      case 'POST /api/guest-session':
        await route.fulfill({ status: sessionStatus });
        break;
      case 'GET /api/profile':
        await route.fulfill({ status: 404 });
        break;
      case 'GET /api/habits':
        await route.fulfill({ json: { date: searchParams.get('date'), items: [], next_offset: null } });
        break;
      case `GET ${newsCandidatesPath}`:
        await route.fulfill({ json: emptyNews });
        break;
      default:
        await route.abort();
    }
  });
  await page.goto('/');
  return calls;
}

async function fixRandom(page: Page, value: number) {
  await page.evaluate((sample) => { Math.random = () => sample; }, value);
}

test('кубик показывает грань только после действия и хранит последний бросок отдельно по датам', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const calls = await openDashboard(page);
  const tile = page.getByRole('region', { name: 'Кубик' });
  const day = page.getByLabel('Выбранная дата');
  const result = tile.getByRole('status');
  const initialRoll = tile.getByRole('button', { name: 'Бросить кубик', exact: true });
  const rollAgain = tile.getByRole('button', { name: 'Бросить ещё раз' });

  await expect(day).toHaveValue(today);
  await expect(tile.getByRole('img', { name: 'Кубик ещё не брошен' })).toHaveText('?');
  await expect(result).toBeEmpty();
  await expect(initialRoll).toBeVisible();
  await expect(page.getByLabel('Дата рождения')).toHaveValue('');
  await expect(page.getByRole('region', { name: 'Новости' }).getByText('Пока нет новостей.')).toBeVisible();
  const callsBeforeRoll = calls.filter((call) => call.startsWith('GET /api/news') || call === 'GET /api/profile');

  await fixRandom(page, 0.99999);
  await initialRoll.press('Enter');
  const six = tile.getByRole('img', { name: 'Грань кубика: 6' });
  await expect(six).toBeVisible();
  await expect(result).toHaveText('Выпало: 6');
  await expect(rollAgain).toBeFocused();
  expect(await six.evaluate((element) => element.getAnimations().length)).toBe(0);

  await fixRandom(page, 0);
  await rollAgain.press('Space');
  await expect(result).toHaveText('Выпало: 1');
  await rollAgain.press('Enter');
  await expect(result).toHaveText('Выпало: 1');

  await day.fill(yesterday);
  await expect(tile.getByRole('time')).toHaveAttribute('datetime', yesterday);
  await expect(result).toBeEmpty();
  await fixRandom(page, 0.5);
  await initialRoll.click();
  await expect(result).toHaveText('Выпало: 4');
  await day.fill(today);
  await expect(result).toHaveText('Выпало: 1');
  expect(calls.filter((call) => call.startsWith('GET /api/news') || call === 'GET /api/profile')).toEqual(callsBeforeRoll);

  await page.reload();
  await expect(day).toHaveValue(today);
  await expect(result).toHaveText('Выпало: 1');
  await day.fill(yesterday);
  await expect(result).toHaveText('Выпало: 4');
});

test('без гостевой сессии и доступа к хранилищу бросок остаётся доступен', async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', {
      get() { throw new DOMException('Storage blocked', 'SecurityError'); },
    });
  });
  const calls = await openDashboard(page, 500);
  const tile = page.getByRole('region', { name: 'Кубик' });
  const result = tile.getByRole('status');
  await expect(page.getByRole('alert')).toHaveText('Не удалось открыть гостевую сессию.');
  await expect(tile.getByText('Не удалось сохранить броски в браузере.', { exact: false })).toBeVisible();
  await fixRandom(page, 0.2);
  await tile.getByRole('button', { name: 'Бросить кубик' }).click();
  await expect(result).toHaveText('Выпало: 2');

  const day = page.getByLabel('Выбранная дата');
  await day.fill(yesterday);
  await expect(result).toBeEmpty();
  await day.fill(today);
  await expect(result).toHaveText('Выпало: 2');
  expect(calls).not.toContain('GET /api/profile');

  await page.reload();
  await expect(result).toBeEmpty();
});

test('кубик не показывает сохранённое число вне диапазона', async ({ page }) => {
  await page.addInitScript(({ key, date }) => {
    window.localStorage.setItem(key, JSON.stringify({ [date]: 42 }));
  }, { key: storageKey, date: today });
  await openDashboard(page);
  const tile = page.getByRole('region', { name: 'Кубик' });
  await expect(tile.getByRole('status')).toBeEmpty();
  await expect(tile.getByRole('img', { name: 'Кубик ещё не брошен' })).toBeVisible();
  await fixRandom(page, 0.7);
  await tile.getByRole('button', { name: 'Бросить кубик' }).click();
  await expect(tile.getByRole('status')).toHaveText('Выпало: 5');
});
