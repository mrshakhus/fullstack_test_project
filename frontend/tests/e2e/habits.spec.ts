import { expect, test } from '@playwright/test';

test.use({ timezoneId: 'Europe/Moscow' });

test('гость без профиля может отметить привычку на отдельную дату и увидеть её после перезагрузки', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-02-12T10:00:00Z'));
  await page.goto('/');

  const birthDate = page.getByLabel('Дата рождения');
  const day = page.getByLabel('Выбранная дата');
  const habit = page.getByRole('checkbox', { name: 'Читать десять минут' });
  await expect(birthDate).toHaveValue('');
  await expect(day).toHaveValue('2026-02-12');
  await page.getByLabel('Название привычки').fill('  Читать десять минут  ');
  await page.getByRole('button', { name: 'Добавить привычку' }).click();
  await expect(habit).toBeVisible();

  await day.fill('2026-02-10');
  await expect(habit).not.toBeChecked();
  await habit.click();
  await expect(habit).toBeChecked();

  await page.reload();
  await expect(birthDate).toHaveValue('');
  await expect(day).toHaveValue('2026-02-12');
  await day.fill('2026-02-10');
  await expect(habit).toBeChecked();

  await page.getByRole('button', { name: 'История: Читать десять минут' }).click();
  const history = page.getByRole('region', { name: 'История: Читать десять минут' });
  await expect(history.getByRole('listitem')).toHaveText('10 февраля 2026 г.');

  await day.fill('2026-02-11');
  await expect(habit).toBeVisible();
  await expect(habit).not.toBeChecked();
});
