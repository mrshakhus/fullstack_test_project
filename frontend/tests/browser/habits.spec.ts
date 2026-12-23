import { expect, test } from '@playwright/test';
import type { HabitListRead, HabitRead } from '../../src/shared/api/generated/types.gen';
import { shiftDay } from '../../src/shared/lib/calendar-date';
import { emptyNews, newsPath } from './news-fixtures';

const habit: HabitRead = { id: '98b102b8-b06a-45b5-9765-d4017fb48b0e', name: 'Читать десять минут' };
const anotherHabit: HabitRead = { id: '98b102b8-b06a-45b5-9765-d4017fb48b0f', name: 'Разминка' };
const completions = `/api/habits/${habit.id}/completions`;
const today = '2026-03-01';
const previous = '2026-02-28';
const newsCall = `GET ${newsPath}`;

function pauseResponse() {
  let release: (() => void) | undefined;
  const wait = new Promise<void>((resolve) => { release = resolve; });
  return { wait, release: () => release?.() };
}

test.use({ timezoneId: 'America/Los_Angeles' });

for (const width of [320, 1280]) {
  test(`календарь, повтор отметки и поздний ответ, экран ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
    const session = pauseResponse();
    const deletion = pauseResponse();
    const calls: string[] = [];
    const mutations: string[] = [];
    const completedDates = new Set([today]);
    const datesInSelectedWeek = (day: string) => [...completedDates]
      .filter((completedDay) => completedDay >= shiftDay(day, -6) && completedDay <= day).sort();

    await page.route('/api/**', async (route) => {
      const request = route.request();
      const { pathname, search, searchParams } = new URL(request.url());
      const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
      calls.push(call);
      if (call === 'POST /api/guest-session') {
        await session.wait;
        await route.fulfill({ status: 204 });
      } else if (call === newsCall) {
        await route.fulfill({ json: emptyNews });
      } else if (call === 'GET /api/profile') {
        await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
      } else if (call === 'GET /api/habits') {
        const date = searchParams.get('date');
        expect([today, previous]).toContain(date);
        const items = [
          { ...habit, completed: completedDates.has(date ?? ''), completed_dates: datesInSelectedWeek(date ?? today) },
          { ...anotherHabit, completed: false, completed_dates: [] },
        ];
        await route.fulfill({ json: { date, items, next_offset: null } });
      } else if (call === `GET ${completions}` || call === `GET /api/habits/${anotherHabit.id}/completions`) {
        const to = searchParams.get('to_date') ?? '';
        expect([today, previous]).toContain(to);
        const dates = call === `GET ${completions}` && completedDates.has(to) ? [to] : [];
        await route.fulfill({ json: { completed_dates: dates } });
      } else if (call === `PUT ${completions}/${previous}`) {
        mutations.push(call);
        expect(request.postData()).toBeNull();
        if (mutations.length === 1) {
          await route.fulfill({ status: 500 });
        } else {
          completedDates.add(previous);
          await route.fulfill({ status: 204 });
        }
      } else if (call === `DELETE ${completions}/${previous}`) {
        mutations.push(call);
        expect(request.postData()).toBeNull();
        await deletion.wait;
        completedDates.delete(previous);
        await route.fulfill({ status: 204 });
      } else {
        await route.abort();
      }
    });

    await page.goto('/');
    const day = page.getByLabel('Выбранная дата');
    await expect(day).toHaveValue(today);
    await expect(page.getByRole('status').filter({ hasText: 'Открываем гостевую сессию…' })).toBeVisible();
    await expect.poll(() => [...calls].sort()).toEqual([newsCall, 'POST /api/guest-session']);
    session.release();

    const calendar = page.getByRole('region', { name: 'Календарь' });
    const habits = page.getByRole('region', { name: 'Привычки' });
    const profile = page.getByRole('region', { name: 'Гостевой профиль' });
    const checkbox = habits.getByRole('checkbox', { name: habit.name });
    const weekFor = (name: string, count: number) => habits.getByRole('img', {
      name: `Отметки за неделю: ${name} — выполнено ${count} из 7`,
    });
    await expect(profile.getByLabel('Дата рождения')).toHaveValue('');
    await expect(checkbox).toBeChecked();
    await expect(weekFor(habit.name, 1)).toBeVisible();
    await expect(weekFor(habit.name, 1).locator('[data-completed="true"]')).toHaveCount(1);
    await expect(weekFor(habit.name, 1).locator('[data-selected="true"][data-completed="true"]')).toHaveCount(1);
    await expect(weekFor(habit.name, 1).locator('[data-selected="true"]')).toHaveCSS('outline-style', 'solid');
    await expect(weekFor(habit.name, 1).locator('[data-selected="true"]')).toHaveCSS('outline-color', 'rgb(9, 92, 161)');
    await expect(weekFor(anotherHabit.name, 0)).toBeVisible();
    await expect(weekFor(anotherHabit.name, 0).locator('[data-completed="true"]')).toHaveCount(0);
    const profileBox = await profile.boundingBox();
    const calendarBox = await calendar.boundingBox();
    const habitsBox = await habits.boundingBox();
    expect(profileBox).not.toBeNull();
    expect(calendarBox).not.toBeNull();
    expect(habitsBox).not.toBeNull();
    if (profileBox && calendarBox && habitsBox) {
      expect(calendarBox.y).toBeGreaterThan(profileBox.y + profileBox.height);
      expect(habitsBox.y).toBeGreaterThan(profileBox.y + profileBox.height);
      if (width === 320) expect(habitsBox.y).toBeGreaterThan(calendarBox.y + calendarBox.height);
      else expect(habitsBox.x).toBeGreaterThan(calendarBox.x + calendarBox.width);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

    await profile.getByRole('button', { name: 'Сохранить профиль' }).press('Tab');
    await expect(day).toBeFocused();
    const previousDay = calendar.getByRole('button', { name: 'Предыдущий день' });
    await previousDay.focus();
    await page.keyboard.press('Enter');
    await expect(day).toHaveValue(previous);
    await expect(checkbox).toBeVisible();
    await expect(checkbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0)).toBeVisible();
    await expect(weekFor(habit.name, 0).locator('[data-completed="true"]')).toHaveCount(0);

    for (const control of [
      calendar.getByRole('button', { name: 'Сегодня' }),
      calendar.getByRole('button', { name: 'Следующий день' }),
      habits.getByLabel('Название привычки'),
      habits.getByRole('button', { name: 'Добавить привычку' }),
      checkbox,
    ]) {
      await page.keyboard.press('Tab');
      await expect(control).toBeFocused();
      await expect(control).toHaveCSS('outline-style', 'solid');
    }

    await page.keyboard.press('Space');
    await expect(habits.getByRole('alert')).toHaveText('Не удалось изменить отметку. Повторите действие.');
    await expect(checkbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0).locator('[data-completed="true"]')).toHaveCount(0);
    await expect(checkbox).toBeFocused();
    await page.keyboard.press('Space');
    await expect(checkbox).toBeChecked();
    await expect(weekFor(habit.name, 1).locator('[data-selected="true"][data-completed="true"]')).toHaveCount(1);
    await expect(habits.getByRole('alert')).toHaveCount(0);

    await page.keyboard.press('Space');
    await expect(habits.getByText('Сохраняем отметку…')).toBeVisible();
    await expect(checkbox).toBeChecked();
    await calendar.getByRole('button', { name: 'Сегодня' }).click();
    await expect(day).toHaveValue(today);
    await expect(checkbox).toBeChecked();
    const deleted = page.waitForResponse((response) => response.request().method() === 'DELETE');
    deletion.release();
    const response = await deleted;
    expect(response.status()).toBe(204);
    await response.finished();
    await expect(checkbox).toBeChecked();
    await previousDay.click();
    await expect(checkbox).toBeVisible();
    await expect(checkbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0).locator('[data-completed="true"]')).toHaveCount(0);
    await calendar.getByRole('button', { name: 'Сегодня' }).click();
    await expect(checkbox).toBeChecked();
    await expect(weekFor(habit.name, 1).locator('[data-completed="true"]')).toHaveCount(1);
    expect(mutations).toEqual([`PUT ${completions}/${previous}`, `PUT ${completions}/${previous}`, `DELETE ${completions}/${previous}`]);
    expect(calls.filter((call) => call === 'POST /api/guest-session')).toHaveLength(1);

    const firstHistory = habits.getByRole('button', { name: `История: ${habit.name}` });
    const secondHistory = habits.getByRole('button', { name: `История: ${anotherHabit.name}` });
    await page.mouse.move(0, 0);
    await expect(firstHistory).toHaveText('▾');
    await firstHistory.press('Enter');
    await expect(firstHistory).toHaveText('▴');
    await expect(firstHistory).toHaveCSS('background-color', 'rgb(28, 96, 69)');
    await expect(secondHistory).toHaveText('▾');

    await secondHistory.press('Enter');
    await expect(secondHistory).toHaveText('▴');
    await expect(firstHistory).toHaveText('▾');
    await expect(firstHistory).toHaveCSS('background-color', 'rgb(242, 247, 243)');

    await previousDay.press('Enter');
    await expect(day).toHaveValue(previous);
    await expect(secondHistory).toHaveCSS('background-color', 'rgb(28, 96, 69)');
    await habits.getByRole('button', { name: 'Закрыть историю' }).press('Enter');
    await expect(secondHistory).toHaveText('▾');
    await expect(secondHistory).toHaveCSS('background-color', 'rgb(242, 247, 243)');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test('создание требует валидного имени и ручного повтора; страницы списка и история загружаются отдельно', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
  const firstHistory = pauseResponse();
  const posted: unknown[] = [];
  let historyRequests = 0;
  let todayCompleted = false;
  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    if (call === 'POST /api/guest-session') {
      await route.fulfill({ status: 204 });
    } else if (call === newsCall) {
      await route.fulfill({ json: emptyNews });
    } else if (call === 'GET /api/profile') {
      await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
    } else if (call === 'POST /api/habits') {
      posted.push(request.postDataJSON());
      if (posted.length === 1) await route.fulfill({ status: 500 });
      else await route.fulfill({ status: 201, json: habit });
    } else if (call === 'GET /api/habits') {
      const date = searchParams.get('date') ?? '';
      expect([today, previous]).toContain(date);
      const offset = searchParams.get('offset');
      expect([null, '50']).toContain(offset);
      const result: HabitListRead = { date, items: [], next_offset: null };
      if (offset === null) {
        result.items = Array.from({ length: 50 }, (_, index) => ({
          id: String(index), name: `Привычка ${index + 1}`, completed: false, completed_dates: [],
        }));
        result.next_offset = posted.length > 1 ? 50 : null;
      } else if (offset === '50') {
        result.items = [{
          ...habit,
          completed: date === today && todayCompleted,
          completed_dates: date === today && todayCompleted ? [today] : [],
        }];
      }
      await route.fulfill({ json: result });
    } else if (call === `PUT ${completions}/${today}`) {
      todayCompleted = true;
      await route.fulfill({ status: 204 });
    } else if (call === `GET ${completions}`) {
      const to = searchParams.get('to_date');
      const from = searchParams.get('from_date');
      if (to === previous) {
        expect(from).toBe('2026-02-22');
        await route.fulfill({ json: { completed_dates: ['2026-02-22'] } });
      } else {
        expect(to).toBe(today);
        expect(from).toBe('2026-02-23');
        historyRequests += 1;
        if (historyRequests === 1) {
          await firstHistory.wait;
          await route.fulfill({ status: 500 });
        } else {
          await route.fulfill({ json: { completed_dates: todayCompleted ? [today] : [] } });
        }
      }
    } else {
      await route.abort();
    }
  });

  await page.goto('/');
  const habits = page.getByRole('region', { name: 'Привычки' });
  const name = habits.getByLabel('Название привычки');
  const add = habits.getByRole('button', { name: 'Добавить привычку' });
  const alert = habits.getByRole('alert');
  const firstRow = habits.getByRole('checkbox', { name: 'Привычка 1', exact: true });
  await expect(firstRow).toBeVisible();
  for (const invalid of ['   ', 'я'.repeat(101)]) {
    await name.fill(invalid);
    await add.click();
    await expect(alert).toContainText('от 1 до 100 символов');
  }
  expect(posted).toEqual([]);
  const draft = `  ${habit.name}  `;
  await name.fill(draft);
  await add.click();
  await expect(alert).toContainText('Не удалось добавить привычку');
  await expect(name).toHaveValue(draft);
  expect(posted).toEqual([{ name: habit.name }]);
  await add.click();
  await expect(habits.getByText(`Привычка «${habit.name}» добавлена.`)).toBeVisible();
  await expect(name).toHaveValue('');
  expect(posted).toEqual([{ name: habit.name }, { name: habit.name }]);
  await habits.getByRole('button', { name: 'Показать ещё' }).click();
  await expect(habits.getByRole('checkbox', { name: habit.name })).toBeVisible();
  await expect(firstRow).toBeVisible();
  await expect(habits.getByRole('button', { name: 'Показать ещё' })).toHaveCount(0);

  const historyName = `История: ${habit.name}`;
  await habits.getByRole('button', { name: historyName }).click();
  const history = habits.getByRole('region', { name: historyName });
  await expect(history.getByRole('status')).toHaveText('Загружаем историю…');
  firstHistory.release();
  await expect(history.getByRole('alert')).toHaveText('Не удалось загрузить историю.');
  await history.getByRole('button', { name: 'Повторить загрузку истории' }).click();
  await expect(history.getByText('За этот период отметок нет.')).toBeVisible();
  await habits.getByRole('checkbox', { name: habit.name }).click();
  await expect(history.getByRole('listitem')).toHaveText('1 марта 2026 г.');

  const prevButton = page.getByRole('button', { name: 'Предыдущий день' });
  await prevButton.press('Enter');
  await expect(page.getByLabel('Выбранная дата')).toHaveValue(previous);
  await expect(habits.getByRole('checkbox', { name: habit.name })).toHaveCount(0);
  await expect(history.getByRole('listitem')).toHaveText('22 февраля 2026 г.');
  await expect(prevButton).toBeFocused();
  await history.getByRole('button', { name: 'Закрыть историю' }).press('Enter');
  await expect(history).toHaveCount(0);
  await expect(habits.getByRole('heading', { name: 'Привычки' })).toBeFocused();
});
