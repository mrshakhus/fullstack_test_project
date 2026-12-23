import { expect, test } from '@playwright/test';
import type { ProfileRead, ProfileWrite } from '../../src/shared/api/generated/types.gen';
import { emptyNews, newsPath } from './news-fixtures';

test('после ошибки сохранения черновик остаётся и его можно отправить повторно', async ({ page }) => {
  const draft: ProfileWrite = { birth_date: '2000-05-01', interests: ['space_and_astronomy'] };
  const savedProfile: ProfileRead = { ...draft, age: 26, zodiac_sign: 'taurus' };
  const calls: string[] = [];
  const saveBodies: unknown[] = [];
  const newsCall = `GET ${newsPath}`;

  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    calls.push(call);

    if (call === 'POST /api/guest-session') {
      await route.fulfill({ status: 204 });
    } else if (call === newsCall) {
      await route.fulfill({ json: emptyNews });
    } else if (call === 'GET /api/profile') {
      await route.fulfill({ status: 404, json: { detail: 'Профиль не найден' } });
    } else if (call === 'GET /api/habits') {
      await route.fulfill({ json: { date: searchParams.get('date'), items: [], next_offset: null } });
    } else if (call === 'PUT /api/profile') {
      saveBodies.push(request.postDataJSON());
      if (saveBodies.length === 1) {
        await route.fulfill({ status: 500, body: 'Internal Server Error' });
      } else {
        await route.fulfill({ status: 201, json: savedProfile });
      }
    } else {
      await route.abort();
    }
  });

  await page.goto('/');
  const birthDate = page.getByLabel('Дата рождения');
  const space = page.getByRole('checkbox', { name: 'Космос и астрономия' });
  const save = page.getByRole('button', { name: 'Сохранить профиль' });
  const summary = page.getByRole('region', { name: 'По дате рождения' });

  await expect(birthDate).toHaveValue('');
  const spaceChoice = page.locator('.profile-choice', { has: space });
  await expect(spaceChoice).toHaveCSS('min-block-size', '32px');
  await expect(spaceChoice).toHaveCSS('padding-inline-start', '8.4px');
  await expect(spaceChoice).toHaveCSS('font-weight', '650');
  await expect(space).not.toBeChecked();
  await expect(page.getByText('Данные профиля', { exact: true })).toHaveCount(0);
  await expect(summary).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Привычки' }).getByText('Пока нет привычек.', { exact: false })).toBeVisible();

  await birthDate.fill(draft.birth_date);
  await space.check();
  await save.click();

  const profile = page.getByRole('region', { name: 'Гостевой профиль' });
  await expect(profile.getByRole('alert')).toContainText('Не удалось сохранить профиль');
  await expect(birthDate).toHaveValue(draft.birth_date);
  await expect(space).toBeChecked();

  await save.click();

  await expect(profile.getByRole('status')).toHaveText('Профиль сохранён.');
  await expect(profile.locator('.profile-saved-icon')).toBeVisible();
  await expect(profile.getByRole('alert')).toHaveCount(0);
  await expect(summary.getByText('Возраст:', { exact: true })).toBeVisible();
  await expect(summary.getByText('26', { exact: true })).toBeVisible();
  await expect(summary.getByText(/Телец/)).toBeVisible();
  await expect(summary.locator('.profile-derived-avatar')).toHaveCount(0);
  await expect(summary).toHaveCSS('border-top-width', '1px');
  await expect(summary).toHaveCSS('border-top-color', 'rgb(111, 138, 123)');
  await expect(summary).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  const birthDateBox = await birthDate.boundingBox();
  const derivedBox = await summary.boundingBox();
  if (!birthDateBox || !derivedBox) throw new Error('Не отображаются поле даты или блок возраста');
  expect(Math.abs(birthDateBox.height - derivedBox.height)).toBeLessThan(1);
  expect(
    Math.abs(birthDateBox.y + birthDateBox.height - (derivedBox.y + derivedBox.height)),
  ).toBeLessThan(1);
  await expect(page.getByText('По последней сохранённой дате.')).toHaveCount(0);
  await expect.poll(() => calls.filter((call) => call === newsCall).length).toBe(2);
  expect(calls.filter((call) => call === newsCall)).toEqual([newsCall, newsCall]);
  expect(calls.filter((call) => call === 'GET /api/habits')).toEqual(['GET /api/habits']);
  expect(calls.filter((call) => call !== 'GET /api/habits' && call !== newsCall)).toEqual([
    'POST /api/guest-session',
    'GET /api/profile',
    'PUT /api/profile',
    'PUT /api/profile',
  ]);
  expect(saveBodies).toEqual([draft, draft]);
});

