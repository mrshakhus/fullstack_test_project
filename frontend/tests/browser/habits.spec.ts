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
    let deletedHabit = false;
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
          ...(deletedHabit ? [] : [{
            ...habit,
            completed: completedDates.has(date ?? ''),
            completed_dates: datesInSelectedWeek(date ?? today),
          }]),
          { ...anotherHabit, completed: false, completed_dates: [] },
        ];
        await route.fulfill({ json: { date, items, next_offset: null } });
      } else if (call === `GET ${completions}`) {
        const from = searchParams.get('from_date') ?? '';
        const to = searchParams.get('to_date') ?? '';
        const dates = [...completedDates].filter((day) => day >= from && day <= to).sort();
        await route.fulfill({ json: { completed_dates: dates } });
      } else if (call === `DELETE /api/habits/${habit.id}`) {
        deletedHabit = true;
        await route.fulfill({ status: 204 });
      } else if (call === `PUT ${completions}/${previous}`) {
        mutations.push(call);
        expect(request.postData()).toBeNull();
        if (mutations.length === 1) {
          await route.fulfill({ status: 500 });
        } else {
          completedDates.add(previous);
          await route.fulfill({ status: 204 });
        }
      } else if (call === `PUT /api/habits/${anotherHabit.id}/completions/${previous}`) {
        mutations.push(call);
        await route.fulfill({ status: 204 });
      } else if (call === `PUT ${completions}/2026-02-23`) {
        completedDates.add('2026-02-23');
        await route.fulfill({ status: 204 });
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
    const dayCheckbox = (name: string, label: string) => habits.getByRole('checkbox', {
      name: `${name}, ${label}`,
    });
    const todayCheckbox = dayCheckbox(habit.name, '1 марта 2026 г.');
    const previousCheckbox = dayCheckbox(habit.name, '28 февраля 2026 г.');
    const anotherPreviousCheckbox = dayCheckbox(anotherHabit.name, '28 февраля 2026 г.');
    const expandButton = habits.getByRole('button', { name: `Развернуть месяц: ${habit.name}` });
    const weekFor = (name: string, count: number) => habits.getByRole('group', {
      name: `Отметки за неделю: ${name} — выполнено ${count} из 7`,
    });
    await expect(profile.getByLabel('Дата рождения')).toHaveValue('');
    await expect(todayCheckbox).toBeChecked();
    await expect(previousCheckbox).not.toBeChecked();
    await expect(weekFor(habit.name, 1)).toBeVisible();
    await expect(weekFor(habit.name, 1).getByText('23', { exact: true })).toBeVisible();
    await expect(weekFor(habit.name, 1).getByText('1', { exact: true })).toBeVisible();
    await expect(weekFor(anotherHabit.name, 0)).toBeVisible();
    await expect(dayCheckbox(anotherHabit.name, '1 марта 2026 г.')).not.toBeChecked();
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
    const todayButtonBox = await calendar.getByRole('button', { name: 'Сегодня' }).boundingBox();
    const previousDayButtonBox = await calendar.getByRole('button', { name: 'Предыдущий день' }).boundingBox();
    expect(todayButtonBox).not.toBeNull();
    expect(previousDayButtonBox).not.toBeNull();
    if (todayButtonBox && previousDayButtonBox) {
      expect(todayButtonBox.y).toBeLessThan(previousDayButtonBox.y);
      expect(todayButtonBox.width).toBeGreaterThan(previousDayButtonBox.width);
    }
    const diceRegion = page.getByRole('region', { name: 'Кубик' });
    const diceDocumentY = () => diceRegion.evaluate(
      (element) => element.getBoundingClientRect().top + window.scrollY,
    );
    const diceY = await diceDocumentY();

    await profile.getByRole('button', { name: 'Сохранить профиль' }).press('Tab');
    await expect(day).toBeFocused();
    const previousDay = calendar.getByRole('button', { name: 'Предыдущий день' });
    await previousDay.focus();
    await page.keyboard.press('Enter');
    await expect(day).toHaveValue(previous);
    await expect(previousCheckbox).toBeVisible();
    await expect(previousCheckbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0)).toBeVisible();
    expect(await diceDocumentY()).toBe(diceY);

    for (const control of [
      calendar.getByRole('button', { name: 'Сегодня' }),
      calendar.getByRole('button', { name: 'Следующий день' }),
      habits.getByLabel('Название привычки'),
      habits.getByRole('button', { name: 'Добавить привычку' }),
      expandButton,
      dayCheckbox(habit.name, '22 февраля 2026 г.'),
    ]) {
      await page.keyboard.press('Tab');
      await expect(control).toBeFocused();
      await expect(control).toHaveCSS('outline-style', 'solid');
    }

    await previousCheckbox.focus();
    await page.keyboard.press('Space');
    await expect(habits.getByRole('alert')).toHaveText('Не удалось изменить отметку. Повторите действие.');
    await expect(previousCheckbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0)).toBeVisible();
    await expect(previousCheckbox).toBeFocused();
    await page.keyboard.press('Space');
    await expect(previousCheckbox).toBeChecked();
    await expect(weekFor(habit.name, 1)).toBeVisible();
    await expect(habits.getByRole('alert')).toHaveCount(0);

    await page.keyboard.press('Space');
    await expect(habits.getByText('Сохраняем отметку…')).toBeAttached();
    await expect(previousCheckbox).toBeChecked();
    await expect(previousCheckbox).toHaveAttribute('aria-disabled', 'true');
    await expect(previousCheckbox.locator('xpath=ancestor::label')).toHaveCSS('opacity', '1');
    await expect(anotherPreviousCheckbox).toHaveAttribute('aria-disabled', 'false');
    await anotherPreviousCheckbox.click();
    await expect(anotherPreviousCheckbox).toBeChecked();
    await calendar.getByRole('button', { name: 'Сегодня' }).click();
    await expect(day).toHaveValue(today);
    await expect(previousCheckbox).toBeVisible();
    await expect(previousCheckbox).toHaveAttribute('aria-disabled', 'true');
    expect(await diceDocumentY()).toBe(diceY);
    const deleted = page.waitForResponse((response) => response.request().method() === 'DELETE');
    deletion.release();
    const response = await deleted;
    expect(response.status()).toBe(204);
    await response.finished();
    await expect(todayCheckbox).toBeChecked();
    await previousDay.click();
    await expect(previousCheckbox).toBeVisible();
    await expect(previousCheckbox).not.toBeChecked();
    await expect(weekFor(habit.name, 0)).toBeVisible();
    await calendar.getByRole('button', { name: 'Сегодня' }).click();
    await expect(todayCheckbox).toBeChecked();
    await expect(weekFor(habit.name, 1)).toBeVisible();
    await previousCheckbox.click();
    await expect(previousCheckbox).toBeChecked();
    await expect(weekFor(habit.name, 2)).toBeVisible();
    expect(mutations).toEqual([`PUT ${completions}/${previous}`, `PUT ${completions}/${previous}`, `DELETE ${completions}/${previous}`, `PUT /api/habits/${anotherHabit.id}/completions/${previous}`, `PUT ${completions}/${previous}`]);
    expect(calls.filter((call) => call === 'POST /api/guest-session')).toHaveLength(1);

    await expandButton.click();
    await expect(habits.getByRole('heading', { name: habit.name })).toBeFocused();
    await expect(habits.getByText(anotherHabit.name)).toHaveCount(0);
    await expect(habits.getByText('Март 2026 г.')).toBeVisible();
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.')).toBeChecked();
    await expect(dayCheckbox(habit.name, '28 февраля 2026 г.')).toHaveCount(0);
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.').locator('xpath=ancestor::label'))
      .toHaveCSS('outline-style', 'none');
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.').locator('xpath=ancestor::label'))
      .toHaveCSS('border-top-width', '1px');
    await habits.getByRole('button', { name: 'Предыдущий месяц' }).click();
    await expect(habits.getByText('Февраль 2026 г.')).toBeVisible();
    await expect(dayCheckbox(habit.name, '28 февраля 2026 г.')).toBeChecked();
    await dayCheckbox(habit.name, '23 февраля 2026 г.').click();
    await expect(dayCheckbox(habit.name, '23 февраля 2026 г.')).toBeChecked();
    await calendar.getByRole('button', { name: 'Сегодня' }).click();
    await expect(habits.getByText('Март 2026 г.')).toBeVisible();
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.')).toBeChecked();
    await habits.getByRole('button', { name: 'Следующий месяц' }).click();
    await expect(habits.getByText('Апрель 2026 г.')).toBeVisible();
    await habits.getByRole('button', { name: 'Предыдущий месяц' }).click();
    await expect(habits.getByText('Март 2026 г.')).toBeVisible();
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.')).toBeChecked();
    await habits.getByRole('button', { name: `Свернуть месяц: ${habit.name}` }).click();
    await expect(expandButton).toBeFocused();
    await expect(weekFor(habit.name, 3)).toBeVisible();
    await expect(habits.getByText(anotherHabit.name)).toBeVisible();

    await expandButton.click();
    const deleteButton = habits.getByRole('button', { name: `Удалить привычку: ${habit.name}` });
    const panelHeading = habits.getByRole('heading', { name: habit.name });
    const collapseButton = habits.getByRole('button', { name: `Свернуть месяц: ${habit.name}` });
    const deleteBox = await deleteButton.boundingBox();
    const headingBox = await panelHeading.boundingBox();
    const collapseBox = await collapseButton.boundingBox();
    const panelBox = await panelHeading.locator('xpath=ancestor::section[1]').boundingBox();
    expect(deleteBox).not.toBeNull();
    expect(headingBox).not.toBeNull();
    expect(collapseBox).not.toBeNull();
    expect(panelBox).not.toBeNull();
    if (deleteBox && headingBox && collapseBox) {
      expect(deleteBox.x).toBeLessThan(headingBox.x);
      expect(collapseBox.x).toBeGreaterThan(headingBox.x + headingBox.width);
    }
    if (headingBox && panelBox) {
      const headingCenter = headingBox.x + headingBox.width / 2;
      const panelCenter = panelBox.x + panelBox.width / 2;
      expect(Math.abs(headingCenter - panelCenter)).toBeLessThanOrEqual(2);
    }
    await deleteButton.click();
    const dialog = habits.getByRole('dialog', { name: 'Удалить привычку?' });
    await expect(dialog).toBeVisible();
    await expect(dialog.locator('svg')).toBeVisible();
    await expect(dialog).toHaveCSS('border-top-color', 'rgb(178, 96, 96)');
    const dialogBox = await dialog.boundingBox();
    expect(dialogBox).not.toBeNull();
    if (dialogBox) {
      expect(dialogBox.x).toBeGreaterThanOrEqual(15);
      expect(dialogBox.x + dialogBox.width).toBeLessThanOrEqual(width - 15);
    }
    const cancelButton = dialog.getByRole('button', { name: 'Отмена' });
    await expect(cancelButton).toBeFocused();
    expect(await dialog.evaluate(
      (element) => getComputedStyle(element, '::backdrop').backdropFilter,
    )).toContain('blur');
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(deleteButton).toBeFocused();
    await deleteButton.click();
    const confirmButton = dialog.getByRole('button', { name: `Да, удалить привычку: ${habit.name}` });
    await expect(confirmButton).toBeVisible();
    await page.mouse.move(0, 0);
    await expect(confirmButton).toHaveCSS('background-color', 'rgb(178, 58, 58)');
    await cancelButton.click();
    await expect(dialog).toBeHidden();
    await deleteButton.click();
    await confirmButton.click();
    await expect(habits.getByRole('heading', { name: habit.name })).toHaveCount(0);
    await expect(habits.getByRole('heading', { name: 'Привычки' })).toBeFocused();
    await expect(dayCheckbox(habit.name, '1 марта 2026 г.')).toHaveCount(0);
    await expect(habits.getByText(anotherHabit.name)).toBeVisible();
    await expect(expandButton).toHaveCount(0);

    await expect(habits.getByRole('button', { name: /История:/ })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test('создание требует валидного имени и ручного повтора; страницы списка загружаются отдельно', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
  const posted: unknown[] = [];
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
        result.items = [{ ...habit, completed: false, completed_dates: [] }];
      }
      await route.fulfill({ json: result });
    } else {
      await route.abort();
    }
  });

  await page.goto('/');
  const habits = page.getByRole('region', { name: 'Привычки' });
  const name = habits.getByLabel('Название привычки');
  const add = habits.getByRole('button', { name: 'Добавить привычку' });
  const alert = habits.getByRole('alert');
  const firstRow = habits.getByRole('checkbox', { name: 'Привычка 1, 23 февраля 2026 г.' });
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
  await expect(habits.getByRole('checkbox', { name: `${habit.name}, 1 марта 2026 г.` })).toBeVisible();
  await expect(firstRow).toBeVisible();
  await expect(habits.getByRole('button', { name: 'Показать ещё' })).toHaveCount(0);
  await expect(habits.getByRole('button', { name: /История:/ })).toHaveCount(0);
});

