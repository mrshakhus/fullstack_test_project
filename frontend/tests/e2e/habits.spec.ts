import { expect, test } from '@playwright/test';

test.use({ timezoneId: 'Europe/Moscow' });

test('гость без профиля может отметить привычку на отдельную дату и увидеть её после перезагрузки', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-02-12T10:00:00Z'));
  await page.goto('/');

  const birthDate = page.getByLabel('Дата рождения');
  const day = page.getByLabel('Выбранная дата');
  const dayCheckbox = (dateLabel: string) => page.getByRole('checkbox', {
    name: `Читать десять минут, ${dateLabel}`,
  });
  await expect(birthDate).toHaveValue('');
  await expect(day).toHaveValue('2026-02-12');
  await page.getByLabel('Название привычки').fill('  Читать десять минут  ');
  await page.getByRole('button', { name: 'Добавить привычку' }).click();
  await expect(dayCheckbox('12 февраля 2026 г.')).toBeVisible();
  await expect(dayCheckbox('12 февраля 2026 г.')).not.toBeChecked();

  await day.fill('2026-02-10');
  await expect(dayCheckbox('10 февраля 2026 г.')).not.toBeChecked();
  await dayCheckbox('10 февраля 2026 г.').click();
  await expect(dayCheckbox('10 февраля 2026 г.')).toBeChecked();

  await page.reload();
  await expect(birthDate).toHaveValue('');
  await expect(day).toHaveValue('2026-02-12');
  await day.fill('2026-02-10');
  await expect(dayCheckbox('10 февраля 2026 г.')).toBeChecked();

  await page.getByRole('button', { name: 'Развернуть месяц: Читать десять минут' }).click();
  await expect(page.getByText('Февраль 2026 г.')).toBeVisible();
  await expect(dayCheckbox('10 февраля 2026 г.')).toBeChecked();
  await page.getByRole('button', { name: 'Свернуть месяц: Читать десять минут' }).click();

  await day.fill('2026-02-11');
  await expect(dayCheckbox('11 февраля 2026 г.')).toBeVisible();
  await expect(dayCheckbox('11 февраля 2026 г.')).not.toBeChecked();
});
