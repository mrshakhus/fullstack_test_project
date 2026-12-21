import { expect, test, type Page, type Route } from '@playwright/test';
import type { ProfileRead } from '../../src/shared/api/generated/types.gen';
import { emptyNews, newsPath } from './news-fixtures';

const taurusProfile: ProfileRead = {
  birth_date: '2000-05-01', interests: ['physics_and_chemistry'], zodiac_sign: 'taurus', age: 25,
};
const ariesProfile: ProfileRead = {
  ...taurusProfile, birth_date: '2000-04-01', zodiac_sign: 'aries',
};
const newsCall = `GET ${newsPath}`;

async function stubApi(page: Page, profile: (route: Route) => Promise<void>, sessionStatus = 204) {
  const calls: string[] = [];
  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    calls.push(call);
    switch (call) {
      case 'POST /api/guest-session':
        await route.fulfill({ status: sessionStatus });
        break;
      case newsCall:
        await route.fulfill({ json: emptyNews });
        break;
      case 'GET /api/profile':
      case 'PUT /api/profile':
        await profile(route);
        break;
      case 'GET /api/habits':
        await route.fulfill({ json: { date: searchParams.get('date'), items: [], next_offset: null } });
        break;
      default:
        await route.abort();
    }
  });
  await page.clock.setFixedTime(new Date('2026-02-02T00:30:00Z'));
  return calls;
}

test.use({ timezoneId: 'America/Los_Angeles' });