test('сброс всех данных очищает профиль и привычки после подтверждения', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  const draft: ProfileWrite = { birth_date: '2000-05-01', interests: ['space_and_astronomy'] };
  const savedProfile: ProfileRead = { ...draft, age: 26, zodiac_sign: 'taurus' };
  const calls: string[] = [];
  const newsCall = `GET ${newsPath}`;
  let saved: ProfileRead | null = null;
  let resetDone = false;

  await page.route('/api/**', async (route) => {
    const request = route.request();
    const { pathname, search, searchParams } = new URL(request.url());
    const call = `${request.method()} ${pathname === '/api/news' ? pathname + search : pathname}`;
    calls.push(call);

    if (call === 'POST /api/guest-session') {
      await route.fulfill({ status: 204 });
    } else if (call === newsCall) {
      await route.fulfill({ json: emptyNews });
    } else if (call === 'GET /api/profile') {
      await route.fulfill(saved === null
        ? { status: 404, json: { detail: 'Профиль не найден' } }
        : { json: saved });
    } else if (call === 'PUT /api/profile') {
      saved = savedProfile;
      await route.fulfill({ status: 201, json: saved });
    } else if (call === 'DELETE /api/guest-session/data') {
      saved = null;
      resetDone = true;
      await route.fulfill({ status: 204 });
    } else if (call === 'GET /api/habits') {
      await route.fulfill({
        json: {
          date: searchParams.get('date'),
          items: resetDone ? [] : [{
            id: '98b102b8-b06a-45b5-9765-d4017fb48b0e',
            name: 'Читать десять минут',
            completed: false,
            completed_dates: [],
          }],
          next_offset: null,
        },
      });
    } else {
      await route.abort();
    }
  });

  await page.goto('/');
  const profile = page.getByRole('region', { name: 'Гостевой профиль' });
  const habits = page.getByRole('region', { name: 'Привычки' });
  const birthDate = page.getByLabel('Дата рождения');
  const space = page.getByRole('checkbox', { name: 'Космос и астрономия' });
  await expect(habits.getByText('Читать десять минут')).toBeVisible();

  await birthDate.fill(draft.birth_date);
  await space.check();
  await profile.getByRole('button', { name: 'Сохранить профиль' }).click();
  await expect(profile.getByRole('region', { name: 'По дате рождения' })).toBeVisible();

  const resetButton = profile.getByRole('button', { name: 'Сбросить все данные' });
  const dialog = profile.getByRole('dialog', { name: 'Сбросить все данные?' });
  const resetBox = await resetButton.boundingBox();
  const saveButton = profile.getByRole('button', { name: 'Сохранить профиль' });
  const saveBox = await saveButton.boundingBox();
  await expect(saveButton).toHaveCSS('overflow-wrap', 'normal');
  expect(resetBox).not.toBeNull();
  expect(saveBox).not.toBeNull();
  if (resetBox && saveBox) {
    expect(resetBox.x).toBeLessThan(saveBox.x);
    expect(resetBox.x + resetBox.width).toBeLessThanOrEqual(320);
    expect(saveBox.x + saveBox.width).toBeLessThanOrEqual(320);
  }
  await resetButton.click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Отмена' }).click();
  await expect(dialog).toBeHidden();
  await expect(birthDate).toHaveValue(draft.birth_date);
  expect(calls.filter((call) => call === 'DELETE /api/guest-session/data')).toEqual([]);

  await resetButton.click();
  await dialog.getByRole('button', { name: 'Да, сбросить все данные гостя' }).click();

  await expect(dialog).toBeHidden();
  await expect(birthDate).toHaveValue('');
  await expect(space).not.toBeChecked();
  await expect(profile.getByRole('region', { name: 'По дате рождения' })).toHaveCount(0);
  await expect(profile.getByRole('heading', { name: 'Гостевой профиль' })).toBeFocused();
  await expect(habits.getByText('Пока нет привычек.')).toBeVisible();
  expect(calls.filter((call) => call === 'DELETE /api/guest-session/data'))
    .toEqual(['DELETE /api/guest-session/data']);
  expect(calls.filter((call) => call === 'GET /api/habits')).toHaveLength(2);
  await expect.poll(() => calls.filter((call) => call === newsCall).length).toBe(3);
});
