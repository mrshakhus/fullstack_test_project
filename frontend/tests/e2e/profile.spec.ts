import { expect, test } from '@playwright/test';

test('новый гость может сохранить и отредактировать профиль с проверкой после перезагрузки', async ({ page }) => {
  await page.goto('/');
  const birthDate = page.getByLabel('Дата рождения');
  const science = page.getByRole('checkbox', { name: 'Наука' });
  const sports = page.getByRole('checkbox', { name: 'Спорт' });
  const save = page.getByRole('button', { name: 'Сохранить профиль' });
  const status = page.getByRole('region', { name: 'Гостевой профиль' }).getByRole('status');

  await expect(birthDate).toHaveValue('');
  await birthDate.fill('2000-05-01');
  await science.check();
  await save.click();
  await expect(status).toHaveText('Профиль сохранён.');

  await page.reload();
  await expect(birthDate).toHaveValue('2000-05-01');
  await expect(science).toBeChecked();
  await expect(sports).not.toBeChecked();

  await birthDate.fill('2001-11-15');
  await science.uncheck();
  await sports.check();
  await save.click();
  await expect(status).toHaveText('Профиль сохранён.');

  await page.reload();
  await expect(birthDate).toHaveValue('2001-11-15');
  await expect(science).not.toBeChecked();
  await expect(sports).toBeChecked();
});