test('переименование в развёрнутой панели: валидация, ошибка сети, отмена и сохранение', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-03-02T00:30:00Z'));
  const patched: unknown[] = [];
  let currentName = habit.name;
  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    if (call === 'POST /api/guest-session') {
      await route.fulfill({ status: 204 });
    } else if (call === newsCall) {
      await route.fulfill({ json: emptyNews });
    } else if (call === 'GET /api/profile') {
      await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
    } else if (call === 'GET /api/habits') {
      await route.fulfill({
        json: { date: today, items: [{ ...habit, name: currentName, completed: false, completed_dates: [] }], next_offset: null },
      });
    } else if (call === `GET ${completions}`) {
      await route.fulfill({ json: { completed_dates: [] } });
    } else if (call === `PATCH /api/habits/${habit.id}`) {
      patched.push(request.postDataJSON());
      if (patched.length === 1) {
        await route.fulfill({ status: 500 });
      } else {
        const last: unknown = patched[patched.length - 1];
        if (typeof last === 'object' && last !== null && 'name' in last && typeof last.name === 'string') {
          currentName = last.name;
        }
        await route.fulfill({ json: { id: habit.id, name: currentName } });
      }
    } else {
      await route.abort();
    }
  });

  await page.goto('/');
  const habits = page.getByRole('region', { name: 'Привычки' });
  await habits.getByRole('button', { name: `Развернуть месяц: ${habit.name}` }).click();
  await expect(habits.getByRole('heading', { name: habit.name })).toBeFocused();

  const editButton = habits.getByRole('button', { name: `Переименовать привычку: ${habit.name}` });
  await editButton.click();
  const input = habits.getByLabel('Новое название привычки');
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(habit.name);
  const saveButton = habits.getByRole('button', { name: `Сохранить название: ${habit.name}` });
  const cancelButton = habits.getByRole('button', { name: `Отменить переименование: ${habit.name}` });
  await page.mouse.move(0, 0);
  await expect(cancelButton).toHaveCSS('background-color', 'rgb(255, 245, 245)');
  await expect(cancelButton).toHaveCSS('border-top-color', 'rgb(178, 96, 96)');
  await expect(input).toHaveCSS('text-align', 'center');

  await input.fill('   ');
  await saveButton.click();
  await expect(habits.getByRole('alert')).toContainText('от 1 до 100 символов');
  expect(patched).toEqual([]);

  await input.fill('  Утренняя разминка  ');
  await saveButton.click();
  await expect(habits.getByRole('alert')).toContainText('Не удалось переименовать привычку');
  await expect(input).toHaveValue('  Утренняя разминка  ');
  expect(patched).toEqual([{ name: 'Утренняя разминка' }]);

  await input.press('Escape');
  await expect(habits.getByRole('heading', { name: habit.name })).toBeFocused();
  await expect(editButton).toBeVisible();

  await editButton.click();
  await expect(input).toHaveValue(habit.name);
  await input.fill('Утренняя разминка');
  await habits.getByRole('button', { name: `Сохранить название: ${habit.name}` }).click();
  await expect(habits.getByRole('heading', { name: 'Утренняя разминка' })).toBeFocused();
  expect(patched).toEqual([{ name: 'Утренняя разминка' }, { name: 'Утренняя разминка' }]);

  await habits.getByRole('button', { name: 'Свернуть месяц: Утренняя разминка' }).click();
  await expect(habits.getByRole('button', { name: 'Развернуть месяц: Утренняя разминка' })).toBeVisible();
  await expect(habits.getByRole('checkbox', { name: 'Утренняя разминка, 1 марта 2026 г.' })).toBeVisible();
});