for (const width of [320, 1280]) {
  test(`установка без профиля и раскладка плитки на ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const calls = await stubApi(page, (route) => route.fulfill({ status: 404 }));
    await page.goto('/');

    const tile = page.getByRole('region', { name: 'Развлекательные тексты' });
    const affirmation = tile.getByRole('region', { name: 'Установка дня' });
    const horoscope = tile.getByRole('region', { name: 'Гороскоп' });
    const day = page.getByLabel('Выбранная дата');
    const date = tile.getByRole('time');
    await expect(date).toHaveText('1 февраля 2026 г.');
    await expect(tile.getByText('На этот день', { exact: true })).toHaveCount(0);
    await expect(tile.getByText('Для развлечения', { exact: true })).toBeVisible();
    await expect(horoscope.getByText('Сохраните дату рождения в гостевом профиле.')).toBeVisible();
    const februaryText = await affirmation.getByRole('paragraph').innerText();

    await day.fill('2026-01-01');
    await expect(affirmation.getByRole('paragraph')).not.toHaveText(februaryText);
    const januaryText = await affirmation.getByRole('paragraph').innerText();
    await day.fill('2026-01-31');
    await expect(affirmation.getByRole('paragraph')).not.toHaveText(januaryText);
    await page.getByRole('button', { name: 'Следующий день' }).press('Enter');
    await expect(date).toHaveAttribute('datetime', '2026-02-01');
    await expect(affirmation.getByRole('paragraph')).toHaveText(februaryText);
    await day.fill('2026-01-02');
    await expect(affirmation.getByRole('paragraph')).toHaveText(februaryText);
    await day.fill('2026-12-02');
    const decemberText = await affirmation.getByRole('paragraph').innerText();
    await day.fill('2027-01-01');
    await expect(affirmation.getByRole('paragraph')).toHaveText(decemberText);

    const heading = page.getByRole('heading', { name: 'DaySpace', exact: true, level: 1 });
    await expect(heading).toBeVisible();
    await expect(heading).toHaveCSS('font-size', width === 320 ? '28px' : '36px');
    await expect(page.getByText('Мой день', { exact: true })).toHaveCount(0);
    const header = page.locator('header').filter({ has: heading });
    const profile = page.getByRole('region', { name: 'Гостевой профиль' });
    const calendar = page.getByRole('region', { name: 'Календарь' });
    const habits = page.getByRole('region', { name: 'Привычки' });
    const news = page.getByRole('region', { name: 'Новости' });
    const boxes = await Promise.all(
      [header, tile, profile, calendar, habits, news, affirmation, horoscope].map((node) => node.boundingBox()),
    );
    const [headerBox, dailyBox, profileBox, calendarBox, habitsBox, newsBox, affirmationBox, horoscopeBox] = boxes;
    if (!headerBox || !dailyBox || !profileBox || !calendarBox || !habitsBox || !newsBox || !affirmationBox || !horoscopeBox) {
      throw new Error('Плитки не отображаются');
    }
    expect(headerBox.y + await page.evaluate(() => window.scrollY)).toBeLessThanOrEqual(width === 320 ? 10 : 20);
    expect(dailyBox.y).toBeGreaterThan(headerBox.y + headerBox.height);
    expect(profileBox.y).toBeGreaterThan(dailyBox.y + dailyBox.height);
    expect(calendarBox.y).toBeGreaterThan(profileBox.y + profileBox.height);
    expect(newsBox.y).toBeGreaterThan(Math.max(calendarBox.y + calendarBox.height, habitsBox.y + habitsBox.height));
    expect(dailyBox.width).toBeCloseTo(newsBox.width, 0);
    if (width === 320) expect(horoscopeBox.y).toBeGreaterThan(affirmationBox.y + affirmationBox.height);
    else {
      expect(horoscopeBox.y).toBeCloseTo(affirmationBox.y, 0);
      expect(horoscopeBox.x).toBeGreaterThan(affirmationBox.x + affirmationBox.width);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    expect(calls.filter((call) => call === 'GET /api/profile')).toHaveLength(1);
    expect(calls.filter((call) => call.startsWith('GET /api/news'))).toEqual([newsCall]);
  });
}

test('гороскоп меняется по дате и только после успешного сохранения нового знака', async ({ page }) => {
  let savedProfile: ProfileRead | null = null;
  let saves = 0;
  const calls = await stubApi(page, async (route) => {
    if (route.request().method() === 'GET') {
      if (savedProfile) await route.fulfill({ json: savedProfile });
      else await route.fulfill({ status: 404 });
    } else {
      saves += 1;
      if (saves === 2) await route.fulfill({ status: 500 });
      else {
        savedProfile = saves === 1 ? taurusProfile : ariesProfile;
        await route.fulfill({ status: saves === 1 ? 201 : 200, json: savedProfile });
      }
    }
  });
  await page.goto('/');

  const profile = page.getByRole('region', { name: 'Гостевой профиль' });
  const birthDate = profile.getByLabel('Дата рождения');
  const save = profile.getByRole('button', { name: 'Сохранить профиль' });
  const tile = page.getByRole('region', { name: 'Развлекательные тексты' });
  const horoscope = tile.getByRole('region', { name: 'Гороскоп' });
  const day = page.getByLabel('Выбранная дата');
  const date = tile.getByRole('time');
  await day.fill('2026-02-02');
  await birthDate.fill(taurusProfile.birth_date);
  await expect(horoscope.getByText('Сохраните дату рождения в гостевом профиле.')).toBeVisible();
  await save.click();
  const message = horoscope.getByRole('paragraph');
  const sign = message.getByText('Телец', { exact: true });
  await expect(message).toHaveText(/^Телец — \S/);
  await expect(sign).toHaveCSS('font-weight', '650');
  await expect(sign).toHaveCSS('color', 'rgb(22, 70, 50)');
  await expect(date).toHaveAttribute('datetime', '2026-02-02');
  const mondayText = await horoscope.innerText();
  const taurusMessage = (await message.innerText()).replace(/^Телец — /, '');
  await day.fill('2026-02-03');
  await expect(horoscope).not.toHaveText(mondayText, { useInnerText: true });
  const tuesdayText = await horoscope.innerText();
  await day.fill('2026-02-09');
  await expect(horoscope).toHaveText(tuesdayText, { useInnerText: true });
  await day.fill('2026-02-02');
  await expect(horoscope).toHaveText(mondayText, { useInnerText: true });

  await birthDate.fill(ariesProfile.birth_date);
  await expect(horoscope).toHaveText(mondayText, { useInnerText: true });
  await save.click();
  await expect(profile.getByRole('alert')).toContainText('Не удалось сохранить профиль');
  await expect(horoscope).toHaveText(mondayText, { useInnerText: true });
  await save.click();
  await expect(message).toHaveText(/^Овен — \S/);
  await expect(message).not.toContainText(taurusMessage);
  await expect(date).toHaveAttribute('datetime', '2026-02-02');
  const ariesText = await horoscope.innerText();

  expect(calls.filter((call) => call === 'GET /api/profile')).toHaveLength(1);
  await expect.poll(() => calls.filter((call) => call.startsWith('GET /api/news')).length).toBe(3);
  expect(calls.filter((call) => call.startsWith('GET /api/news'))).toEqual([newsCall, newsCall, newsCall]);
  await page.reload();
  await day.fill('2026-02-02');
  await expect(horoscope).toHaveText(ariesText, { useInnerText: true });
  expect(calls.filter((call) => call === 'GET /api/profile')).toHaveLength(2);
  await expect.poll(() => calls.filter((call) => call.startsWith('GET /api/news')).length).toBe(5);
  expect(calls.filter((call) => call.startsWith('GET /api/news')))
    .toEqual(Array.from({ length: 5 }, () => newsCall));
});

test('установка видна во время загрузки профиля и при её сбое', async ({ page }) => {
  let release: (() => void) | undefined;
  const pendingResponse = new Promise<void>((resolve) => { release = resolve; });
  let loads = 0;
  await stubApi(page, async (route) => {
    loads += 1;
    if (loads === 1) {
      await pendingResponse;
      await route.fulfill({ status: 500 });
    } else await route.fulfill({ json: taurusProfile });
  });
  await page.goto('/');

  const tile = page.getByRole('region', { name: 'Развлекательные тексты' });
  const affirmation = tile.getByRole('region', { name: 'Установка дня' });
  const horoscope = tile.getByRole('region', { name: 'Гороскоп' });
  await expect(affirmation.getByRole('paragraph')).not.toBeEmpty();
  await expect(horoscope.getByRole('status')).toHaveText('Ждём загрузки профиля…');
  release?.();
  await expect(horoscope.getByText('Гороскоп недоступен: не удалось загрузить профиль.')).toBeVisible();
  await expect(affirmation.getByRole('paragraph')).not.toBeEmpty();

  await page.getByRole('button', { name: 'Повторить загрузку' }).click();
  await expect(horoscope.getByText('Телец', { exact: true })).toBeVisible();
  expect(loads).toBe(2);
});

test('сбой гостевой сессии не мешает установке для выбранной даты', async ({ page }) => {
  const calls = await stubApi(page, (route) => route.abort(), 500);
  await page.goto('/');

  const tile = page.getByRole('region', { name: 'Развлекательные тексты' });
  await expect(page.getByRole('alert')).toHaveText('Не удалось открыть гостевую сессию.');
  await expect(tile.getByText('Гороскоп недоступен: не удалось загрузить профиль.')).toBeVisible();
  const affirmation = tile.getByRole('region', { name: 'Установка дня' }).getByRole('paragraph');
  await expect(affirmation).not.toBeEmpty();
  const text = await affirmation.innerText();
  await page.getByRole('button', { name: 'Следующий день' }).click();
  await expect(affirmation).not.toHaveText(text);
  expect(calls).not.toContain('GET /api/profile');
});
